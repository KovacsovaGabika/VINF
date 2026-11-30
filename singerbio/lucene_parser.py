"""Classic query syntax with numeric clauses for fields indexed as IntPoint."""
from org.apache.lucene.document import IntPoint
from org.apache.lucene.search import BooleanClause, BooleanQuery, MatchNoDocsQuery
from org.apache.pylucene.queryparser.classic import PythonQueryParser

from .index import NUMERIC_FIELDS


INT_MIN = -(2**31)
INT_MAX = 2**31 - 1


def _integer(text):
    value = int(text)
    if not INT_MIN <= value <= INT_MAX:
        raise ValueError(f"Value outside IntPoint range: {text}")
    return value


class ArtistQueryParser(PythonQueryParser):
    def getFieldQuery_quoted(self, field, text, quoted):
        if field not in NUMERIC_FIELDS:
            return self.getFieldQuery_quoted_super(field, text, quoted)
        values = [text] if quoted else text.split()
        if len(values) == 1:
            return IntPoint.newExactQuery(field, _integer(values[0]))
        # Classic QueryParser passes adjacent terms in a field group together.
        group = BooleanQuery.Builder()
        for value in values:
            group.add(IntPoint.newExactQuery(field, _integer(value)), BooleanClause.Occur.SHOULD)
        return group.build()

    def getFieldQuery_slop(self, field, text, slop):
        return self.getFieldQuery_slop_super(field, text, slop)

    def getRangeQuery(self, field, lower, upper, include_lower, include_upper):
        if field not in NUMERIC_FIELDS:
            return super().getRangeQuery(field, lower, upper, include_lower, include_upper)
        first = INT_MIN if lower is None else _integer(lower) + (0 if include_lower else 1)
        last = INT_MAX if upper is None else _integer(upper) - (0 if include_upper else 1)
        if first > last:
            return MatchNoDocsQuery()
        return IntPoint.newRangeQuery(field, first, last)
