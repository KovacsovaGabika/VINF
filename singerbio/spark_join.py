"""Spark extraction and independent artist identity matching against Wikipedia."""
import argparse
import csv
import hashlib
from pathlib import Path
import re
import tempfile

from .extract import ARTIST_FIELDS, extract_artist
from .name_keys import name_key, wiki_title_keys
from .spark_tables import ARTICLE_FIELDS, EVIDENCE_FIELDS, write_table
from .wiki_candidates import cached_artists, prepare_cache, source_names


def input_profiles(artists, metadata, html_root):
    """Use the roster accepted by the first submission (which removes duplicates)."""
    with artists.open(encoding="utf-8", newline="") as stream:
        roster = [row["artist_id"] for row in csv.DictReader(stream, delimiter="\t")]
    with metadata.open(encoding="utf-8", newline="") as stream:
        refs = {row["artist_id"]: row for row in csv.DictReader(stream, delimiter="\t")
                if row["kind"] == "artist"}
    if any(not aid for aid in roster) or len(roster) != len(set(roster)):
        raise ValueError("Expected unique, non-empty SingerBio artist_id values")
    # Resolve shared parents once, not 11,325 times through an NTFS/Docker mount.
    artist_dir = (html_root / "html" / "artists").resolve()
    if not artist_dir.is_relative_to(html_root):
        raise ValueError(f"HTML archive resolves outside {html_root}")
    for aid in roster:
        row = refs[aid]
        digest = row["sha256"]
        if (not re.fullmatch(r"[0-9a-f]{64}", digest) or
                row["path"].replace("\\", "/") != f"html/artists/{digest}.html"):
            raise ValueError(f"Invalid archive path for {aid}")
        yield aid, str(artist_dir / f"{digest}.html"), row["encoding"] or "utf-8", digest


def read_profile(ref):
    aid, path, encoding, expected = ref
    path = Path(path)
    if path.is_symlink():
        raise ValueError(f"Unexpected linked HTML file for {aid}")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"Snapshot differs from metadata for {aid}")
    source = raw.decode(encoding)
    artist = extract_artist(source, aid)
    return tuple(str(artist[f]) for f in ARTIST_FIELDS) + (name_key(artist["name"]),)


def inventory_rows(directory, roster_names):
    for article in cached_artists(directory):
        keys = wiki_title_keys(article["wiki_title"])
        # Empty match_keys excludes a page only from candidate matching.
        # The independent inventory retains the page for the final outer join.
        match_keys = [key for key in keys if key in roster_names]
        yield (name_key(article["wiki_title"]), match_keys, *(article[f] for f in ARTICLE_FIELDS))


def resolve_row(row):
    from .identity import resolve

    fields = ("artist_id", "name", "artist_type", "birth_year", "formation_year", "country")
    # Only structured artist attributes can enter identity resolution.
    profile = {f: row[f] for f in fields}
    candidates = [c.asDict() for c in (row["candidates"] or [])]
    chosen, reason = resolve(profile, candidates)
    return (profile["artist_id"], "matched" if chosen else "unmatched", reason, len(candidates),
            chosen["wiki_page_id"] if chosen else None)


