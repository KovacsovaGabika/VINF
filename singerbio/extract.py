# OBSAHOVÁ EXTRAKCIA: uložené HTML -> povolené údaje interpreta -> tabuľky TSV.
# Všetok obsah sa vyberá vlastnými regulárnymi výrazmi v ohraničených sekciách.
# HTMLParser sa na túto obsahovú extrakciu nepoužíva. Vnorené značky sa vyvažujú
# počítaním otváracích a zatváracích značiek nájdených cez REGEX.
# Chýbajúca hodnota je prázdny reťazec, zatiaľ čo skutočná číselná nula zostáva nulou.
# Biografia je iba prvý neprázdny obsahový element p, aj keď v sebe má viac br.

"""REGEX extraction of the agreed profile fields and the first biography paragraph.

The source website embeds nested release popovers inside biography paragraphs.
Tag balancing below is driven only by regular expressions; no DOM library,
JSON-LD, external API, or broad whole-page text extraction is used.
"""
from collections import Counter
from datetime import datetime, timezone
import csv
import hashlib
from html import unescape
import json
from pathlib import Path
import re
import shutil
import uuid

from .storage import read_json, read_jsonl, write_json

SCHEMA_VERSION = 1
# Toto je centrálny zoznam povolených obsahových polí. Indexovanie aj počítanie tokenov používajú tú
# istú množinu.
CONTENT_FIELDS = ("name", "artist_type", "gender", "country", "birth_year", "formation_year",
                  "debut_year", "recording_span", "awards", "latest_album", "biography")
ARTIST_FIELDS = ("artist_id", *CONTENT_FIELDS)
META_FIELDS = ("artist_id", "canonical_url", "kind", "path", "sha256", "bytes", "status",
               "mime", "encoding", "referrer", "section", "discovered_at", "fetched_at", "recorded_at")
# Skupiny REGEXu rozlišujú názov atribútu a tri prípustné formy hodnoty. Z každej zhody sa vezme práve
# jedna neprázdna zachytená hodnota.
ATTRIBUTE_RE = re.compile(r'''([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))''')
NO_VALUE = {"", "not recorded", "unknown", "n/a", "—", "–"}


# Zo zdroja otváracej značky vytvorí slovník atribútov. REGEX podporuje dvojité úvodzovky, jednoduché
# úvodzovky aj hodnoty bez nich; HTML entity sa dekódujú.
def attributes(source):
    return {m[0].lower(): unescape(next((v for v in m[1:] if v), "")) for m in ATTRIBUTE_RE.findall(source)}


# Generátor vyvážených elementov jednej značky. Vracia atribúty, vnútorné HTML a začiatok/koniec v
# pôvodnom texte. Hĺbka sa zvyšuje pri otvorení a znižuje pri zatvorení, takže vnorené span alebo
# section neskončia priskoro.
def elements(source, tag):
    """Yield balanced elements, including their source offsets, using REGEX tags."""
    pattern = re.compile(r"<(?P<end>/?)" + re.escape(tag) + r"\b(?P<attrs>[^>]*)>", re.I)
    cursor = 0
    while opening := pattern.search(source, cursor):
        if opening["end"]:
            cursor = opening.end()
            continue
        # Po nájdení otváracej značky sme na hĺbke 1. Zodpovedajúca koncová značka je až tá, pri
        # ktorej sa hĺbka vráti na nulu.
        depth = 1
        for closing in pattern.finditer(source, opening.end()):
            depth += -1 if closing["end"] else 1
            if depth == 0:
                yield attributes(opening["attrs"]), source[opening.end():closing.start()], opening.start(), closing.end()
                cursor = closing.end()
                break
        else:
            return


# Vyberie vnútorné HTML prvého elementu, ktorého atribúty spĺňajú predicate. Hľadá každú otváraciu
# značku, preto vie nájsť aj požadovanú vnorenú sekciu. Ak ju nenájde, vráti prázdny reťazec.
def element(source, tag, predicate=lambda attrs: True):
    # Search opening tags directly so a nested matching section is still found.
    opening_re = re.compile(r"<" + re.escape(tag) + r"\b([^>]*)>", re.I)
    for opening in opening_re.finditer(source):
        if predicate(attributes(opening[1])):
            return next(elements(source[opening.start():], tag), ({}, "", 0, 0))[1]
    return ""


