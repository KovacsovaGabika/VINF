# POROVNANIE RELEVANTNOSTI OBOCH IDF METÓD.
# Používa výslovné lexikálne/profilové pravidlá nad uloženým zdrojom, nie expertný
# zlatý štandard. Podmienky relevantnosti sú oddelené od výpočtu skóre vyhľadávača.
# Výstup qrels.tsv zachová zdôvodnenie hodnotenia; JSON obsahuje P@5 a prienik pätíc.

"""Reprodukovateľné úzke pravidlá relevantnosti nad zdrojom, bez expertného zlatého štandardu."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from singerbio.extract import read_tsv, write_tsv
from singerbio.index import DEFAULT_QUERIES, normalize


# Pre číslo jedného z troch dohodnutých dopytov vyhodnotí konkrétne pravidlo relevantnosti. Používa
# iba povolené profilové polia a prvý odsek biografie.
def relevant(number, artist):
    bio = normalize(artist["biography"])
    if number == 0:
        return (artist["artist_type"] == "person" and artist["gender"] == "female"
                and bool(re.search(r"\bpop\b", bio)) and bool(re.search(r"\b(?:singer|songwriter)\b", bio)))
    if number == 1:
        return (artist["artist_type"] == "group" and normalize(artist["country"]) == "united kingdom"
                and bool(re.search(r"\b(?:rock|metal)\b", bio)))
    return bool(re.search(r"\bcomposer\b", bio)) and bool(re.search(r"\b(?:classical|opera|symphony|symphonic)\b", bio))


# Načíta uložené poradia classic/smooth, pre každý dopyt označí relevantné profily a spočíta presnosť
# prvých piatich. Zachová hodnotenia zjednotenia oboch pätíc aj krátke zdrojové úryvky.
def main():
    artists = {a["artist_id"]: a for a in read_tsv(ROOT / "data/extracted/artists.tsv")}
    ranking = read_tsv(ROOT / "data/analysis/idf_comparison.tsv")
    criteria = ["Osoba ženského pohlavia; prvý odsek biografie obsahuje pop a zároveň singer alebo songwriter.",
                "Skupina zo Spojeného kráľovstva; prvý odsek biografie opisuje rock alebo metal. Triá sú zahrnuté, jednotliví členovia skupín sú vylúčení.",
                "Prvý odsek biografie obsahuje composer a aspoň jeden výraz classical, opera, symphony alebo symphonic."]
    qrels, results, preview = [], [], []
    for number, query in enumerate(DEFAULT_QUERIES):
        judged = {slug: int(relevant(number, a)) for slug, a in artists.items()}
        top = {method: [r for r in ranking if r["query"] == query and r["idf"] == method][:5] for method in ("classic", "smooth")}
        # Hodnotí sa zjednotenie oboch metód, takže profil nebude vynechaný len preto, že sa objavil
        # iba v jednej prvej pätici.
        union = sorted({r["artist_id"] for rows in top.values() for r in rows})
        for slug in union:
            qrels.append({"query": query, "artist_id": slug, "relevant": judged[slug], "criterion": criteria[number]})
            a = artists[slug]
            preview.append({"query": query, "name": a["name"], "relevant": judged[slug], "type": a["artist_type"],
                            "gender": a["gender"], "country": a["country"], "biography_opening": a["biography"][:350]})
        order = {m: [r["artist_id"] for r in rows] for m, rows in top.items()}
        results.append({"query": query, "criterion": criteria[number], "relevant_in_corpus_under_rule": sum(judged.values()),
                        # P@5 je počet relevantných profilov medzi prvými piatimi delený piatimi.
                        # Nejde o percento správnosti jednotlivého TF-IDF skóre.
                        "precision_at_5": {m: sum(judged[r["artist_id"]] for r in rows) / 5 for m, rows in top.items()},
                        "top5_overlap": len(set(order["classic"]) & set(order["smooth"])),
                        "observation": "Poradie v prvých päticiach je rovnaké." if order["classic"] == order["smooth"] else "Poradie v prvých päticiach sa medzi metódami líši."})
    write_tsv(ROOT / "data/analysis/qrels.tsv", ("query", "artist_id", "relevant", "criterion"), qrels)
    summary = {"methodology": "Výslovné reprodukovateľné lexikálne a profilové pravidlá nad extrahovanou verziou zdroja. Bez nezávisle anotovaného expertného zlatého štandardu.", "queries": results}
    (ROOT / "output/reports/retrieval_evaluation.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    (ROOT / "output/reports/relevance_preview.json").write_text(json.dumps(preview, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(json.dumps(preview, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
