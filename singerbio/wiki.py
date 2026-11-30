"""Streaming REGEX extraction from the October 2026 MediaWiki XML export."""
import bz2
from html import unescape
import re
from urllib.parse import quote


WIKI_DETAIL_FIELDS = ("wiki_instruments", "wiki_father_name", "wiki_mother_name",
                      "wiki_partners", "wiki_birth_name")
WIKI_FIELDS = ("wiki_page_id", "wiki_title", "wiki_url", "wiki_genre", "wiki_occupation",
               "wiki_years_active", "wiki_description", *WIKI_DETAIL_FIELDS)

# The MediaWiki Content File Export writer uses unprefixed element names under
# the default XML namespace and escapes all markup inside titles and wikitext.
PAGE_OPEN = re.compile(rb"<page(?:\s+[^<>]*)?>")
PAGE_CLOSE = re.compile(rb"</page>")
EXPORT_CLOSE = re.compile(rb"</mediawiki>\s*\Z")
PAGE_HEADER = re.compile(
    rb"<page(?:\s+[^<>]*)?>\s*<title>(?P<title>[^<]+)</title>\s*"
    rb"<ns>(?P<ns>-?\d+)</ns>")
PAGE_ID = re.compile(rb"\s*<id>(\d+)</id>")
PAGE_RECORD = re.compile(rb"<(redirect|revision)(?=[\s/>])")
REVISION_OPEN = re.compile(rb"<revision\s*>")
# Tokenize only revision metadata before the direct <text> child. A secondary
# content slot can contain its own <text>, and contributor IDs are not page IDs.
METADATA_TAG = re.compile(
    rb"""<(?P<end>/)?(?P<name>[\w:.-]+)(?=[\s/>])"""
    rb"""(?:[^<>"'/]|"[^"]*"|'[^']*'|/(?!>))*(?P<empty>/)?>""")
TEXT_VALUE = re.compile(rb"([^<]*)</text\s*>")
XML_ENTITY = re.compile(r"&(#x[\da-fA-F]+|#\d+|amp|lt|gt|apos|quot);|&")
XML_NAMED = {"amp": "&", "lt": "<", "gt": ">", "apos": "'", "quot": '"'}


def xml_value(raw):
    """Decode UTF-8 and exactly one layer of MediaWiki XML character references."""
    value = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    if "&" not in value:
        return value

    def character(match):
        entity = match[1]
        if entity is None:
            raise ValueError("Invalid or unescaped XML entity")
        if entity in XML_NAMED:
            return XML_NAMED[entity]
        code = int(entity[2:], 16) if entity.startswith("#x") else int(entity[1:])
        if not (code in (9, 10, 13) or 32 <= code <= 0xD7FF or
                0xE000 <= code <= 0xFFFD or 0x10000 <= code <= 0x10FFFF):
            raise ValueError(f"Invalid XML character reference: {entity}")
        return chr(code)

    return XML_ENTITY.sub(character, value)


def page_header(block):
    match = PAGE_HEADER.match(block)
    if match is None:
        raise ValueError("Expected MediaWiki page header with title and namespace")
    return match


def main_title(block):
    """Read only the direct title and namespace before scanning the revision."""
    header = page_header(block)
    return xml_value(header["title"]) if header["ns"] == b"0" else None


def wiki_pages(path):
    """Frame serialized XML by page. Literal '<' in wikitext is XML-escaped."""
    # BZ2File requests small compressed blocks. Buffer the shared filesystem
    # underneath it so Windows/Docker mounts need fewer round trips per shard.
    with open(path, "rb", buffering=4 * 1024 * 1024) as raw, bz2.BZ2File(raw) as stream:
        tail = b""
        while chunk := stream.read(512 * 1024):
            # A closing tag may straddle two reads. Completed prefixes of long
            # pages have already been searched, so examine only the overlap.
            search_from = max(0, len(tail) - len(b"</page>") + 1)
            buffer = tail + chunk
            pos = 0
            for end in PAGE_CLOSE.finditer(buffer, search_from):
                start = PAGE_OPEN.search(buffer, pos, end.start())
                if start is None:
                    raise ValueError(f"Unexpected page boundary in {path}")
                yield buffer[start.start():end.end()]
                pos = end.end()
            tail = buffer[pos:]
        if PAGE_OPEN.search(tail) or not EXPORT_CLOSE.search(tail):
            raise ValueError(f"Incomplete XML export: {path}")


