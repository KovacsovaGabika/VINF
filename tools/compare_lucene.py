"""Compare the two SingerBio search engines using the consultation 2b judgments."""

import argparse
import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from singerbio.index import DEFAULT_QUERIES, SearchEngine
from singerbio.extract import ARTIST_FIELDS
from singerbio.storage import write_json
from tools.evaluate_retrieval import relevant


K = 5
CRITERIA = (
    "Osoba, žena, v biografii pop a aspoň jedno zo slov singer alebo songwriter.",
    "Skupina zo Spojeného kráľovstva, v biografii rock alebo metal.",
    "V biografii composer a aspoň jedno zo slov classical, opera, symphony alebo symphonic.",
)

# Examples exercising the extra Lucene query syntax on the same index. A numeric
# range is passed to IntPoint via the search API rather than the text parser.
LUCENE_EXAMPLES = (
    ("Boolean AND", "rock opera", "rock AND opera", (), "TSV pripúšťa aj jediný výraz. Lucene vyžaduje oba."),
    ("Boolean OR", "soprano contralto", "soprano OR contralto", (), "Oba indexy pripúšťajú aspoň jeden výraz."),
    ("Phrase", "rock band", 'biography:"rock band"', (), "Lucene vyžaduje súvislú frázu v biografii."),
    ("Fuzzy", "beetles", "name:beetles~1", (), "Lucene pripustí jednu úpravu v tokene mena."),
    ("Range", "singer", "singer", (("birth_year", 1980, 1989),),
     "TSV podporuje jediný presný rok. Uvádzame text bez vekového filtra. Lucene vynúti uzavretý rozsah rokov narodenia."),
)


def summarize_hits(hits, relevant_ids):
    ranking = [
        {"artist_id": hit["artist_id"], "name": hit["name"], "score": hit["score"],
         "relevant": hit["artist_id"] in relevant_ids}
        for hit in hits
    ]
    return {"precision_at_5": sum(row["relevant"] for row in ranking) / K, "ranking": ranking}


def preview(hits):
    return [{"artist_id": row["artist_id"], "name": row["name"], "birth_year": row.get("birth_year")} for row in hits]


