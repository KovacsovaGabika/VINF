# TESTY SCHVÁLENIA MALÉHO PILOTNÉHO ZBERU.
# PilotNetwork pripraví dvadsať profilov aj žánrové prechody bez internetu.
# Overuje sa, že pilot_verified vznikne až po kontrole uložených dát a HTTP pravidiel.

"""The automatic full run must be gated by a verified, independent pilot."""

from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

from singerbio.crawler import Crawler
from singerbio.links import ORIGIN
from singerbio.stats import collect_stats, verify_pilot
from singerbio.storage import append_jsonl, read_json, read_jsonl, write_json

SEEDS = [ORIGIN + "/artist/" + name for name in ("madonna", "eminem", "taylor-swift", "wolfgang-amadeus-mozart")]


# Malá simulovaná sieť profilov a žánrov s evidenciou navštívených URL.
class PilotNetwork:
    delay = 1

    # Pripraví počítadlá a údaje pre testovacie odpovede.
    def __init__(self, directory):
        self.directory = Path(directory)
        self.calls = []
        self.time = 1791800000.0

    # Vráti lokálnu odpoveď pre testovaciu adresu a zapíše technické údaje pokusu.
    def fetch(self, url, known_target=None):
        self.calls.append(url)
        name = url.rsplit("/", 1)[-1]
        if "/genres/" in url:
            body = '<html lang="en"><main><h1>pop artists</h1><h2>Most famous pop artists</h2><div class="grid"><a href="/artist/madonna">Madonna</a></div></main></html>'
        else:
            links = ''
            genre = ''
            if url == SEEDS[0]:
                genre = '<a href="/genres/pop">pop</a>'
                links = '<section aria-labelledby="similar-artists"><h2 id="similar-artists">Similar artists</h2><div class="grid">' + ''.join(f'<a href="/artist/person-{number}">Person {number}</a>' for number in range(16)) + '</div></section>'
            body = f'<html lang="en"><main><header><h1>{name}</h1>{genre}</header>{links}</main></html>'
        started = self.time
        finished = started + .1
        self.time = finished + 1.1
        iso = lambda value: datetime.fromtimestamp(value, timezone.utc).isoformat()
        append_jsonl(self.directory / "http_attempts.jsonl", {
            "url": url, "method": "GET", "started_at": iso(started), "finished_at": iso(finished),
            "next_allowed_at": finished + 1, "status": 200, "error": None})
        response = requests.Response()
        response.status_code = 200
        response._content = body.encode("utf-8")
        response.headers["Content-Type"] = "text/html"
        response.url = url
        return response


# Spustí crawler nad falošnou sieťou do určeného počtu profilov a vráti pripravený dočasný korpus.
def create_pilot(directory):
    config = {"seed_urls": SEEDS, "source_origin": ORIGIN, "rules_version": 1,
              "delay_seconds": 1, "target_bytes": 550000000}
    network = PilotNetwork(directory)
    Crawler(directory, config, network).run(max_artists=20)
    return config, network


# Úspešný pilot má aspoň 20 pôvodných profilov, prechod cez žáner a žiadne zbytočné opakované
# požiadavky.
def test_verified_pilot_has_twenty_original_artists_genre_links_and_no_repeat(tmp_path):
    config, network = create_pilot(tmp_path)
    before = {path: path.read_bytes() for path in (tmp_path / "html").rglob("*.html")}
    assert verify_pilot(tmp_path)["pilot_verified"]
    assert read_json(tmp_path / "frontier.json")["pilot_verified"]
    assert collect_stats(tmp_path)["unique_artist_pages"] == 20
    resumed = PilotNetwork(tmp_path)
    Crawler(tmp_path, config, resumed).run()
    assert resumed.calls == []
    assert network.calls[:4] == SEEDS
    assert len(network.calls) == len(set(network.calls))
    assert before == {path: path.read_bytes() for path in (tmp_path / "html").rglob("*.html")}


# Nedostatočný počet profilov nesmie zapísať úspešné overenie.
def test_pilot_below_minimum_cannot_enable_full_collection(tmp_path):
    config = {"seed_urls": SEEDS, "target_bytes": 550000000}
    Crawler(tmp_path, config, PilotNetwork(tmp_path)).run(max_artists=4)
    with pytest.raises(ValueError, match="20 valid"):
        verify_pilot(tmp_path)
    assert not read_json(tmp_path / "frontier.json")["pilot_verified"]


# Pozmenené pôvodné HTML spôsobí odmietnutie pilotu.
def test_pilot_rejects_corrupt_original_html(tmp_path):
    create_pilot(tmp_path)
    page = next((tmp_path / "html/artists").glob("*.html"))
    page.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="valid unique"):
        verify_pilot(tmp_path)
    assert not read_json(tmp_path / "frontier.json")["pilot_verified"]


# Kontroluje sa aj skutočný odstup medzi časmi, nielen tvrdenie next_allowed_at v denníku.
def test_pilot_checks_one_second_even_if_journal_next_allowed_is_wrong(tmp_path):
    create_pilot(tmp_path)
    rows = read_jsonl(tmp_path / "http_attempts.jsonl")
    rows[0]["next_allowed_at"] = 0
    rows[1]["started_at"] = rows[0]["finished_at"]
    (tmp_path / "http_attempts.jsonl").write_text('')
    for row in rows:
        append_jsonl(tmp_path / "http_attempts.jsonl", row)
    with pytest.raises(ValueError, match="one-second"):
        verify_pilot(tmp_path)


# Sieťový denník nesmie obsahovať požiadavky na assety ani nepovolené vyhľadávacie cesty.
def test_pilot_rejects_asset_or_search_http_attempt(tmp_path):
    create_pilot(tmp_path)
    path = tmp_path / "http_attempts.jsonl"
    rows = read_jsonl(path)
    rows[0]["url"] = ORIGIN + "/search?q=madonna"
    path.write_text('')
    for row in rows:
        append_jsonl(path, row)
    with pytest.raises(ValueError, match="out-of-scope"):
        verify_pilot(tmp_path)