# Odstráni vnorené span karty s triedou mention-card. Najskôr vypočíta ich vyvážené rozsahy a potom
# ich maže odzadu, aby sa neposunuli zostávajúce pozície. Viditeľný názov odkazu mimo karty zostane.
def remove_popovers(source):
    pattern = re.compile(r"<span\b([^>]*)>", re.I)
    ranges = []
    end = 0
    for opening in pattern.finditer(source):
        if opening.start() < end:
            continue
        if "mention-card" in attributes(opening[1]).get("class", "").split():
            block = next(elements(source[opening.start():], "span"), None)
            if block:
                end = opening.start() + block[3]
                ranges.append((opening.start(), end))
    # Mazanie od posledného rozsahu zachová platnosť indexov predchádzajúcich rozsahov v reťazci.
    for start, end in reversed(ranges):
        source = source[:start] + source[end:]
    return source


# Vyčistí vybraný úsek HTML: odstráni komentáre, script/style a karty vydaní, nahradí zalomenia
# medzerou, odstráni značky, dekóduje entity a zjednotí medzery. Výsledkom je obyčajný text.
def clean_text(source):
    source = re.sub(r"<!--.*?-->|<(script|style)\b[^>]*>.*?</\1\s*>", "", source, flags=re.I | re.S)
    source = remove_popovers(source)
    source = re.sub(r"<br\b[^>]*>|</(?:p|div|li|h[1-6])\s*>", " ", source, flags=re.I)
    source = re.sub(r"<[^>]*>", "", source)
    return " ".join(unescape(source).split())


# Použije clean_text a známe označenia chýbajúcej hodnoty, napríklad unknown alebo not recorded,
# prevedie na prázdny reťazec.
def value(source):
    result = clean_text(source)
    return "" if result.casefold() in NO_VALUE else result


# Prijme iba celú číselnú hodnotu, prípadne s oddeľovačmi tisícov alebo príponou years. Nevyberá
# náhodné číslo z dlhšieho textu. Neprítomná či neplatná hodnota zostane prázdna.
def integer(source):
    match = re.fullmatch(r"(-?\d[\d,]*)(?:\s+years?)?", value(source), flags=re.I)
    return int(match[1].replace(",", "")) if match else ""


# Z jedného HTML profilu vráti slovník s presne povolenými poľami. Rok narodenia patrí osobe, rok
# vzniku skupine; pohlavie sa vyplní iba pri osobe. Zdrojová URL ani identifikátor sa nestávajú
# biografickým textom.
def extract_artist(source, artist_id=""):
    """Return only the content allowlist; identifiers are never searchable text."""
    # Obsahový rozsah sa najskôr zúži na main a header. Menu, pätička a iné časti celej stránky sa tým
    # nepomýlia s profilom.
    main = element(source, "main")
    header = element(main, "header")
    # Všetky polia existujú aj pri neúplnom profile. Chýbajúce údaje sa nedopĺňajú odhadom.
    result = dict.fromkeys(ARTIST_FIELDS, "")
    result["artist_id"] = artist_id
    result["name"] = clean_text(element(header, "h1"))
    profile = next((clean_text(body) for _, body, _, _ in elements(header, "p")
                    if re.match(r"^(?:Person|Group)\s*·", clean_text(body), re.I)), "")
    # Profilový riadok oddeľuje typ, pohlavie, krajinu a ďalšie údaje znakom ·. offset sa pri osobe
    # posunie cez pohlavie; krajina sa preto číta zo správnej pozície.
    parts = [part.strip() for part in profile.split("·")]
    if parts and parts[0].casefold() in {"person", "group"}:
        result["artist_type"] = parts[0].casefold()
        offset = 1
        if result["artist_type"] == "person" and len(parts) > 1 and parts[1].casefold() in {"male", "female", "non-binary", "other", "unknown"}:
            result["gender"] = value(parts[1]).casefold()
            offset += 1
        if len(parts) > offset:
            result["country"] = value(parts[offset])
        # Osoba a skupina majú odlišný význam roku. Vznik skupiny sa nikdy neuloží do birth_year.
        keyword, field = ("born", "birth_year") if result["artist_type"] == "person" else ("formed", "formation_year")
        match = re.search(r"\b" + keyword + r"\s+(-?\d{1,4})\b", profile, re.I)
        if match:
            result[field] = int(match[1])
    facts = {}
    # REGEX páruje názov vlastnosti dt s jej hodnotou dd. re.I ignoruje veľkosť písmen značiek, re.S
    # dovolí bodke pokryť aj zalomenie riadku.
    for match in re.finditer(r"<dt\b[^>]*>(.*?)</dt>\s*<dd\b[^>]*>(.*?)</dd>", header, re.I | re.S):
        facts[clean_text(match[1]).casefold()] = match[2]
    result["debut_year"] = integer(facts.get("debut", ""))
    # Recording span sa preberá zo zdroja. Neprepočítava sa podľa dnešného roka ani podľa prvého a
    # posledného albumu.
    result["recording_span"] = integer(facts.get("recording span", ""))
    result["awards"] = integer(facts.get("awards recorded", facts.get("awards", "")))
    for _, figure, _, _ in elements(header, "figure"):
        if clean_text(element(figure, "figcaption")).casefold() == "latest studio album":
            result["latest_album"] = value(element(figure, "p"))
            break
    # Najskôr sa vyberie panel biografie a v ňom sekcia prose-bio. Nevytvára sa náhradný výber z
    # ľubovoľného p na stránke.
    panel = element(main, "section", lambda attrs: attrs.get("id") == "panel-biography")
    prose = element(panel, "section", lambda attrs: "prose-bio" in attrs.get("class", "").split())
    # Prechádza odseky v ich pôvodnom poradí. Prázdne p a údaje o zdroji/licencii preskočí; prvý
    # obsahový text ukončí slučku cez break.
    for attrs, paragraph, _, _ in elements(prose, "p"):
        if set(attrs.get("class", "").split()) & {"source", "metadata", "license", "licence"}:
            continue
        text = clean_text(paragraph)
        if text and not re.match(r"^(?:source|licen[cs]e|revision)\s*:", text, re.I):
            # Do výsledku sa uloží iba tento prvý obsahový odsek. Ďalšie HTML p sa už nepridávajú.
            result["biography"] = text
            break
    return result


