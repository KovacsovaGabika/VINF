# TESTY HTTP POLITIKY POMOCOU FAKE HODÍN A RELÁCIE.
# FakeClock posúva čas bez skutočného čakania, FakeSession vracia pripravené odpovede.
# V testoch sa kontrolujú parametre GET, časové odstupy, robots a počet pokusov.
# Žiadny z týchto testov nevolá skutočný web ani neobchádza jeho blokovanie.

"""Offline HTTP policy tests; no public site is contacted."""

import json
from datetime import datetime, timezone
from email.utils import format_datetime

import pytest
import requests

from singerbio.http import (AlreadyDownloaded, Downloader, HttpPaused,
                            ROBOTS_URL, retry_after_seconds)

ARTIST = "https://singers.beyouth.me/artist/madonna"
OTHER = "https://singers.beyouth.me/artist/eminem"


# Riadené hodiny umožnia overiť aj minútové prestávky okamžite, bez reálneho spánku.
class FakeClock:
    # Nastaví počiatočný testovací čas a záznam požadovaných prestávok.
    def __init__(self, now=100):
        self.now = float(now)
        self.sleeps = []

    # Vráti aktuálny testovací čas rovnakým rozhraním ako time.time.
    def time(self):
        return self.now

    # Posunie testovací čas a zaznamená odstup namiesto reálneho uspania procesu.
    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


# Pripraví HTTP odpoveď vrátane tela, stavu a hlavičiek pre falošnú reláciu.
def response(status=200, body=b"<html lang='en'><body>Artist biography</body></html>", headers=None):
    result = requests.Response()
    result.status_code = status
    result._content = body
    result.encoding = "utf-8"
    result.headers.update({"Content-Type": "text/html; charset=utf-8"})
    if headers:
        result.headers.update(headers)
    return result


# Vytvorí odpoveď robots.txt s testovanými pravidlami.
def robots(body=b"User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /search?\n", status=200):
    return response(status, body, {"Content-Type": "text/plain; charset=utf-8"})


# Zachytí volania siete a poskytne pripravené výsledky. Záznam argumentov umožňuje overiť timeouty a
# zákaz automatických presmerovaní.
class FakeSession:
    # Uloží sekvenciu odpovedí a pripraví hlavičky a evidenciu požiadaviek.
    def __init__(self, queue, clock, duration=0.2):
        self.queue = list(queue)
        self.clock = clock
        self.duration = duration
        self.headers = {}
        self.calls = []
        self.mounts = []

    # Nahradí nastavenie adaptéra relácie bez skutočného sieťového spojenia.
    def mount(self, scheme, adapter):
        self.mounts.append((scheme, adapter))

    # Zaznamená metódu, URL a parametre a vráti nasledujúcu pripravenú odpoveď alebo chybu.
    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, "started": self.clock.time(), **kwargs})
        self.clock.now += self.duration
        result = self.queue.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


# Zostaví skutočný Downloader s falošnou reláciou, hodinami a dočasným priečinkom.
def downloader(tmp_path, queue, *, delay=1, clock=None, duration=0.2):
    clock = clock or FakeClock()
    session = FakeSession(queue, clock, duration=duration)
    result = Downloader(tmp_path, delay=delay, contact="test operator",
                        session=session, clock=clock.time, sleep=clock.sleep)
    return result, session, clock


# Načíta uložené HTTP pokusy pre kontrolu časov a stavov.
def records(tmp_path):
    return [json.loads(line) for line in (tmp_path / "http_attempts.jsonl").read_text().splitlines()]


# Prevedie zaznamenaný ISO čas na číslo na jednoduché porovnanie intervalov.
def timestamp(value):
    return datetime.fromisoformat(value).timestamp()


