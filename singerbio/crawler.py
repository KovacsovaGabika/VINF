# RIADENIE ZBERU: fronta URL -> HTTP odpoveď -> pôvodné HTML -> nové odkazy.
# Tento modul riadi poradie práce. Samotnú sieťovú komunikáciu vykonáva Downloader
# z http.py a získavanie odkazov z HTML zabezpečuje discover_links z links.py.
# self.pending je zoznam položiek čakajúcich na spracovanie v poradí FIFO.
# self.queued urýchľuje kontrolu URL už vo fronte; self.completed eviduje hotové URL.
# Obsah stránok sa tu ešte nemení na údaje interpretov; to robí extract.py.

"""One resumable FIFO frontier, with URL deduplication before network requests."""

import hashlib
import json
import os
import uuid
from contextlib import contextmanager
from email.message import Message
from pathlib import Path

from .html_regex import html_tokens
from .http import AlreadyDownloaded, Downloader, HttpPaused, utc_now
from .links import ORIGIN, classify_url, discover_links, normalize_url, valid_page
from .storage import append_jsonl, read_json, read_jsonl, write_bytes, write_json

STATE_VERSION = 1
RULES_VERSION = 1
HTML_MIMES = {"text/html", "application/xhtml+xml"}


@contextmanager
# Získa výhradný zámok korpusu počas celého bloku with. Vstupom je priečinok dát. Windows zamyká jeden
# bajt cez msvcrt, ostatné systémy používajú flock. finally uvoľní zámok aj pri výnimke; samotný
# existujúci súbor neznamená aktívny proces.
def crawl_lock(data_dir):
    path = Path(data_dir) / ".crawl.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise HttpPaused("Another crawler owns this corpus") from error
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _html_info(head):
    """Read charset and canonical link from the REGEX tokens in the HTML prefix."""
    charset = canonical = None
    for token in html_tokens(head):
        if isinstance(token, str) or token.closing:
            continue
        attrs = token.attrs
        if token.name == "meta":
            if attrs.get("charset"):
                charset = attrs["charset"]
            elif (attrs.get("http-equiv") or "").casefold() == "content-type":
                message = Message()
                message["content-type"] = attrs.get("content") or ""
                charset = message.get_content_charset()
        elif token.name == "link" and "canonical" in (attrs.get("rel") or "").casefold().split():
            canonical = attrs.get("href")
    return charset, canonical


# Prevedie pôvodné bajty odpovede na text. Kódovanie sa volí z HTTP hlavičky, HTML, dodaného odhadu
# alebo UTF-8. Vráti trojicu text, použité kódovanie a deklarovaný kanonický odkaz; originálne bajty
# zostávajú na uloženie nezmenené.
def decode_page(content, content_type="", encoding=None):
    charset, _ = _html_info(content[:16384].decode("ascii", errors="ignore"))
    message = Message()
    message["content-type"] = content_type
    codec = message.get_content_charset() or charset or encoding or "utf-8"
    try:
        text = content.decode(codec, errors="replace")
    except LookupError:
        codec, text = "utf-8", content.decode("utf-8", errors="replace")
    _, canonical = _html_info(text[:16384])
    return text, codec, canonical


# Načíta uložené HTML iba vtedy, ak cesta patrí do korpusu, súbor existuje a súhlasí počet bajtov aj
# SHA-256. Pri chýbajúcom alebo poškodenom súbore vráti None, aby sa dal znovu zaradiť do fronty.
def verified_bytes(directory, record):
    """Return unchanged bytes only after checking containment, length and SHA-256."""
    directory = Path(directory).resolve()
    path = (directory / record["path"]).resolve()
    if not path.is_relative_to(directory):
        raise ValueError("Stored HTML path escapes the corpus")
    if not path.is_file():
        return None
    content = path.read_bytes()
    if len(content) != record["bytes"] or hashlib.sha256(content).hexdigest() != record["sha256"]:
        return None
    return content


# Vytvorí odtlačok zdroja, verzie pravidiel a počiatočných URL. Bráni obnoveniu starej fronty pod inou
# konfiguráciou zberu.
def profile_hash(config):
    payload = [ORIGIN, RULES_VERSION, config["seed_urls"]]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()


