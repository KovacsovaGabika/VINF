"""Build a roster-independent inventory of musical artists from MediaWiki shards."""
import argparse
import csv
import gzip
import hashlib
from itertools import islice
import json
from pathlib import Path
import tempfile

from . import identity, wiki
from .name_keys import name_key
from .spark_tables import ARTICLE_FIELDS
from .wiki import extract_page, wiki_pages

CACHE_VERSION = 3
CACHE_FILE = "artists.tsv.gz"


def source_names(artists):
    with Path(artists).open(encoding="utf-8", newline="") as src:
        return {key for row in csv.DictReader(src, delimiter="\t") if (key := name_key(row["name"]))}


def manifest(directory, expected):
    saved = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if any(saved.get(k) != v for k, v in expected.items()):
        raise ValueError(f"Artist cache does not match requested archive and extractor: {directory}")
    if (directory / CACHE_FILE).stat().st_size != saved["cache_bytes"]:
        raise ValueError(f"Incomplete artist cache: {directory}")
    return saved


def cache_shard(task, limit):
    archive, target, signature = task
    target = Path(target)
    if target.is_dir():
        return manifest(target, signature)
    scanned = artist_pages = 0
    print(f"Scanning {signature['archive']}", flush=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
        stage = Path(temporary) / "shard"
        stage.mkdir()
        with gzip.open(stage / CACHE_FILE, "wt", compresslevel=1, encoding="utf-8", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=ARTICLE_FIELDS, delimiter="\t", lineterminator="\r\n")
            writer.writeheader()
            for page in islice(wiki_pages(archive), limit):
                scanned += 1
                article = extract_page(page, artists_only=True)
                if article is not None:
                    writer.writerow(article)
                    artist_pages += 1
                if scanned % 250_000 == 0:
                    print(f"{signature['archive']}: {scanned:,} pages, {artist_pages:,} artists", flush=True)
        summary = {**signature, "scanned": scanned, "artist_pages": artist_pages,
                   "candidate_pages": artist_pages, "cache_bytes": (stage / CACHE_FILE).stat().st_size}
        (stage / "manifest.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        try:
            stage.rename(target)
        except OSError:
            # A retried/speculative Spark task may have already published this shard.
            if not target.is_dir():
                raise
    print(f"Scanned {signature['archive']}: {scanned:,} pages, {artist_pages:,} artists", flush=True)
    return manifest(target, signature)


def cached_artists(directory):
    csv.field_size_limit(10_000_000)
    with gzip.open(Path(directory) / CACHE_FILE, "rt", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source, delimiter="\t")
        if reader.fieldnames != list(ARTICLE_FIELDS):
            raise ValueError(f"Unexpected wiki artist fields in {directory}")
        for row in reader:
            artist = {key: value or None for key, value in row.items()}
            artist["wiki_page_id"] = int(row["wiki_page_id"])
            if row["wiki_identity_year"]:
                artist["wiki_identity_year"] = int(row["wiki_identity_year"])
            yield artist


def prepare_cache(sc, wiki_path, cache, limit):
    wiki_path = Path(wiki_path).resolve()
    archives = sorted(wiki_path.glob("*.xml.bz2")) if wiki_path.is_dir() else [wiki_path]
    if not archives or any(not a.is_file() for a in archives):
        raise ValueError(f"No wiki archives found in {wiki_path}")
    fingerprint = hashlib.sha256()
    for module in (wiki, identity):
        fingerprint.update(Path(module.__file__).read_bytes())
    fingerprint.update(json.dumps(ARTICLE_FIELDS).encode())
    cache = Path(cache).resolve()
    cache.mkdir(parents=True, exist_ok=True)
    tasks = []
    for archive in archives:
        stat = archive.stat()
        signature = {"archive": archive.name, "archive_bytes": stat.st_size,
                     "archive_mtime_ns": stat.st_mtime_ns, "extractor_sha256": fingerprint.hexdigest(),
                     "pages_per_shard": limit,
                     "cache_version": CACHE_VERSION}
        cache_id = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
        target = cache / (archive.name.removesuffix(".xml.bz2") + "-" + cache_id[:24])
        tasks.append((str(archive), str(target), signature))
    pending = [task for task in tasks if not Path(task[1]).is_dir()]
    if pending:
        sc.parallelize(pending, len(pending)).map(lambda t: cache_shard(t, limit)).collect()
    return [(target, manifest(Path(target), sig)) for _, target, sig in tasks]


def main():
    from pyspark.sql import SparkSession
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wiki", type=Path, default=Path("wikipedia"))
    parser.add_argument("--cache", type=Path, default=Path("output/wiki-artist-cache"))
    parser.add_argument("--master")
    parser.add_argument("--pages-per-shard", type=int)
    args = parser.parse_args()
    if args.pages_per_shard is not None and args.pages_per_shard < 1:
        parser.error("--pages-per-shard must be positive")
    builder = SparkSession.builder.appName("Wikipedia musical artist inventory")
    if args.master:
        builder = builder.master(args.master)
    spark = builder.getOrCreate()
    try:
        results = prepare_cache(spark.sparkContext, args.wiki, args.cache, args.pages_per_shard)
        print(json.dumps([r for _, r in results], ensure_ascii=False))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
