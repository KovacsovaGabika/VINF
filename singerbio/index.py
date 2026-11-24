# VLASTNÝ VYHĽADÁVAČ: povolené polia -> tokeny -> invertovaný TSV index -> výsledky.
# TF vyjadruje počet výskytov výrazu v dokumente; DF počet dokumentov s výrazom.
# V postings.tsv je uložené surové TF, vo vocabulary.tsv DF a v documents.tsv
# údaje profilov a dĺžky váhových vektorov pre classic aj smooth.
# Pri vyhľadávaní sa index iba načíta. Každý zadaný filter musí platiť (AND),
# aspoň jedno známe kľúčové slovo môže prispieť ku skóre (model OR).

"""Own TSV inverted index and two cosine TF-IDF rankers; no search framework."""
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
import re
import unicodedata
import uuid

from .extract import ARTIST_FIELDS, CONTENT_FIELDS, digest_file, read_tsv, write_tsv
from .storage import read_json, write_json

METHODS = ("classic", "smooth")
NUMERIC_FIELDS = {"birth_year", "formation_year", "debut_year", "recording_span", "awards"}
# Aliasy riešia len presne uvedené skrátené názvy krajín. Nejde o všeobecné odhadovanie významu slov.
COUNTRY_ALIASES = {"usa": "united states", "us": "united states", "u.s.": "united states",
                   "u.s.a.": "united states", "united states of america": "united states",
                   "uk": "united kingdom", "u.k.": "united kingdom", "britain": "united kingdom"}
DEFAULT_QUERIES = ("female pop singer songwriter", "British rock band", "Classical composer opera symphony")


# NFKC zjednotí kompatibilné zápisy Unicode, casefold odstráni rozdiel veľkosti písmen a split/join
# zjednotí medzery. Rovnaká normalizácia sa používa na dáta, dopyty aj textové filtre.
def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", str(text)).casefold().split())


# REGEX rozdelí normalizovaný text na postupnosti Unicode písmen a číslic. Výraz [^\W_]+ znamená
# slovné znaky bez podčiarkovníka. Čísla sa zachovávajú; stemming ani stop slová sa nepoužívajú.
def tokens(text):
    return re.findall(r"[^\W_]+", normalize(text), flags=re.UNICODE)


# Jediný vstupný bod pre obsah indexu aj BPE štatistiku. Spojí neprázdne hodnoty CONTENT_FIELDS novými
# riadkami, takže URL, hashe, identifikátory a iné pomocné polia nevstúpia do výpočtu.
def indexed_text(artist):
    # This allowlist is the only entry point into the index and BPE token count.
    return "\n".join(str(artist.get(field, "")) for field in CONTENT_FIELDS if artist.get(field, "") != "")


# Vráti vzácnosť výrazu pre celý korpus. total je N a frequency je df, teda počet dokumentov s
# výrazom. classic = ln(N/df), smooth = ln((N+1)/(df+1)) + 1. Sú platné iba hodnoty 1 <= df <= N.
def idf(total, frequency, method):
    if method not in METHODS or not 1 <= frequency <= total:
        raise ValueError("IDF requires a known method and 1 <= df <= N")
    return math.log(total / frequency) if method == "classic" else math.log((total + 1) / (frequency + 1)) + 1


# Logaritmická váha početnosti je 1 + ln(count). Jediný výskyt má váhu 1; opakovanie váhu zväčšuje
# pomalšie než priamo počet výskytov.
def tf(count):
    if count <= 0:
        raise ValueError("TF count must be positive")
    return 1 + math.log(count)


# Overí existenciu manifestu extrakcie a jeho väzbu na aktuálny denník, zdrojový súbor extraktora aj
# artists.tsv. Nezhoda znamená zastarané alebo pozmenené údaje a vyžaduje explicitné nové spracovanie.
def check_extraction(directory):
    directory = Path(directory)
    manifest = read_json(directory / "extracted/manifest.json")
    if not manifest:
        raise ValueError("No extraction. Run: python -m singerbio extract")
    from . import extract
    if (manifest["source_journal_sha256"] != digest_file(directory / "crawl_metadata.jsonl")
            or manifest["extractor_sha256"] != digest_file(extract.__file__)
            or manifest["artists_tsv_sha256"] != digest_file(directory / "extracted/artists.tsv")):
        raise ValueError("Extraction is stale or altered. Run extract, then index.")
    return manifest


