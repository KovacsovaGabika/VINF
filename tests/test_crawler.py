# TESTY RIADENIA ZBERU BEZ SKUTOČNÉHO INTERNETU.
# FakeDownloader vracia pripravené odpovede a pamätá si požadované URL.
# Malé HTML sa vyrába v pomocných funkciách artist a genre. tmp_path oddeľuje dáta.
# assert kontroluje výsledok, počet HTTP volaní aj uložený stav po chybách a reštarte.
# Parametrizácia vytvára viac prípadov z jedného testu, preto počet funkcií nie je
# rovnaký ako konečný počet testov zobrazený pytestom.

"""Acceptance tests for the independent HTML-link corpus and crash recovery."""

import hashlib
import json
from pathlib import Path

import pytest
import requests

from singerbio.crawler import Crawler, crawl_lock
from singerbio.http import AlreadyDownloaded, HttpPaused
from singerbio.links import ORIGIN
from singerbio.stats import collect_stats
from singerbio.storage import read_json, read_jsonl, write_json


# Vytvorí adresu malého testovacieho profilu na povolenom hoste.
def url(slug):
    return ORIGIN + "/artist/" + slug


# Vytvorí adresu žánrovej stránky pre pripravenú testovaciu sieť odkazov.
def genre_url(slug):
    return ORIGIN + "/genres/" + slug


SEEDS = [url(name) for name in ("madonna", "eminem", "taylor-swift", "wolfgang-amadeus-mozart")]


# Zostaví minimálny platný profil s vloženými odkazmi. Slúži na overenie navigácie, nie obsahovej
# extrakcie biografie.
def artist(name="Artist", *, genres=(), debut=(), similar=(), noise=""):
    genre_anchors = "".join(f'<a href="/genres/{slug}">{slug}</a>' for slug in genres)
    debut_anchors = "".join(f'<li><a href="/artist/{slug}">{slug}</a></li>' for slug in debut)
    similar_anchors = "".join(f'<li><a href="/artist/{slug}">{slug}</a></li>' for slug in similar)
    return (f'<!doctype html><html lang="en"><main><header><h1>{name}</h1>{genre_anchors}</header>'
            f'<div><p>Debuted around 1980</p><ul>{debut_anchors}</ul></div>'
            f'<section aria-labelledby="similar-artists"><div><h2 id="similar-artists">Similar artists</h2></div>'
            f'<ul>{similar_anchors}</ul></section>{noise}</main></html>').encode("utf-8")


# Zostaví malú žánrovú stránku s požadovanými sekciami na testovanie hraníc objavovania.
def genre(name="Pop", *, famous=(), more=()):
    famous_links = "".join(f'<li><a href="/artist/{slug}">{slug}</a></li>' for slug in famous)
    more_links = "".join(f'<li><a href="/artist/{slug}">{slug}</a></li>' for slug in more)
    return (f'<html lang="en"><main><h1>{name} artists</h1>'
            f'<h2>Most famous {name} artists</h2><ul>{famous_links}</ul>'
            f'<section><h2>More {name} artists</h2><ul>{more_links}</ul></section></main></html>').encode("utf-8")


# Vytvorí objekt napodobňujúci HTTP odpoveď s bajtmi, stavom a hlavičkami. Crawler tak používa rovnaké
# rozhranie ako pri Requests.
def result(body, status=200, *, final=None, aliases=()):
    response = requests.Response()
    response.status_code = status
    response._content = body
    response.encoding = "utf-8"
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    response.crawl_attempts = 1
    response.crawl_redirects = len(aliases)
    response.crawl_fetched_at = "2026-10-12T12:00:00+00:00"
    response.crawl_aliases = list(aliases)
    if final is not None:
        response.crawl_final_url = final
    return response


