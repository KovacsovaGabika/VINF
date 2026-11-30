# PRÍKAZOVÉ ROZHRANIE: argumenty terminálu -> príslušná fáza projektu.
# Príklady: python -m singerbio search --name Queen; python -m singerbio stats.
# extract a index vytvárajú dáta výslovne. search/show iba načítajú uložený index.
# Hodnoty obsahu a názvy CLI zostávajú anglické; tieto slovenské komentáre vysvetľujú kód.
# FILTERS mapuje používateľské prepínače na názvy stĺpcov, LABELS na názvy výpisu.

"""English command-line interface for collection, REGEX extraction and retrieval."""
import argparse
import json
from pathlib import Path
import sys

from .analysis import extended_stats
from .extract import CONTENT_FIELDS, extract_corpus
from .index import DEFAULT_QUERIES, METHODS, SearchEngine, build_index, compare_queries, normalize
from .storage import read_json, write_json

ROOT = Path(__file__).resolve().parent.parent
FILTERS = {"name": "name", "type": "artist_type", "gender": "gender", "country": "country",
           "born": "birth_year", "formed": "formation_year", "debut": "debut_year",
           "recording-span": "recording_span", "awards": "awards", "latest-album": "latest_album"}
LABELS = {"name": "Name", "artist_type": "Artist type", "gender": "Gender", "country": "Country of origin",
          "birth_year": "Birth year", "formation_year": "Formation year", "debut_year": "Debut year",
          "recording_span": "Recording span (years)", "awards": "Awards recorded", "latest_album": "Latest studio album",
          "biography": "Biography (first paragraph)"}


# Konverzná funkcia argparse pre kladné limity. Nula a záporné čísla sa odmietnu ešte pri spracovaní
# príkazového riadka.
def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return number


# Vytvorí parser príkazov a ich volieb. --data-dir je globálna voľba pred názvom príkazu. Text dopytu
# je nepovinný, preto možno vyhľadávať aj samotnými filtrami.
def parser():
    cli = argparse.ArgumentParser(description="SingerBio: collection, TF-IDF and PyLucene search")
    # Predvolený korpus patrí tejto pracovnej kópii projektu. Vlastný --data-dir umožňuje napríklad
    # spustiť izolovanú offline ukážku.
    cli.add_argument("--data-dir", type=Path, help="Independent corpus directory (overrides the default Lucene index location)")
    commands = cli.add_subparsers(dest="command", required=True)
    crawl = commands.add_parser("crawl", help="Resume the existing section-limited crawler")
    crawl.add_argument("--config", type=Path, default=ROOT / "configs/corpus.json")
    crawl.add_argument("--max-artists", type=positive)
    crawl.add_argument("--max-pages", type=positive)
    crawl.add_argument("--contact")
    verify = commands.add_parser("verify-pilot")
    verify.add_argument("--min-artists", type=positive, default=20)
    commands.add_parser("extract", help="Verify all HTML hashes and extract the agreed fields using REGEX")
    commands.add_parser("index", help="Explicitly rebuild the own TSV index")
    lucene_index = commands.add_parser("lucene-index", help="Build a PyLucene index from the Spark join")
    lucene_index.add_argument("--joined", type=Path, default=Path("output/consult3-full-outer/joined"),
                              help="Spark joined TSV directory or one joined TSV file (default: output/consult3-full-outer/joined)")
    lucene_search = commands.add_parser("lucene-search", help="Search with BM25, Boolean, phrase and fuzzy queries")
    lucene_search.add_argument("query", nargs="?", default="", help="Lucene query syntax, default field: text")
    lucene_search.add_argument("--limit", type=positive, default=10)
    lucene_search.add_argument("--born-from", type=int, help="Minimum birth year (inclusive)")
    lucene_search.add_argument("--born-to", type=int, help="Maximum birth year (inclusive)")
    lucene_search.add_argument("--range", nargs=3, action="append", default=[], metavar=("FIELD", "MIN", "MAX"),
                               help="Inclusive integer range, e.g. --range debut_year 1970 1980")
    lucene_search.add_argument("--json", action="store_true")
    commands.add_parser("lucene-ui", help="Open the interactive Slovak artist search")
    stats = commands.add_parser("stats", help="Show corpus/index statistics")
    stats.add_argument("--tokens", action="store_true", help="Count cl100k_base tokens of the exact indexed text")
    stats.add_argument("--verify-html", action="store_true", help="Additionally rerun the legacy full HTML audit")
    search = commands.add_parser("search", help="Combine exact AND filters with optional English keywords")
    search.add_argument("query", nargs="?", default="")
    for option, field in FILTERS.items():
        # Číselné filtre sa prekonvertujú na int už v argparse. Textové hodnoty sa neskôr normalizujú
        # pri porovnávaní.
        numeric = field in {"birth_year", "formation_year", "debut_year", "recording_span", "awards"}
        kwargs = {"type": int} if numeric else {}
        if option == "type":
            kwargs["choices"] = ("person", "group")
            kwargs["type"] = normalize
        search.add_argument("--" + option, **kwargs)
    # Používateľ zvolí classic alebo smooth nad tým istým indexom; nová stavba indexu sa pri zmene
    # tejto voľby nespúšťa.
    search.add_argument("--idf", choices=METHODS, default="smooth")
    search.add_argument("--limit", type=positive, default=10)
    search.add_argument("--json", action="store_true", help="Emit searchable fields, URL, and score as JSON")
    show = commands.add_parser("show", help="Show the agreed fields for an artist slug")
    show.add_argument("artist_id")
    show.add_argument("--json", action="store_true")
    compare = commands.add_parser("compare", help="Save both IDF rankings as TSV")
    compare.add_argument("--query", action="append", help="Repeat to override the three demonstration queries")
    compare.add_argument("--limit", type=positive, default=10)
    return cli


