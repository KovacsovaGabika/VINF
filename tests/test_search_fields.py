import pytest

from singerbio.search_fields import FIELDS, query_for


def test_picker_preserves_user_facing_shortcut_numbers():
    keys = [field for field, _, _ in FIELDS]
    assert keys == [
        "name", "text", "instruments", "birth_name", "father_name", "mother_name", "partners",
        "genre", "birth_year", "formation_year", "lucene", "artist_type", "country", "gender",
        "occupation", "years_active", "debut_year", "recording_span", "awards", "latest_album",
    ]


@pytest.mark.parametrize(("field", "value", "expected"), [
    ("formation_year", "1980 - 1995", (1980, 1995)),
    ("debut_year", "≤ 1990", (None, 1990)),
    ("recording_span", "20+", (20, None)),
    ("awards", ">=0", (0, None)),
    ("awards", "10", (10, 10)),
])
def test_numeric_bounds(field, value, expected):
    assert query_for(field, value) == ("", [(field, *expected)])


@pytest.mark.parametrize(("field", "value"), [
    ("birth_year", "2005-1995"), ("formation_year", ">=10000"), ("awards", "2147483648"),
    ("awards", "1.5"), ("awards", "-2"), ("artist_type", "guitar"),
])
def test_invalid_selections(field, value):
    with pytest.raises(ValueError):
        query_for(field, value)


@pytest.mark.parametrize(("field", "value", "expected"), [
    ("artist_type", "Skupina", 'artist_type:"group"'),
    ("gender", "zena", 'gender:"female"'),
    ("gender", "non-binary", 'gender:"non-binary"'),
    ("country", "UK", 'country:"united kingdom"'),
    ("latest_album", 'An:"Album"\\x', r'latest_album:"An:\"Album\"\\x"'),
])
def test_keyword_values_and_literal_text(field, value, expected):
    assert query_for(field, value) == (expected, ())