# Overí explicitné GET, hlavičky, timeout 10/30 a aspoň sekundový odstup od dokončenia
# predchádzajúceho pokusu.
def test_timeout_headers_get_and_one_second_after_every_finished_request(tmp_path):
    instance, session, clock = downloader(tmp_path, [robots(), response(), response()])
    first = instance.fetch(ARTIST)
    instance.fetch(OTHER)
    assert [call["url"] for call in session.calls] == [ROBOTS_URL, ARTIST, OTHER]
    assert all(call["method"] == "GET" and call["timeout"] == (10, 30)
               and call["allow_redirects"] is False for call in session.calls)
    assert session.headers["User-Agent"] == "VINFSingerBioCrawler/1.0 (test operator)"
    assert session.headers["Accept-Language"].startswith("en")
    journal = records(tmp_path)
    for previous, current in zip(journal, journal[1:]):
        assert timestamp(current["started_at"]) - timestamp(previous["finished_at"]) >= 0.999999
    assert first.crawl_final_url == ARTIST
    assert first.crawl_attempts == 1 and first.crawl_redirects == 0
    assert first.crawl_aliases == []
    state = json.loads((tmp_path / "http_state.json").read_text())
    assert state["next_allowed_at"] == pytest.approx(clock.time() + 1)


@pytest.mark.parametrize("requested_delay", [0, 0.5, 1, 2])
# Aj pri menšej zadanej hodnote musí downloader vynútiť minimálne jednu sekundu.
def test_minimum_delay_enforced(tmp_path, requested_delay):
    instance, session, clock = downloader(tmp_path, [robots(), response()], delay=requested_delay)
    instance.fetch(ARTIST)
    assert session.calls[1]["started"] - session.calls[0]["started"] >= max(1, requested_delay) + session.duration - 1e-9
    assert instance.delay == max(1, requested_delay)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
# Každý presmerovaný GET prejde čakaním a zaznamená sa spolu s aliasmi.
def test_explicit_redirect_get_wait_and_metadata(tmp_path, status):
    instance, session, _ = downloader(tmp_path, [robots(), response(status, headers={"Location": "/artist/eminem#top"}), response()])
    result = instance.fetch(ARTIST)
    assert [call["url"] for call in session.calls] == [ROBOTS_URL, ARTIST, OTHER]
    assert result.crawl_final_url == OTHER
    assert result.crawl_aliases == [ARTIST]
    assert result.crawl_attempts == 2
    assert result.crawl_redirects == 1
    journal = records(tmp_path)
    assert timestamp(journal[-1]["started_at"]) - timestamp(journal[-2]["finished_at"]) >= 0.999999


# Známy cieľ presmerovania sa nenačíta znova, ale prenesie sa informácia o aliase.
def test_redirect_to_saved_page_never_requests_target(tmp_path):
    instance, session, _ = downloader(tmp_path, [robots(), response(302, headers={"Location": OTHER})])
    checked = []
    def known(url):
        checked.append(url)
        return url == OTHER
    with pytest.raises(AlreadyDownloaded) as captured:
        instance.fetch(ARTIST, known_target=known)
    assert captured.value.target_url == OTHER
    assert captured.value.aliases == [ARTIST]
    assert checked == [OTHER]
    assert [call["url"] for call in session.calls] == [ROBOTS_URL, ARTIST]
    assert len(records(tmp_path)) == 2


# Cyklus presmerovaní sa odhalí pred ďalším opakovaným GET.
def test_redirect_loop_never_repeats_request_to_same_url(tmp_path):
    instance, session, _ = downloader(tmp_path, [robots(), response(302, headers={"Location": OTHER}),
                                               response(302, headers={"Location": ARTIST})])
    with pytest.raises(HttpPaused, match="Redirect loop"):
        instance.fetch(ARTIST)
    assert [call["url"] for call in session.calls] == [ROBOTS_URL, ARTIST, OTHER]


@pytest.mark.parametrize("target", [
    "https://example.com/artist/eminem", "/api/artist", "/search?q=test",
    "/sitemap.xml", "/genres", "/artist/eminem?x=1", "/assets/photo.jpg",
    "https://singers.beyouth.me.evil.example/artist/eminem", "/robots.txt",
])
# Každý cieľ presmerovania podlieha URL politike, takže nepovolený host alebo cesta nedostane
# požiadavku.
def test_every_redirect_rejects_out_of_scope_without_get(tmp_path, target):
    instance, session, _ = downloader(tmp_path, [robots(), response(302, headers={"Location": target})])
    with pytest.raises(HttpPaused):
        instance.fetch(ARTIST)
    assert len(session.calls) == 2