def clean_value(value):
    value = re.sub(r"<!--.*?-->|<ref\b[^>]*?/\s*>|<ref\b[^>]*>.*?</ref\s*>", "", value, flags=re.I | re.S)
    value = re.sub(r"\[\[(?:[^\[\]|]+\|)?([^\[\]]+)\]\]", r"\1", value)
    # Flatten common MediaWiki list templates and drop unknown presentation templates.
    def template(match):
        name, *args = (part.strip() for part in match[1].split("|"))
        args = [arg for arg in args if "=" not in arg]
        if name.casefold() in {"hlist", "flatlist", "plainlist", "ubl", "unbulleted list", "nowrap", "small"}:
            return "; ".join(args)
        if name.casefold() in {"start date", "start date and age"} and args:
            return args[0]
        return ""

    while re.search(r"\{\{[^{}]*\}\}", value):
        value = re.sub(r"\{\{([^{}]*)\}\}", template, value)
    value = re.sub(r"<br\s*/?>|(?:^|\n)\s*\*+", "; ", value, flags=re.I)
    value = re.sub(r"<[^>]*>|'{2,5}", "", value)
    return " ".join(unescape(value).split()).strip(" ;") or None


BOX = re.compile(r"\{\{\s*infobox[ _]+(?:musical[ _]+artist|person|band|singer|musician)\s*(?=[|\n}])", re.I)
ANY_BOX = re.compile(r"\{\{\s*infobox[ _]+[^{}|\n]+", re.I)
MUSIC_MODULE = re.compile(r"\{\{\s*infobox[ _]+(?:musical[ _]+artist|singer|musician)\s*(?=[|\n}])", re.I)
PERSON_MODULE = re.compile(r"\{\{\s*infobox[ _]+person\s*(?=[|\n}])", re.I)
TOKEN = re.compile(r"\{\{|\}\}|\[\[|\]\]|\|")


def box_parameters(text, offset):
    """Iterate direct parameters, preserving nested templates and piped links in values."""
    depth, links, start = 1, 0, None
    for token in TOKEN.finditer(text, offset):
        tag = token[0]
        if depth == 1 and (tag == "}}" or (tag == "|" and not links)):
            if start is not None:
                key, sep, value = text[start:token.start()].partition("=")
                if sep:
                    yield key.strip().lower().replace(" ", "_"), value
            if tag == "}}":
                break
            start = token.end()
        elif tag == "{{":
            depth += 1
        elif tag == "}}":
            depth -= 1
        elif tag == "[[":
            links += 1
        elif tag == "]]" and links:
            links -= 1


def infobox_fields(text):
    # Editorial notes can follow an infobox name or contain apparent delimiters.
    text = re.sub(r"<!--.*?-->|<nowiki\b[^>]*>.*?</nowiki\s*>", "", text, flags=re.I | re.S)
    fields = {}
    for box in BOX.finditer(text):
        for key, value in box_parameters(text, box.end()):
            key = {"genres": "genre", "occupations": "occupation"}.get(key, key)
            if key in {"genre", "occupation", "years_active"} and key not in fields:
                if cleaned := clean_value(value):
                    fields[key] = cleaned
    return fields


PLACEHOLDER = re.compile(r"(?:unknown|none|n/?a|not known|unnamed|undisclosed|unidentified|[—–?\-]+)"
                         r"(?:\s*\([^()]*\))?", re.I)


