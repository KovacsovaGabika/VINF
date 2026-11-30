"""Fields and literal search conditions used by the interactive search."""
import re
import unicodedata

from .index import COUNTRY_ALIASES, NUMERIC_FIELDS, normalize
from .search_view import ARTIST_TYPES, GENDERS


# The position of a field is its shortcut in the terminal.
FIELDS = (
    ("name", "Meno interpreta", "Queen alebo Miley Cyrus"),
    ("text", "Celý text", "British rock band"),
    ("instruments", "Hudobný nástroj", "piano"),
    ("birth_name", "Rodné meno", "Destiny Hope Cyrus"),
    ("father_name", "Meno otca", "Woody Guthrie"),
    ("mother_name", "Meno matky", "Marjorie Mazia"),
    ("partners", "Partner alebo partnerka", "Liam Hemsworth"),
    ("genre", "Hudobný žáner", "folk rock"),
    ("birth_year", "Rok narodenia", "1992 alebo 1980–1990"),
    ("formation_year", "Rok vzniku skupiny", "1970 alebo 1970–1979"),
    ("lucene", "Vlastný dopyt Lucene", "instruments:piano AND genre:jazz"),
    ("artist_type", "Typ interpreta", "osoba alebo skupina"),
    ("country", "Krajina pôvodu", "Finland alebo United Kingdom"),
    ("gender", "Pohlavie", "muž, žena alebo nebinárne"),
    ("occupation", "Povolanie", "composer"),
    ("years_active", "Obdobie činnosti z Wikipédie", "present"),
    ("debut_year", "Rok debutu", "1995 alebo 1990–1999"),
    ("recording_span", "Dĺžka nahrávania v rokoch", "10–20"),
    ("awards", "Počet ocenení", "5 alebo 10+"),
    ("latest_album", "Posledný štúdiový album", "From Zero"),
)


def _phrase(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _choice_key(text):
    return "".join(c for c in unicodedata.normalize("NFD", normalize(text))
                   if not unicodedata.combining(c))


CHOICES = {"artist_type": ARTIST_TYPES, "gender": GENDERS}
ALIASES = {
    "artist_type": {"kapela": "group", "sólista": "person", "sólistka": "person"},
}


def _choice(field, value):
    choices = CHOICES[field]
    key = _choice_key(value)
    if key in choices:
        return key
    for stored, label in choices.items():
        if key == _choice_key(label):
            return stored
    for alias, stored in ALIASES.get(field, {}).items():
        if key == _choice_key(alias):
            return stored
    raise ValueError(f"Vyber jednu z hodnôt: {', '.join(choices.values())}.")


def _bounds(field, value):
    number = r"([0-9]{1,10})"
    limit = re.fullmatch(r"(<=|>=|≤|≥)\s*" + number, value)
    if limit:
        n = int(limit[2])
        low, high = (None, n) if limit[1] in ("<=", "≤") else (n, None)
    else:
        interval = re.fullmatch(number + r"(?:\s*(\+)|\s*[-–—]\s*" + number + r")?", value)
        if not interval:
            raise ValueError("Zadaj číslo, rozsah alebo hranicu, napríklad 10, 10–20, 10+ alebo <=20.")
        low = int(interval[1])
        high = None if interval[2] else int(interval[3] or interval[1])
    maximum = 9999 if field.endswith("_year") else 2**31 - 1
    if any(n is not None and n > maximum for n in (low, high)):
        raise ValueError(f"Najvyššia prípustná hodnota pre toto pole je {maximum}.")
    if low is not None and high is not None and low > high:
        raise ValueError("Začiatok rozsahu musí byť menší alebo rovný jeho koncu.")
    return [(field, low, high)]


def query_for(field, value):
    """Translate a picked value into QueryParser text and inclusive IntPoint filters."""
    value = value.strip()
    if not value:
        raise ValueError("Zadaj hľadanú hodnotu.")
    if field in NUMERIC_FIELDS:
        return "", _bounds(field, value)
    if field == "lucene":
        return value, ()
    if field == "text":
        return " AND ".join(_phrase(word) for word in value.split()), ()
    if field in CHOICES:
        value = _choice(field, value)
    elif field == "country":
        value = COUNTRY_ALIASES.get(normalize(value), value)
    return field + ":" + _phrase(value), ()
