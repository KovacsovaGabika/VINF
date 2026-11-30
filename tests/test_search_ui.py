from io import StringIO
import re

from singerbio.search_fields import FIELDS
from singerbio.search_ui import run_ui


class FakeEngine:
    document_count = 8

    def __init__(self):
        self.calls = []
        self.records = [
            {"document_id": f"artist-{rank}", "name": f"Musician {rank}", "artist_type": "person",
             "row_origin": "singerbio_only", "source_url": f"https://example.org/profile/{rank}"}
            for rank in range(1, self.document_count + 1)
        ]

    def search_page(self, query, page_size, *, ranges=(), after=None):
        self.calls.append((query, list(ranges), after))
        if query == "name:(":
            raise ValueError("Invalid Lucene query: name:(")
        if query == 'name:"Nobody"':
            return [], None
        start = 0 if after is None else after
        end = start + page_size
        return self.records[start:end], end if end < self.document_count else None


def session(*lines):
    engine = FakeEngine()
    output = StringIO()
    run_ui(engine, StringIO("\n".join(lines) + "\n"), output)
    return engine.calls, output.getvalue()


def test_plain_words_search_everywhere_and_name_is_a_selectable_field():
    calls, _ = session('jazz piano')
    assert calls == [('"jazz" AND "piano"', [], None)]

    calls, _ = session('1', '1975', r'Art "Sub"\Music', '/pole', '3', 'piano', 'bass guitar',
                       '/pole', '7', 'Evan Smith', '/koniec', 'silence')
    assert [query for query, _, _ in calls] == [
        'name:"1975"', r'name:"Art \"Sub\"\\Music"', 'instruments:"piano"',
        'instruments:"bass guitar"', 'partners:"Evan Smith"',
    ]


def test_numbered_menu_lists_all_twenty_fields_on_start_and_in_each_picker(monkeypatch):
    monkeypatch.setenv('COLUMNS', '80')
    for action in ((), ('/pole',), ('/filtre',)):
        calls, output = session(*action, '/koniec')
        assert not calls
        for number, (_, label, _) in enumerate(FIELDS, 1):
            entry = rf'(?<!\d){number}[.)\]]\s+{re.escape(label)}'
            assert len(re.findall(entry, output)) == 1 + len(action)
        assert 'Biografia zo SingerBio' not in output
        assert 'Zdroj a identifikátory' not in output


def test_start_accepts_a_field_number_followed_directly_by_the_search_value():
    assert session('8', 'rock')[0] == [('genre:"rock"', [], None)]
    assert session('B')[0] == [('"B"', [], None)]


def test_lucene_choice_prints_query_reference_on_entry_and_help(monkeypatch):
    monkeypatch.setenv('COLUMNS', '80')
    raw = 'genre:jazz AND instruments:piano'
    calls, output = session('11', '/pomoc', raw)
    assert calls == [(raw, [], None)]
    _, initial, repeated = output.split('Polia pre dopyt Lucene')
    for guide in (initial, repeated):
        assert 'genre:rock' in guide
        assert 'name:"Linkin Park"' in guide
        for field in ('birth_name', 'country', 'artist_type', 'gender', 'instruments',
                      'latest_album', 'occupation', 'years_active', 'father_name', 'mother_name',
                      'partners', 'text', 'biography', 'description', 'row_origin', 'artist_id',
                      'wiki_page_id', 'document_id'):
            assert re.search(rf'\b{field}:\S', guide)
        assert 'AND, OR, NOT' in guide
        assert 'genre:jazz AND instruments:piano' not in guide


def test_result_list_and_detail_display_canonical_profile_fields(monkeypatch):
    monkeypatch.setenv('COLUMNS', '80')
    engine = FakeEngine()
    engine.records[0].update(genre='Jazz', occupation='Pianist', years_active='1990–present',
                             description='American jazz musician', row_origin='matched')
    output = StringIO()
    run_ui(engine, StringIO('8\njazz\n/1\n'), output)
    summary, detail = output.getvalue().split("Detail: /1 až /5")
    assert 'Jazz' in summary and 'SingerBio + Wikipédia' in summary
    for text in ('American jazz musician', 'Žánre: Jazz', 'Povolanie: Pianist',
                 'Obdobie činnosti: 1990–present'):
        assert text in detail


