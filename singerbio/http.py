# SIEŤOVÁ VRSTVA: jedna požiadavka GET naraz, riadené presmerovania a prestávky.
# Downloader vracia odpoveď crawlerovi; nevyberá ďalšie odkazy ani neextrahuje údaje.
# Čas ďalšej dovolenej požiadavky sa zapisuje na disk a rešpektuje sa aj po reštarte.
# Pri dočasnej chybe sa požiadavka opakuje, pri blokovaní sa zber pozastaví.

"""GET-only downloader with explicit redirects and a durable HTTP cooldown."""

import hashlib
import math
import os
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests
from requests.adapters import HTTPAdapter

from .links import ORIGIN, normalize_url
from .storage import append_jsonl, read_json, write_json

ROBOTS_URL = ORIGIN + "/robots.txt"


# Výnimka oznamujúca riadené pozastavenie. Crawler zachová čelo fronty, aby bolo možné pokračovať po
# vyriešení problému.
class HttpPaused(RuntimeError):
    """The frontier head remains pending until the operator resumes collection."""


# Špeciálna výnimka pre presmerovanie na už uloženú stránku. Prenáša cieľ a aliasy, aby sa nemuselo
# znova prenášať telo odpovede.
class AlreadyDownloaded(RuntimeError):
    """A redirect points to a valid saved page; do not request its body again."""

    # Uloží známu cieľovú URL a vlastnú kópiu zoznamu prechodných adries presmerovania.
    def __init__(self, target_url, aliases):
        super().__init__(f"Already downloaded: {target_url}")
        self.target_url = target_url
        self.aliases = list(aliases)


# Vráti čas ako ISO 8601 reťazec v UTC. Voliteľný timestamp umožňuje zaznamenať presný čas meraný
# downloaderom alebo použiť riadené hodiny v testoch.
def utc_now(timestamp=None):
    return datetime.fromtimestamp(time.time() if timestamp is None else timestamp,
                                  timezone.utc).isoformat()


# Prevedie hlavičku Retry-After na nezáporný počet sekúnd. Podporuje číselný interval aj HTTP dátum.
# Neplatná hodnota dá 0, záporná prestávka sa nepoužije.
def retry_after_seconds(value, now):
    if not value:
        return 0.0
    try:
        seconds = float(value)
        return max(0.0, seconds) if math.isfinite(seconds) else 0.0
    except (ValueError, TypeError):
        try:
            stamp = parsedate_to_datetime(value)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            return max(0.0, stamp.timestamp() - now)
        except (ValueError, TypeError, OverflowError):
            return 0.0