@pytest.mark.parametrize("target", ["/api/artist", "/search", "/sitemap.xml", "/robots.txt", "/genres", "https://example.com/artist/a"])
# Verejný fetch pre profily nesmie navštevovať technické alebo nepovolené cesty.
def test_public_request_cannot_access_special_or_forbidden_routes(tmp_path, target):
    url = target if target.startswith("https") else "https://singers.beyouth.me" + target
    instance, session, _ = downloader(tmp_path, [])
    with pytest.raises(HttpPaused):
        instance.fetch(url)
    assert not session.calls


@pytest.mark.parametrize("body, expected_delay", [
    (b"User-agent: *\nCrawl-delay: 4\nAllow: /\n", 4),
    (b"User-agent: *\nRequest-rate: 2/7\nAllow: /\n", 7),
])
# Odstup uvedený v robots sa vzťahuje aj na prechod od samotného robots k prvej stránke.
def test_robots_advertised_cooldown_applies_after_robots_too(tmp_path, body, expected_delay):
    instance, session, _ = downloader(tmp_path, [robots(body), response()])
    instance.fetch(ARTIST)
    assert instance.delay == expected_delay
    assert session.calls[1]["started"] - session.calls[0]["started"] >= expected_delay + session.duration - 1e-9


# Zakázaný profil vyvolá pozastavenie ešte pred odoslaním jeho GET.
def test_robots_disallow_artist_stops_before_artist_request(tmp_path):
    instance, session, _ = downloader(tmp_path, [robots(b"User-agent: *\nDisallow: /artist/\n")])
    with pytest.raises(HttpPaused, match="disallows"):
        instance.fetch(ARTIST)
    assert [call["url"] for call in session.calls] == [ROBOTS_URL]


@pytest.mark.parametrize("bad", [
    robots(b"<html><body>Oops</body></html>"), robots(b""), robots(b"not robots rules"),
    response(200, b"User-agent: *\nAllow: /\n", {"Content-Type": "text/html"}),
])
# Neplatný alebo HTML dokument robots sa nepomýli s povolením sťahovania.
def test_corrupt_or_html_robots_never_silently_allows(tmp_path, bad):
    instance, session, _ = downloader(tmp_path, [bad])
    with pytest.raises(HttpPaused):
        instance.fetch(ARTIST)
    assert [call["url"] for call in session.calls] == [ROBOTS_URL]


# Nesprávne UTF-8 robots spôsobí riadené pozastavenie.
def test_invalid_utf8_robots_pauses(tmp_path):
    instance, session, _ = downloader(tmp_path, [robots(b"User-agent: *\nAllow: /\n\xff")])
    with pytest.raises(HttpPaused, match="UTF-8"):
        instance.fetch(ARTIST)
    assert len(session.calls) == 1


# Neexistujúci robots sa spracuje ako povolenie a jeho HTTP pokus zostane v denníku.
def test_robots_404_means_no_policy_and_is_audited(tmp_path):
    instance, session, _ = downloader(tmp_path, [robots(status=404), response()])
    assert instance.fetch(ARTIST).status_code == 200
    assert records(tmp_path)[0]["status"] == 404


# Špeciálna cesta robots sa nesmie presmerovať na profil alebo cudzí host.
def test_robots_redirect_cannot_reach_artist_or_off_origin(tmp_path):
    instance, session, _ = downloader(tmp_path, [response(302, headers={"Location": ARTIST})])
    with pytest.raises(HttpPaused, match="robots redirect"):
        instance.fetch(ARTIST)
    assert len(session.calls) == 1


# Platná uložená kópia sa znovu nesťahuje; jej pozmenenie odhalí SHA-256.
def test_saved_robots_reused_but_corruption_pauses(tmp_path):
    instance, _, clock = downloader(tmp_path, [robots(), response()])
    instance.fetch(ARTIST)
    resumed, session, _ = downloader(tmp_path, [response()], clock=clock)
    resumed.fetch(OTHER)
    assert [call["url"] for call in session.calls] == [OTHER]
    (tmp_path / "robots.txt").write_text("User-agent: *\nAllow: /\n# tampered", encoding="utf-8")
    corrupted, session, _ = downloader(tmp_path, [], clock=clock)
    with pytest.raises(HttpPaused, match="integrity"):
        corrupted.fetch(ARTIST)
    assert not session.calls


