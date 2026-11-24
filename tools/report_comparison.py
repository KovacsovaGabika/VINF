"""Insert the measured evaluation of the joined index into the consultation report."""
import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "output" / "reports"
START = "<!-- vysledky-spojeneho-indexu -->"
END = "<!-- koniec-vysledkov-spojeneho-indexu -->"
OUTER_START = "<!-- vysledky-full-outer -->"
OUTER_END = "<!-- koniec-vysledkov-full-outer -->"


def cell(value):
    return str(value).replace("\n", " ").replace("|", "\\|")


def fraction(record):
    return f'{sum(hit["relevant"] for hit in record["ranking"])}/5'


def render(control, enriched):
    for key in ("sorted_artist_ids_sha256", "artists_tsv_sha256"):
        if control[key] != enriched[key]:
            raise ValueError(f"Different corpora: {key}")
    if control["variant"] != "original_fields_only" or enriched["variant"] != "spark_joined_index":
        raise ValueError("Expected the control and Spark-joined evaluation reports in that order")
    method = enriched.get("matching_method")
    if method not in {"full_outer_verified_artist_identity", "independent_display_name_and_wiki_evidence"}:
        raise ValueError("Unknown Wikipedia matching method in the evaluation report")
    if method == "full_outer_verified_artist_identity" and enriched.get("evaluation_scope") != "singerbio_profiles_only":
        raise ValueError("A comparison of the full-outer index must use the SingerBio relevance judgments on source profiles")
    old_queries = {q["query"]: q for q in control["queries"]}
    if old_queries.keys() != {q["query"] for q in enriched["queries"]}:
        raise ValueError("The two reports contain different queries")
    scope = ("Meranie po plnom vonkajšom spojení" if method == "full_outer_verified_artist_identity"
             else "Meranie nad pôvodným ľavým spojením")
    n_wiki_only = enriched.get("wiki_only_documents", 0)
    header = [
        f"## {scope}", "",
        f'Z oboch indexov sa hodnotilo {enriched["profile_count"]:,} profilov SingerBio. '
        f'K {enriched["profiles_with_wikipedia"]:,} z nich Spark pripojil článok z Wikipédie. '
        f'Index obsahoval aj {n_wiki_only:,} samostatných wiki článkov mimo hodnotenej množiny.'.replace(",", " "),
        "",
        "| Dopyt | P@5 TSV | P@5 PyLucene s wiki | Spoločné s TSV |",
        "|---|---:|---:|---:|",
    ]
    top = ["", "| Dopyt | Prvé tri výsledky v PyLucene s wiki | Zmeny v prvej pätici po pridaní wiki polí |",
           "|---|---|---|"]
    for row in enriched["queries"]:
        query = row["query"]
        base = old_queries[query]
        if base["tsv_smooth"] != row["tsv_smooth"]:
            raise ValueError(f"Baseline changed for {query!r}")
        ranked = row["pylucene_bm25"]["ranking"]
        previous = base["pylucene_bm25"]["ranking"]
        previous_ids = [hit["artist_id"] for hit in previous]
        new_ids = [hit["artist_id"] for hit in ranked]
        arrivals = [cell(hit["name"]) for hit in ranked if hit["artist_id"] not in previous_ids]
        if arrivals:
            delta = "Nové v prvej pätici (" + ", ".join(arrivals) + ")."
        elif new_ids == previous_ids:
            delta = "Rovnaké profily aj poradie."
        else:
            delta = "Rovnaké profily v inom poradí."
        header.append(f'| `{cell(query)}` | {fraction(row["tsv_smooth"])} | '
                      f'{fraction(row["pylucene_bm25"])} | {row["common_top5_count"]}/5 |')
        top.append(f'| `{cell(query)}` | {", ".join(cell(h["name"]) for h in ranked[:3])} | {delta} |')
    return "\n".join(header + top)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", type=Path, default=REPORTS / "tsv_vs_pylucene_control.json")
    parser.add_argument("--enriched", type=Path, help="Joined index evaluation JSON (prefers the full-outer report)")
    parser.add_argument("--markdown", type=Path, default=ROOT / "docs" / "POROVNANIE.md")
    args = parser.parse_args()
    source = args.enriched or REPORTS / "tsv_vs_pylucene_full_outer.json"
    if not args.enriched and not source.exists():
        source = REPORTS / "tsv_vs_pylucene.json"
    enriched = json.loads(source.read_text(encoding="utf-8"))
    report = render(json.loads(args.control.read_text(encoding="utf-8")), enriched)
    start, end = (OUTER_START, OUTER_END) if enriched["matching_method"] == "full_outer_verified_artist_identity" else (START, END)
    doc = args.markdown.read_text(encoding="utf-8")
    if doc.count(start) != 1 or doc.count(end) != 1 or doc.index(start) >= doc.index(end):
        raise ValueError(f"Expected one ordered pair of report markers in {args.markdown}")
    prefix, _, rest = doc.partition(start)
    _, _, suffix = rest.partition(end)
    tmp = args.markdown.with_suffix(".md.tmp")
    tmp.write_text(f"{prefix}{start}\n{report}\n{end}{suffix}", encoding="utf-8")
    tmp.replace(args.markdown)
    print(args.markdown)


if __name__ == "__main__":
    main()
