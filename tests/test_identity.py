"""Regression cases for independent title, musical identity and year matching."""
import unittest

from singerbio.identity import name_key, resolve, wiki_evidence, wiki_title_keys


def page(page_id, title, text, description=""):
    return {"wiki_title": title, "wiki_page_id": page_id,
            **wiki_evidence(title, text, description, {})}


class IndependentIdentityTests(unittest.TestCase):
    def test_homonymous_works_and_people(self):
        artist = {"name": "Echo", "artist_type": "person", "birth_year": "1983"}
        album = page(1, "Echo", "{{Infobox album|artist=Echo}}", "Studio album by a British singer")
        singer = page(2, "Echo (singer)", "{{Infobox musical artist\n| birth_date = {{birth date|1983|2|1}}\n}}")
        rapper = page(3, "Echo (rapper)", "{{Infobox musical artist\n| birth_date = 27 May 1984\n}}")
        band = page(4, "Echo (band)", "", "British rock band")
        self.assertEqual(resolve(artist, [album, rapper, band, singer]), (singer, "matched_name_type_year"))
        self.assertEqual(resolve(artist, [album, rapper, band]), (None, "conflict_or_insufficient"))
        self.assertEqual(resolve(dict(artist, birth_year=""), [singer, rapper]), (None, "ambiguous"))

    def test_name_based_candidates_ignore_external_identifiers(self):
        artist = {"name": "O’Neill", "artist_type": "person", "birth_year": "1978",
                  "biography": "Another performer", "citation_title": "Unrelated",
                  "wiki_url": "https://en.wikipedia.org/wiki/Unrelated", "wiki_page_id": 41}
        person = page(12, "O'Neill (rapper)", "", "Irish rapper (born 1978)")
        unrelated = page(41, "Unrelated", "", "Irish rapper (born 1978)")
        self.assertEqual(resolve(artist, [unrelated, person]), (person, "matched_name_type_year"))
        self.assertEqual(resolve(artist, [unrelated]), (None, "no_candidate"))
        self.assertNotEqual(name_key("Céline"), name_key("Celine"))
        self.assertEqual(wiki_title_keys("A (B)"), ("a (b)", "a"))

    def test_distinguish_formation_from_period_of_activity(self):
        band = page(31, "North (band)", "{{Infobox musical artist\n| years_active = 1990–present\n}}\n"
                    "'''North''' is an English [[rock band]] formed in Bristol in 1986.", "English rock band")
        artist = {"name": "North", "artist_type": "group", "formation_year": "1986"}
        self.assertEqual(resolve(artist, [band]), (band, "matched_name_type_year"))
        self.assertEqual(resolve(dict(artist, formation_year="1990"), [band]), (None, "conflict_or_insufficient"))
        first_year = page(33, "North (band)", "'''North''' is a rock band formed in 1986 and first recorded in 1990.")
        self.assertEqual(first_year["wiki_identity_year"], 1986)
        no_formation = page(32, "North (band)", "{{Infobox musical artist\n| years_active = 1990–present\n}}")
        self.assertEqual(resolve(artist, [no_formation]), (no_formation, "matched_name_type"))

    def test_dont_assign_music_or_birth_year_from_a_relative_or_later_section(self):
        governor = page(24, "Gray", "'''Gray''' is an American governor and daughter of a famous singer.\n"
                        "== Family ==\n{{Infobox musical artist\n| occupation = Singer\n| birth_date = 1983\n}}",
                        "American governor")
        event = page(25, "Gray", "'''Gray''' was a music festival for rock bands.", "Music festival")
        person = page(26, "Gray", "'''Gray''' is a singer whose sister (born 1983) is also a singer.", "Singer")
        self.assertIsNone(governor['wiki_artist_type'])
        self.assertIsNone(event['wiki_artist_type'])
        self.assertIsNone(person['wiki_identity_year'])
        nested = page(27, "Gray", "{{Infobox person\n| module = {{Infobox person\n| birth_date = 1983\n}}\n"
                      "| occupation = Singer\n}}", "Singer")
        self.assertIsNone(nested['wiki_identity_year'])

    def test_no_type_confirmation_or_tied_birth_year(self):
        artist = {"name": "Name", "artist_type": "person", "birth_year": "1983"}
        neutral = page(1, "Name", "", "Spanish politician")
        self.assertEqual(resolve(artist, [neutral]), (None, "conflict_or_insufficient"))
        cand = [page(i, title, "", "Canadian singer (born 1983)")
                for i, title in enumerate(["Name", "Name (musician)"], 1)]
        self.assertEqual(resolve(artist, cand), (None, "ambiguous"))
