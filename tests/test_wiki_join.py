"""Regression tests for the independent name scan, evidence join and archive handling."""
import bz2
import hashlib
import tempfile
import unittest
from pathlib import Path

from singerbio.extract import ARTIST_FIELDS
from singerbio.identity import resolve
from singerbio.spark_join import read_profile
from singerbio.wiki import extract_page, main_title, wiki_pages
from singerbio.wiki_candidates import cache_shard, cached_artists


def page(title, page_id, text, *, ns=0, redirect=False):
    marker = '<redirect title="Other" />' if redirect else ''
    return (f'<page><title>{title}</title><ns>{ns}</ns><id>{page_id}</id>{marker}'
            f'<revision><id>777</id><text>{text}</text></revision></page>').encode()


class WikiJoinTests(unittest.TestCase):
    def test_changing_removing_or_adding_source_link_cannot_steer_decision(self):
        musician = extract_page(page("Example (rapper)", 42, "{{Short description|Polish rapper}}"))
        song = extract_page(page("Example (song)", 43, "{{Short description|Song by a Polish rapper}}"))
        header = "<main><header><h1>Example</h1><p>Person · male · Poland · born 1978</p></header>"
        panel = "<section id='panel-biography'><section class='prose-bio'>"
        bio = "<p>Example is a musician.</p></section></section></main>"
        with tempfile.TemporaryDirectory() as directory:
            outcomes = []
            for target in ("Example_%28rapper%29", "Example_%28song%29", "Unrelated", None):
                link = (f'<span>source: <a href="https://en.wikipedia.org/wiki/{target}">'
                        'wikipedia-en</a></span>') if target else ""
                raw = (header + panel + link + bio).encode()
                path = Path(directory) / "profile.html"
                path.write_bytes(raw)
                values = read_profile(("example", path, "utf-8", hashlib.sha256(raw).hexdigest()))
                profile = dict(zip((*ARTIST_FIELDS, "name_key"), values))
                selected, reason = resolve(profile, [song, musician])
                outcomes.append((profile["name_key"], selected["wiki_page_id"], reason))
        self.assertEqual(len(set(outcomes)), 1)
        self.assertEqual(outcomes[0][:2], ("example", 42))

    def test_inventory_preserves_independently_recognized_artists_and_rejects_other_subjects(self):
        box = """{{Short description|British rock band}}
{{Infobox musical artist
| genres = {{hlist|[[Rock music|rock]]|[[jazz]]}}
| years_active = 1992–present
}}"""
        article = page("ABC (band)", 42, box)
        redirect = page("ABC", 43, "", redirect=True)
        disambig = page("ABC (disambiguation)", 44, "{{disambiguation}}")
        talk = page("ABC", 45, "", ns=1)
        stranger = page("Completely Different", 46, "{{Short description|Polish singer (born 1980)}}")
        song = page("ABC (song)", 47, "{{Short description|Song by a Polish singer}}")
        place = page("District", 48, "{{Short description|Town in Poland}}\n== Culture ==\n'''A''' is a singer.")
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)
            dump = p / "test.xml.bz2"
            dump.write_bytes(bz2.compress(b"<mediawiki>" + redirect + article + disambig + talk +
                                          stranger + song + place + b"</mediawiki>"))
            sig = dict(archive=dump.name)
            task = (str(dump), str(p / "cache"), sig)
            result = cache_shard(task, None)
            self.assertEqual((result["scanned"], result["artist_pages"]), (7, 2))
            band, person = cached_artists(task[1])
            self.assertEqual(band["wiki_page_id"], 42)
            self.assertEqual(band["wiki_genre"], "rock; jazz")
            self.assertEqual(band["wiki_years_active"], "1992–present")
            self.assertEqual(person["wiki_page_id"], 46)
            self.assertEqual(person["wiki_identity_year"], 1980)
            self.assertIsNone(person["wiki_genre"])
            self.assertEqual(cache_shard(task, None), result)
            with self.assertRaisesRegex(ValueError, "does not match"):
                cache_shard((str(dump), task[1], {"archive": "different.xml.bz2"}), None)
            self.assertIsNone(main_title(talk))
            dump.write_bytes(bz2.compress(b"<mediawiki>" + article + b"<page>"))
            with self.assertRaisesRegex(ValueError, "Incomplete XML"):
                list(wiki_pages(dump))

    def test_inventory_classifies_the_subject_without_a_singerbio_name(self):
        # These contain musical terms but describe a technique and a concept.
        technique = page("Beatmatching", 11, "{{Short description|DJing technique}}\n"
                         "'''Beatmatching''' is a DJ technique of shifting the tempo.")
        concept = page("A cappella", 12, "{{Short description|Group or solo singing without instrumental sound}}")
        singer = page("Unknown Artist", 13, "'''Unknown Artist''' is a jazz singer from Toronto.")
        for other in (technique, concept):
            self.assertIsNone(extract_page(other, artists_only=True))
        self.assertEqual(extract_page(singer, artists_only=True)["wiki_artist_type"], "person")