# Náhrada siete založená na slovníku URL -> pripravený výsledok. Umožňuje overiť poradie volaní a
# vyvolať chybu na konkrétnom mieste.
class FakeDownloader:
    # Uloží pripravené odpovede a založí záznam volaní pre následné overenie testom.
    def __init__(self, pages, redirects=None):
        self.pages = pages
        self.redirects = redirects or {}
        self.calls = []
        self.known_checks = []

    # Zaznamená URL a vydá pripravenú odpoveď, presmerovanie alebo chybu. Neposiela reálny GET.
    def fetch(self, target, known_target=None):
        self.calls.append(target)
        if target in self.redirects:
            destination = self.redirects[target]
            self.known_checks.append(destination)
            if known_target and known_target(destination):
                raise AlreadyDownloaded(destination, [target])
        value = self.pages[target]
        if isinstance(value, list):
            value = value.pop(0)
        if isinstance(value, BaseException):
            raise value
        response = result(value) if isinstance(value, bytes) else value
        if not hasattr(response, "crawl_final_url"):
            response.crawl_final_url = self.redirects.get(target, target)
        return response


# Vytvorí minimálnu platnú konfiguráciu so zadanými počiatočnými URL a limitom.
def config(seeds=None, target=550_000_000):
    return {"source_origin": ORIGIN, "rules_version": 1, "delay_seconds": 1,
            "target_bytes": target, "seed_urls": seeds or [SEEDS[0]]}


# Načíta uložený frontier.json, aby test kontroloval aj stav na disku a nielen premenné objektu.
def front(data_dir):
    return read_json(data_dir / "frontier.json")


# Vráti z denníka iba záznamy uložených stránok, oddelene od aliasov presmerovania.
def pages(data_dir):
    return [record for record in read_jsonl(data_dir / "crawl_metadata.jsonl")
            if record.get("event") == "page"]


