"""Generate the consultation report and reconcile independently read TSV counts."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from singerbio.extract import ARTIST_FIELDS
from singerbio.name_keys import name_key, wiki_title_keys
from singerbio.spark_tables import ARTICLE_FIELDS, read_table


def fmt(value):
    return f"{value:,}".replace(",", " ")


def cell(value):
    return str(value if value not in (None, "") else "—").replace("|", "\\|").replace("\n", " ")


WIKI_LABELS = {
    "wiki_genre": "Umožňuje vyhľadať interpretov podľa hudobného štýlu.",
    "wiki_occupation": "Rozlišuje napríklad speváka, skladateľa a producenta.",
    "wiki_years_active": "Zachováva obdobia hudobnej činnosti.",
    "wiki_description": "Poskytuje krátky opis pri vyhľadávaní a kontrole identity.",
    "wiki_instruments": "Hudobné nástroje a spev uvedené v infoboxe.",
    "wiki_father_name": "Meno otca výslovne označeného v infoboxe.",
    "wiki_mother_name": "Meno matky výslovne označenej v infoboxe.",
    "wiki_partners": "Manželia, manželky a partneri s dostupnými údajmi o vzťahu.",
    "wiki_birth_name": "Rodné meno interpreta uvedené v infoboxe.",
}
ORIGINS = ("matched", "singerbio_only", "wiki_only")
EXAMPLE_TITLES = {"matched": "The Alan Parsons Project", "singerbio_only": "ABBA",
                  "wiki_only": "ABBA", "wiki_only_new_name": "Analog Brothers"}


def render(folder, artists):
    (stats,) = read_table(folder / "metrics", "metrics")
    method = stats["matching_method"]
    full = method == "full_outer_verified_artist_identity"
    if not full and method != "independent_display_name_and_wiki_evidence":
        raise ValueError(f"Neznámy spôsob spojenia: {method}")
    scans = list(read_table(folder / "archives", "archives"))
    archive_field, total_field = ("artist_pages", "wiki_artist_pages") if full else ("candidate_pages", "name_candidate_pages")
    if (len({r["archive"] for r in scans}) != len(scans) or len(scans) != stats["archive_count"]
            or sum(r["scanned"] for r in scans) != stats["pages_scanned"]
            or sum(r[archive_field] for r in scans) != stats[total_field]):
        raise ValueError("Počty v archívoch sa líšia od spoločných metrík.")

    with artists.open(encoding="utf-8", newline="") as stream:
        original = {}
        for profile in csv.DictReader(stream, delimiter="\t"):
            if not profile["artist_id"] or profile["artist_id"] in original:
                raise ValueError("Na vstupe sa vyžaduje unikátne neprázdne artist_id.")
            original[profile["artist_id"]] = profile
    roster = {name_key(row["name"]) for row in original.values()}
    evidence = {}
    for candidate in read_table(folder / "candidates", "candidates"):
        key = candidate["name_key"], candidate["wiki_page_id"]
        if key in evidence or key[0] not in roster:
            raise ValueError(f"Neplatný alebo opakovaný kandidát: {key}")
        evidence[key] = (candidate["wiki_artist_type"], candidate["wiki_identity_year"], candidate["wiki_music_evidence"])

    counts, reasons, coverage = Counter(), Counter(), Counter()
    seen_pages = set()
    examples = {}
    for row in read_table(folder / "joined", "joined"):
        aid, pid = row["artist_id"], row["wiki_page_id"]
        origin = "wiki_only" if not aid else ("singerbio_only" if pid is None else "matched")
        if (full and row["row_origin"] != origin) or (not full and origin == "wiki_only"):
            raise ValueError(f"Nesprávne označený pôvod riadka: {aid} / {pid}")
        if row["match_status"] != ("matched" if origin == "matched" else "unmatched"):
            raise ValueError(f"Nesprávny stav spojenia: {aid} / {pid}")
        counts[origin] += 1
        reason = row["match_reason"]
        reasons[reason] += 1
        if aid:
            profile = original.pop(aid, None)
            if profile is None or any((row[k] or "") != v for k, v in profile.items()):
                raise ValueError(f"Neznámy, zmenený alebo opakovaný profil SingerBio: {aid}")
        else:
            if (pid is None or any(row[k] for k in ARTIST_FIELDS) or row["candidate_count"] is not None
                    or reason != "no_accepted_profile"):
                raise ValueError(f"Nekonzistentný samostatný wiki článok: {pid}")
        if pid is not None:
            if pid in seen_pages:
                raise ValueError(f"Dvakrát uložený wiki článok: {pid}")
            seen_pages.add(pid)
            if not row["wiki_music_evidence"] or row["wiki_artist_type"] not in ("person", "group"):
                raise ValueError(f"Wiki článku chýba dôkaz o interpretovi: {pid}")
            coverage.update(k for k in WIKI_LABELS if row[k])
        elif any(row[k] for k in ARTICLE_FIELDS):
            raise ValueError(f"Nepripojený profil má vyplnené polia Wikipédie: {aid}")

        if origin == "matched":
            source_year = row["birth_year" if row["artist_type"] == "person" else "formation_year"]
            wiki_year = row["wiki_identity_year"]
            comparable = bool(re.fullmatch(r"[12]\d{3}", source_year or "")) and wiki_year is not None
            expected_reason = "matched_name_type_year" if comparable else "matched_name_type"
            if (evidence.get((row["name_key"], pid)) != (row["artist_type"], wiki_year, row["wiki_music_evidence"])
                    or row["wiki_artist_type"] != row["artist_type"] or (comparable and str(wiki_year) != source_year)
                    or row["candidate_count"] < 1 or reason != expected_reason):
                raise ValueError(f"Prijatú zhodu nepodporujú kandidáti a údaje oboch zdrojov: {aid}")

        # Keep one deterministic example for each outcome, including genuinely new wiki names.
        category = origin
        if origin == "wiki_only" and roster.isdisjoint(wiki_title_keys(row["wiki_title"])):
            category = "wiki_only_new_name"
        title = row["name"] or row["wiki_title"]
        rank = (title != EXAMPLE_TITLES[category], title, aid or str(pid))
        if category not in examples or rank < examples[category][0]:
            examples[category] = (rank, row)

    if original:
        raise ValueError("Niektoré vstupné profily SingerBio chýbajú v joined TSV.")
    if full and any(pid not in seen_pages for _, pid in evidence):
        raise ValueError("Kandidátsky článok sa stratil z plného spojenia.")
    expected = {"artists": counts["matched"] + counts["singerbio_only"], "matched_artists": counts["matched"],
                "unmatched_artists": counts["singerbio_only"], "unique_wiki_pages": counts["matched"],
                "distinct_profile_name_keys": len(roster)}
    if full:
        expected.update(wiki_only_pages=counts["wiki_only"], wiki_artist_pages=len(seen_pages), output_rows=sum(counts.values()))
    if any(stats[k] != v for k, v in expected.items()):
        raise ValueError(f"Počty z joined TSV sú odlišné od agregácie Sparku: {expected}")
    reason_rows = list(read_table(folder / "match_reasons", "match_reasons"))
    reported = {r["match_reason"]: r["count"] for r in reason_rows}
    if len(reported) != len(reason_rows) or reported != reasons:
        raise ValueError("Dôvody v jednotlivých riadkoch nesúhlasia so súhrnom.")

    scope = (f"prvých najviac {fmt(stats['pages_per_shard'])} stránok každého archívu"
             if stats["pages_per_shard"] else "celý obsah dodaných archívov")
    lines = ["# Konzultácia 3 · Spojenie SingerBio s Wikipédiou", "", f"**Rozsah merania** · {scope}.", ""]
    if full:
        lines += [f"Vo výsledku je **{fmt(stats['output_rows'])} riadkov**. Spark overil spojenie pri "
                  f"**{fmt(counts['matched'])} rôznych wiki článkoch**. "
                  f"Ďalších **{fmt(counts['wiki_only'])} wiki článkov** zostalo samostatne.", "",
                  "Spark vyberá hudobné osoby a skupiny priamo podľa obsahu wiki článkov. "
                  "Do výberu sa tak dostane aj interpret s menom, ktoré úplne chýba v dodanom zozname SingerBio. "
                  "Pri plnom vonkajšom spojení sa článok a profil spoja iba cez overenú dvojicu. "
                  "Ak dvojica neprejde kontrolou, každý zdroj zachová svoj vlastný riadok.", ""]
    else:
        lines += ["**Archívne meranie so spojením zľava.** Tento beh zachováva všetky profily SingerBio. "
                  "Na výpočet výsledkov s nezávislým výberom wiki interpretov spusti nový full outer join.", ""]
    lines += ["| Čo sa počítalo | Výsledok |", "|---|---:|",
              f"| Vstupné archívy | {fmt(stats['archive_count'])} |",
              f"| Prečítané XML elementy `<page>` | {fmt(stats['pages_scanned'])} |",
              f"| Vstupné profily SingerBio | {fmt(stats['artists'])} |",
              f"| Pripojené rôzne wiki články · `matched` | {fmt(counts['matched'])} |",
              f"| Samostatné profily SingerBio · `singerbio_only` | {fmt(counts['singerbio_only'])} |"]
    if full:
        lines += [f"| Samostatné wiki články · `wiki_only` | {fmt(counts['wiki_only'])} |",
                  f"| Všetky rozpoznané wiki články o interpretoch | {fmt(len(seen_pages))} |",
                  f"| Výsledné riadky · súčet troch skupín | {fmt(stats['output_rows'])} |"]
    lines += ["", "## Ako overujem, že profil a článok patria k sebe", "",
              "Porovnám normalizované meno s názvom článku. Ak má titul na konci upresnenie v zátvorke, skúšam aj názov bez neho. "
              "Wiki opis, úvod alebo infobox musia podporovať správny typ interpreta. Pri osobe kontrolujem rok narodenia a pri skupine rok vzniku. "
              "Zhodný rok posilní výber, rozdielne roky vylúčia kandidáta. Pri chýbajúcom roku môžem vybrať jediného vhodného kandidáta. "
              "Viac rovnako silných kandidátov alebo spoločný nárok profilov na rovnaké ID zostane bez potvrdenej zhody. "
              "Odkaz na Wikipédiu zo SingerBio do porovnania nevstupuje.", "",
              "| Dôvod rozhodnutia | Počet riadkov |", "|---|---:|"]
    lines.extend(f"| `{k}` | {fmt(v)} |" for k, v in sorted(reasons.items()))
    lines += ["", "## Ukážka priamo z TSV", "",
              "| Pôvod riadka | Meno SingerBio | Wiki titul | Wiki ID | Rok SingerBio | Rok wiki | Dôvod |",
              "|---|---|---|---:|---:|---:|---|"]
    for kind in (*ORIGINS, "wiki_only_new_name"):
        if kind in examples:
            _, row = examples[kind]
            cells = (row.get("row_origin") or kind, row["name"], row["wiki_title"], row["wiki_page_id"],
                     row["birth_year"] if row["artist_type"] == "person" else row["formation_year"],
                     row["wiki_identity_year"], row["match_reason"])
            lines.append("| " + " | ".join(map(cell, cells)) + " |")
    lines += ["", "## Wiki údaje použiteľné pri vyhľadávaní", "",
              "| Wiki atribút | Význam | Články s hodnotou |", "|---|---|---:|"]
    lines.extend(f"| `{k}` | {description} | {fmt(coverage[k])} |" for k, description in WIKI_LABELS.items())
    lines += ["", "Každé wiki ID vo výsledku sa počíta najviac raz. Prázdne pole znamená, že podporovaný vzor hodnotu nezískal. "
              "Tabuľka `joined` obsahuje výsledné riadky, v `candidates` sú stránky s názvovým kľúčom zhodným s niektorým vstupným profilom. "
              "V `metrics` sú súhrny, v `archives` počty po archívoch a v `match_reasons` počty podľa výsledku. "
              "Wiki interpret s iným umeleckým menom môže zostať samostatným záznamom.", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=Path("output/consult3-full-outer"))
    parser.add_argument("--artists", type=Path, default=Path("data/extracted/artists.tsv"))
    parser.add_argument("--out", type=Path, default=Path("docs/JOIN.md"))
    args = parser.parse_args()
    report = render(args.run, args.artists)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
