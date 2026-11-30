"""File contract shared by the Spark job, consultation report and PyLucene."""
import csv
from pathlib import Path

from .extract import ARTIST_FIELDS
from .wiki import WIKI_DETAIL_FIELDS, WIKI_FIELDS


EVIDENCE_FIELDS = ("wiki_artist_type", "wiki_identity_year", "wiki_music_evidence")
ARTICLE_FIELDS = WIKI_FIELDS + EVIDENCE_FIELDS
LEGACY_COUNTS = ("artists", "matched_artists", "unique_wiki_pages", "distinct_profile_name_keys",
                 "unmatched_artists", "pages_scanned", "name_candidate_pages", "archive_count")
LEGACY_TABLE_FIELDS = {
    "joined": (*ARTIST_FIELDS, "name_key", "match_status", "match_reason", "candidate_count", *ARTICLE_FIELDS),
    "candidates": ("name_key", "wiki_page_id", "wiki_title", *EVIDENCE_FIELDS, "wiki_description"),
    "metrics": (*LEGACY_COUNTS, "pages_per_shard", "matching_method", "scope"),
    "match_reasons": ("match_reason", "count"),
    "archives": ("archive", "scanned", "candidate_pages"),
}
COUNT_FIELDS = ("artists", "matched_artists", "unique_wiki_pages", "distinct_profile_name_keys",
                "unmatched_artists", "pages_scanned", "wiki_artist_pages", "archive_count", "wiki_only_pages", "output_rows")
TABLE_FIELDS = {
    **LEGACY_TABLE_FIELDS,
    "joined": (*ARTIST_FIELDS, "name_key", "row_origin", "match_status", "match_reason", "candidate_count", *ARTICLE_FIELDS),
    "metrics": (*COUNT_FIELDS, "pages_per_shard", "matching_method", "scope"),
    "archives": ("archive", "scanned", "artist_pages"),
}
INTEGER_FIELDS = {*COUNT_FIELDS, *LEGACY_COUNTS, "pages_per_shard", "wiki_page_id", "wiki_identity_year",
                  "candidate_count", "count", "scanned", "candidate_pages", "artist_pages"}
OPTIONAL_FIELDS = {*ARTICLE_FIELDS, "pages_per_shard"}

# Published runs from before the infobox extension have the same join
# decisions, but lack the five optional detail columns.
PRIOR_JOINED_HEADERS = {
    tuple(key for key in schema["joined"] if key not in WIKI_DETAIL_FIELDS)
    for schema in (TABLE_FIELDS, LEGACY_TABLE_FIELDS)
}


def write_table(run, table, rows):
    """The driver publishes the whole run atomically after every table is complete."""
    folder = run / table
    folder.mkdir()
    # CRLF as the record delimiter also quotes a literal CR or LF within a field.
    with (folder / "part-00000.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=TABLE_FIELDS[table], delimiter="\t", lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(rows)
    (folder / "_SUCCESS").touch()


def read_table(path, table):
    """Read headered TSV parts and restore the Spark column types, including nulls."""
    path = Path(path)
    if path.is_dir():
        if not (path / "_SUCCESS").is_file():
            raise ValueError(f"Incomplete Spark output (missing _SUCCESS): {path}")
        files = sorted(path.glob("part-*.tsv"))
        if not files or any(path.glob("part-*.json")):
            raise ValueError(f"Expected Spark TSV parts in {path}. Rebuild the independent join in TSV format.")
    elif path.suffix.lower() == ".tsv":
        files = [path]
    else:
        raise ValueError(f"Expected a TSV file or Spark TSV directory: {path}")
    csv.field_size_limit(10_000_000)
    fields = TABLE_FIELDS[table]
    accepted_headers = {fields, LEGACY_TABLE_FIELDS[table]}
    if table == "joined":
        accepted_headers.update(PRIOR_JOINED_HEADERS)
    run_header = None
    for file in files:
        with file.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream, delimiter="\t", strict=True)
            header = tuple(reader.fieldnames or ())
            if header not in accepted_headers or (run_header and header != run_header):
                raise ValueError(f"{file}: expected {table} TSV header {fields}, got {reader.fieldnames}")
            run_header = header
            missing_details = table == "joined" and header in PRIOR_JOINED_HEADERS
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError(f"{file}:{reader.line_num}: wrong number of columns")
                for key, value in row.items():
                    if value == "" and (key in OPTIONAL_FIELDS or (key == "candidate_count" and row.get("row_origin") == "wiki_only")):
                        row[key] = None
                    elif key in INTEGER_FIELDS:
                        try:
                            row[key] = int(value)
                        except ValueError as exc:
                            raise ValueError(f"{file}:{reader.line_num}: invalid integer in {key}") from exc
                if missing_details:
                    row.update(dict.fromkeys(WIKI_DETAIL_FIELDS))
                yield row