# Nová inštancia Downloadera musí obnoviť uložený čas čakania z disku.
def test_persistent_cooldown_survives_resume(tmp_path):
    instance, _, clock = downloader(tmp_path, [robots(), response()])
    instance.fetch(ARTIST)
    end = clock.time()
    resumed, session, _ = downloader(tmp_path, [response()], clock=clock)
    resumed.fetch(OTHER)
    assert session.calls[0]["started"] >= end + 1 - 1e-9


@pytest.mark.parametrize("failure", [requests.ConnectionError("offline"), response(429), response(503), response(599)])
# Tri neúspešné pokusy majú exponenciálne odstupy a posledná prestávka zostane uložená aj pri
# pozastavení.
def test_retry_backoff_30_60_120_is_persisted(tmp_path, failure):
    instance, session, clock = downloader(tmp_path, [robots(), failure, failure, failure])
    with pytest.raises(HttpPaused):
        instance.fetch(ARTIST)
    artist_calls = session.calls[1:]
    assert len(artist_calls) == 3
    assert artist_calls[1]["started"] == pytest.approx(artist_calls[0]["started"] + session.duration + 30)
    assert artist_calls[2]["started"] == pytest.approx(artist_calls[1]["started"] + session.duration + 60)
    assert instance.next_allowed == pytest.approx(clock.time() + 120)
    assert records(tmp_path)[-1]["next_allowed_at"] == instance.next_allowed


# Úspech po opakovaní rešpektuje aj dlhší interval požadovaný serverom.
def test_success_after_retry_and_longer_server_wait(tmp_path):
    instance, session, _ = downloader(tmp_path, [robots(), response(503, headers={"Retry-After": "90"}), response()])
    result = instance.fetch(ARTIST)
    assert result.crawl_attempts == 2
    assert session.calls[2]["started"] == pytest.approx(session.calls[1]["started"] + session.duration + 90)


# Aj úspešná odpoveď môže prikázať Retry-After pre nasledujúci GET.
def test_successful_response_retry_after_persists_for_next_request(tmp_path):
    instance, session, _ = downloader(tmp_path, [robots(), response(headers={"Retry-After": "6"}), response()])
    instance.fetch(ARTIST)
    instance.fetch(OTHER)
    assert session.calls[-1]["started"] == pytest.approx(session.calls[-2]["started"] + session.duration + 6)


# Retry-After vo formáte HTTP dátumu sa prevedie na správny interval.
def test_retry_after_http_date():
    future = format_datetime(datetime.fromtimestamp(120, timezone.utc), usegmt=True)
    assert retry_after_seconds(future, 100) == 20
    assert retry_after_seconds("nonsense", 100) == 0
    assert retry_after_seconds("-5", 100) == 0
    assert retry_after_seconds("inf", 100) == 0


@pytest.mark.parametrize("result", [response(403), response(401), response(body=b"<html>Verify you are human</html>")])
# Odmietnutie prístupu a známe overovacie stránky zastavia zber.
def test_block_or_challenge_pauses_without_bypass(tmp_path, result):
    instance, session, _ = downloader(tmp_path, [robots(), result])
    with pytest.raises(HttpPaused):
        instance.fetch(ARTIST)
    assert len(session.calls) == 2
    assert records(tmp_path)[-1]["status"] == result.status_code


# Súbor STOP sa vyhodnotí skôr, než by sa čakal vzdialený časovač.
def test_stop_file_prevents_request_even_with_future_timer(tmp_path):
    instance, session, clock = downloader(tmp_path, [])
    instance.next_allowed = clock.time() + 120
    (tmp_path / "STOP").touch()
    with pytest.raises(HttpPaused, match="manual_stop"):
        instance.fetch(ARTIST)
    assert not session.calls
    assert not clock.sleeps


# Aj dlhý cooldown sa dá prerušiť operátorským STOP najneskôr pri ďalšom sekundovom kroku čakania.
def test_stop_file_interrupts_long_wait_within_one_second(tmp_path):
    instance, session, clock = downloader(tmp_path, [robots()])
    instance.load_robots()
    instance.next_allowed = clock.time() + 120
    def stop_sleep(seconds):
        clock.sleep(seconds)
        (tmp_path / "STOP").touch()
    instance.sleep = stop_sleep
    with pytest.raises(HttpPaused, match="manual_stop"):
        instance.fetch(ARTIST)
    assert clock.sleeps[-1] == 1
    assert len(session.calls) == 1
