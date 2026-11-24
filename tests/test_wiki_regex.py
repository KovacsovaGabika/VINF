"""MediaWiki current-content XML read through the same regexes as the Spark job."""
import bz2
from pathlib import Path
import tempfile
import unittest

from singerbio.wiki import extract_page, main_title, wiki_pages, wiki_revision_text


def article(title, revision, page_id=b"<id>17</id>", before_revision=b""):
    return (b'<page xmlns="http://www.mediawiki.org/xml/export-0.11/"><title>' + title +
            b"</title><ns>0</ns>" + page_id + before_revision + b"<revision>" +
            revision + b"</revision></page>")


class MediaWikiRegexTests(unittest.TestCase):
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