def run(args):
    from pyspark.sql import SparkSession, functions as F

    refs = list(input_profiles(args.artists, args.metadata, args.html_data.resolve()))
    destination = args.output.resolve()
    if destination.exists():
        raise FileExistsError(f"Use a new output directory: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    builder = SparkSession.builder.appName("SingerBio independent Wikipedia identity join")
    if args.master:
        builder = builder.master(args.master)
    spark = builder.getOrCreate()
    try:
        sc = spark.sparkContext
        cached = prepare_cache(sc, args.wiki, args.cache, args.pages_per_shard)
        expected_keys = source_names(args.artists)
        profile_schema = ", ".join(f"{f} string" for f in (*ARTIST_FIELDS, "name_key"))
        profiles = spark.createDataFrame(sc.parallelize(refs, max(1, min(len(refs), sc.defaultParallelism * 2)))
                                         .map(read_profile), profile_schema).persist()
        html_keys = {r[0] for r in profiles.select("name_key").distinct().collect() if r[0]}
        if html_keys != expected_keys:
            raise ValueError("The names re-extracted from HTML differ from the input roster. Rebuild the original TSV.")
        wanted = sc.broadcast(expected_keys)
        raw_rows = sc.parallelize([folder for folder, _ in cached], len(cached)).flatMap(
            lambda folder: inventory_rows(folder, wanted.value))
        column_types = {f: "long" if f == "wiki_page_id" else "int" if f == "wiki_identity_year" else "string"
                        for f in ARTICLE_FIELDS}
        info_schema = ", ".join(f"{f} {t}" for f, t in column_types.items())
        wiki = spark.createDataFrame(raw_rows, f"wiki_name_key string, match_keys array<string>, {info_schema}").persist()
        if wiki.groupBy("wiki_page_id").count().where("count > 1").take(1):
            raise ValueError("Repeated Wikipedia page ID. Check the input archives for overlap.")
        candidates_by_name = wiki.select(F.explode("match_keys").alias("name_key"), *ARTICLE_FIELDS)
        match_fields = ("wiki_page_id", "wiki_title", *EVIDENCE_FIELDS)
        by_key = candidates_by_name.groupBy("name_key").agg(F.collect_list(F.struct(*match_fields)).alias("candidates"))
        identity_fields = ["artist_id", "name", "artist_type", "birth_year", "formation_year", "country", "name_key"]
        candidates = profiles.select(*identity_fields).join(by_key, "name_key", "left")
        decisions = spark.createDataFrame(candidates.rdd.map(resolve_row),
            "artist_id string, match_status string, match_reason string, candidate_count int, wiki_page_id long")
        # Even independently plausible decisions can link two source profiles to the same person.
        # Keep this ambiguity explicit instead of arbitrarily assigning the article to one of them.
        from pyspark.sql import Window
        decisions = decisions.withColumn("conflict", F.count("wiki_page_id").over(Window.partitionBy("wiki_page_id")) > 1)
        decisions = decisions.select(
            "artist_id", F.when(F.col("conflict"), "unmatched").otherwise(F.col("match_status")).alias("match_status"),
            F.when(F.col("conflict"), "shared_wiki_page").otherwise(F.col("match_reason")).alias("match_reason"),
            "candidate_count", F.when(~F.col("conflict"), F.col("wiki_page_id")).alias("wiki_page_id"))
        source = profiles.join(decisions, "artist_id", "inner")
        # Only an accepted relationship carries a wiki_page_id on the source side.
        # In particular a rejected namesake produces two independent output rows.
        joined = (source.join(wiki.drop("match_keys"), "wiki_page_id", "full_outer")
                  .withColumn("row_origin", F.when(F.col("artist_id").isNull(), "wiki_only")
                              .when(F.col("wiki_page_id").isNull(), "singerbio_only").otherwise("matched"))
                  .withColumn("name_key", F.coalesce("name_key", "wiki_name_key"))
                  .withColumn("match_reason", F.coalesce("match_reason", F.lit("no_accepted_profile")))
                  .withColumn("match_status", F.coalesce("match_status", F.lit("unmatched")))
                  .drop("wiki_name_key").persist())
        matched = F.col("row_origin") == "matched"
        summary = joined.agg(
            F.count("*").alias("output_rows"), F.count("artist_id").alias("artists"),
            F.countDistinct("artist_id").alias("source_ids"),
            F.count(F.when(matched, 1)).alias("matched_artists"),
            F.countDistinct(F.when(matched, F.col("wiki_page_id"))).alias("unique_wiki_pages"),
            F.count(F.when(F.col("row_origin") == "wiki_only", 1)).alias("wiki_only_pages"),
            F.countDistinct("wiki_page_id").alias("wiki_artist_pages")).first().asDict()
        unique_profiles = summary.pop("source_ids")
        if summary["artists"] != len(refs) or unique_profiles != len(refs):
            raise ValueError("Missing or duplicated SingerBio profiles in full outer join")
        reasons = {row["match_reason"]: row["count"] for row in joined.groupBy("match_reason").count().collect()}
        scans = [dict(archive=m["archive"], scanned=m["scanned"], artist_pages=m["artist_pages"])
                 for _, m in cached]
        if (summary["wiki_artist_pages"] != sum(m["artist_pages"] for m in scans)
                or summary["unique_wiki_pages"] != summary["matched_artists"]
                or summary["output_rows"] != len(refs) + summary["wiki_only_pages"]
                or summary["wiki_artist_pages"] != summary["matched_artists"] + summary["wiki_only_pages"]):
            raise ValueError("Missing or duplicated Wikipedia pages in full outer join")
        limit = args.pages_per_shard
        summary.update(unmatched_artists=summary["artists"] - summary["matched_artists"],
                       pages_scanned=sum(m["scanned"] for m in scans),
                       distinct_profile_name_keys=len(expected_keys),
                       pages_per_shard=limit, archive_count=len(scans),
                       matching_method="full_outer_verified_artist_identity",
                       scope="prefix_per_input_shard" if limit else "all_supplied_archives")
        with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
            stage = Path(folder) / "result"
            stage.mkdir()
            write_table(stage, "joined", (r.asDict() for r in joined.toLocalIterator()))
            audit = candidates_by_name.select("name_key", "wiki_page_id", "wiki_title", *EVIDENCE_FIELDS, "wiki_description")
            write_table(stage, "candidates", (r.asDict() for r in audit.toLocalIterator()))
            write_table(stage, "metrics", [summary])
            write_table(stage, "match_reasons", ({"match_reason": key, "count": count}
                                                for key, count in sorted(reasons.items())))
            write_table(stage, "archives", scans)
            stage.rename(destination)
        print(f"{summary['output_rows']} rows: {summary['matched_artists']} matched, "
              f"{summary['unmatched_artists']} SingerBio only, {summary['wiki_only_pages']} Wiki only. TSV: {destination}")
    finally:
        spark.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wiki", type=Path, default=Path("wikipedia"), help="One .xml.bz2 or a directory of shards")
    parser.add_argument("--cache", type=Path, default=Path("output/wiki-artist-cache"), help="Shared artist inventory cache directory")
    parser.add_argument("--artists", type=Path, default=Path("data/extracted/artists.tsv"))
    parser.add_argument("--metadata", type=Path, default=Path("data/extracted/metadata.tsv"))
    parser.add_argument("--html-data", type=Path, default=Path("singers_sites_2b/data"),
                        help="Archive root containing html/artists/ on every executor")
    parser.add_argument("--output", type=Path, required=True, help="New result directory on the driver")
    parser.add_argument("--master", help="For example local[4] or spark://HOST:7077")
    parser.add_argument("--pages-per-shard", type=int, help="Read at most this many pages per input shard")
    args = parser.parse_args()
    if args.pages_per_shard is not None and args.pages_per_shard < 1:
        parser.error("--pages-per-shard must be positive")
    run(args)


if __name__ == "__main__":
    main()