def detail_template(match):
    name, *args = (part.strip() for part in match[1].split("|"))
    name = name.lower().replace("_", " ")
    positional = []
    for arg in args:
        key, sep, value = arg.partition("=")
        if not sep:
            positional.append(arg)
        elif key.strip().isdigit() and 1 <= int(key) <= 20:
            index = int(key)
            positional.extend([""] * max(0, index - len(positional)))
            positional[index - 1] = value.strip()
    if name in {"ill", "interlanguage link", "interlanguage link multi", "nihongo"} and positional:
        return next((arg[3:].strip() for arg in args if arg.startswith("lt=")), positional[0])
    if name in {"lang", "langx", "abbr"} and len(positional) >= 2:
        return positional[1]
    if name in {"marriage", "married", "m."} and positional:
        person, start, end = (positional + ["", ""])[:3]
        person = re.sub(r"<br\s*/?>", " ", person, flags=re.I).strip()
        period = f"{start}–{end}" if start and end else start or (f"until {end}" if end else "")
        return f"; {person} ({period}); " if person and period else f"; {person}; "
    if name in {"start date", "end date", "date", "start date and age", "end date and age"}:
        date = positional[:3]
        if date and re.fullmatch(r"\d{4}", date[0]):
            return "-".join([date[0], *(part.zfill(2) for part in date[1:] if part.isdigit())])
        return " ".join(date)
    if name in {"hlist", "horizontal list", "flatlist", "flat list", "plainlist", "plain list", "cslist",
                "ubl", "ublist", "unbulleted list", "unbulletedlist", "bulleted list", "blist"}:
        return "; ".join(positional)
    if name in {"nowrap", "nobr", "small", "smaller", "nobold", "longitem", "no wrap"}:
        return " ".join(positional)
    if name in {"nee", "née"}:
        return " ".join(positional)
    if name in {"snd", "spaced ndash", "ndash", "en dash"}:
        return "–"
    return ""


def detail_text(raw):
    # Work from the inside out so lists of marriage templates retain names and dates.
    raw = re.sub(r"\[\[(?:[^\[\]|]+\|)?([^\[\]]+)\]\]", r"\1", raw)
    while "{{" in raw:
        raw, count = re.subn(r"\{\{([^{}]*)\}\}", detail_template, raw)
        if not count:
            break
    return clean_value(raw) or ""


def subject_parameters(intro, offset, title):
    primary = dict(box_parameters(intro, offset))
    for key, raw in primary.items():
        if not re.fullmatch(r"(?:module|embed(?:ded)?)(?:_?\d+)?", key):
            continue
        raw = raw.lstrip()
        music = MUSIC_MODULE.match(raw)
        box = music or PERSON_MODULE.match(raw)
        if not box:
            continue
        module = dict(box_parameters(raw, box.end()))
        if module.get("name", "").strip():
            child_name = detail_text(module["name"]).casefold()
            if not child_name or child_name not in {detail_text(primary.get("name", "")).casefold(), title.casefold()}:
                continue
        if music:
            yield from ((key, value) for key, value in module.items() if key in {"instrument", "instruments"})
        elif any(module.get(flag, "").strip().casefold() in {"yes", "y", "true", "1"} for flag in ("child", "embed")):
            # A biographical child module explicitly extends the same subject.
            yield from module.items()
    # Explicit values of the primary subject take precedence over module values.
    yield from primary.items()


def artist_details(intro, title=""):
    # Only follow direct infobox modules. Related people can have other boxes in the article.
    intro = re.sub(r"<!--.*?-->|<nowiki\b[^>]*>.*?</nowiki\s*>|"
                   r"<ref\b[^>]*?/\s*>|<ref\b[^>]*>.*?</ref\s*>", "", intro, flags=re.I | re.S)
    box = ANY_BOX.search(intro)
    if not box:
        return {}
    fields = {}
    partners = []
    for key, raw in subject_parameters(intro, box.end(), title):
        if key in {"birth_name", "birthname", "father", "mother", "instrument", "instruments"}:
            canonical = {"birthname": "birth_name", "instrument": "instruments"}.get(key, key)
            if value := detail_text(raw):
                if not PLACEHOLDER.fullmatch(value):
                    fields[canonical] = value
        elif key in {"parents", "parent"}:
            value = detail_text(raw)
            # The role must be explicit. Two unnamed roles cannot be assigned from list order.
            value = re.sub(r"(\((?:father|mother)\))", r"\1;", value, flags=re.I)
            for entry in value.split(";"):
                entry = re.sub(r"^\s*(?:,|and\b|&)\s*", "", entry, flags=re.I).strip()
                labelled = re.fullmatch(r"(.+?)\s*\((father|mother)\)", entry, re.I)
                prefix = re.fullmatch(r"(father|mother)\s*:\s*(.+)", entry, re.I)
                if labelled or prefix:
                    person, role = labelled.groups() if labelled else (prefix[2], prefix[1])
                    person = re.sub(r"\s*\((?:born\s+\d{4}|\d{4}\s*[-–]\s*\d{4})\)$", "", person, flags=re.I)
                    if not PLACEHOLDER.fullmatch(person.strip()):
                        fields.setdefault(role.lower(), person.strip())
        elif key in {"spouse", "spouses", "partner", "partners", "domestic_partner"}:
            role = "spouse" if key.startswith("spouse") else "partner"
            value = re.sub(r";\s*(?=\()", " ", detail_text(raw))
            for person in re.split(r";(?![^()]*\))", value):
                person = person.strip()
                if person and not person.startswith("(") and not PLACEHOLDER.fullmatch(person):
                    partners.append(f"{role}: {person}")
    if partners:
        fields["partners"] = "; ".join(dict.fromkeys(partners))
    if fields.get("instruments"):
        items = re.split(r"[,;](?![^()]*\))", fields["instruments"])
        fields["instruments"] = "; ".join(dict.fromkeys(item.strip() for item in items if item.strip()))
    return fields


