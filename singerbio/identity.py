"""Match independently observed SingerBio names/types/years to Wikipedia articles."""
import re

from .name_keys import name_key, wiki_title_keys
from .wiki import TOKEN, clean_value


PERSON = re.compile(
    r"\b(?:singers?|songwriters?|rappers?|musicians?|composers?|conductors?|vocalists?|"
    r"guitarists?|pianists?|violinists?|organists?|keyboardists?|bassists?|drummers?|"
    r"saxophonists?|trumpeters?|cellists?|percussionists?|instrumentalists?|djs?|disc jockeys?|"
    r"bandleaders?|sopranos?|tenors?|baritones?|record(?:ing)? producers?|music producers?)\b", re.I)
GROUP = re.compile(r"\b(?:bands?|duos?|trios?|quartets?|ensembles?|groups?|collectives?|orchestras?|choirs?)\b", re.I)
MUSIC = re.compile(r"\b(?:rock|metal|pop|punk|folk|rap|hip[ -]hop|music(?:al)?|jazz|soul|reggae|"
                   r"vocal|electronic|dance|instrumental|classical|blues|country|symphon(?:y|ic)|"
                   r"k[ -]pop|r&b|orchestras?|choirs?|bands?)\b", re.I)
NON_ARTIST = re.compile(
    r"\b(?:albums?|songs?|singles?|recordings?|films?|documentar(?:y|ies)|characters?|episodes?|"
    r"novels?|television series|festivals?|record labels?|video games?|musical instruments?|"
    r"concert tours?|soundtracks?|tribute albums?|discograph(?:y|ies)|compilations?)\b", re.I)
INFOBOX = re.compile(r"\{\{\s*infobox[ _]+([^|}\n]+)", re.I)
ARTIST_BOXES = {"person", "musical artist", "band", "musician", "singer", "classical composer",
                "composer", "opera biography", "classical music"}
WORK_BOX = re.compile(r"album|song|single|film|television|book|concert tour|video game|"
                      r"fictional character|musical composition|music festival|record label")
FIRST_PARA = re.compile(r"(?m)^[ \t]*'{3,5}[^\n]+")
SUBJECT_END = re.compile(r"\b(?:by|about|for|who|which|whose|best known|known for|of the|"
                         r"son of|daughter of|member of|composed of|consisting of)\b|[.;]", re.I)
YEAR = re.compile(r"(?<!\d)([1-2]\d{3})(?!\d)")
# A short defining phrase can end in an artist occupation or a group noun.
# An article mentioning a DJ, a frequency band, or a group of instruments
# somewhere in its introduction does not establish an artist's identity.
ARTIST_NOUN_END = re.compile(
    "(?:" + PERSON.pattern + "|" + GROUP.pattern + r")\s*[.!]?$", re.I)
ENTITY_SUFFIX = re.compile(r"\s*(?:\(|\b(?:from|based in|formed|founded|born|active since)\b)", re.I)
NON_ENTITY = re.compile(
    r"\b(?:frequency|frequencies|signal processing|techniques?|applications?|telecommunication|"
    r"solo singing|instrumental sound|types? of|styles? of|kinds? of|lists? of)\b", re.I)
FORMED = re.compile(r"\b(?:formed|founded|established)\s+"
                    r"(?:(?:in|on)\s+(?:[^\d.!?;\n]{1,65}?\s(?:in|on)\s+)?)?"
                    r"(?:(?:[A-Za-z]+\s+)?\d{1,2}(?:st|nd|rd|th)?[,]?\s+|[A-Za-z]+\s+)?([12]\d{3})\b", re.I)


def subject_type(phrase, musical_box=False):
    """Interpret only a short phrase about the subject, e.g. 'Polish rapper'."""
    phrase = SUBJECT_END.split(phrase or "", maxsplit=1)[0].strip()
    if NON_ARTIST.search(phrase):
        return None
    person = PERSON.search(phrase)
    group = GROUP.search(phrase)
    if group and (musical_box or MUSIC.search(phrase)) and (not person or group.start() < person.start()):
        return "group"
    return "person" if person else None


def _primary_infobox(header):
    """Read only top-level fields of the lead's first infobox; nested people's dates do not count."""
    box = INFOBOX.search(header)
    if not box:
        return "", {}
    name = " ".join(box[1].replace("_", " ").strip().lower().split())
    fields = {}
    if name not in ARTIST_BOXES:
        return name, fields
    depth, links, start = 1, 0, None
    keep = {"birth_date", "birth_name", "birth_place", "occupation", "occupations", "background",
            "current_members", "past_members", "formation", "formed"}
    for token in TOKEN.finditer(header, box.end()):
        mark = token[0]
        if depth == 1 and not links and mark in ("|", "}}"):
            if start is not None:
                key, sep, value = header[start:token.start()].partition("=")
                key = key.strip().lower().replace(" ", "_")
                if sep and key in keep and value.strip():
                    fields.setdefault(key, value.strip())
            if mark == "}}":
                break
            start = token.end()
        elif mark == "{{":
            depth += 1
        elif mark == "}}":
            depth -= 1
        elif mark == "[[":
            links += 1
        elif mark == "]]" and links:
            links -= 1
    return name, fields