def compare(baseline, lucene, *, independent_join=False):
    ids = set(baseline.artists)
    wiki_count = None
    if lucene is not None:
        # Compare only profiles eligible for the SingerBio relevance criteria.
        indexed_profiles = lucene.search("*:*", limit=len(ids) + 1, profiles_only=True)
        indexed_ids = {row["artist_id"] for row in indexed_profiles}
        if indexed_ids != ids or len(indexed_profiles) != len(ids):
            raise ValueError("The two indexes contain different artist IDs. Rebuild them on the same corpus.")
        for profile in indexed_profiles:
            artist_id = profile["artist_id"]
            if independent_join and (
                profile.get("match_status") not in {"matched", "unmatched"}
                or not profile.get("match_reason")
                or (profile["match_status"] == "matched") != (profile.get("wiki_page_id") is not None)
            ):
                raise ValueError(f"Missing independent identity decision for {artist_id}. Rebuild the Lucene index.")
            for key in ARTIST_FIELDS:
                # Accepted pairs use Wikipedia's display name and can fill a
                # missing identity year. All other SingerBio data must agree.
                wiki_can_supply_value = key == "name" or (
                    key in {"birth_year", "formation_year"} and not baseline.artists[artist_id][key]
                )
                if independent_join and profile["match_status"] == "matched" and wiki_can_supply_value:
                    continue
                value = profile.get(key)
                if ("" if value is None else str(value)) != baseline.artists[artist_id][key]:
                    raise ValueError(f"Profile content differs for {artist_id}: {key}")
        wiki_count = sum(row.get("wiki_page_id") not in (None, "") for row in indexed_profiles)
    report = {
        "profile_count": len(ids),
        "sorted_artist_ids_sha256": hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest(),
        "artists_tsv_sha256": baseline.manifest["artists_tsv_sha256"],
        "engines": ["tsv_smooth"] if lucene is None else ["tsv_smooth", "pylucene_bm25"],
        "method": "Tie isté voľné textové dopyty (OR). P@5 = počet relevantných v prvých piatich / 5. "
                  "Relevantnosť hodnotia pôvodné pravidlá SingerBio 2b nad profilom a prvým odsekom biografie.",
        "queries": [],
    }
    if lucene is not None:
        report["profiles_with_wikipedia"] = wiki_count
        report["lucene_documents"] = lucene.document_count
        report["wiki_only_documents"] = lucene.document_count - len(ids)
        report["evaluation_scope"] = "singerbio_profiles_only"
    if independent_join:
        full_outer = all("row_origin" in row for row in indexed_profiles)
        report["matching_method"] = ("full_outer_verified_artist_identity" if full_outer
                                     else "independent_display_name_and_wiki_evidence")
    for number, (query, criterion) in enumerate(zip(DEFAULT_QUERIES, CRITERIA, strict=True)):
        relevant_ids = {key for key, profile in baseline.artists.items() if relevant(number, profile)}
        old_hits = baseline.search(query, method="smooth", limit=K)
        row = {"query": query, "criterion": criterion, "relevant_in_corpus": len(relevant_ids),
               "tsv_smooth": summarize_hits(old_hits, relevant_ids)}
        if lucene is not None:
            new_hits = lucene.search(query, limit=K, profiles_only=True)
            row["pylucene_bm25"] = summarize_hits(new_hits, relevant_ids)
            row["common_top5_count"] = len(
                {hit["artist_id"] for hit in old_hits} & {hit["artist_id"] for hit in new_hits}
            )
        report["queries"].append(row)
    if lucene is not None:
        report["lucene_examples"] = [
            {"type": kind, "difference": difference, "tsv_query": old, "lucene_query": new, "inclusive_ranges": ranges,
             "tsv_hits": preview(baseline.search(old, limit=3)),
             "lucene_hits": preview(lucene.search(new, limit=3, ranges=ranges, profiles_only=True))}
            for kind, old, new, ranges, difference in LUCENE_EXAMPLES
        ]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--lucene-index", type=Path, help="Default: committed full-outer index, otherwise the legacy index")
    parser.add_argument("--output", type=Path, help="Output JSON with scores, judgments and ordered hits")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--baseline-only", action="store_true", help="Measure just the original TSV engine")
    modes.add_argument("--original-fields", action="store_true",
                       help="Build a temporary PyLucene control index on the original SingerBio data without wiki fields")
    args = parser.parse_args()
    baseline = SearchEngine(args.data_dir)
    if args.baseline_only:
        report = compare(baseline, None)
        filename = "tsv_baseline.json"
    elif args.original_fields:
        from singerbio.lucene_index import LuceneSearch, build_lucene

        with TemporaryDirectory() as workdir:
            index = Path(workdir) / "index"
            build_lucene(args.data_dir / "extracted/artists.tsv", index, original_fields_only=True)
            with LuceneSearch(index) as lucene:
                report = compare(baseline, lucene)
        report["variant"] = "original_fields_only"
        filename = "tsv_vs_pylucene_control.json"
    else:
        from singerbio.lucene_index import LuceneSearch, default_search_index

        with LuceneSearch(args.lucene_index or default_search_index(args.data_dir)) as lucene:
            report = compare(baseline, lucene, independent_join=True)
        report["variant"] = "spark_joined_index"
        filename = ("tsv_vs_pylucene_full_outer.json" if report["matching_method"] == "full_outer_verified_artist_identity"
                    else "tsv_vs_pylucene.json")
    output = args.output or ROOT / "output" / "reports" / filename
    write_json(output, report)
    print(f'{report["profile_count"]} profiles | {output}')
    for row in report["queries"]:
        scores = ", ".join(f'{key}={row[key]["precision_at_5"]:.2f}' for key in report["engines"])
        print(f'{row["query"]}: P@5 {scores}')


if __name__ == "__main__":
    main()