def test_lucene_filter_help_keeps_waiting_for_the_query(monkeypatch):
    monkeypatch.setenv('COLUMNS', '80')
    raw = 'name:"Linkin Park"'
    calls, output = session('/filtre', '11', '/pomoc', raw, '')
    assert calls == [(raw, [], None)]
    assert output.count('Polia pre dopyt Lucene') == 2


def test_filter_builder_accepts_each_field_number_directly():
    calls, _ = session('/filtre', '13', 'Finland', '8', 'metal', '', '/koniec')
    (query, bounds, cursor), = calls
    assert set(query.replace('(', '').replace(')', '').split(' AND ')) == {
        'country:"Finland"', 'genre:"metal"'}
    assert bounds == []
    assert cursor is None


def test_text_menu_and_filters_keep_two_text_modes_and_reject_removed_shortcuts():
    obsolete = ("21", "22", "23", "24", "25", "26")
    calls, picker = session("/pole", *obsolete, "2", "jazz piano")
    assert calls == [('"jazz" AND "piano"', [], None)]

    raw = 'genre:rock OR name:"Queen"'
    calls, filters = session("/filtre", *obsolete, "11", raw, "")
    assert calls == [(raw, [], None)]
    for output in (picker, filters):
        assert "Celý text" in output and "Vlastný dopyt Lucene" in output
        assert "Biografia zo SingerBio" not in output
        assert "Opis z Wikipédie" not in output
        assert "Zdroj a identifikátory" not in output


def test_paging_opens_the_chosen_profile_and_new_search_starts_at_rank_one():
    calls, output = session('1', 'Example', '/dalej', '/6', '/spat', '/1', 'Nobody', '/1')
    assert ('name:"Example"', [], 5) in calls
    assert calls[-1] == ('name:"Nobody"', [], None)
    # Source links appear in the detail view. Check exactly the profiles opened.
    assert output.count('https://example.org/profile/6') == 1
    assert output.count('https://example.org/profile/1') == 1
    assert 'https://example.org/profile/2' not in output


def test_malformed_year_and_lucene_syntax_allow_a_followup_search():
    calls, _ = session('/pole', '9', 'oops', '1992', '/pole', '10', '1980-1990',
                       '/pole', '11', 'name:(', 'artist_type:group')
    assert [bounds for _, bounds, _ in calls] == [
        [('birth_year', 1992, 1992)], [('formation_year', 1980, 1990)], [], [],
    ]
    assert [query for query, _, _ in calls[-2:]] == ['name:(', 'artist_type:group']


def test_combined_fields_are_applied_together_and_editing_restarts_paging():
    calls, output = session('/filtre', '12', 'skupina', '13', 'Finland', '10', '1990-1999', '',
                            '/dalej', '/6', '/filtre', '-2', '', '/1')
    assert len(calls) == 3
    (first, bounds, cursor), following_page, (edited, kept_bounds, edited_cursor) = calls
    assert cursor is None
    clauses = first.replace('"', '').replace('(', '').replace(')', '').split(' AND ')
    assert set(clauses) == {'artist_type:group', 'country:Finland'}
    assert bounds == [('formation_year', 1990, 1999)]
    assert following_page == (first, bounds, 5)
    assert edited.replace('"', '').strip('()') == 'artist_type:group'
    assert kept_bounds == bounds
    assert edited_cursor is None
    assert 'https://example.org/profile/6' in output
    assert 'https://example.org/profile/1' in output


def test_clearing_draft_and_cancelling_preserve_previous_search_and_saved_filters():
    calls, output = session('/filtre', '9', '1992', '', '/dalej',
                            '/filtre', '/vymaz', '', '/spat', '/6',
                            '/filtre', '', '/koniec', 'silence')
    assert len(calls) == 3
    assert all(bounds == [('birth_year', 1992, 1992)] for _, bounds, _ in calls)
    assert [cursor for _, _, cursor in calls] == [None, 5, None]
    assert 'https://example.org/profile/6' in output


def test_unsubmitted_filter_never_runs_on_exit_or_eof():
    assert session('/filtre', '3')[0] == []
    assert session('/filtre', '3', '/koniec', 'piano', '')[0] == []