# Vyberie iba verejné obsahové polia, ID, zdrojovú URL a skóre. Interné normy a pomocné údaje indexu
# sa do výsledného JSON neprenášajú.
def public_result(result):
    return {key: result[key] for key in ("artist_id", *CONTENT_FIELDS, "source_url", "score") if key in result}


# Vypíše výsledky čitateľne do terminálu. Prázdne profilové údaje preskočí. Pri search skráti
# zobrazený úryvok biografie, pri show zobrazí celý uložený prvý odsek.
def display_results(results, full=False):
    if not results:
        print("No matching results. Check exact filters and indexed keywords.")
    for rank, row in enumerate(results, 1):
        print(f"{rank}. {row['name']} [{row['artist_id']}]" + (f"  score={row['score']:.6f}" if "score" in row else ""))
        for field in CONTENT_FIELDS:
            if field in {"name", "biography"} or row.get(field, "") == "":
                continue
            print(f"   {LABELS[field]}: {row[field]}")
        biography = row.get("biography", "")
        # Toto je iba skrátenie výpisu na približne 360 znakov. V TSV aj indexe zostáva celý povolený
        # prvý HTML odsek.
        if not full and len(biography) > 360:
            biography = biography[:357].rsplit(" ", 1)[0] + "..."
        print(f"   Biography (first paragraph): {biography or 'Not recorded'}")
        print(f"   Source: {row['source_url']}\n")


