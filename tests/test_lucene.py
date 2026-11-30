"""Run with Python unittest inside the PyLucene image."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from singerbio.lucene_index import LuceneSearch, build_lucene, index_record, wiki_display_name
from singerbio.spark_tables import write_table


class TestIndexRecord(unittest.TestCase):
    def test_wiki_precedence_and_join_evidence(self):
        # Exercise value selection independently of the stricter upstream pairing rules.
        row = dict(name="ALPHA", artist_type="person", birth_year="1970", name_key="alpha",
                   wiki_title="Alpha (singer)", wiki_artist_type="person", wiki_identity_year=1971,
                   wiki_page_id=24, artist_id="alpha", match_reason="matched_name_type",
                   wiki_birth_name="Alice Example", wiki_genre="Folk", wiki_occupation="Singer",
                   wiki_years_active="1992–present", wiki_description="A folk singer")
        record = index_record(row)
        self.assertEqual((record["name"], record["artist_type"], record["birth_year"]),
                         ("Alpha", "person", "1971"))
        self.assertEqual((record["artist_id"], record["wiki_page_id"], record["match_reason"]),
                         ("alpha", 24, "matched_name_type"))
        self.assertEqual(record["birth_name"], "Alice Example")
        for field in ("genre", "occupation", "years_active", "description"):
            self.assertEqual(record[field], row["wiki_" + field])
            self.assertNotIn("wiki_" + field, record)
        self.assertTrue({"name_key", "wiki_title", "wiki_artist_type", "wiki_identity_year", "wiki_birth_name"}
                        .isdisjoint(record))
        self.assertEqual(row["birth_year"], "1970")

    def test_missing_wiki_values_and_wiki_only_groups(self):
        record = index_record(dict(name="Beta", artist_type="person", birth_year="1980", wiki_title=None,
                                   wiki_artist_type=None, wiki_identity_year=None))
        self.assertEqual((record["name"], record["artist_type"], record["birth_year"]), ("Beta", "person", "1980"))
        group = index_record(dict(wiki_title="Beta (British band)", wiki_artist_type="group",
                                  wiki_identity_year=1981, birth_year="", formation_year=""))
        self.assertEqual((group["name"], group["artist_type"], group["formation_year"]), ("Beta", "group", "1981"))
        self.assertEqual(group["birth_year"], "")
        self.assertIsNone(group["father_name"])

    def test_type_selects_only_the_corresponding_year(self):
        record = index_record(dict(artist_type="person", birth_year="1995", formation_year="",
                                   wiki_artist_type="group", wiki_identity_year=2011))
        self.assertEqual((record["artist_type"], record["formation_year"], record["birth_year"]),
                         ("group", "2011", ""))

    def test_literal_parentheses_survive_disambiguation(self):
        self.assertEqual(wiki_display_name("An Example (Live)", ""), "An Example (Live)")
        self.assertEqual(wiki_display_name("An Example (DJ)", "An Example (DJ)"), "An Example (DJ)")
        self.assertEqual(wiki_display_name("An Example (Live) (singer)", ""), "An Example (Live)")
        title = "Singakademie Frankfurt (Oder)"
        self.assertEqual(wiki_display_name(title, "", description="Choir from Frankfurt (Oder)"), title)

    def test_professional_qualifiers_and_explicit_wiki_evidence(self):
        for title in ("Phil Wilson (trombonist)", "Jamie Fox (fiddler)", "Asif Iqbal (lyricist)",
                      "Stuart White (sound engineer)", "Sam Smith (disambiguation)"):
            self.assertEqual(wiki_display_name(title, ""), title.partition(" (")[0])
        journalist = dict(wiki_title="Lee Hawkins (journalist)", wiki_occupation="Journalist; author")
        self.assertEqual(index_record(journalist)["name"], "Lee Hawkins")
        self.assertEqual(wiki_display_name("Brian Cox (physicist)", "", description="English physicist and musician"),
                         "Brian Cox")


@unittest.skipUnless(importlib.util.find_spec("lucene"), "requires the PyLucene runtime")
class TestPyLucene(unittest.TestCase):
    def test_joined_search_and_failed_rebuild(self):
        rows = [
            dict(artist_id="a-a", name="Alpha Example", artist_type="person",
                 biography="A folk singer", birth_year=1970, awards=2, wiki_page_id=24,
                 wiki_genre="chamber pop", wiki_occupation="singer", wiki_years_active="1992–present",
                 wiki_description="American vocalist", wiki_title="Alpha Example (singer)", wiki_artist_type="person",
                 wiki_identity_year=1970, wiki_instruments="vocals; piano", wiki_birth_name="Alice Example",
                 wiki_father_name="Paul Example", wiki_mother_name="Rita Example",
                 wiki_partners="spouse: Evan Smith (2000–2008); partner: Lee Taylor (2010–)",
                 row_origin="matched", match_status="matched", match_reason="matched_name_type_year", candidate_count=1),
            dict(artist_id="b", name="Beta", artist_type="group", biography="A rock band",
                 row_origin="singerbio_only", match_status="unmatched", match_reason="no_candidate", candidate_count=0),
            dict(artist_id="c", name="Gamma", artist_type="person", biography="A folk composer",
                 birth_year=1990, awards=10, row_origin="singerbio_only", match_status="unmatched",
                 match_reason="no_candidate", candidate_count=0),
            dict(wiki_title="Wiki Quartet (group)", wiki_page_id=88, wiki_genre="string quartet",
                 wiki_artist_type="group", wiki_identity_year=1995,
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
                from org.apache.lucene.index import Term
                self.assertEqual(searcher.document_count, 4)
                reader = searcher.searcher.getIndexReader()
                for token in ("alpha", "1970"):
                    self.assertEqual(reader.totalTermFreq(Term("text", token)), 1)
                hit, = searcher.search('row_origin:wiki_only AND name:"Wiki Quartet" AND artist_type:group',
                                       ranges=[("formation_year", 1995, 1995)])
                self.assertEqual(hit["document_id"], "wiki:88")
                self.assertFalse(hit["artist_id"])
                self.assertEqual(hit["name"], "Wiki Quartet")
                self.assertNotIn("wiki_title", hit)
                self.assertEqual(searcher.search("wiki_page_id:88", profiles_only=True), [])
                def ids(query, **opts):
                    return {row["artist_id"] for row in searcher.search(query, **opts)}
                self.assertEqual(ids("folk AND singer"), {"a-a"})
                self.assertEqual(ids("rock OR composer"), {"b", "c"})
                self.assertEqual(ids('genre:"chamber pop" AND occupation:singer AND years_active:present '
                                     'AND description:"American vocalist" AND row_origin:matched'), {"a-a"})
                self.assertEqual(ids("wiki_genre:chamber OR wiki_occupation:singer OR wiki_years_active:present "
                                     "OR wiki_description:vocalist"), set())
                self.assertEqual(ids("name:alhpa~1"), {"a-a"})
                self.assertEqual(ids("artist_id:a-a"), {"a-a"})
                self.assertEqual(ids("*:*", born_from=1970, born_to=1970), {"a-a"})
                self.assertEqual(ids("folk", ranges=[("birth_year", 1980, 2000)]), {"c"})
                for query, expected in (
                    ("birth_year:1970", {"a-a"}),
                    ("birth_year:(1970 1990)", {"a-a", "c"}),
                    ("birth_year:1992", set()),
                    ("years_active:1992", {"a-a"}),
                    ("birth_year:[1970 TO 1990]", {"a-a", "c"}),
                    ("birth_year:[* TO *]", {"a-a", "c"}),
                    ("birth_year:{1970 TO *]", {"c"}),
                    ("birth_year:[* TO 1990}", {"a-a"}),
                    ("(birth_year:1990 OR genre:pop) AND artist_type:person", {"a-a", "c"}),
                    ("artist_type:person NOT birth_year:1970", {"c"}),
                    ("awards:[2 TO 10]", {"a-a", "c"}),
                ):
                    with self.subTest(query=query):
                        self.assertEqual(ids(query), expected)
                fields = {"instruments": "piano", "father_name": "Paul", "mother_name": "Rita",
                          "partners": "Evan", "birth_name": "Alice"}
                for field, value in fields.items():
                    self.assertEqual(ids(f"{field}:{value}"), {"a-a"})
                    self.assertEqual(ids(value), {"a-a"})
                self.assertEqual(ids("partners:Taylor"), {"a-a"})
                self.assertEqual(ids("wiki_title:alpha OR wiki_artist_type:person"), set())
                first, cursor = searcher.search_page("folk", 1)
                self.assertIsNotNone(cursor)
                second, last = searcher.search_page("folk", 1, after=cursor)
                self.assertIsNone(last)
                self.assertEqual(first + second, searcher.search("folk"))
                filtered, last = searcher.search_page("", 1, ranges=[("birth_year", 1990, 1990)])
                self.assertIsNone(last)
                self.assertEqual(filtered[0]["artist_id"], "c")

    def test_canonical_queries_and_values_on_an_existing_legacy_index(self):
        import json
        from contextlib import ExitStack
        from singerbio.lucene_index import analyzer, start_vm
        start_vm()
        from java.nio.file import Paths
        from org.apache.lucene.document import Document, Field, StoredField, StringField, TextField
        from org.apache.lucene.index import IndexWriter, IndexWriterConfig
        from org.apache.lucene.store import FSDirectory

        with TemporaryDirectory() as tmp:
            with ExitStack() as stack:
                directory = FSDirectory.open(Paths.get(tmp))
                stack.callback(directory.close)
                tokenizer = analyzer()
                stack.callback(tokenizer.close)
                writer = IndexWriter(directory, IndexWriterConfig(tokenizer))
                stack.callback(writer.close)
                record = dict(artist_id="genre:rock", wiki_genre="rock", wiki_occupation="Singer",
                              wiki_years_active="", wiki_description=None, row_origin="matched")
                doc = Document()
                doc.add(StringField("artist_id", record["artist_id"], Field.Store.NO))
                for field in ("wiki_genre", "wiki_occupation"):
                    doc.add(TextField(field, record[field], Field.Store.NO))
                doc.add(StoredField("record", json.dumps(record)))
                writer.addDocument(doc)
            with LuceneSearch(tmp) as engine:
                for query in ('genre:(rock OR jazz) AND artist_id:"genre:rock" NOT occupation:producer',
                              r'g\u0065nre:ro* AND artist_id:genre\:rock', 'wiki_genre:rock'):
                    [hit] = engine.search(query)
                    for field in ("genre", "occupation", "years_active", "description"):
                        self.assertEqual(hit[field], record["wiki_" + field])
                        self.assertNotIn("wiki_" + field, hit)
                    self.assertEqual(hit["row_origin"], "matched")
                self.assertEqual(engine.search("genre:rock NOT occupation:singer"), [])
                with self.assertRaisesRegex(ValueError, "Invalid Lucene query"):
                    engine.search("genre:(rock")
