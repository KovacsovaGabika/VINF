# TESTY ROZHRANIA TERMINÁLU.
# Parser sa testuje bez sťahovania a bez potreby kompletného korpusu.
# Rozhranie má sprístupniť iba dohodnuté filtre a zrozumiteľne oznámiť chýbajúci index.

import pytest

from singerbio.console import FILTERS, main, parser


# Overí dostupné filtre vrátane normalizovaného typu GROUP a odmietnutie nepovolených volieb. Tým
# chráni dohodnutý rozsah používateľského rozhrania.
def test_cli_exposes_only_the_agreed_content_filters():
    assert set(FILTERS) == {"name", "type", "gender", "country", "born", "formed", "debut", "recording-span", "awards", "latest-album"}
    args = parser().parse_args(["search", "composer", "--born", "1756", "--idf", "classic"])
    assert args.born == 1756 and args.query == "composer"
    assert parser().parse_args(["search", "--type", "ＧＲＯＵＰ"]).type == "group"
    with pytest.raises(SystemExit):
        parser().parse_args(["search", "--genre", "pop"])
    with pytest.raises(SystemExit):
        parser().parse_args(["search", "--limit", "0"])


# Na prázdnom dočasnom korpuse skontroluje návratový kód a správu, ktorá používateľa nasmeruje na
# vytvorenie indexu.
def test_missing_index_has_an_actionable_english_error(tmp_path, capsys):
    assert main(["--data-dir", str(tmp_path), "search", "test"]) == 2
    assert "Run:" in capsys.readouterr().err