# Zodpovedá za HTTP reláciu, pravidlá robots.txt, timeouty, opakovania a denník každého pokusu. Hodiny
# a spánok sa dajú nahradiť v testoch.
class Downloader:
    # Nastaví minimálne sekundový odstup a obnoví čas ďalšej povolenej požiadavky z http_state.json.
    # Hlavičky identifikujú crawler a požadujú anglické HTML; automatické retries knižnice sú vypnuté.
    def __init__(self, data_dir, delay=1, contact="VINF course project, local operator",
                 session=None, clock=time.time, sleep=time.sleep):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.clock, self.sleep = clock, sleep
        self.delay = max(1.0, float(delay))
        self.state_path = self.data_dir / "http_state.json"
        self.state = read_json(self.state_path, {})
        self.next_allowed = float(self.state.get("next_allowed_at", 0))
        self.session = session or requests.Session()
        # Automatické pokusy Requests/urllib3 sú vypnuté: všetky opakovania musia prejsť naším
        # časovačom a denníkom.
        self.session.mount("https://", HTTPAdapter(max_retries=0))
        self.user_agent = f"VINFSingerBioCrawler/1.0 ({contact})"
        # Hlavičky sa nastavia raz pre celú reláciu. User-Agent identifikuje projekt; Accept a Accept-
        # Language uprednostnia očakávaný formát a jazyk.
        self.session.headers.update({
            "User-Agent": self.user_agent,
            "Accept": "text/html, application/xhtml+xml, text/plain;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate",
        })
        self.robots = None

    # Existencia súboru STOP je požiadavka operátora na pozastavenie. Vyvolá HttpPaused bez zmazania
    # rozpracovaného stavu.
    def _stop_requested(self):
        if (self.data_dir / "STOP").exists():
            raise HttpPaused("manual_stop")

    # Čaká do uloženého času next_allowed. Spí najviac jednu sekundu naraz, aby vedel rýchlo zachytiť
    # STOP.
    def _wait(self):
        self._stop_requested()
        while self.next_allowed > self.clock():
            self.sleep(min(1.0, self.next_allowed - self.clock()))
            self._stop_requested()

    # Po skončení pokusu vypočíta a trvalo uloží najbližší dovolený štart ďalšej požiadavky. Platí
    # väčšia z bežnej prestávky a prestávky požadovanej serverom alebo opakovaním.
    def _schedule(self, finished, extra=0):
        self.next_allowed = finished + max(self.delay, extra)
        self.state["next_allowed_at"] = self.next_allowed
        self.state["last_attempt_finished_at"] = utc_now(finished)
        self.state["delay_seconds"] = self.delay
        write_json(self.state_path, self.state)

    @staticmethod
    # Samostatne povoľuje iba robots.txt na správnom hoste. Profilová URL politika by túto technickú
    # cestu odmietla, preto má vlastnú presnú kontrolu.
    def _robots_route(url):
        try:
            parsed = urlsplit(url)
            return (parsed.scheme in {"http", "https"}
                    and parsed.hostname == "singers.beyouth.me"
                    and parsed.port in {None, 80, 443}
                    and not parsed.username and not parsed.password
                    and parsed.path == "/robots.txt" and not parsed.query)
        except (TypeError, ValueError):
            return False

    @staticmethod
    # Overí, že odpoveď vyzerá ako robots.txt a obsahuje User-agent. HTML alebo prázdny dokument sa
    # nepovažuje za povolenie sťahovať.
    def _validate_robots(text):
        if not text.strip() or "<html" in text.casefold() or "<!doctype" in text.casefold():
            raise HttpPaused("Invalid or HTML robots.txt; collection paused")
        directives = [line.partition("#")[0].strip().casefold()
                      for line in text.splitlines()]
        if not any(line.startswith("user-agent:") and line.split(":", 1)[1].strip()
                   for line in directives):
            raise HttpPaused("robots.txt has no valid User-agent directive")

    # Použije overenú lokálnu kópiu robots mladšiu než 24 hodín alebo ju obnoví cez GET. Vytvorí
    # RobotFileParser a predĺži odstup podľa Crawl-delay alebo Request-rate.
    def load_robots(self):
        path = self.data_dir / "robots.txt"
        # Lokálne robots sa môže použiť iba s časom stiahnutia a nevypršanou 24-hodinovou platnosťou;
        # ďalej sa overuje aj jeho SHA-256.
        fresh = (path.exists() and "robots_fetched_at" in self.state
                 and self.clock() - float(self.state["robots_fetched_at"]) < 86400)
        if fresh:
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != self.state.get("robots_sha256"):
                raise HttpPaused("Saved robots.txt failed integrity verification")
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as error:
                raise HttpPaused("Saved robots.txt has invalid UTF-8") from error
        else:
            response = self._fetch(ROBOTS_URL, robots_request=True)
            # Pri neexistujúcom robots.txt sa vytvorí explicitné pravidlo Allow. Iné chyby servera sa
            # nepovažujú za rovnakú situáciu.
            if response.status_code == 404:
                text = "User-agent: *\nAllow: /\n"
            elif response.status_code == 200:
                mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().casefold()
                if mime and mime != "text/plain":
                    raise HttpPaused(f"Unexpected robots.txt MIME: {mime}")
                try:
                    text = response.content.decode("utf-8-sig")
                except UnicodeDecodeError as error:
                    raise HttpPaused("robots.txt has invalid UTF-8") from error
                self._validate_robots(text)
            else:
                raise HttpPaused(f"robots.txt returned HTTP {response.status_code}")
            raw = text.encode("utf-8")
            temporary = path.with_suffix(".txt.tmp")
            with temporary.open("wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            self.state["robots_fetched_at"] = self.clock()
            self.state["robots_sha256"] = hashlib.sha256(raw).hexdigest()
            self.state["robots_status"] = response.status_code
            write_json(self.state_path, self.state)
        self._validate_robots(text)
        parser = RobotFileParser(ROBOTS_URL)
        parser.parse(text.splitlines())
        self.robots = parser
        crawl_delay = parser.crawl_delay(self.user_agent) or parser.crawl_delay("*") or 0
        rate = parser.request_rate(self.user_agent) or parser.request_rate("*")
        # Zvolí sa najprísnejšia prestávka. Použitie celého rate.seconds je konzervatívne aj vtedy,
        # keď Request-rate povoľuje viac požiadaviek v intervale.
        self.delay = max(self.delay, crawl_delay, rate.seconds if rate else 0)
        # Include the robots request itself in the advertised cooldown.
        self.next_allowed = max(self.next_allowed,
                                float(self.state["robots_fetched_at"]) + self.delay)
        self.state["next_allowed_at"] = self.next_allowed
        self.state["delay_seconds"] = self.delay
        write_json(self.state_path, self.state)

    # Verejný vstup na stiahnutie profilu alebo žánru. Najskôr overí URL a STOP, obnoví potrebné
    # robots a až potom spustí riadený cyklus _fetch.
    def fetch(self, url, known_target=None):
        canonical = normalize_url(url)
        if canonical is None:
            raise HttpPaused(f"Out-of-scope URL rejected: {url}")
        self._stop_requested()
        if self.robots is None or self.clock() - float(self.state.get("robots_fetched_at", 0)) >= 86400:
            self.load_robots()
        return self._fetch(canonical, known_target=known_target)

    # Vykoná jednotlivé pokusy GET. Každý prechod presmerovania znova overí, zaznamená jeho čas a
    # dodrží prestávku. Vráti odpoveď obohatenú o crawl_* metadáta pre crawler.
    def _fetch(self, url, known_target=None, robots_request=False):
        current_url = url
        aliases = []
        redirects = 0
        attempts = 0
        failures = 0
        while True:
            if robots_request:
                if not self._robots_route(current_url):
                    raise HttpPaused(f"Out-of-scope robots redirect rejected: {current_url}")
                current_url = ROBOTS_URL
            else:
                current_url = normalize_url(current_url)
                if current_url is None:
                    raise HttpPaused("Out-of-scope redirect rejected")
                # Po presmerovaní možno zistiť, že cieľ už máme. Výnimka odovzdá aliasy crawlerovi
                # ešte pred ďalším GET.
                if redirects and known_target is not None and known_target(current_url):
                    raise AlreadyDownloaded(current_url, aliases)
                if not self.robots.can_fetch(self.user_agent, current_url):
                    raise HttpPaused(f"robots.txt disallows {current_url}")
            if current_url in aliases:
                raise HttpPaused(f"Redirect loop at {current_url}; duplicate request prevented")
            # Pred KAŽDÝM GET sa čaká na povolený čas, teda aj pred robots, opakovaním a ďalším krokom
            # presmerovania.
            self._wait()
            started = self.clock()
            attempts += 1
            response = None
            failure = None
            try:
                # Timeout 10 s platí pre spojenie, 30 s pre nečinnosť pri čítaní.
                # allow_redirects=False zabezpečí, že ďalší GET nebude mimo nášho riadenia.
                response = self.session.request("GET", current_url, timeout=(10, 30),
                                                allow_redirects=False)
            except requests.RequestException as error:
                failure = str(error)
            finished = self.clock()
            status = response.status_code if response is not None else None
            # Opakovateľné sú sieťové chyby, obmedzenie HTTP 429 a serverové chyby 5xx. Ostatné stavy
            # sa vyhodnocujú samostatne.
            retriable = failure is not None or status == 429 or (status is not None and 500 <= status < 600)
            extra = retry_after_seconds(response.headers.get("Retry-After"), finished) if response is not None else 0
            if retriable:
                failures += 1
                # Exponenciálny odstup je pri troch zlyhaniach 30, 60 a 120 sekúnd. Po treťom sa zber
                # pozastaví, ale posledný cooldown zostáva uložený.
                extra = max(extra, 30 * (2 ** (failures - 1)))
            self._schedule(finished, extra)
            # Zaznamená sa aj neúspešný pokus. Časy started_at, finished_at a next_allowed_at umožňujú
            # spätne skontrolovať dodržanie prestávok.
            append_jsonl(self.data_dir / "http_attempts.jsonl", {
                "url": current_url, "method": "GET", "started_at": utc_now(started),
                "finished_at": utc_now(finished), "status": status, "error": failure,
                "attempt": attempts, "redirect": redirects,
                "next_allowed_at": self.next_allowed,
                "content_type": response.headers.get("Content-Type") if response is not None else None,
                "retry_after": response.headers.get("Retry-After") if response is not None else None,
            })
            if retriable:
                if failures < 3:
                    continue
                raise HttpPaused(f"HTTP/network failure after {failures} attempts at {current_url}: {failure or status}")
            if status in {401, 403}:
                raise HttpPaused(f"HTTP {status} at {current_url}; collection paused")
            # Presmerovania sa sledujú ručne, najviac päťkrát. Location sa vyrieši voči aktuálnej URL
            # a v ďalšom kole prejde kontrolami od začiatku.
            if status in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location")
                if not location or redirects >= 5:
                    raise HttpPaused("Missing Location or redirect limit exceeded")
                if current_url not in aliases:
                    aliases.append(current_url)
                current_url = urljoin(current_url, location)
                redirects += 1
                failures = 0
                continue
            if status == 200:
                # Aj HTTP 200 môže obsahovať stránku overenia návštevníka. Kontrola známych značiek
                # zabráni vydávaniu takej odpovede za hudobný profil.
                fragment = response.text[:100000].casefold()
                if any(marker in fragment for marker in ("cf-chl-", "verify you are human", "g-recaptcha", "checking your browser", "challenge-platform")):
                    raise HttpPaused(f"Challenge page at {current_url}; collection paused")
            # Tieto doplnené atribúty nie sú údaje interpreta. Sú to technické metadáta prenosu, ktoré
            # crawler zapíše do denníka.
            response.crawl_final_url = current_url
            response.crawl_aliases = aliases
            response.crawl_attempts = attempts
            response.crawl_redirects = redirects
            response.crawl_fetched_at = utc_now(finished)
            return response
