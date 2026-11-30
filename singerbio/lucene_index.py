"""Build and query the PyLucene 10 index of the SingerBio/Wikipedia join."""
import json
import re
from contextlib import ExitStack
from pathlib import Path

from .extract import ARTIST_FIELDS, CONTENT_FIELDS, read_tsv
from .identity import ARTIST_NOUN_END
from .index import NUMERIC_FIELDS
from .name_keys import name_key
from .spark_tables import read_table
from .wiki import WIKI_DETAIL_FIELDS


RENAMED_FIELDS = {key: "wiki_" + key for key in ("genre", "occupation", "years_active", "description")}
WIKI_TEXT = (*RENAMED_FIELDS, *(field.removeprefix("wiki_") for field in WIKI_DETAIL_FIELDS))
KEYWORDS = ("document_id", "artist_id", "wiki_page_id", "row_origin", "artist_type", "gender")
TITLE_SUFFIX = re.compile(r"^(.+)\s+\(([^()]+)\)$")
OTHER_QUALIFIER = re.compile(
    r"\b(?:actor|actress|artist|producer|entertainer|dancer|performer|lyricist|musicologist|"
    r"trombonist|fiddler|clarinett?ist|piper|harpist|flautist|accordionist|oboist|"
    r"contralto|countertenor|bass|(?:sound|audio|recording) engineer|music(?:al)? project|"
    r"writer|poet|comedian|broadcaster|director|disambiguation|born \d{4})$")
OCCUPATION_ENDING = re.compile(r"(?:ist|ian|er|or|ent|ant|man|woman|ess|eur)$")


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


def wiki_display_name(title, profile_name, occupation="", description=""):
    """Strip a disambiguator, preserving literal parentheses in artist names."""
    match = TITLE_SUFFIX.fullmatch(title)
    if not match:
        return title
    base, qualifier = match.groups()
    qualifier = qualifier.strip()
    if not qualifier:
        return title
    if profile_name and name_key(profile_name) == name_key(title):
        return title
    if name_key(base) == name_key(profile_name):
        return base.rstrip()
    if OTHER_QUALIFIER.search(qualifier):
        return base.rstrip()
    # Wiki uses lower-case profession nouns, including after a capitalized nationality.
    # A place such as Frankfurt (Oder) can be repeated in the description as well.
    last_word = qualifier.split()[-1]
    if last_word in ("DJ", "MC"):
        return base.rstrip()
    if not last_word.islower():
        return title
    if ARTIST_NOUN_END.search(qualifier):
        return base.rstrip()
    normalized = name_key(qualifier)
    if normalized in {name_key(role) for role in re.split(r"[,;\n]", occupation or "")}:
        return base.rstrip()
    if OCCUPATION_ENDING.search(last_word) and re.search(
            r"(?<!\w)" + re.escape(normalized) + r"(?!\w)", name_key(description or "")):
        return base.rstrip()
    return title


def index_record(row):
    """Project a joined row to one public value per fact, retaining source IDs and match evidence."""
    record = dict(row)
    record.pop("name_key", None)
    if "row_origin" not in record and "match_status" in record:
        # The historical left join only contains SingerBio profiles.
        record["row_origin"] = "matched" if record["match_status"] == "matched" else "singerbio_only"
    title = record.pop("wiki_title", None)
    if title:
        record["name"] = wiki_display_name(title, record.get("name") or "",
                                           record.get("wiki_occupation"), record.get("wiki_description"))
    kind = record.pop("wiki_artist_type", None) or record.get("artist_type")
    year = record.pop("wiki_identity_year", None)
    if kind in ("person", "group"):
        record["artist_type"] = kind
        year_field = "birth_year" if kind == "person" else "formation_year"
        other_year_field = "formation_year" if kind == "person" else "birth_year"
        if record.get(other_year_field):
            record[other_year_field] = ""
        if year not in (None, ""):
            record[year_field] = str(year)
    for field in WIKI_TEXT:
        record[field] = record.pop("wiki_" + field, None)
    return record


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
        # A birth name matching the display name stays field-searchable without boosting the full text twice.
        if key != "birth_name" or name_key(value) != name_key(row["name"]):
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
                record = row if original_fields_only else index_record(row)
                writer.addDocument(document(dict(record, document_id=document_id)))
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
        from org.apache.lucene.index import DirectoryReader, FieldInfos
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
            fields = FieldInfos.getMergedFieldInfos(reader)
            self.legacy_fields = {key: old for key, old in RENAMED_FIELDS.items()
                                  if fields.fieldInfo(key) is None and fields.fieldInfo(old) is not None}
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

    def _parse(self, query):
        from org.apache.lucene.queryparser.classic import QueryParser
        parser = QueryParser("text", self.tokenizer)
        if not self.legacy_fields or ":" not in query:
            return parser.parse(query)

        from java.io import StringReader
        from org.apache.lucene.queryparser.charstream import FastCharStream
        from org.apache.lucene.queryparser.classic import QueryParserConstants as K
        from org.apache.lucene.queryparser.flexible.standard.parser import EscapeQuerySyntaxImpl
        from org.apache.lucene.search import BooleanQuery
        # Feed the classic grammar its own tokens, translating only a field before its colon.
        parser.ReInit(FastCharStream(StringReader(query)))
        previous = parser.token
        while True:
            current = parser.token_source.getNextToken()
            previous.next = current
            if current.kind == K.COLON and previous.kind == K.TERM:
                field = previous.image
                if "\\" in field:
                    field = EscapeQuerySyntaxImpl.discardEscapeChar(field).toString()
                if field in self.legacy_fields:
                    previous.image = self.legacy_fields[field]
            if current.kind == K.EOF:
                break
            previous = current
        parsed = parser.TopLevelQuery("text")
        return parsed if parsed is not None else BooleanQuery.Builder().build()

    def _query(self, query, born_from=None, born_to=None, ranges=(), profiles_only=False):
        from org.apache.lucene.document import IntPoint
        from org.apache.lucene.index import Term
        from org.apache.lucene.search import BooleanClause, BooleanQuery, MatchAllDocsQuery, TermQuery
        try:
            parsed = self._parse(query) if query.strip() else MatchAllDocsQuery()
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
        return parsed

    def _records(self, hits):
        stored = self.searcher.storedFields()
        records = []
        for hit in hits:
            record = json.loads(stored.document(hit.doc).get("record"))
            # A legacy key may be stored even if every value was empty and never indexed.
            for key, old in RENAMED_FIELDS.items():
                if old in record:
                    record.setdefault(key, record.pop(old))
            record["score"] = hit.score
            records.append(record)
        return records

    def search(self, query="", limit=10, born_from=None, born_to=None, ranges=(), *, profiles_only=False):
        if limit < 1:
            raise ValueError("limit must be positive")
        parsed = self._query(query, born_from, born_to, ranges, profiles_only)
        return self._records(self.searcher.search(parsed, limit).scoreDocs)

    def search_page(self, query, page_size, *, ranges=(), after=None):
        """Return one page and the cursor for the next page on this open reader."""
        if page_size < 1:
            raise ValueError("page_size must be positive")
        parsed = self._query(query, ranges=ranges)
        if after is None:
            hits = self.searcher.search(parsed, page_size + 1).scoreDocs
        else:
            hits = self.searcher.searchAfter(after, parsed, page_size + 1).scoreDocs
        page = list(hits)
        next_cursor = page[page_size - 1] if len(page) > page_size else None
        return self._records(page[:page_size]), next_cursor
