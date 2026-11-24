"""Build and query the PyLucene 10 index of the SingerBio/Wikipedia join."""
import json
from contextlib import ExitStack
from pathlib import Path

from .extract import ARTIST_FIELDS, CONTENT_FIELDS, read_tsv
from .index import NUMERIC_FIELDS
from .spark_tables import read_table


WIKI_TEXT = ("wiki_title", "wiki_genre", "wiki_occupation", "wiki_years_active", "wiki_description")
KEYWORDS = ("document_id", "artist_id", "wiki_page_id", "row_origin", "artist_type", "wiki_artist_type", "gender")


def start_vm():
    try:
        import lucene
    except ImportError as error:
        raise ImportError("PyLucene is required. Use the coady/pylucene:10.0.0 container.") from error
    if lucene.getVMEnv() is None:
        lucene.initVM(vmargs=["-Djava.awt.headless=true"])
    else:
        lucene.getVMEnv().attachCurrentThread()
    return lucene


def joined_rows(path):
    for row in read_table(path, "joined"):
        artist = row.get("artist_id")
        page = row["wiki_page_id"]
        if not artist and page is None:
            raise ValueError("Joined row is missing both a profile and a Wikipedia article")
        matched = bool(artist) and page is not None
        origin = "matched" if matched else ("singerbio_only" if artist else "wiki_only")
        if (row.get("row_origin", origin) != origin
                or row["match_status"] != ("matched" if matched else "unmatched")
                or not row["match_reason"]
                or matched != (row["match_reason"] in {"matched_name_type", "matched_name_type_year"})):
            raise ValueError(f"Inconsistent match decision for profile {artist} and article {page}")
        if not artist and (not row.get("wiki_title") or row["match_reason"] != "no_accepted_profile"):
            raise ValueError(f"Missing title or invalid decision for wiki-only article {page}")
        yield row


def analyzer():
    from java.util import HashMap
    from org.apache.lucene.analysis.core import KeywordAnalyzer
    from org.apache.lucene.analysis.miscellaneous import PerFieldAnalyzerWrapper
    from org.apache.lucene.analysis.standard import StandardAnalyzer
    exact = HashMap()
    for key in KEYWORDS:
        exact.put(key, KeywordAnalyzer())
    return PerFieldAnalyzerWrapper(StandardAnalyzer(), exact)


def default_search_index(data_root):
    """Prefer the committed full-outer index, including during an interrupted first build."""
    current = Path(data_root) / "full-outer" / "lucene"
    return current if any(current.glob("segments_*")) else Path(data_root) / "lucene"


def document(row):
    from org.apache.lucene.document import Document, Field, IntPoint, StoredField, StringField, TextField
    doc = Document()
    for key in KEYWORDS:
        value = row.get(key)
        if value not in (None, ""):
            doc.add(StringField(key, str(value), Field.Store.NO))
    text = []
    for key in (*CONTENT_FIELDS, *WIKI_TEXT):
        value = row.get(key)
        if value in (None, ""):
            continue
        text.append(str(value))
        if key in NUMERIC_FIELDS:
            doc.add(IntPoint(key, [int(value)]))
        elif key not in KEYWORDS:
            doc.add(TextField(key, str(value), Field.Store.NO))
    doc.add(TextField("text", "\n".join(text), Field.Store.NO))
    doc.add(StoredField("record", json.dumps(row, ensure_ascii=False)))
    return doc