def _revision_bytes(block):
    """Read the main text slot, leaving its XML escaping intact."""
    revision = REVISION_OPEN.search(block)
    if not revision:
        return b""
    parents = []
    for tag in METADATA_TAG.finditer(block, revision.end()):
        name = tag["name"]
        if tag["end"]:
            if not parents and name == b"revision":
                return b""
            if not parents or parents.pop() != name:
                raise ValueError("Mismatched tag in MediaWiki revision metadata")
        elif not parents and name == b"text":
            if tag["empty"]:
                return b""
            value = TEXT_VALUE.match(block, tag.end())
            if value is None:
                raise ValueError("Expected XML-escaped text inside MediaWiki revision")
            return value[1]
        elif not tag["empty"]:
            parents.append(name)
    raise ValueError("Incomplete MediaWiki revision")


def wiki_revision_text(block):
    """Return the first revision's main wikitext in a current-content export."""
    return xml_value(_revision_bytes(block))


def extract_page(block, *, artists_only=False):
    from .identity import wiki_evidence

    header = page_header(block)
    if header["ns"] != b"0":
        return None
    page_id = PAGE_ID.match(block, header.end())
    if page_id is None:
        raise ValueError("Missing page ID before MediaWiki revision")
    record = PAGE_RECORD.search(block, page_id.end())
    if record is None or record[1] == b"redirect":
        return None
    raw = _revision_bytes(block)
    if not raw:
        return None
    title = xml_value(header["title"])
    # Classify the subject using only the lead. Most entries, including many
    # long articles, can be rejected without decoding their references or body.
    heading = raw.find(b"\n==")
    intro = xml_value(raw if heading < 0 else raw[:heading])
    description = re.search(r"\{\{\s*short description\s*\|\s*([^|{}]+)", intro, re.I)
    short = clean_value(description[1]) if description else None
    if short and short.casefold() in {"none", "wikidata", "auto"}:
        short = None
    evidence = wiki_evidence(title, intro, short, {}, require_artist_subject=artists_only)
    if artists_only and not evidence["wiki_artist_type"]:
        return None
    text = intro if heading < 0 else xml_value(raw)
    if re.search(r"\{\{\s*(?:disambiguation|disambig|dab)\s*[|}]", text, re.I):
        return None
    values = infobox_fields(text)
    details = artist_details(intro, title)
    url = "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"), safe="()/_-")
    return dict(wiki_page_id=int(page_id[1]), wiki_title=title, wiki_url=url,
                wiki_genre=values.get("genre"), wiki_occupation=values.get("occupation"),
                wiki_years_active=values.get("years_active"), wiki_description=short,
                wiki_instruments=details.get("instruments"), wiki_father_name=details.get("father"),
                wiki_mother_name=details.get("mother"), wiki_partners=details.get("partners"),
                wiki_birth_name=details.get("birth_name"),
                **evidence)
