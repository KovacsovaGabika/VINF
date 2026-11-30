"""Slovak terminal presentation for the interactive artist search."""
import os
import re
import shutil
import textwrap
from itertools import zip_longest

from .links import normalize_url


ARTIST_TYPES = {"person": "Osoba", "group": "Skupina"}
GENDERS = {"male": "muž", "female": "žena", "non-binary": "nebinárne", "other": "iné"}
ORIGINS = {"matched": "SingerBio + Wikipédia", "wiki_only": "Wikipédia", "singerbio_only": "SingerBio"}

PROFILE_SECTIONS = (
    ("Profil interpreta", (
        ("artist_type", "Typ interpreta"), ("birth_name", "Rodné meno"),
        ("birth_year", "Rok narodenia"), ("formation_year", "Rok vzniku"),
        ("country", "Krajina pôvodu"), ("gender", "Pohlavie"),
    )),
    ("Hudba a kariéra", (
        ("genre", "Žánre"), ("instruments", "Nástroje"), ("occupation", "Povolanie"),
        ("years_active", "Obdobie činnosti"), ("debut_year", "Rok debutu"),
        ("recording_span", "Dĺžka nahrávania v rokoch"), ("latest_album", "Posledný štúdiový album"),
        ("awards", "Počet ocenení"),
    )),
    ("Rodina a vzťahy", (
        ("father_name", "Otec"), ("mother_name", "Matka"), ("partners", "Partneri a partnerky"),
    )),
)

# Do not let controls from an indexed name or biography act on the terminal.
CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def _clean(value):
    if value is None:
        return ""
    return " ".join(CONTROLS.sub(" ", str(value)).split())


def _name(hit):
    return _clean(hit.get("name") or hit.get("wiki_title") or hit.get("document_id")) or "Bez mena"


def _source(hit):
    if hit.get("row_origin") in ORIGINS:
        return ORIGINS[hit["row_origin"]]
    return " + ".join(label for key, label in (("artist_id", "SingerBio"), ("wiki_page_id", "Wikipédia"))
                      if hit.get(key))


class SearchView:
    def __init__(self, stream):
        self.stream = stream
        self.color = stream.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"

    @property
    def width(self):
        return max(16, min(96, shutil.get_terminal_size((80, 24)).columns - 1))

    def _write(self, text, style=""):
        if self.color and style:
            text = f"\033[{style}m{text}\033[0m"
        print(text, file=self.stream)

    def _wrap(self, text, *, indent="", continuation=None, style=""):
        wrapped = textwrap.wrap(text, width=self.width, initial_indent=indent,
                                subsequent_indent=indent if continuation is None else continuation,
                                break_on_hyphens=False)
        for line in wrapped:
            self._write(line, style)

    def line(self, text=""):
        if text:
            self._wrap(_clean(text))
        else:
            self._write("")

    def heading(self, text):
        self._write("")
        self._wrap(_clean(text), style="1;36")
        self._write("─" * min(self.width, 48), "36")

    def _numbered_fields(self, fields, active=None):
        entries = [f"{number:2}. {_clean(label)}" + (" ✓" if key == active else "")
                   for number, (key, label, _) in enumerate(fields, 1)]
        self._columns(entries)

    def _columns(self, entries):
        middle = (len(entries) + 1) // 2
        left, right = entries[:middle], entries[middle:]
        column_width = max(map(len, left), default=0) + 5
        if right and column_width + max(map(len, right)) <= self.width:
            for first, second in zip_longest(left, right, fillvalue=""):
                self._write(f"{first:<{column_width}}{second}".rstrip())
        else:
            for entry in entries:
                self._wrap(entry, continuation="    ")

    def home(self, document_count, fields):
        self.heading("SingerBio  /  Vyhľadávač interpretov")
        count = format(document_count, ",").replace(",", " ")
        self.line(f"{count} profilov v indexe")
        self.line()
        self._numbered_fields(fields)
        self.line()
        self.line("Podľa mena zadaj 1, stlač Enter, napíš Queen a potvrď.")
        self.line("Voľný text napíš priamo, napríklad jazz piano.")
        self._wrap("/pole  Výber poľa    /pomoc  Návod    /koniec  Ukončiť")

    def field_menu(self, fields, *, active=None):
        self.heading("Výber poľa")
        self._numbered_fields(fields, active)

    def lucene_help(self):
        self.heading("Polia pre dopyt Lucene")
        self._columns((
            "genre:rock", 'name:"Linkin Park"', 'birth_name:"Destiny Hope Cyrus"',
            "birth_year:1992", "birth_year:[1990 TO 1999]", "artist_type:group",
            "formation_year:1970", "country:Finland", "gender:female",
            "instruments:piano", "occupation:singer", "years_active:present", 'latest_album:"From Zero"',
            'father_name:"Woody Guthrie"', 'mother_name:"Marjorie Mazia"', 'partners:"Liam Hemsworth"',
            "debut_year:1995", "recording_span:10", "awards:5",
            "text:jazz", "biography:rock", 'description:"rock band"',
            "row_origin:matched", "artist_id:queen", "wiki_page_id:880", "document_id:queen",
        ))
        self.line()
        self._write("Logické operátory", "1;36")
        self.line("AND, OR, NOT")

    def results(self, hits, has_more=False, offset=0):
        if not hits:
            self.heading("Žiadne výsledky")
            self.line("Skús kratší výraz alebo uprav podmienky hľadania.")
            return
        title = f"Výsledky {offset + 1}–{offset + len(hits)}"
        self.heading(title + ("  ·  ďalšie na nasledujúcej strane" if has_more else ""))
        for rank, hit in enumerate(hits, offset + 1):
            number = f"{rank:>2}. "
            self._wrap(_name(hit), indent=number, continuation=" " * len(number), style="1")
            kind = hit.get("artist_type")
            metadata = [ARTIST_TYPES.get(kind, _clean(kind))]
            for key, prefix in (("birth_year", "nar. "), ("formation_year", "vznik ")):
                value = _clean(hit.get(key))
                if value:
                    metadata.append(prefix + value)
            first_genre = _clean(hit.get("genre")).partition(";")[0]
            metadata.extend((_clean(hit.get("country")), textwrap.shorten(first_genre, 35, placeholder="…"),
                             _source(hit)))
            self._wrap("  ·  ".join(filter(None, metadata)), indent=" " * len(number))

    def detail(self, hit):
        self.heading(_name(hit))
        description = _clean(hit.get("description"))
        if description:
            self.line(description)
        for section, fields in PROFILE_SECTIONS:
            entries = []
            for key, label in fields:
                value = _clean(hit.get(key))
                if key == "artist_type":
                    value = ARTIST_TYPES.get(value, value)
                elif key == "gender":
                    value = GENDERS.get(value, value)
                if value:
                    entries.append((label, value))
            if entries:
                self._write("")
                self._write(section, "1;36")
                for label, value in entries:
                    self._wrap(f"{label}: {value}", indent="  ", continuation="    ")
        singer_url = hit.get("source_url")
        if not singer_url and hit.get("artist_id"):
            singer_url = normalize_url(f"/artist/{hit['artist_id']}")
        sources = (("SingerBio", singer_url), ("Wikipédia", hit.get("wiki_url")))
        if any(url for _, url in sources):
            self._write("")
            self._write("Zdroje", "1;36")
            for label, url in sources:
                if url:
                    # Preserve a single copyable URL, even on a narrow terminal.
                    self._write(f"  {label}  {_clean(url)}")
        biography = _clean(hit.get("biography"))
        if biography:
            self._write("")
            self._write("Biografia", "1;36")
            self._wrap(biography, indent="  ")