def _subject_year(kind, fields, lead, description):
    if kind == "person":
        value = fields.get("birth_date", "").split("<", 1)[0]
        # Exclude uncertain, alternative or calculated birth years.
        if value and not re.search(r"based on age|death date|circa|\bc\.|\?|–|\bor\b", value, re.I):
            years = set(YEAR.findall(value))
            if len(years) == 1:
                return int(years.pop())
        subject = re.split(r"\b(?:is|was|are|were)\b", lead[:350], maxsplit=1, flags=re.I)[0]
        where = re.search(r"\(born\s+(?:[A-Za-z]+\s+)?(?:\d{1,2}[, ]+)?(?:[A-Za-z]+\s+)?([12]\d{3})\b",
                          (description or "") + " " + subject, re.I)
        return int(where[1]) if where else None
    if kind == "group":
        explicit = fields.get("formed") or fields.get("formation") or ""
        years = set(YEAR.findall(explicit.split("<", 1)[0]))
        if len(years) == 1:
            return int(years.pop())
        # Restrict to the subject's opening definition; later sentences can name other bands.
        definition = re.split(r"[.;]|\b(?:whose|best known for|after joining|member of)\b", lead[:550],
                              maxsplit=1, flags=re.I)[0]
        where = FORMED.search(definition) or FORMED.search(description or "")
        if where:
            return int(where[1])
    return None


def wiki_evidence(title, wikitext, short_description, infobox, *, require_artist_subject=False):
    """Use the Wiki subject's own description, infobox, lead or explicit qualifier."""
    intro = re.split(r"(?m)^==", wikitext[:65536], maxsplit=1)[0]
    intro = re.sub(r"<!--.*?-->|<nowiki\b[^>]*>.*?</nowiki\s*>", "", intro, flags=re.S | re.I)
    lead_match = FIRST_PARA.search(intro)
    header = intro[:lead_match.start()] if lead_match else intro
    lead = (clean_value(lead_match[0][:3000]) or "") if lead_match else ""
    predicate = re.search(r"\b(?:is|are|was|were)\s+(.{1,220})", lead, re.I)
    qualifier = re.search(r"\s+\(([^()]+)\)\s*$", title)
    qualifier = qualifier[1] if qualifier else ""
    box_name, fields = _primary_infobox(header)
    musical_box = box_name in {"musical artist", "band", "musician", "singer"}
    signals = {}
    description = short_description or ""
    # A song/album by a musician is not that musician, even when their names coincide.
    work = (WORK_BOX.match(box_name) or NON_ARTIST.search(qualifier)
            or NON_ARTIST.search(SUBJECT_END.split(description, maxsplit=1)[0]))
    if not work:
        for source, phrase in (("description", description), ("title_qualifier", qualifier),
                               ("lead", predicate[1] if predicate else "")):
            kind = subject_type(phrase, musical_box)
            if kind:
                signals[source] = kind
        if not signals:
            occupation = subject_type(clean_value(fields.get("occupation") or fields.get("occupations") or ""))
            if occupation:
                signals["occupation"] = occupation
            elif musical_box:
                if fields.get("current_members") or fields.get("past_members") or fields.get("background") == "group_or_band":
                    signals["band_infobox"] = "group"
                elif any(fields.get(k) for k in ("birth_date", "birth_name", "birth_place")) or fields.get("background") == "solo_singer":
                    signals["artist_infobox"] = "person"
    kinds = set(signals.values())
    kind = kinds.pop() if len(kinds) == 1 else None
    if kind and require_artist_subject and not (musical_box or box_name in ARTIST_BOXES or "title_qualifier" in signals):
        # For a page without a biographical/music box or artist qualifier,
        # require a direct definition such as 'German hip-hop band'. This
        # extra gate matters when scanning the entire encyclopedia.
        phrases = {"description": description, "lead": predicate[1] if predicate else ""}
        direct = any(
            ARTIST_NOUN_END.search(ENTITY_SUFFIX.split(phrases[key].split(".")[0], maxsplit=1)[0].strip())
            for key in signals if key in phrases
        )
        if not direct or NON_ENTITY.search(description):
            kind = None
    return {"wiki_artist_type": kind, "wiki_identity_year": _subject_year(kind, fields, lead, description),
            "wiki_music_evidence": "+".join(signals) if kind else None}


def resolve(profile, candidates):
    """Return the unique best corroborated page or explain why this profile is left unmatched."""
    key = name_key(profile.get("name") or "")
    pages = {page["wiki_page_id"]: page for page in candidates
             if key and key in wiki_title_keys(page.get("wiki_title") or "")}
    if not pages:
        return None, "no_candidate"
    kind = profile.get("artist_type")
    source_year = str(profile.get("birth_year" if kind == "person" else "formation_year") or "")
    source_year = int(source_year) if re.fullmatch(r"[12]\d{3}", source_year) else None
    compatible = []
    confirmed = []
    for page in pages.values():
        if kind not in ("person", "group") or page.get("wiki_artist_type") != kind or not page.get("wiki_music_evidence"):
            continue
        wiki_year = page.get("wiki_identity_year")
        if source_year is not None and wiki_year is not None:
            if source_year == wiki_year:
                confirmed.append(page)
        else:
            compatible.append(page)
    best = confirmed or compatible
    if len(best) > 1:
        return None, "ambiguous"
    if not best:
        return None, "conflict_or_insufficient"
    return best[0], "matched_name_type_year" if confirmed else "matched_name_type"
