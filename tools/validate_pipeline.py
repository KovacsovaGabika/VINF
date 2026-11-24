# PÄŤ AKCEPTAČNÝCH PRÍKLADOV NAD CELÝM ULOŽENÝM INDEXOM.
# CASES obsahuje slovenskú otázku, očakávaný profil, presné filtre a spustiteľný príkaz.
# Nejde o automatické porozumenie prirodzenému jazyku: otázka opisuje účel príkazu.
# Skript zapisuje acceptance.json, ktorý následne používa generátor reportu.

"""Overí päť určených akceptačných dopytov nad vytvoreným indexom celého korpusu."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from singerbio.index import SearchEngine

CASES = [
    {"question": "Ktorá interpretka zo Spojených štátov sa narodila v roku 1989 a debutovala v roku 2003?",
     "expected": "taylor-swift", "query": "", "filters": {"artist_type": "person", "gender": "female", "country": "USA", "birth_year": 1989, "debut_year": 2003},
     "command": 'search --type person --gender female --country USA --born 1989 --debut 2003'},
    {"question": "Ktorí mužskí interpreti zo Spojených štátov sa narodili v roku 1972?",
     "expected": "eminem", "query": "", "limit": 100, "filters": {"artist_type": "person", "gender": "male", "country": "USA", "birth_year": 1972},
     "command": 'search --type person --gender male --country USA --born 1972 --limit 100'},
    {"question": "Ktorá skupina zo Spojeného kráľovstva vznikla v roku 1970, debutovala v roku 1973 a má uvedené pôsobenie 53 rokov?",
     "expected": "queen", "query": "", "filters": {"artist_type": "group", "country": "UK", "formation_year": 1970, "debut_year": 1973, "recording_span": 53},
     "command": 'search --type group --country UK --formed 1970 --debut 1973 --recording-span 53'},
    {"question": "Ktorá skupina má posledný štúdiový album 72 Seasons a štyri zaznamenané ocenenia?",
     "expected": "metallica", "query": "", "filters": {"artist_type": "group", "latest_album": "72 Seasons", "awards": 4},
     "command": 'search --type group --latest-album "72 Seasons" --awards 4'},
    {"question": "Ktorý interpret narodený v roku 1756 je opísaný ako klasicistický skladateľ s viac než 800 dielami?",
     "expected": "wolfgang-amadeus-mozart", "query": "Classical composer more than 800 works", "filters": {"birth_year": 1756},
     "command": 'search "Classical composer more than 800 works" --born 1756'},
]


# Načíta index raz, spustí každý príklad a vyhľadá pozíciu očakávaného ID. Zapíše aj ostatné oprávnené
# výsledky, aby otázka s viacerými zhodami nepôsobila ako jedinečná odpoveď. Overí úspech všetkých
# príkladov a plný počet 11 325 profilov.
def main():
    engine = SearchEngine(ROOT / "data")
    results = []
    for case in CASES:
        found = engine.search(case["query"], case["filters"], limit=case.get("limit", 10))
        rank = next((i for i, row in enumerate(found, 1) if row["artist_id"] == case["expected"]), None)
        result = {**case, "passed": rank is not None, "expected_rank": rank,
                  "returned": [{key: row[key] for key in ("artist_id", "name", "score", "source_url")} for row in found]}
        results.append(result)
        print(case["expected"], "PASS" if rank else "FAIL", "rank", rank, "results", len(found))
    summary = {"passed": all(r["passed"] for r in results), "corpus_artists": engine.total, "cases": results}
    (ROOT / "output/reports/acceptance.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if not summary["passed"] or engine.total != 11325:
        raise SystemExit("Acceptance or full-corpus count failed")


if __name__ == "__main__":
    main()