# Zapíše tabuľku v UTF-8 so záhlavím a tabulátorovým oddeľovačom. csv.DictWriter správne ošetrí
# úvodzovky, tabulátory aj dlhé texty biografií.
def write_tsv(path, fields, records):
    with Path(path).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


# Načíta TSV ako zoznam slovníkov podľa názvov stĺpcov. Zvýšený limit povoľuje dlhšie biografie, ktoré
# by predvolený CSV limit odmietol.
def read_tsv(path):
    csv.field_size_limit(10_000_000)
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


# Vypočíta hexadecimálny SHA-256 odtlačok celého súboru. Odtlačky viažu odvodené dáta na konkrétny
# obsah vstupov a implementácie.
def digest_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# Spracuje posledný záznam každej URL z denníka. Overí pôvodné súbory, extrahuje iba unikátne
# relevantné profily a zapíše dáta, metadáta, problémy aj manifest. Celý výstup pripraví v samostatnom
# pracovnom priečinku pred nahradením tabuliek.
def extract_corpus(data_dir):
    directory = Path(data_dir)
    journal_path = directory / "crawl_metadata.jsonl"
    journal_digest = digest_file(journal_path)
    # Ak denník obsahuje viac záznamov jednej kanonickej URL, neskorší v slovníku nahradí starší.
    # Záznamy aliasov tu nie sú samostatné dokumenty.
    latest = {r["canonical_url"]: r for r in read_jsonl(journal_path) if r.get("event") == "page"}
    artists, metadata, issues, seen = [], [], [], set()
    missing = Counter()
    total_bytes = Counter()
    valid_counts = Counter()
    stage = directory / (".extract-" + uuid.uuid4().hex)
    stage.mkdir(parents=True)
    for number, row in enumerate(sorted(latest.values(), key=lambda r: r["canonical_url"]), 1):
        slug = row["canonical_url"].rsplit("/", 1)[-1]
        meta = {**row, "artist_id": slug}
        metadata.append(meta)
        path = row["path"]
        try:
            if not re.fullmatch(r"html/(?:artists|genres)/[a-f0-9]{64}\.html", path.replace("\\", "/")):
                raise ValueError("Unexpected HTML path")
            file = directory / path
            if file.is_symlink() or file.parent.is_symlink() or file.parent.parent.is_symlink():
                raise ValueError("HTML symlink is not allowed")
            content = file.read_bytes()
            # Pred extrakciou sa overuje totožnosť HTML s denníkom. Poškodený alebo ručne zmenený
            # vstup nesmie ticho vstúpiť do indexu.
            if len(content) != row["bytes"] or hashlib.sha256(content).hexdigest() != row["sha256"]:
                raise ValueError("HTML size/SHA-256 mismatch")
            total_bytes[row["kind"]] += len(content)
            if not (row.get("valid") and row["status"] == 200):
                raise ValueError("Saved page is not valid HTTP 200 HTML")
            valid_counts[row["kind"]] += 1
            # Žánrové stránky zostanú v technických metadátach a štatistike, ale neindexujú sa.
            # Obsahovo duplicitný profil sa spracuje iba raz.
            if row["kind"] != "artist" or not row.get("relevant") or row["sha256"] in seen:
                continue
            seen.add(row["sha256"])
            artist = extract_artist(content.decode(row.get("encoding") or "utf-8"), slug)
            if not artist["name"] or not artist["artist_type"]:
                raise ValueError("Required profile name/type missing")
            required = [f for f in CONTENT_FIELDS if f not in {"birth_year", "formation_year", "gender"}]
            # Úplnosť sa hodnotí podľa typu interpreta: pri skupine sa chýbajúce pohlavie ani
            # birth_year nepovažujú za problém.
            required += ["birth_year", "gender"] if artist["artist_type"] == "person" else ["formation_year"]
            absent = [f for f in required if artist[f] == ""]
            missing.update(absent)
            if absent:
                issues.append({"artist_id": slug, "severity": "incomplete", "fields": ",".join(absent), "message": "Source values not recorded"})
            artists.append(artist)
        # Chyba jedného vstupu sa zaznamená do issues.tsv. Ostatné stránky sa ďalej spracujú.
        except (OSError, UnicodeError, ValueError) as error:
            issues.append({"artist_id": slug, "severity": "error", "fields": "", "message": str(error)})
        if number % 1000 == 0:
            print(f"Verified/extracted {number}/{len(latest)} pages", flush=True)
    # Kontrola odhalí súbežnú zmenu zdrojových metadát počas výpočtu. Taký výstup sa nesmie vyhlásiť
    # za konzistentný.
    if digest_file(journal_path) != journal_digest:
        raise ValueError("Crawler metadata changed during extraction; stop collection and retry")
    write_tsv(stage / "artists.tsv", ARTIST_FIELDS, artists)
    write_tsv(stage / "metadata.tsv", META_FIELDS, metadata)
    write_tsv(stage / "issues.tsv", ("artist_id", "severity", "fields", "message"), issues)
    state = read_json(directory / "frontier.json", {})
    attempts = read_jsonl(directory / "http_attempts.jsonl")
    gaps = [(datetime.fromisoformat(b["started_at"]) - datetime.fromisoformat(a["finished_at"])).total_seconds()
            for a, b in zip(attempts, attempts[1:])]
    summary = {"schema_version": SCHEMA_VERSION, "generated_at": datetime.now(timezone.utc).isoformat(),
               "source_journal_sha256": journal_digest, "extractor_sha256": digest_file(__file__),
               "artists_tsv_sha256": digest_file(stage / "artists.tsv"),
               "saved_page_urls": len(latest), "artist_pages": valid_counts["artist"], "genre_pages": valid_counts["genre"],
               "indexed_artist_candidates": len(artists), "artist_html_bytes": total_bytes["artist"],
               "genre_html_bytes": total_bytes["genre"], "raw_html_bytes": sum(total_bytes.values()),
               "complete_extractions": len(artists) - sum(i["severity"] == "incomplete" for i in issues),
               "incomplete_extractions": sum(i["severity"] == "incomplete" for i in issues),
               "failed_extractions": sum(i["severity"] == "error" for i in issues), "missing_fields": dict(missing),
               "stop_reason": state.get("stop_reason"), "target_bytes": state.get("target_bytes", 7000000000),
               "http_attempts": len(attempts), "http_status_counts": dict(Counter(str(a["status"]) for a in attempts)),
               "minimum_http_gap_seconds": min(gaps, default=None),
               "all_http_cooldowns_observed": all(datetime.fromisoformat(b["started_at"]).timestamp() >= a["next_allowed_at"]
                                                  for a, b in zip(attempts, attempts[1:]))}
    write_json(stage / "manifest.json", summary)
    output = directory / "extracted"
    output.mkdir(exist_ok=True)
    # Po dokončení výpočtu sa pripravené súbory presunú na stabilné cesty. Dočasný priečinok sa potom
    # odstráni.
    for path in stage.iterdir():
        path.replace(output / path.name)
    stage.rmdir()
    return summary