# Vytvorí invertovaný index zo všetkých extrahovaných profilov. Najskôr spočíta surové výskyty, potom
# DF a obe normy dokumentov. Zapíše tri TSV a manifest s kontrolnými súčtami; nejde o externý
# vyhľadávací framework.
def build_index(data_dir):
    directory = Path(data_dir)
    extraction = check_extraction(directory)
    artists = read_tsv(directory / "extracted/artists.tsv")
    if not artists:
        raise ValueError("Cannot index an empty artist corpus")
    metadata = {r["canonical_url"]: r for r in read_tsv(directory / "extracted/metadata.tsv") if r["kind"] == "artist"}
    by_slug = {r["artist_id"]: r for r in metadata.values()}
    postings = defaultdict(dict)
    word_counts = {}
    for artist in artists:
        doc = artist["artist_id"]
        # Counter spočíta výskyty každého tokenu v jednom dokumente. Jeden profil tvorí jeden
        # dokument.
        counts = Counter(tokens(indexed_text(artist)))
        word_counts[doc] = sum(counts.values())
        for term, count in counts.items():
            # Invertovaný index obráti pohľad: pre výraz si pamätá dokumenty, ktoré ho obsahujú, a
            # počet jeho výskytov v každom z nich.
            postings[term][doc] = count
    total = len(artists)
    norms = {method: defaultdict(float) for method in METHODS}
    for term, docs in postings.items():
        for method in METHODS:
            # len(docs) je DF výrazu. Všetky výskyty toho istého výrazu v jednom profile zvyšujú TF,
            # nie DF.
            weight = idf(total, len(docs), method)
            for doc, count in docs.items():
                # Norma dokumentu je odmocnina súčtu druhých mocnín váh TF-IDF všetkých jeho výrazov.
                # Zatiaľ sa akumuluje súčet; odmocnina sa použije pri zápise.
                norms[method][doc] += (tf(count) * weight) ** 2
    stage = directory / (".index-" + uuid.uuid4().hex)
    stage.mkdir()
    write_tsv(stage / "documents.tsv", (*ARTIST_FIELDS, "source_url", "source_sha256", "word_tokens", "norm_classic", "norm_smooth"),
              ({**a, "source_url": by_slug[a["artist_id"]]["canonical_url"], "source_sha256": by_slug[a["artist_id"]]["sha256"],
                "word_tokens": word_counts[a["artist_id"]],
                **{"norm_" + m: repr(math.sqrt(norms[m][a["artist_id"]])) for m in METHODS}} for a in artists))
    write_tsv(stage / "vocabulary.tsv", ("term", "df"), ({"term": t, "df": len(postings[t])} for t in sorted(postings)))
    write_tsv(stage / "postings.tsv", ("term", "artist_id", "tf"),
              ({"term": t, "artist_id": d, "tf": c} for t in sorted(postings) for d, c in sorted(postings[t].items())))
    files = {p.name: digest_file(p) for p in stage.iterdir()}
    manifest = {"schema_version": 1, "built_at": datetime.now(timezone.utc).isoformat(),
                "artist_count": total, "term_count": len(postings), "posting_count": sum(map(len, postings.values())),
                "word_tokens": sum(word_counts.values()), "indexed_fields": list(CONTENT_FIELDS),
                "biography_policy": "First non-empty content p in the biography section; release popovers removed",
                "artists_tsv_sha256": extraction["artists_tsv_sha256"], "indexer_sha256": digest_file(__file__),
                "files_sha256": files, "methods": list(METHODS), "default_idf": "smooth"}
    write_json(stage / "manifest.json", manifest)
    output = directory / "index"
    output.mkdir(exist_ok=True)
    for path in stage.iterdir():
        path.replace(output / path.name)
    stage.rmdir()
    return manifest


# Vyhodnotí presné filtre nad jedným profilom. Všetky aktívne podmienky musia platiť; nezadané filtre
# sa preskočia. Čísla sa porovnajú ako celé čísla, text po normalizácii a krajiny aj cez podporované
# aliasy.
def matches(artist, filters):
    for field, expected in (filters or {}).items():
        if expected is None:
            continue
        if field not in CONTENT_FIELDS or field == "biography":
            raise ValueError(f"Unsupported filter: {field}")
        # Chýbajúca hodnota sa nesmie považovať za nulu alebo ľubovoľnú hodnotu zadaného filtra.
        actual = artist.get(field, "")
        if field == "gender" and artist.get("artist_type") != "person":
            return False
        if field in NUMERIC_FIELDS:
            if actual == "" or int(actual) != int(expected):
                return False
        elif field == "country":
            if COUNTRY_ALIASES.get(normalize(actual), normalize(actual)) != COUNTRY_ALIASES.get(normalize(expected), normalize(expected)):
                return False
        elif normalize(actual) != normalize(expected):
            return False
    return True


