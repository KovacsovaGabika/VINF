# UNIT TESTY OBSAHOVEJ EXTRAKCIE.
# Reálne HTML je vstup; expected.tsv sú vopred overené očakávania, nie výstup
# práve testovaného extraktora. Parametrizácia spustí jeden prípad na každý profil.
# Malé umelé stránky pod tým izolujú hraničné situácie prvého odseku a rozsahu dát.
# Tieto testy nič nesťahujú a nespracúvajú celý korpus.

"""Golden source tests plus the important paragraph/scope edge cases."""
import hashlib
import json
from pathlib import Path

import pytest

from singerbio.extract import ARTIST_FIELDS, extract_artist, read_tsv
from singerbio.index import indexed_text, tokens

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("expected", read_tsv(FIXTURES / "expected.tsv"), ids=lambda row: row["artist_id"])
# Pre každý riadok expected.tsv načíta zodpovedajúce uložené HTML, spustí skutočný extract_artist a
# porovná všetky hodnoty aj poradie polí. Jeden nesprávny údaj spôsobí zlyhanie konkrétneho
# pomenovaného prípadu.
def test_twenty_reviewed_real_pages(expected):
    body = (FIXTURES / (expected["artist_id"] + ".html")).read_text(encoding="utf-8")
    actual = extract_artist(body, expected["artist_id"])
    # TSV obsahuje reťazce, preto sa na porovnanie prevedú aj číselné výsledky extraktora na str.
    # Hodnoty sa neprepočítavajú z aktuálneho výsledku.
    assert {key: str(v) for key, v in actual.items()} == expected
    assert tuple(actual) == ARTIST_FIELDS


# Overí aspoň 20 vstupov a ich presné bajty a SHA-256 podľa metadát. Testovacie HTML teda nie je ručne
# upravená náhrada stránky.
def test_all_fixture_html_are_unchanged_downloads():
    metadata = json.loads((FIXTURES / "metadata.json").read_text(encoding="utf-8"))
    assert len(metadata) >= 20
    for row in metadata:
        body = (FIXTURES / row["fixture_path"]).read_bytes()
        assert len(body) == row["bytes"]
        assert hashlib.sha256(body).hexdigest() == row["sha256"]


# Zostaví malú samostatnú HTML stránku na izolované testy. Parametre umožňujú meniť biografiu, typ
# profilu a cudzie polia bez závislosti od reálneho webu.
def page(biography="", profile="Person · female · Canada · born 1980", extra=""):
    return f'''<html><main><header><h1>Test &amp; Artist</h1><p>{profile}</p>
    <dl><dt>Debut</dt><dd><a>2001</a></dd><dt>Recording span</dt><dd>17 years</dd>
    <dt>Awards recorded</dt><dd>0</dd></dl>{extra}</header>
    <section id='panel-biography'><h2>Biography</h2><section class='prose-bio' lang='en'>
    <div>source: NOTBIO license CC BY-SA</div><h3>Biography</h3>{biography}</section></section>
    <section id='panel-discography'><p>DO_NOT_INDEX_ALBUM_LIST</p></section></main></html>'''


# Prázdny p musí preskočiť, prvý obsahový vyčistiť vrátane entity a br a ďalší odsek vynechať. Overuje
# aj zachovanie skutočnej hodnoty 0 ocenení.
def test_only_first_nonempty_content_paragraph_and_clean_entities():
    row = extract_artist(page('<p> &nbsp; </p><p>First <em>real</em> &amp; clear.<br>Same paragraph.</p><p>UNIQUE_LATER_TEXT</p>'))
    assert row["biography"] == "First real & clear. Same paragraph."
    # Jedinečný text nasledujúceho odseku slúži ako kontrolná značka: ak by sa indexovala celá
    # biografia, táto podmienka zlyhá.
    assert "unique" not in tokens(indexed_text(row))
    assert "notbio" not in tokens(indexed_text(row))
    assert row["name"] == "Test & Artist"
    assert row["awards"] == 0
    assert row["recording_span"] == 17


# Vnorená karta vydania nesmie preniknúť do biografie, ale viditeľný názov odkazu sa musí zachovať.
def test_balanced_nested_release_popovers_are_not_biography():
    row = extract_artist(page('<p>The "<span class="mention"><a>King</a><span class="mention-card"><span>BAD_POPUP</span><span><span>TRACK_LIST</span></span></span></span>" continues.</p>'))
    assert row["biography"] == 'The "King" continues.'


# Bez odseku biografie sa musí vrátiť prázdna hodnota; nesmie sa použiť text z diskografie alebo inej
# sekcie.
def test_missing_biography_never_falls_back_to_other_page_paragraphs():
    assert extract_artist(page())["biography"] == ""


# Skupina má formation_year; birth_year a gender zostávajú prázdne aj pri ďalších údajoch v profilovom
# riadku.
def test_group_has_formation_and_no_gender_or_birth():
    row = extract_artist(page(profile="Group · United Kingdom · London · formed 1970"))
    assert (row["artist_type"], row["country"], row["formation_year"]) == ("group", "United Kingdom", 1970)
    assert row["gender"] == row["birth_year"] == ""


# Úmyselne vložené jedinečné značky do URL, mesta, žánru a diskografie sa nesmú objaviť v indexovanom
# texte.
def test_other_page_fields_and_metadata_are_not_indexed():
    row = extract_artist(page('<p>Allowed biography.</p>', extra='<a href="/genres/UNIQUE_GENRE">UNIQUE_GENRE</a>'))
    row.update(source_url="UNIQUE_URL", sha256="UNIQUE_HASH", city="UNIQUE_CITY", genres="UNIQUE_GENRE")
    text = indexed_text(row)
    assert all(term not in text for term in ("UNIQUE_URL", "UNIQUE_HASH", "UNIQUE_CITY", "UNIQUE_GENRE", "DO_NOT_INDEX_ALBUM_LIST"))