# Hlavný vstup programu. Nastaví UTF-8, rozparsuje argumenty, spustí zvolenú fázu a preloží známe
# výnimky na správu a návratový kód. Úspech vracia 0, chyba 2 a prerušenie 130.
def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    custom_data = args.data_dir is not None
    if not custom_data:
        args.data_dir = ROOT / "data"
    try:
        if args.command == "crawl":
            from .crawler import Crawler
            from .http import HttpPaused
            config = read_json(args.config)
            if not config:
                raise ValueError(f"Missing configuration: {args.config}")
            if args.contact:
                config["contact"] = args.contact
            try:
                result = Crawler(args.data_dir, config).run(max_artists=args.max_artists, max_pages=args.max_pages)
            except HttpPaused as error:
                raise ValueError(str(error)) from error
        elif args.command == "verify-pilot":
            from .stats import verify_pilot
            result = verify_pilot(args.data_dir, args.min_artists)
        elif args.command == "extract":
            result = extract_corpus(args.data_dir)
        elif args.command == "index":
            result = build_index(args.data_dir)
        elif args.command == "lucene-index":
            from .lucene_index import build_lucene
            index_dir = (args.data_dir if custom_data else args.data_dir / "full-outer") / "lucene"
            result = build_lucene(args.joined, index_dir)
        elif args.command in {"lucene-search", "lucene-ui"}:
            from .lucene_index import LuceneSearch, default_search_index
            index_dir = args.data_dir / "lucene" if custom_data else default_search_index(args.data_dir)
            with LuceneSearch(index_dir) as engine:
                if args.command == "lucene-ui":
                    from .search_ui import run_ui
                    return run_ui(engine)
                hits = engine.search(args.query, args.limit, args.born_from, args.born_to, args.range)
            if args.json:
                print(json.dumps(hits, ensure_ascii=False, indent=2))
            else:
                if not hits:
                    print("No matching artists.")
                for rank, hit in enumerate(hits, 1):
                    name = hit.get("name") or hit["wiki_title"]
                    identifier = hit.get("document_id") or hit["artist_id"]
                    print(f"{rank}. {name} [{identifier}]  BM25={hit['score']:.4f}")
                    if hit.get("wiki_url"):
                        print(f"   {hit.get('genre') or ''}  {hit['wiki_url']}".rstrip())
            return 0
        elif args.command == "compare":
            rows = compare_queries(args.data_dir, args.query or DEFAULT_QUERIES, args.limit)
            result = {"rows": len(rows), "path": str(args.data_dir / "analysis/idf_comparison.tsv")}
        # Oba príkazy používajú existujúci SearchEngine. Tu sa nevolá crawler, extrakcia ani
        # build_index.
        elif args.command in {"search", "show"}:
            engine = SearchEngine(args.data_dir)
            if args.command == "show":
                artist = engine.artists.get(args.artist_id.rstrip("/").rsplit("/", 1)[-1])
                if not artist:
                    raise ValueError(f"Unknown artist: {args.artist_id}")
                results = [artist]
            else:
                # Argparse mení pomlčku v názve voľby na podčiarkovník. Mapovanie získa hodnoty
                # prepínačov a preloží ich na názvy dátových polí.
                filters = {field: getattr(args, option.replace("-", "_")) for option, field in FILTERS.items()}
                results = engine.search(args.query, filters, args.idf, args.limit)
            if args.json:
                print(json.dumps([public_result(row) for row in results], ensure_ascii=False, indent=2))
            else:
                display_results(results, full=args.command == "show")
            return 0
        else:
            from .stats import collect_stats
            # Pri už extrahovanom korpuse sa použijú rozšírené štatistiky. Starší korpus bez extrakcie
            # má iba technický režim collect_stats.
            if (args.data_dir / "extracted/manifest.json").exists():
                result = extended_stats(args.data_dir, args.tokens)
                if args.verify_html:
                    result["legacy_html_audit"] = collect_stats(args.data_dir)
            elif args.tokens:
                raise ValueError("Run extract and index before counting indexed-text tokens")
            else:
                result = collect_stats(args.data_dir)
                write_json(args.data_dir / "stats.json", result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    # Očakávané chyby dostanú stručný text na stderr a nenulový návratový kód pre PowerShell skripty.
    # Nevykoná sa automatické obídenie neplatného indexu.
    except (ValueError, OSError, ImportError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted. Existing HTML is preserved; rerun the interrupted build command.", file=sys.stderr)
        return 130