# Uchováva frontu, množiny URL, denník uložených stránok a mapu obsahových hashov. Stav v pamäti
# pravidelne zapisuje do frontier.json, aby sa zber dal obnoviť.
class Crawler:
    # Založí prázdny stav. downloader môže byť dodaný zvonka, čo v testoch umožňuje použiť falošné
    # odpovede bez internetu. Metóda ešte nezačína sťahovanie.
    def __init__(self, data_dir, config, downloader=None):
        self.directory = Path(data_dir).resolve()
        self.config = dict(config)
        self.downloader = downloader
        self.state = {}
        self.pending = []
        self.queued = set()
        self.completed = set()
        self.pages = {}
        self.digests = {}
        self.committed = set()
        self.prepared = False

    # Overí zdroj, verziu pravidiel, platné počiatočné profily a limity. Chybné nastavenia odmietne
    # skôr, než vznikne sieťová požiadavka.
    def _check_config(self):
        if self.config.get("source_origin", ORIGIN) != ORIGIN or self.config.get("rules_version", RULES_VERSION) != RULES_VERSION:
            raise ValueError("Configuration belongs to a different source or rules version")
        if not self.config.get("seed_urls") or any(classify_url(url) != "artist" for url in self.config["seed_urls"]):
            raise ValueError("Seed URLs must be observed SingerBio artist pages")
        if float(self.config.get("delay_seconds", 1)) < 1:
            raise ValueError("Minimum HTTP delay is one second")
        if int(self.config.get("target_bytes", 7000000000)) < 0:
            raise ValueError("Target cannot be negative")

    # Normalizuje objavenú URL a zaradí ju na koniec FIFO fronty len raz. K URL uloží typ stránky,
    # odkiaľ prišla, sekciu a čas objavenia. Vracia True pri pridaní, False pri odmietnutí alebo
    # duplicite.
    def enqueue(self, url, referrer=None, section="seed", discovered_at=None):
        canonical = normalize_url(url, referrer)
        if canonical is None or canonical in self.queued or canonical in self.completed:
            return False
        # append pridáva novú položku na koniec fronty. Spolu s čítaním pending[0] tým vzniká FIFO:
        # prvá pridaná URL sa spracuje ako prvá.
        self.pending.append({"url": canonical, "kind": classify_url(canonical),
                             "referrer": referrer, "section": section,
                             "discovered_at": discovered_at or utc_now()})
        self.queued.add(canonical)
        return True

    # Kontroluje, že záznam denníka vznikol pre tento zdroj a pravidlá a neobsahuje nepovolenú URL.
    # Neoveruje ešte samotné bajty HTML.
    def _check_record(self, record):
        if record.get("source_origin") != ORIGIN or record.get("rules_version") != RULES_VERSION:
            raise ValueError("Response journal belongs to another source or rules version")
        if normalize_url(record.get("url")) is None:
            raise ValueError("Response journal contains an out-of-scope URL")

    # Zaradí overený záznam medzi známe stránky a označí všetky jeho URL aliasy ako hotové. Pri
    # platnom HTML uloží hash do mapy na rozpoznávanie duplicitného obsahu.
    def _register_page(self, record):
        canonical = record["canonical_url"]
        self.pages[canonical] = record
        self.completed.update([record["url"], record["final_url"], canonical, *record.get("aliases", [])])
        self.committed.add(record["record_id"])
        if record.get("valid"):
            self.digests.setdefault((record["kind"], record["sha256"]), record)

    # Dokončí prerušené uloženie stránky podľa page_commit.json. Ak HTML už bezpečne existuje, doplní
    # chýbajúci záznam denníka najviac raz a odstráni pomocný commit.
    def _recover_commit(self, journal):
        path = self.directory / "page_commit.json"
        record = read_json(path)
        if record is None:
            return
        self._check_record(record)
        if verified_bytes(self.directory, record) is not None:
            if not any(row.get("record_id") == record["record_id"] for row in journal):
                append_jsonl(self.directory / "crawl_metadata.jsonl", record)
                journal.append(record)
                print(f"{utc_now()} Recovered durable page commit: {record['url']}", flush=True)
        path.unlink()

    # Obnoví zber z kontrolného bodu a denníka. Skontroluje uložené HTML, chýbajúce dáta zaradí späť,
    # obnoví čakajúce URL a počiatočné odkazy. Z už uložených, ale ešte nezaevidovaných stránok obnoví
    # objavovanie odkazov.
    def _prepare(self):
        self._check_config()
        stored = read_json(self.directory / "frontier.json")
        expected = profile_hash(self.config)
        if stored is not None and (stored.get("version") != STATE_VERSION or stored.get("source_origin") != ORIGIN
                                   or stored.get("rules_version") != RULES_VERSION or stored.get("profile_hash") != expected):
            raise ValueError("This frontier is incompatible with the configured source and seeds")
        print(f"{utc_now()} Preparing SingerBio frontier and verifying saved HTML", flush=True)
        self.state = stored or {"version": STATE_VERSION, "source_origin": ORIGIN,
                               "rules_version": RULES_VERSION, "profile_hash": expected,
                               "pending": [], "pilot_verified": False, "seed_urls": self.config["seed_urls"]}
        # Kontrolný bod hovorí, z ktorých uložených stránok už boli objavené odkazy. Denník môže po
        # páde obsahovať aj novší záznam než tento bod.
        checkpoint = set(self.state.get("committed_record_ids", []))
        self.prepared = True
        self.state.update(running=True, process_id=os.getpid(), phase="restoring",
                          stop_reason=None, pause_reason=None, run_started_at=utc_now(),
                          target_bytes=int(self.config.get("target_bytes", 7000000000)))
        journal = read_jsonl(self.directory / "crawl_metadata.jsonl")
        for record in journal:
            self._check_record(record)
        self._recover_commit(journal)
        latest = {record["canonical_url"]: record for record in journal if record.get("event") == "page"}
        # Sem patria stránky, ktorých súbor chýba alebo nesedí jeho hash. Ich pôvodná URL sa neskôr
        # znovu zaradí na stiahnutie.
        missing = []
        for index, record in enumerate(latest.values(), 1):
            if verified_bytes(self.directory, record) is None:
                missing.append(record)
            else:
                self._register_page(record)
            if index % 50 == 0:
                print(f"{utc_now()} Verified {index}/{len(latest)} saved pages", flush=True)
        for row in journal:
            if row.get("event") == "alias" and row["target_url"] in self.completed:
                self.completed.update([row["url"], *row.get("aliases", [])])
        for record in missing:
            self.enqueue(record["url"], record.get("referrer"), record.get("section", "recovery"), record.get("discovered_at"))
        for item in self.state.get("pending", []):
            self.enqueue(item["url"], item.get("referrer"), item.get("section", "seed"), item.get("discovered_at"))
        for url in self.config["seed_urls"]:
            self.enqueue(url)
        for record in self.pages.values():
            # HTML uložené tesne pred pádom môže byť platné, ale jeho odkazy ešte nemusia byť vo
            # fronte. Obnovíme preto aj tento krok.
            if record.get("valid") and record["record_id"] not in checkpoint:
                content = verified_bytes(self.directory, record)
                text, _, _ = decode_page(content, record.get("content_type", ""), record.get("encoding"))
                self._discover(text, record["final_url"])
        if self.downloader is None:
            self.downloader = Downloader(self.directory, delay=self.config.get("delay_seconds", 1),
                                         contact=self.config.get("contact", "VINF course project, local operator"))
        self.state["phase"] = "collecting"
        self._persist(True)
        print(f"{utc_now()} Ready: artists={self._totals()[0]} pending={len(self.pending)}", flush=True)

    # Pre každý povolený odkaz nájdený v konkrétnom HTML zavolá enqueue. Do fronty prenáša aj zdrojovú
    # stránku a názov sekcie.
    def _discover(self, text, url):
        for link in discover_links(text, url):
            self.enqueue(link["url"], url, link["section"])

    # Počíta počet a veľkosť relevantných profilov. Slovník podľa SHA-256 zabezpečí, že obsahová
    # duplicita nezvýši počet ani objem.
    def _totals(self):
        artists = {}
        for row in self.pages.values():
            if row.get("relevant"):
                artists.setdefault(row["sha256"], row)
        return len(artists), sum(row["bytes"] for row in artists.values())

    # Uloží aktuálnu frontu, hotové URL, spracované záznamy a štatistiky do atómového kontrolného
    # bodu. current_url sa pri ukončení vyprázdni.
    def _persist(self, running, reason=None):
        artists, size = self._totals()
        self.state.update(pending=self.pending, completed_urls=sorted(self.completed),
                          committed_record_ids=sorted(self.committed), current_url=self.state.get("current_url") if running else None,
                          running=running, updated_at=utc_now(), corpus_artists=artists, corpus_bytes=size,
                          delay_seconds=float(getattr(self.downloader, "delay", self.config.get("delay_seconds", 1))))
        if reason is not None:
            self.state["stop_reason"] = reason
        write_json(self.directory / "frontier.json", self.state)

    # Spracuje úspešne prijatú HTTP odpoveď: určí URL a typ, preverí HTML, odhalí duplicity a uloží
    # pôvodné bajty spolu s metadátami. Z platnej stránky potom objaví ďalšie odkazy. Vracia záznam
    # uloženia alebo záznam aliasu.
    def _write_page(self, item, response):
        content = response.content
        final = normalize_url(getattr(response, "crawl_final_url", None) or getattr(response, "url", None) or item["url"])
        if final is None:
            raise HttpPaused("Response has an out-of-scope final URL")
        mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().casefold()
        text, encoding, declaration = decode_page(content, response.headers.get("Content-Type", ""))
        declared = normalize_url(declaration, final) if declaration else final
        canonical = declared or final
        kind = classify_url(final)
        # Platnosť vyžaduje HTTP 200, HTML MIME, povolenú kanonickú URL rovnakého typu a očakávanú
        # štruktúru stránky. Chybové stránky sa nepovažujú za profily.
        valid = response.status_code == 200 and mime in HTML_MIMES and declared is not None and classify_url(canonical) == kind and valid_page(text, final)
        known = next((row for row in self.pages.values() if row.get("valid")
                      and canonical in row.get("aliases", [])), None) if valid else None
        if known is not None:
            aliases = list(dict.fromkeys([item["url"], final, canonical, *getattr(response, "crawl_aliases", [])]))
            aliases = [url for url in aliases if normalize_url(url) == url]
            row = {"event": "alias", "source_origin": ORIGIN, "rules_version": RULES_VERSION,
                   "url": item["url"], "final_url": final, "target_url": known["canonical_url"],
                   "aliases": aliases, "via": "html_canonical", "status": response.status_code,
                   "kind": kind, "valid": True, "received_bytes": len(content),
                   "referrer": item.get("referrer"), "section": item["section"],
                   "discovered_at": item["discovered_at"], "recorded_at": utc_now()}
            append_jsonl(self.directory / "crawl_metadata.jsonl", row)
            self.completed.update(aliases)
            return row
        # Hash sa počíta z pôvodných rozbalených bajtov HTTP odpovede. Názov súboru podľa obsahu
        # umožňuje odhaliť zhodné HTML pod rôznymi URL.
        digest = hashlib.sha256(content).hexdigest()
        duplicate = self.digests.get((kind, digest)) if valid else None
        relative = duplicate["path"] if duplicate else f"{'html/artists' if kind == 'artist' else 'html/genres'}/{digest}.html"
        if not valid:
            relative = f"errors/{digest}.html"
        aliases = list(dict.fromkeys([item["url"], final, canonical, *getattr(response, "crawl_aliases", [])]))
        aliases = [url for url in aliases if normalize_url(url) == url]
        record = {"event": "page", "record_id": uuid.uuid4().hex, "source_origin": ORIGIN,
                  "rules_version": RULES_VERSION, "source": "http", "url": item["url"],
                  "final_url": final, "canonical_url": canonical, "aliases": aliases,
                  "kind": kind, "artist_slug": canonical.rsplit("/", 1)[-1] if kind == "artist" else None,
                  "referrer": item.get("referrer"), "section": item["section"],
                  "discovered_at": item["discovered_at"], "recorded_at": utc_now(),
                  "fetched_at": getattr(response, "crawl_fetched_at", None) or utc_now(),
                  "method": "GET", "status": response.status_code,
                  "content_type": response.headers.get("Content-Type", ""), "mime": mime,
                  "encoding": encoding, "bytes": len(content), "sha256": digest,
                  "attempts": getattr(response, "crawl_attempts", 1),
                  "redirects": getattr(response, "crawl_redirects", 0), "path": relative,
                  "valid": valid, "relevant": valid and kind == "artist",
                  "duplicate_of": duplicate["canonical_url"] if duplicate else None}
        commit = self.directory / "page_commit.json"
        # Poradie obnoviteľného uloženia: najprv plán commit, potom HTML, potom denník. Až po
        # dokončení sa pomocný commit odstráni.
        write_json(commit, record)
        if duplicate is None:
            write_bytes(self.directory / relative, content)
        append_jsonl(self.directory / "crawl_metadata.jsonl", record)
        commit.unlink()
        self._register_page(record)
        if valid:
            self._discover(text, final)
        return record

    # Odstráni spracované čelo fronty a vyradí ďalšie čakajúce aliasy už hotových stránok. Zostaví
    # aktuálnu množinu queued a vymaže označenie práve spracúvanej URL.
    def _finish_item(self, item):
        self.pending.pop(0)
        self.queued.discard(item["url"])
        self.pending[:] = [row for row in self.pending if row["url"] not in self.completed]
        self.queued = {row["url"] for row in self.pending}
        self.state["current_url"] = None

    # HLAVNÁ SLUČKA CRAWLERA. Najskôr obnoví stav a potom opakuje: skontrolovať limity -> vybrať prvú
    # položku -> stiahnuť -> uložiť -> odstrániť z fronty -> uložiť stav. Pri pozastavení alebo chybe
    # uchová rozpracovanú URL na ďalší pokus.
    def run(self, max_artists=None, max_pages=None):
        if (max_artists is not None and max_artists < 0) or (max_pages is not None and max_pages < 0):
            raise ValueError("Run limits must be non-negative")
        with crawl_lock(self.directory):
            try:
                self._prepare()
                processed = 0
                while True:
                    artists, size = self._totals()
                    if (self.directory / "STOP").exists():
                        raise HttpPaused("manual_stop")
                    if self.config.get("target_bytes", 7000000000) and size >= int(self.config.get("target_bytes", 7000000000)):
                        reason = "target_reached"
                        break
                    if max_artists and artists >= max_artists:
                        reason = "artist_limit"
                        break
                    if max_pages is not None and processed >= max_pages:
                        reason = "page_limit"
                        break
                    # Prázdna fronta znamená, že už neostala žiadna objavená povolená URL. To je bežné
                    # dokončenie zberu, aj keď sa nedosiahol cieľ v GB.
                    if not self.pending:
                        reason = "frontier_exhausted"
                        break
                    # TU SA VYBERÁ POLOŽKA Z FRONTY. Index 0 znamená prvú čakajúcu položku. Zatiaľ ju
                    # neodstraňujeme, aby zostala obnoviteľná pri chybe.
                    item = self.pending[0]
                    # URL sa mohla medzičasom dokončiť cez presmerovanie inej položky. V takom prípade
                    # sa jej ďalšie sťahovanie preskočí.
                    if item["url"] in self.completed:
                        self._finish_item(item)
                        continue
                    # item je slovník s metadátami; jeho kľúč url obsahuje samotnú adresu. Pred
                    # požiadavkou sa aktuálna URL uloží do kontrolného bodu.
                    self.state["current_url"] = item["url"]
                    self._persist(True)
                    try:
                        # TU PREBIEHA SŤAHOVANIE vybratej URL. known_target je funkcia na overenie, či
                        # cieľ presmerovania už máme uložený.
                        response = self.downloader.fetch(item["url"], known_target=self.completed.__contains__)
                    except AlreadyDownloaded as alias:
                        row = {"event": "alias", "source_origin": ORIGIN, "rules_version": RULES_VERSION,
                               "url": item["url"], "target_url": alias.target_url,
                               "aliases": alias.aliases, "referrer": item.get("referrer"),
                               "section": item["section"], "discovered_at": item["discovered_at"], "recorded_at": utc_now()}
                        append_jsonl(self.directory / "crawl_metadata.jsonl", row)
                        self.completed.update([item["url"], *alias.aliases])
                        print(f"{utc_now()} Known redirect skipped: {item['url']} -> {alias.target_url}", flush=True)
                    else:
                        # Prijatá odpoveď sa overí a trvalo uloží. _write_page zároveň môže zaradiť
                        # nové odkazy na koniec fronty.
                        row = self._write_page(item, response)
                        artists, size = self._totals()
                        print(f"{utc_now()} {row['status']} {row['kind']} valid={row['valid']} artists={artists} bytes={size} {item['url']}", flush=True)
                    # Po úspešnom spracovaní alebo potvrdenom aliase sa aktuálna položka odstráni z
                    # fronty.
                    self._finish_item(item)
                    processed += 1
                    # Po aktualizácii fronty sa uloží nový kontrolný bod. Prerušenie preto nespôsobí
                    # stratu už dokončenej práce.
                    self._persist(True)
                self.state["phase"] = "finished"
                self._persist(False, reason)
                return {"stop_reason": reason, "artist_pages": self._totals()[0],
                        "artist_html_bytes": self._totals()[1], "pending": len(self.pending)}
            except (HttpPaused, KeyboardInterrupt, OSError, ValueError):
                if self.prepared:
                    import sys
                    error = sys.exc_info()[1]
                    # Výnimka nezmaže frontu. Stav paused a dôvod zastavenia sa uložia pred odovzdaním
                    # chyby volajúcemu.
                    self.state.update(phase="paused", pause_reason=str(error) or "interrupted")
                    self._persist(False, "paused")
                raise
