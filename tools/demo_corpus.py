# SAMOSTATNÁ OFFLINE UKÁŽKA PO ROZBALENÍ ZIP.
# Z pribalených pôvodných HTML a ich metadát vytvorí nový dvadsaťstránkový korpus.
# Nespúšťa crawler a nepotrebuje celý 2,18 GB pracovný korpus.
# Použije skutočnú extrakciu, index, porovnanie aj tiktoken vrátane lokálnej cache.

"""Vytvorí offline ukážku na 20 nezmenených zdrojových stránkach z odovzdávacieho ZIP."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from singerbio.analysis import extended_stats
from singerbio.extract import extract_corpus
from singerbio.index import build_index, compare_queries


# Vyžiada nový výstupný priečinok, overí pôvodné vstupy cez SHA-256 a vytvorí minimálne zdrojové
# denníky. Potom spustí jednotlivé fázy a vypíše cestu a príkaz na ukážkové vyhľadávanie.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "demo_data", help="Nový priečinok pre ukážkový korpus")
    args = parser.parse_args()
    output = args.output.absolute()
    # Existujúci priečinok sa neprepisuje. Každé opakovanie ukážky musí dostať novú cestu alebo vedome
    # pripravený nový priestor.
    if output.exists():
        raise SystemExit(f"Výstup už existuje; pre --output vyberte nový priečinok: {output}")
    (output / "html/artists").mkdir(parents=True)
    fixtures = ROOT / "tests/fixtures"
    metadata = json.loads((fixtures / "metadata.json").read_text(encoding="utf-8"))
    for row in metadata:
        body = (fixtures / row.pop("fixture_path")).read_bytes()
        if hashlib.sha256(body).hexdigest() != row["sha256"]:
            raise ValueError("Kontrola integrity ukážkovej stránky zlyhala")
        (output / row["path"]).write_bytes(body)
    (output / "crawl_metadata.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in metadata), encoding="utf-8")
    (output / "frontier.json").write_text(json.dumps({"running": False, "stop_reason": "demo_snapshot", "pending": []}), encoding="utf-8")
    cache = ROOT / "assets/tokenizer_cache"
    if not cache.exists():
        cache = ROOT / "data/tokenizer_cache"
    if cache.exists():
        shutil.copytree(cache, output / "tokenizer_cache")
    # Fázy používajú ten istý aplikačný kód ako plný projekt; nejde o falošný výstup napísaný iba na
    # prezentáciu.
    extract_corpus(output)
    build_index(output)
    compare_queries(output)
    stats = extended_stats(output, count_tokens=True)
    print(json.dumps({"demo_data": str(output), "artist_count": stats["indexed_artist_candidates"], "tokens": stats["bpe_tokens"]["total"]}, indent=2))
    print(f'Použitie: python -m singerbio --data-dir "{output}" search --name "Taylor Swift"')


if __name__ == "__main__":
    main()
