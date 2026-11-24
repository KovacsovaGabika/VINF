"""Navigation and metadata must use actual tags inside their allowed HTML regions."""
from singerbio.crawler import decode_page
from singerbio.links import ORIGIN, discover_links


def test_only_real_anchors_in_the_header_are_discovered():
    page = """
    <!DOCTYPE html><HTML LANG=en><main><header><h1>Artist</h1>
    <!-- <a href="/genres/comment"> -->
    <script>var template = '<a href="/genres/script">';</SCRIPT >
    <style>/* <a href="/genres/style"> */</style>
    <textarea><a href="/genres/textarea">not a link</a></textarea>
    <span title="> and <a href='/genres/attribute'>">visible</span>
    <A data-label='1 > 0' HREF='/genres/r&#111;ck'>Rock</A>
    <a href='/genres/rock#section'>duplicate</a>
    <a href='/genres/rock?x=1&amp;y=2'>query</a>
    <a href='https://other.test/genres/jazz'>outside</a>
    <a href=/genres/pop>Pop</a>
    </header><a href="/genres/outside-header">out of scope</a></main></HTML>
    """
    assert discover_links(page, ORIGIN + "/artist/example") == [
        {"url": ORIGIN + "/genres/rock", "section": "profile_genres"},
        {"url": ORIGIN + "/genres/pop", "section": "profile_genres"},
    ]


def test_declared_charset_and_canonical_are_read_once_from_real_attributes():
    source = """<html><head>
        <meta http-equiv="Content-Type" content="text/html; charset=windows-1250">
        <LINK data-test='a > b' REL='alternate CANONICAL' HREF='/artist/ž&#97;ba'>
        <!-- <meta charset="ascii"><link rel=canonical href=/artist/comment> -->
        <script>let s = '<meta charset="utf-16"><link rel=canonical href=/artist/script>'</script>
        </head><body>Žaba</body></html>"""
    raw = source.encode("cp1250")
    assert decode_page(raw) == (source, "windows-1250", "/artist/žaba")


def test_truncated_prefix_and_boolean_attributes_do_not_create_metadata():
    raw = b"""<meta http-equiv><link rel><link rel=canonical href='/artist/real'>
        <meta charset='unknown-encoding'><span title="broken <link rel=canonical href=/artist/fake>"""
    assert decode_page(raw) == (raw.decode(), "utf-8", "/artist/real")


def test_a_twice_escaped_reference_is_decoded_once():
    raw = b'<link rel="canonical" href="/artist/a&amp;#98;">'
    assert decode_page(raw)[2] == "/artist/a&#98;"
