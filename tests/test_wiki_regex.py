"""MediaWiki current-content XML read through the same regexes as the Spark job."""
import bz2
from pathlib import Path
import tempfile
import unittest
from xml.sax.saxutils import escape

from singerbio.wiki import extract_page, main_title, wiki_pages, wiki_revision_text


def article(title, revision, page_id=b"<id>17</id>", before_revision=b""):
    return (b'<page xmlns="http://www.mediawiki.org/xml/export-0.11/"><title>' + title +
            b"</title><ns>0</ns>" + page_id + before_revision + b"<revision>" +
            revision + b"</revision></page>")


class MediaWikiRegexTests(unittest.TestCase):
    def test_musical_career_and_family_in_the_subject_infobox(self):
        markup = """{{Short description|American singer (born 1992)}}
{{Infobox person
| birth_name = Destiny Hope Cyrus<!--note-->
| parents = {{ubl|[[Tish Cyrus]] {{small|(mother)}}|[[Billy Ray Cyrus]] (father)}}
| spouse = {{plainlist|
* {{marriage|[[Liam Hemsworth]]|2018|2020|end=divorce}}
* {{Marriage|1=[[Maxx Morando]]|2=2026}}
}}
| partner = [[Example Partner|Alex Example]] <small>(2010; separated 2012)</small>
| module = {{Infobox musical artist|embed=yes
| instruments = {{hlist|Vocals|[[acoustic guitar|guitar]]|piano}}<ref>{{cite web|title=A}}</ref>
}}
}}
==Other musicians==
{{Infobox person|birth_name=Somebody Else|father=Unrelated}}"""
        row = extract_page(article(b"Miley Cyrus", b"<text>" + escape(markup).encode() + b"</text>"),
                           artists_only=True)
        self.assertEqual(row["wiki_instruments"], "Vocals; guitar; piano")
        self.assertEqual(row["wiki_birth_name"], "Destiny Hope Cyrus")
        self.assertEqual(row["wiki_father_name"], "Billy Ray Cyrus")
        self.assertEqual(row["wiki_mother_name"], "Tish Cyrus")
        self.assertEqual(row["wiki_partners"], "spouse: Liam Hemsworth (2018–2020); "
                         "spouse: Maxx Morando (2026); partner: Alex Example (2010; separated 2012)")
        self.assertEqual((row["wiki_artist_type"], row["wiki_identity_year"]), ("person", 1992))

    def test_unlabelled_parents_and_other_people_are_not_attributed(self):
        markup = """{{Infobox musical artist
| parents = {{ubl|[[First Person]]|[[Second Person]]}}
| module = {{Infobox person|birth_name=Other Name|partner=X|instrument=harp}}
| module2 = {{Infobox person|child=yes|name=Another Subject|father=Another Father}}
}}
== Family ==
{{Infobox person|father=Other Father|mother=Other Mother|instrument=violin}}"""
        row = extract_page(article(b"Artist", b"<text>" + escape(markup).encode() + b"</text>"))
        for key in ("wiki_father_name", "wiki_mother_name", "wiki_birth_name", "wiki_partners", "wiki_instruments"):
            self.assertIsNone(row[key])

    def test_same_subject_child_person_extends_musical_infobox(self):
        markup = """{{Infobox musical artist
| instrument = Guitar
| module = {{Infobox person|child=yes
| children = 4
| father = [[Woody Guthrie]]
| mother = [[Marjorie Guthrie|Marjorie Mazia]]
}}
}}"""
        row = extract_page(article(b"Arlo Guthrie", b"<text>" + escape(markup).encode() + b"</text>"))
        self.assertEqual(row["wiki_father_name"], "Woody Guthrie")
        self.assertEqual(row["wiki_mother_name"], "Marjorie Mazia")
        self.assertEqual(row["wiki_instruments"], "Guitar")

    def test_direct_parent_fields_and_nested_marriage_dates(self):
        markup = """{{Infobox musician
|father = [[Tim Smith (musician)|Tim Smith]]
|mother = [[Ann Smith]]
|instrument = Guitar, drums<br />piano
|spouses = {{marriage|First|{{start date|1981|2|3}}|{{end date|1991|1|17}}}}{{marriage|Second|2000}}
}}"""
        row = extract_page(article(b"Artist", b"<text>" + escape(markup).encode() + b"</text>"))
        self.assertEqual(row["wiki_father_name"], "Tim Smith")
        self.assertEqual(row["wiki_mother_name"], "Ann Smith")
        self.assertEqual(row["wiki_instruments"], "Guitar; drums; piano")
        self.assertEqual(row["wiki_partners"], "spouse: First (1981-02-03–1991-01-17); spouse: Second (2000)")

    def test_real_dump_relationship_formats_and_anonymous_partners(self):
        markup = """{{Infobox person
| spouse = {{ubl|{{marriage|{{ill|Helene Nahowski|de|Helene Berg}}<br />|1911}}
                |{{marriage|Unknown|2020}}}}
| partner = Maxx Morando ({{abbr|eng.|engaged}} 2025)
| parents = Father: [[Dallin H. Oaks]] <small>(born 1932)</small><br />Mother: June Dixon (1933–1998)
| birth_name = {{lang|fr|Marie Duval}}
}}"""
        row = extract_page(article(b"Artist", b"<text>" + escape(markup).encode() + b"</text>"))
        self.assertEqual(row["wiki_father_name"], "Dallin H. Oaks")
        self.assertEqual(row["wiki_mother_name"], "June Dixon")
        self.assertEqual(row["wiki_birth_name"], "Marie Duval")
        self.assertEqual(row["wiki_partners"], "spouse: Helene Nahowski (1911); partner: Maxx Morando (engaged 2025)")
        markup = """{{Infobox person|parents=Gloria Rodríguez (mother)
                    Tomás Quintana (father)|spouse=Marie Claude<br><small>(m. January – July 1970)</small>}}"""
        row = extract_page(article(b"Artist", b"<text>" + escape(markup).encode() + b"</text>"))
        self.assertEqual(row["wiki_mother_name"], "Gloria Rodríguez")
        self.assertEqual(row["wiki_father_name"], "Tomás Quintana")
        self.assertEqual(row["wiki_partners"], "spouse: Marie Claude (m. January – July 1970)")

    def test_title_id_entities_and_direct_revision_text(self):
        title = b"Rock &amp;amp; Roll &#x266B;"
        raw = article(title, b"<id>921</id><contributor><id>207</id></contributor>"
                      b"<content><text>Wrong secondary slot</text></content>"
                      b'<text bytes="130" xml:space="preserve">'
                      b"{{Short description|British rock band}}\r\n"
                      b"&lt;/page&gt; &amp;lt; &#13;"
                      b"</text>")
        self.assertEqual(main_title(raw), "Rock &amp; Roll \u266b")
        self.assertEqual(wiki_revision_text(raw),
                         "{{Short description|British rock band}}\n</page> &lt; \r")
        row = extract_page(raw)
        self.assertEqual(row["wiki_page_id"], 17)
        self.assertEqual(row["wiki_title"], main_title(raw))
        self.assertEqual(row["wiki_description"], "British rock band")

    def test_redirect_secondary_content_and_suppressed_text(self):
        self.assertIsNone(extract_page(article(b"Alias", b"<text>words</text>",
                                               before_revision=b'<redirect title="Artist" />')))
        self.assertIsNone(extract_page(article(b"Other", b"<content><text>secondary</text></content>")))
        self.assertIsNone(extract_page(article(b"Hidden", b'<text deleted="deleted" />')))
        self.assertIsNone(extract_page(article(b"Empty", b'<text xml:space="preserve"></text>')))

    def test_invalid_values_do_not_borrow_an_id_or_silently_corrupt_text(self):
        with self.assertRaisesRegex(ValueError, "page ID"):
            extract_page(article(b"No page ID", b"<id>99</id><text>x</text>", page_id=b""))
        with self.assertRaisesRegex(ValueError, "entity"):
            main_title(article(b"A &unresolved;", b""))
        with self.assertRaisesRegex(ValueError, "character reference"):
            wiki_revision_text(article(b"X", b"<text>&#xD800;</text>"))
        with self.assertRaisesRegex(ValueError, "Mismatched tag"):
            wiki_revision_text(article(b"X", b"<contributor><id>99</contributor>"))

    def test_frame_closing_page_tag_across_read_boundary(self):
        root = b"<mediawiki>"
        prefix = article(b"First", b"<text>INSERT</text>")
        # Put the first three bytes of the closing page tag in the first read.
        marker = len(root) + len(prefix) - len(b"INSERT") - len(b"</page>")
        raw = prefix.replace(b"INSERT", b"x" * (512 * 1024 - 3 - marker))
        other = article(b"B", b"<text>escaped &lt;/page&gt; in wikitext</text>")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "export.xml.bz2"
            path.write_bytes(bz2.compress(root + raw + other + b"</mediawiki>"))
            self.assertEqual(list(wiki_pages(path)), [raw, other])