# Vytvorí mapu názvov súborov a hashov na overenie, že čítacia operácia nezmenila korpus.
def snapshot(directory):
    return {str(path.relative_to(directory)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in directory.rglob("*") if path.is_file()}


# Samotné vytvorenie Crawlera nesmie začať sieťovú komunikáciu ani obnovu dát.
def test_constructor_is_inert_before_run(tmp_path):
    directory = tmp_path / "not-created"
    network = FakeDownloader({})
    Crawler(directory, config(), downloader=network)
    assert not directory.exists()
    assert network.calls == []


# Overí poradie počiatočných URL a potom odkazov nájdených v dokumentoch, vrátane jediného spracovania
# žánru.
def test_seed_fifo_then_links_in_document_order_and_genre_only_once(tmp_path):
    initial = artist("Madonna", genres=("pop", "pop"), debut=("first", "second"), similar=("first", "third"))
    network = FakeDownloader({SEEDS[0]: initial, SEEDS[1]: artist("Eminem", genres=("pop",)),
                              SEEDS[2]: artist("Taylor", genres=("pop",)), SEEDS[3]: artist("Mozart"),
                              genre_url("pop"): genre(), url("first"): artist("First"),
                              url("second"): artist("Second"), url("third"): artist("Third")})
    Crawler(tmp_path, config(SEEDS), downloader=network).run()
    assert network.calls == SEEDS + [genre_url("pop"), url("first"), url("second"), url("third")]
    assert network.calls.count(genre_url("pop")) == 1
    assert network.calls.count(url("first")) == 1
    assert front(tmp_path)["stop_reason"] == "frontier_exhausted"


# Rôzne povolené zápisy tej istej URL a duplicitné odkazy nesmú vyvolať opakovaný GET.
def test_url_duplicates_and_normalized_variants_never_repeat_http(tmp_path):
    repeats = ('<a href="https://singers.beyouth.me/artist/first/">first alias</a>'
               '<a href="http://singers.beyouth.me/artist/first#bio">first fragment</a>')
    body = artist("Madonna", similar=("first",))
    body = body.replace(b"</ul></section>", repeats.encode() + b"</ul></section>")
    network = FakeDownloader({SEEDS[0]: body, url("first"): artist("First", similar=("madonna",))})
    Crawler(tmp_path, config(), downloader=network).run()
    assert network.calls == [SEEDS[0], url("first")]


# Z žánru sa majú navštíviť iba interpreti z dvoch dohodnutých zoznamov.
def test_genre_to_artist_from_two_lists_only(tmp_path):
    network = FakeDownloader({SEEDS[0]: artist("Madonna", genres=("folk",)),
                              genre_url("folk"): genre("Folk", famous=("first", "madonna"), more=("second", "first")),
                              url("first"): artist("First"), url("second"): artist("Second")})
    Crawler(tmp_path, config(), downloader=network).run()
    assert network.calls == [SEEDS[0], genre_url("folk"), url("first"), url("second")]
    statistics = collect_stats(tmp_path)
    assert statistics["unique_artist_pages"] == 3
    assert statistics["genre_pages"] == 1


# Odkazy mimo povolených sekcií alebo URL politiky nesmú rozšíriť frontu.
def test_disallowed_or_outside_section_links_do_not_expand_frontier(tmp_path):
    body = artist("Madonna", noise='<nav><a href="/artist/unrelated">Other</a><a href="/genres">Genre catalog</a></nav>'
                  '<section><h2>Biography</h2><a href="/artist/biography-person">Other artist</a></section>')
    network = FakeDownloader({SEEDS[0]: body})
    Crawler(tmp_path, config(), downloader=network).run()
    assert network.calls == [SEEDS[0]]


# Reštart zachová poradie fronty a platné uložené HTML znova nesťahuje.
def test_resume_retains_fifo_and_does_not_refetch_valid_saved_html(tmp_path):
    network = FakeDownloader({SEEDS[0]: artist("Madonna", similar=("third",)),
                              SEEDS[1]: artist("Eminem"), url("third"): artist("Third")})
    Crawler(tmp_path, config(SEEDS[:2]), downloader=network).run(max_pages=1)
    first_body = pages(tmp_path)[0]
    raw = (tmp_path / first_body["path"]).read_bytes()
    resumed = FakeDownloader({SEEDS[1]: artist("Eminem"), url("third"): artist("Third")})
    Crawler(tmp_path, config(SEEDS[:2]), downloader=resumed).run()
    assert resumed.calls == [SEEDS[1], url("third")]
    assert (tmp_path / first_body["path"]).read_bytes() == raw
    again = FakeDownloader({})
    Crawler(tmp_path, config(SEEDS[:2]), downloader=again).run()
    assert again.calls == []


# Presmerovanie na známy cieľ vytvorí alias, ale neprenesie znova telo už uloženej stránky.
def test_redirect_to_saved_target_records_alias_without_fetching_target(tmp_path):
    alias = url("madonna-old-name")
    network = FakeDownloader({SEEDS[0]: artist("Madonna")}, redirects={alias: SEEDS[0]})
    Crawler(tmp_path, config([SEEDS[0], alias]), downloader=network).run()
    assert network.calls == [SEEDS[0], alias]
    assert network.known_checks == [SEEDS[0]]
    assert collect_stats(tmp_path)["unique_artist_pages"] == 1
    aliases = [record for record in read_jsonl(tmp_path / "crawl_metadata.jsonl") if record.get("event") == "alias"]
    assert aliases
    resumed = FakeDownloader({})
    Crawler(tmp_path, config([SEEDS[0], alias]), downloader=resumed).run()
    assert resumed.calls == []


# Rovnaké bajty pod rôznymi URL sa do počtu a cieľového objemu relevantných profilov započítajú raz.
def test_same_content_under_different_unknown_urls_counts_once(tmp_path):
    identical = artist("Shared profile")
    network = FakeDownloader({SEEDS[0]: identical, SEEDS[1]: identical})
    Crawler(tmp_path, config(SEEDS[:2]), downloader=network).run()
    statistics = collect_stats(tmp_path)
    assert statistics["unique_artist_pages"] == 1
    assert statistics["artist_html_bytes"] == len(identical)
    assert statistics["duplicate_content_pages"] == 1
    assert network.calls == SEEDS[:2]


# Chybová odpoveď ani navigačný žáner nesmú zväčšiť objem artist HTML použitý pri limite.
def test_error_response_and_genre_html_do_not_count_toward_artist_quota(tmp_path):
    valid = artist("Madonna", genres=("pop",), similar=("missing",))
    network = FakeDownloader({SEEDS[0]: valid, genre_url("pop"): genre(),
                              url("missing"): result(artist("Not Found"), status=404)})
    Crawler(tmp_path, config(), downloader=network).run()
    statistics = collect_stats(tmp_path)
    assert statistics["unique_artist_pages"] == 1
    assert statistics["artist_html_bytes"] == len(valid)
    assert statistics["genre_pages"] == 1
    records = pages(tmp_path)
    assert len(records) == 3
    assert sum(bool(record["relevant"]) for record in records) == 1


@pytest.mark.parametrize("damage", ["missing", "different-size", "same-size"])
# Poškodené alebo chýbajúce uložené HTML sa po obnove musí zaradiť na opätovné stiahnutie.
def test_missing_or_corrupted_saved_page_is_requeued_and_refetched(tmp_path, damage):
    original = artist("Madonna")
    initial = FakeDownloader({SEEDS[0]: original})
    Crawler(tmp_path, config(), downloader=initial).run()
    saved = tmp_path / pages(tmp_path)[0]["path"]
    if damage == "missing":
        saved.unlink()
    elif damage == "different-size":
        saved.write_bytes(b"truncated")
    else:
        saved.write_bytes(b"x" * len(original))
    resumed = FakeDownloader({SEEDS[0]: original})
    Crawler(tmp_path, config(), downloader=resumed).run()
    assert resumed.calls == [SEEDS[0]]
    assert collect_stats(tmp_path)["artist_html_bytes"] == len(original)
    assert saved.read_bytes() == original


# Dosiahnutie limitu zastaví slučku pred ďalším GET a nechá nespracované URL vo fronte.
def test_limit_stops_before_next_artist_and_preserves_pending(tmp_path):
    first = artist("Madonna")
    network = FakeDownloader({SEEDS[0]: first})
    Crawler(tmp_path, config(SEEDS[:2], target=len(first)), downloader=network).run()
    assert network.calls == [SEEDS[0]]
    state = front(tmp_path)
    assert state["corpus_bytes"] == len(first)
    assert state["pending"]
    assert state["stop_reason"] != "frontier_exhausted"


# Vyčerpaná fronta sa oznámi ako frontier_exhausted aj pri menšom objeme než požadovaný cieľ.
def test_empty_frontier_stops_with_honest_smaller_volume(tmp_path):
    body = artist("Madonna")
    Crawler(tmp_path, config(), downloader=FakeDownloader({SEEDS[0]: body})).run()
    state = front(tmp_path)
    assert state["stop_reason"] == "frontier_exhausted"
    assert state["corpus_bytes"] == len(body) < 550_000_000
    assert not state["running"]


@pytest.mark.parametrize("body", [
    b'<html lang="en"><main><h1>Not found</h1></main></html>',
    b'<html lang="en"><main><h1>Generic page</h1></main></html>',
    b'<html lang="sk"><main><header><h1>Artist</h1></header></main></html>',
])
# HTTP 200 nestačí: nesprávna štruktúra alebo jazyk sa neoznačia ako relevantný profil.
def test_non_profile_or_non_english_response_not_relevant(tmp_path, body):
    Crawler(tmp_path, config(), downloader=FakeDownloader({SEEDS[0]: body})).run()
    assert collect_stats(tmp_path)["unique_artist_pages"] == 0
    assert pages(tmp_path)[0]["valid"] is False
    assert pages(tmp_path)[0]["relevant"] is False


# Ak denník predbehol kontrolný bod, obnoví sa objavenie odkazov z HTML bez zbytočného nového GET.
def test_checkpoint_behind_journal_replays_links_without_repeat_http(tmp_path):
    body = artist("Madonna", similar=("first",))
    Crawler(tmp_path, config(), downloader=FakeDownloader({SEEDS[0]: body})).run(max_pages=1)
    state = front(tmp_path)
    state["committed_record_ids"] = []
    state["completed_urls"] = []
    state["pending"] = []
    write_json(tmp_path / "frontier.json", state)
    resumed = FakeDownloader({url("first"): artist("First")})
    Crawler(tmp_path, config(), downloader=resumed).run()
    assert resumed.calls == [url("first")]
    assert collect_stats(tmp_path)["unique_artist_pages"] == 2


# Pozastavenie HTTP zachová prvú položku fronty na ďalší pokus.
def test_http_pause_keeps_head_and_can_resume(tmp_path):
    paused = FakeDownloader({SEEDS[0]: HttpPaused("offline")})
    with pytest.raises(HttpPaused, match="offline"):
        Crawler(tmp_path, config(), downloader=paused).run()
    assert front(tmp_path)["pending"]
    assert not front(tmp_path)["running"]
    resumed = FakeDownloader({SEEDS[0]: artist("Madonna")})
    Crawler(tmp_path, config(), downloader=resumed).run()
    assert resumed.calls == [SEEDS[0]]
    assert collect_stats(tmp_path)["unique_artist_pages"] == 1


# Súbor STOP zabráni spracovaniu ďalšej stránky a dôvod sa uloží do stavu.
def test_stop_signal_pauses_before_next_page(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "STOP").touch()
    network = FakeDownloader({})
    with pytest.raises(HttpPaused, match="manual_stop"):
        Crawler(tmp_path, config(), downloader=network).run()
    assert network.calls == []
    assert front(tmp_path)["pause_reason"] == "manual_stop"
    assert front(tmp_path)["pending"]


# Technické počítanie nemení korpus a uložené bajty sú presne bajty prijatej odpovede.
def test_collect_stats_is_read_only_and_saved_bytes_are_exact(tmp_path):
    raw = artist("Björk &amp; Mozart") + b"\r\n"
    Crawler(tmp_path, config(), downloader=FakeDownloader({SEEDS[0]: raw})).run()
    record = pages(tmp_path)[0]
    assert (tmp_path / record["path"]).read_bytes() == raw
    assert record["sha256"] == hashlib.sha256(raw).hexdigest()
    before = snapshot(tmp_path)
    assert collect_stats(tmp_path)["artist_html_bytes"] == len(raw)
    assert snapshot(tmp_path) == before


# Zmena zdroja alebo verzie pravidiel nesmie potichu použiť nekompatibilnú starú frontu.
def test_source_or_rules_mismatch_refuses_old_frontier(tmp_path):
    Crawler(tmp_path, config(), downloader=FakeDownloader({SEEDS[0]: artist("Madonna")})).run()
    state = front(tmp_path)
    state["source_origin"] = "https://www.theaudiodb.com"
    write_json(tmp_path / "frontier.json", state)
    network = FakeDownloader({})
    with pytest.raises((ValueError, RuntimeError)):
        Crawler(tmp_path, config(), downloader=network).run()
    assert network.calls == []


# Výhradný zámok sa musí získať pred obnovou denníka a sieťovou komunikáciou.
def test_lock_obtained_before_recovery_or_network(tmp_path):
    network = FakeDownloader({})
    with crawl_lock(tmp_path):
        with pytest.raises(HttpPaused, match="owns this corpus"):
            Crawler(tmp_path, config(), downloader=network).run()
    assert network.calls == []
    assert not (tmp_path / "frontier.json").exists()


@pytest.mark.parametrize("raw_committed", [True, False])
# Simuluje pád po uložení HTML, ale pred dopísaním metadát. Commit musí obnoviť chýbajúci záznam.
def test_durable_response_commit_recovers_crash_before_journal_append(tmp_path, raw_committed):
    raw = artist("Madonna", similar=("first",))
    Crawler(tmp_path, config(), downloader=FakeDownloader({SEEDS[0]: raw})).run(max_pages=1)
    record = pages(tmp_path)[0]
    state = front(tmp_path)
    state.update(committed_record_ids=[], completed_urls=[], pending=[])
    write_json(tmp_path / "frontier.json", state)
    (tmp_path / "crawl_metadata.jsonl").unlink()
    write_json(tmp_path / "page_commit.json", record)
    if not raw_committed:
        (tmp_path / record["path"]).unlink()
    resumed = FakeDownloader({SEEDS[0]: raw, url("first"): artist("First")})
    Crawler(tmp_path, config(), downloader=resumed).run()
    assert resumed.calls == ([url("first")] if raw_committed else [SEEDS[0], url("first")])
    assert collect_stats(tmp_path)["unique_artist_pages"] == 2
    assert not (tmp_path / "page_commit.json").exists()


# Opakovaná obnova toho istého commitu nesmie zdvojiť záznam denníka.
def test_commit_already_in_journal_is_not_appended_twice(tmp_path):
    Crawler(tmp_path, config(), downloader=FakeDownloader({SEEDS[0]: artist("Madonna")})).run()
    record = pages(tmp_path)[0]
    write_json(tmp_path / "page_commit.json", record)
    resumed = FakeDownloader({})
    Crawler(tmp_path, config(), downloader=resumed).run()
    assert resumed.calls == []
    assert len(pages(tmp_path)) == 1
    assert not (tmp_path / "page_commit.json").exists()


# Kanonický odkaz na už známeho interpreta vytvorí alias namiesto ďalšieho relevantného dokumentu.
def test_declared_canonical_known_artist_does_not_count_new_bytes_as_new_artist(tmp_path):
    original = artist("Madonna")
    alternate = artist("Madonna alternate profile")
    alternate = alternate.replace(b'<html lang="en">',
        b'<html lang="en"><head><link rel="canonical" href="' + SEEDS[0].encode() + b'"></head>')
    network = FakeDownloader({SEEDS[0]: original, SEEDS[1]: alternate})
    Crawler(tmp_path, config(SEEDS[:2]), downloader=network).run()
    assert network.calls == SEEDS[:2]
    statistics = collect_stats(tmp_path)
    assert statistics["unique_artist_pages"] == 1
    assert statistics["artist_html_bytes"] == len(original)
    assert front(tmp_path)["corpus_artists"] == 1
    assert front(tmp_path)["corpus_bytes"] == len(original)
    initial = next(row for row in pages(tmp_path) if row["url"] == SEEDS[0])
    assert (tmp_path / initial["path"]).read_bytes() == original
    resumed = FakeDownloader({})
    Crawler(tmp_path, config(SEEDS[:2]), downloader=resumed).run()
    assert resumed.calls == []
    assert collect_stats(tmp_path)["artist_html_bytes"] == len(original)


# Nedokončený posledný riadok UTF-8 denníka sa opraví bez opätovného sťahovania platných stránok.
def test_partial_utf8_journal_tail_recovers_without_redownload(tmp_path):
    raw = artist("Madonna", similar=("first",))
    Crawler(tmp_path, config(), downloader=FakeDownloader({SEEDS[0]: raw})).run(max_pages=1)
    with (tmp_path / "crawl_metadata.jsonl").open("ab") as stream:
        stream.write(b'{"interrupted":"' + b"\xc3")
    resumed = FakeDownloader({url("first"): artist("First")})
    Crawler(tmp_path, config(), downloader=resumed).run()
    assert resumed.calls == [url("first")]
    assert collect_stats(tmp_path)["unique_artist_pages"] == 2
    assert len(pages(tmp_path)) == 2