def build_lucene(joined, index_dir, *, original_fields_only=False):
    lucene = start_vm()
    from java.nio.file import Paths
    from org.apache.lucene.index import IndexWriter, IndexWriterConfig
    from org.apache.lucene.store import FSDirectory
    index_dir = Path(index_dir).resolve()
    index_dir.mkdir(parents=True, exist_ok=True)
    seen = set()
    seen_pages = set()
    matched = 0
    with ExitStack() as stack:
        directory = FSDirectory.open(Paths.get(str(index_dir)))
        stack.callback(directory.close)
        tokenizer = analyzer()
        stack.callback(tokenizer.close)
        cfg = IndexWriterConfig(tokenizer)
        cfg.setOpenMode(IndexWriterConfig.OpenMode.CREATE)
        writer = IndexWriter(directory, cfg)
        try:
            # The control experiment reads the original artist fields directly from artists.tsv.
            rows = read_tsv(joined) if original_fields_only else joined_rows(joined)
            for row in rows:
                if original_fields_only and tuple(row) != ARTIST_FIELDS:
                    raise ValueError("Expected only the original artist fields for the control index")
                artist, page = row.get("artist_id"), row.get("wiki_page_id")
                if (artist and not row.get("name")) or (original_fields_only and not artist):
                    raise ValueError("Missing SingerBio artist_id or name in index input")
                document_id = artist or f"wiki:{page}"
                if document_id in seen or (page is not None and page in seen_pages):
                    raise ValueError(f"Duplicate document ID {document_id} or Wikipedia page {page}")
                seen.add(document_id)
                if page is not None:
                    seen_pages.add(page)
                    if artist:
                        matched += 1
                writer.addDocument(document(dict(row, document_id=document_id)))
            if not seen:
                raise ValueError("The joined corpus contains zero artists.")
            writer.commit()
        except BaseException:
            writer.rollback()
            raise
        writer.close()
    return {"index": str(index_dir), "documents": len(seen), "with_wikipedia": len(seen_pages),
            "matched_artists": matched, "wiki_only": len(seen_pages) - matched,
            "pylucene_version": lucene.VERSION}


class LuceneSearch:
    """Open one committed index and reuse the reader for multiple queries."""

    def __init__(self, index_dir):
        self.lucene = start_vm()
        from java.nio.file import Paths
        from org.apache.lucene.index import DirectoryReader
        from org.apache.lucene.search import IndexSearcher
        from org.apache.lucene.store import FSDirectory
        self.resources = ExitStack()
        try:
            directory = FSDirectory.open(Paths.get(str(Path(index_dir).resolve())))
            self.resources.callback(directory.close)
            if not DirectoryReader.indexExists(directory):
                raise ValueError(f"No Lucene index at {index_dir}. Run lucene-index first.")
            reader = DirectoryReader.open(directory)
            self.resources.callback(reader.close)
            self.document_count = reader.numDocs()
            self.searcher = IndexSearcher(reader)
            self.tokenizer = analyzer()
            self.resources.callback(self.tokenizer.close)
        except BaseException:
            self.resources.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.resources.close()

    def search(self, query="", limit=10, born_from=None, born_to=None, ranges=(), *, profiles_only=False):
        from org.apache.lucene.document import IntPoint
        from org.apache.lucene.index import Term
        from org.apache.lucene.queryparser.classic import QueryParser
        from org.apache.lucene.search import BooleanClause, BooleanQuery, MatchAllDocsQuery, TermQuery
        if limit < 1:
            raise ValueError("limit must be positive")
        try:
            parsed = (QueryParser("text", self.tokenizer).parse(query)
                      if query.strip() else MatchAllDocsQuery())
        except self.lucene.JavaError as error:
            raise ValueError(f"Invalid Lucene query: {query}") from error
        bounds = list(ranges)
        if born_from is not None or born_to is not None:
            bounds.append(("birth_year", born_from, born_to))
        if bounds or profiles_only:
            combined = BooleanQuery.Builder()
            combined.add(parsed, BooleanClause.Occur.MUST)
            if profiles_only:
                # Legacy indexes contain exclusively SingerBio profiles and have no origin field.
                combined.add(TermQuery(Term("row_origin", "wiki_only")), BooleanClause.Occur.MUST_NOT)
            for field, low, high in bounds:
                if field not in NUMERIC_FIELDS:
                    raise ValueError(f"Numeric ranges support {', '.join(sorted(NUMERIC_FIELDS))}")
                lo = int(low) if low is not None else -(2**31)
                hi = int(high) if high is not None else 2**31-1
                if not -(2**31) <= lo <= hi < 2**31:
                    raise ValueError(f"Invalid inclusive range for {field}: {lo} to {hi}")
                combined.add(IntPoint.newRangeQuery(field, lo, hi), BooleanClause.Occur.FILTER)
            parsed = combined.build()
        hits = self.searcher.search(parsed, limit).scoreDocs
        stored = self.searcher.storedFields()
        return [dict(json.loads(stored.document(hit.doc).get("record")), score=hit.score) for hit in hits]