# Načíta uložené dokumenty a postings a vykonáva filtrovanie a zoradenie. Nevytvára index, nemení dáta
# a neposiela HTTP požiadavky.
class SearchEngine:
    # Skontroluje platnosť extrakcie, odtlačok indexera a SHA-256 všetkých tabuliek indexu. Potom
    # načíta mapu profilov a invertovaný slovník term -> artist_id -> surové TF.
    def __init__(self, data_dir):
        directory = Path(data_dir)
        extraction = check_extraction(directory)
        self.manifest = read_json(directory / "index/manifest.json")
        if not self.manifest:
            raise ValueError("No index. Run: python -m singerbio index")
        if (self.manifest["artists_tsv_sha256"] != extraction["artists_tsv_sha256"]
                or self.manifest["indexer_sha256"] != digest_file(__file__)):
            raise ValueError("Index is stale. Run: python -m singerbio index")
        for name, expected in self.manifest["files_sha256"].items():
            if digest_file(directory / "index" / name) != expected:
                raise ValueError(f"Index integrity failure: {name}; rebuild the index")
        self.artists = {a["artist_id"]: a for a in read_tsv(directory / "index/documents.tsv")}
        self.postings = defaultdict(dict)
        with (directory / "index/postings.tsv").open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                self.postings[row["term"]][row["artist_id"]] = int(row["tf"])
        self.total = len(self.artists)

    # Vráti najviac limit profilov s najvyšším skóre. Filter určí prípustné dokumenty a slovný dopyt
    # ich zoradí kosínusovou podobnosťou. IDF sa počíta z celého korpusu, nie iba z výsledkov filtra.
    # Bez slovného dopytu sa vrátia filtrované profily so skóre 0.
    def search(self, query="", filters=None, method="smooth", limit=10):
        if method not in METHODS or limit < 1:
            raise ValueError("Choose classic/smooth IDF and a positive limit")
        # Najskôr sa vyberú profily spĺňajúce všetky filtre. Tento výber nemení počet N ani DF uložené
        # v indexe.
        eligible = {doc for doc, a in self.artists.items() if matches(a, filters)}
        # Aj dopyt prejde tým istým REGEX tokenizérom. Opakované slovo v dopyte má vlastné
        # logaritmické TF.
        counts = Counter(tokens(query))
        scores = defaultdict(float)
        if counts:
            # Váhový vektor dopytu obsahuje iba známe výrazy. Neznáme slovo nemá postings a nepridáva
            # váhu.
            weights = {t: tf(c) * idf(self.total, len(self.postings[t]), method)
                       for t, c in counts.items() if t in self.postings}
            query_norm = math.sqrt(sum(w * w for w in weights.values()))
            # Pri classic môže mať dopyt zložený iba zo slov prítomných všade nulovú váhu. Taký vektor
            # nemožno kosínusovo normalizovať.
            if not query_norm:
                return []
            for term, weight in weights.items():
                if not weight:
                    continue
                inverse = idf(self.total, len(self.postings[term]), method)
                for doc, count in self.postings[term].items():
                    if doc in eligible:
                        # Čitateľ kosínusovej podobnosti: súčet súčinov váhy slova v dopyte a jeho
                        # váhy v dokumente. Prispievajú iba zhodné výrazy.
                        scores[doc] += weight * tf(count) * inverse
            for doc in scores:
                norm = float(self.artists[doc]["norm_" + method])
                # Konečné skóre = skalárny súčin / (norma dopytu × norma celého dokumentu).
                # Dokumentová norma zahŕňa aj slová, ktoré dopyt neobsahuje.
                scores[doc] = scores[doc] / (query_norm * norm) if norm else 0.0
        else:
            # Pri samotných filtroch nevzniká textové skóre. Hodnota 0 je tu očakávané správanie, nie
            # chyba vyhľadávania.
            scores.update({doc: 0.0 for doc in eligible})
        # Záporné skóre v kľúči dá vyššie hodnoty na začiatok. Pri zhode rozhodne normalizovaný názov
        # a potom ID, takže je poradie reprodukovateľné.
        ordered = sorted(scores, key=lambda doc: (-scores[doc], normalize(self.artists[doc]["name"]), doc))[:limit]
        return [{**self.artists[doc], "score": scores[doc]} for doc in ordered]


# Spustí rovnaké dopyty metódami classic a smooth nad tým istým uloženým indexom. Zapíše poradia a
# skóre do idf_comparison.tsv na priame porovnanie.
def compare_queries(data_dir, queries=DEFAULT_QUERIES, limit=10):
    engine = SearchEngine(data_dir)
    rows = []
    for query in queries:
        for method in METHODS:
            for rank, result in enumerate(engine.search(query, method=method, limit=limit), 1):
                rows.append({"query": query, "idf": method, "rank": rank, "artist_id": result["artist_id"],
                             "name": result["name"], "score": f"{result['score']:.10f}", "source_url": result["source_url"]})
    output = Path(data_dir) / "analysis"
    output.mkdir(exist_ok=True)
    write_tsv(output / "idf_comparison.tsv", ("query", "idf", "rank", "artist_id", "name", "score", "source_url"), rows)
    return rows
