"""Run with Python unittest inside the PyLucene image."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from singerbio.lucene_index import LuceneSearch, build_lucene
from singerbio.spark_tables import write_table


@unittest.skipUnless(importlib.util.find_spec("lucene"), "requires the PyLucene runtime")
class TestPyLucene(unittest.TestCase):
    def test_joined_search_and_failed_rebuild(self):
        rows = [
            dict(artist_id="a-a", name="Alpha Example", artist_type="person",
                 biography="A folk singer", birth_year=1970, wiki_page_id=24,
                 wiki_genre="chamber pop", row_origin="matched", match_status="matched", match_reason="matched_name_type_year", candidate_count=1),
            dict(artist_id="b", name="Beta", artist_type="group", biography="A rock band",
                 row_origin="singerbio_only", match_status="unmatched", match_reason="no_candidate", candidate_count=0),
            dict(artist_id="c", name="Gamma", artist_type="person", biography="A folk composer",
                 birth_year=1990, row_origin="singerbio_only", match_status="unmatched", match_reason="no_candidate", candidate_count=0),
            dict(wiki_title="Wiki Quartet", wiki_page_id=88, wiki_genre="string quartet", wiki_artist_type="group",
                 row_origin="wiki_only", match_status="unmatched", match_reason="no_accepted_profile", candidate_count=0),
        ]
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "joined"
            idx = Path(tmp) / "index"
            write_table(Path(tmp), "joined", rows)
            counts = build_lucene(src, idx)
            self.assertEqual([counts[k] for k in ("documents", "with_wikipedia", "matched_artists", "wiki_only")],
                             [4, 2, 1, 1])
            # An incomplete rebuild must leave the last committed index searchable.
            (src / "part-00001.tsv").write_bytes((src / "part-00000.tsv").read_bytes())
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                build_lucene(src, idx)
            with LuceneSearch(idx) as searcher:
                self.assertEqual(searcher.document_count, 4)
                hit, = searcher.search('row_origin:wiki_only AND wiki_title:"Wiki Quartet"')
                self.assertEqual(hit["document_id"], "wiki:88")
                self.assertFalse(hit["artist_id"])
                self.assertFalse(hit["name"])
                self.assertEqual(searcher.search("wiki_page_id:88", profiles_only=True), [])
                def ids(query, **opts):
                    return {row["artist_id"] for row in searcher.search(query, **opts)}
                self.assertEqual(ids("folk AND singer"), {"a-a"})
                self.assertEqual(ids("rock OR composer"), {"b", "c"})
                self.assertEqual(ids('wiki_genre:"chamber pop"'), {"a-a"})
                self.assertEqual(ids("name:alhpa~1"), {"a-a"})
                self.assertEqual(ids("artist_id:a-a"), {"a-a"})
                self.assertEqual(ids("*:*", born_from=1970, born_to=1970), {"a-a"})
                self.assertEqual(ids("folk", ranges=[("birth_year", 1980, 2000)]), {"c"})
