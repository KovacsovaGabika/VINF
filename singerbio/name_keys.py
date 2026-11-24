"""Identity candidate keys from display names and article titles."""
import re
import unicodedata


_PUNCTUATION = str.maketrans({"’": "'", "‘": "'", "‐": "-", "‑": "-", "–": "-", "—": "-"})
_QUALIFIER = re.compile(r"\s+\([^()]+\)$")


def name_key(value):
    """Keep words, accents and meaningful punctuation; ignore case and spacing."""
    value = unicodedata.normalize("NFC", value).replace("_", " ")
    return " ".join(value.translate(_PUNCTUATION).casefold().split())


def wiki_title_keys(title):
    """A literal stage name can contain parentheses, so keep the full title too."""
    full = name_key(title)
    if not full:
        return ()
    base = _QUALIFIER.sub("", full) if full.endswith(")") else full
    return (full, base) if base and base != full else (full,)
