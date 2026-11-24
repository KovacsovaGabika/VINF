"""REGEX tokens for the HTML tags, attributes and text used by the SingerBio crawler."""
from dataclasses import dataclass
from html import unescape
import re


MARKUP = re.compile(
    r"<(?:(?P<skip>!--|!\[CDATA\[|[!?])|(?P<end>/)?(?P<name>[a-z][\w:.-]*)(?=[\s/>]))", re.I)
# A '>' inside a quoted attribute is part of its value. The alternatives have
# disjoint first characters so a long or truncated tag can be scanned linearly.
TAG_BODY = re.compile(r"""(?:[^'">]|"[^"]*"|'[^']*')*>""")
ATTRIBUTE = re.compile(
    r"""(?P<name>[^\s/=<>]+)(?:\s*=\s*(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<bare>[^\s>]*)))?""")
COMMENT_END = re.compile(r"--!?\s*>")
CDATA_END = re.compile(r"\]\]>")
TEXT_END = {name: re.compile(r"</" + name + r"\s*>", re.I) for name in ("script", "style", "title", "textarea")}


@dataclass(slots=True)
class Tag:
    name: str
    attrs: dict[str, str | None]
    closing: bool = False
    self_closing: bool = False


def html_tokens(source):
    """Yield text and Tag objects in document order without executing or fetching anything."""
    pos = 0
    while mark := MARKUP.search(source, pos):
        if mark.start() > pos:
            yield unescape(source[pos:mark.start()])
        skip = mark["skip"]
        if skip == "!--":
            end = COMMENT_END.search(source, mark.end())
        elif skip and skip.upper() == "![CDATA[":
            end = CDATA_END.search(source, mark.end())
        else:
            end = TAG_BODY.match(source, mark.end())
        if end is None:
            return  # A truncated tag/comment cannot supply an anchor or metadata.
        pos = end.end()
        if skip:
            continue
        name = mark["name"].lower()
        if mark["end"]:
            yield Tag(name, {}, closing=True)
            continue
        body = source[mark.end():pos-1]
        attrs = {}
        last_end = 0
        for attr in ATTRIBUTE.finditer(body):
            key, double, single, bare = attr.groups()
            value = next((v for v in (double, single, bare) if v is not None), None)
            attrs[key.lower()] = unescape(value) if value is not None else None
            last_end = attr.end()
        # In an unquoted href=x/, the slash belongs to the value.
        empty = body.endswith("/") and last_end < len(body)
        yield Tag(name, attrs, self_closing=empty)
        if name in TEXT_END and not empty:
            end_tag = TEXT_END[name].search(source, pos)
            raw = source[pos:end_tag.start() if end_tag else len(source)]
            yield unescape(raw) if name in {"title", "textarea"} else raw
            if end_tag is None:
                return
            yield Tag(name, {}, closing=True)
            pos = end_tag.end()
    if pos < len(source):
        yield unescape(source[pos:])
