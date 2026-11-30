import csv
import tempfile
from pathlib import Path
import unittest

from singerbio.lucene_index import joined_rows
from singerbio.spark_tables import LEGACY_TABLE_FIELDS, TABLE_FIELDS, read_table, write_table
from singerbio.wiki import WIKI_DETAIL_FIELDS


class SparkTableTests(unittest.TestCase):
    def test_published_join_before_infobox_extension_keeps_its_original_values(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "original.tsv"
            fields = [f for f in TABLE_FIELDS["joined"] if f not in WIKI_DETAIL_FIELDS]
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fields, delimiter="\t")
                writer.writeheader()
                writer.writerow(dict(wiki_page_id=42, wiki_title="Example", wiki_identity_year=1986,
                                     row_origin="wiki_only", match_status="unmatched", match_reason="no_accepted_profile"))
            row, = joined_rows(path)
            self.assertEqual((row["wiki_title"], row["wiki_identity_year"]), ("Example", 1986))
            self.assertTrue(all(row[field] is None for field in WIKI_DETAIL_FIELDS))

    def test_wiki_only_row_preserves_absent_profile_and_old_tsv_still_opens(self):
        standalone = dict(row_origin="wiki_only", match_status="unmatched", match_reason="no_accepted_profile",
                          wiki_page_id=875, wiki_title="Analog Brothers", wiki_artist_type="group")
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            write_table(root, "joined", [standalone])
            row, = joined_rows(root / "joined")
            self.assertEqual((row["artist_id"], row["name"], row["candidate_count"]), ("", "", None))
            self.assertEqual((row["wiki_page_id"], row["wiki_title"]), (875, "Analog Brothers"))

            legacy = root / "old.tsv"
            with legacy.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, LEGACY_TABLE_FIELDS["joined"], delimiter="\t")
                writer.writeheader()
                writer.writerow(dict(artist_id="abba", name="ABBA", candidate_count=1,
                                     match_status="unmatched", match_reason="conflict_or_insufficient"))
            old_row, = joined_rows(legacy)
            self.assertEqual((old_row["artist_id"], old_row["wiki_page_id"]), ("abba", None))
            self.assertNotIn("row_origin", old_row)
            legacy.rename(root / "joined/part-00001.tsv")
            with self.assertRaisesRegex(ValueError, "header"):
                list(joined_rows(root / "joined"))

    def test_tsv_round_trip_nullable_columns_control_characters_and_multiple_parts(self):
        biography = 'Slovenské "meno"\tprvý riadok\rdruhý\r\ntretí\nštvrtý.'
        original = dict(artist_id="m", name="M", biography=biography, birth_year="1985",
                        row_origin="singerbio_only", match_status="unmatched", match_reason="no_candidate", candidate_count=0)
        matched = dict(artist_id="y", name="Y", row_origin="matched", match_status="matched", match_reason="matched_name_type_year",
                       candidate_count=2, wiki_page_id=1307, wiki_identity_year=1975, wiki_genre="Rock")
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            for label, row in (("run1", original), ("run2", matched)):
                (path / label).mkdir()
                write_table(path / label, "joined", [row])
            first = path / "run1/joined"
            (path / "run2/joined/part-00000.tsv").rename(first / "part-00001.tsv")
            records = list(joined_rows(first))
            self.assertEqual(records[0]["biography"], biography)
            self.assertEqual(records[0]["candidate_count"], 0)
            self.assertEqual(records[0]["birth_year"], "1985")
            self.assertIsNone(records[0]["wiki_page_id"])
            self.assertIsNone(records[0]["wiki_title"])
            self.assertEqual(records[0]["formation_year"], "")
            self.assertEqual(records[1]["wiki_page_id"], 1307)
            self.assertEqual(records[1]["wiki_identity_year"], 1975)
            self.assertEqual(list(joined_rows(first / "part-00001.tsv")), records[1:])

    def test_incomplete_mixed_or_obsolete_data_is_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            with self.assertRaisesRegex(ValueError, "_SUCCESS"):
                list(joined_rows(path))
            (path / "_SUCCESS").touch()
            (path / "part-00000.json").write_text("{}", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "TSV"):
                list(joined_rows(path))
            legacy = path / "part-00000.tsv"
            legacy.write_text("artist_id\tname\tcitation_title\nm\tM\tM\n", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "TSV"):
                list(joined_rows(path))
            with self.assertRaisesRegex(ValueError, "header"):
                list(joined_rows(legacy))

    def test_empty_table_has_a_header_and_missing_numbers_are_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            write_table(path, "candidates", [])
            self.assertEqual(list(read_table(path / "candidates", "candidates")), [])
            write_table(path, "archives", [dict(archive="a.xml.bz2", scanned=2, artist_pages="")])
            with self.assertRaisesRegex(ValueError, "integer in artist_pages"):
                list(read_table(path / "archives", "archives"))
