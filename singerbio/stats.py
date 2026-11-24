# TECHNICKÉ ŠTATISTIKY PÔVODNÉHO ZBERU A OVERENIE PILOTNEJ VZORKY.
# collect_stats prepočíta uložené súbory a HTTP denník bez obsahovej extrakcie.
# verify_pilot navyše overí minimálnu vzorku a zaznamená povolenie pokračovať.
# Rozšírené štatistiky extrakcie, indexu a BPE tokenov sú v analysis.py.

"""Read-only, verified technical statistics; no entity extraction or index."""

from collections import Counter
from datetime import datetime
from pathlib import Path

from .crawler import HTML_MIMES, RULES_VERSION, crawl_lock, decode_page, verified_bytes
from .http import utc_now
from .links import ORIGIN, normalize_url, valid_page
from .storage import read_json, read_jsonl, write_json


# Z aktuálneho denníka načíta posledný záznam každej stránky a overí uložené HTML. Vráti počty, bajty,
# chyby, duplicity, stav fronty a audit HTTP odstupov. Samotná funkcia výsledok neukladá.
def collect_stats(data_dir):
    directory = Path(data_dir).resolve()
    state = read_json(directory / "frontier.json", {})
    journal = read_jsonl(directory / "crawl_metadata.jsonl")
    latest = {row["canonical_url"]: row for row in journal if row.get("event") == "page"}
    pages, invalid = [], []
    for row in latest.values():
        if row.get("source_origin") != ORIGIN or row.get("rules_version") != RULES_VERSION:
            raise ValueError("Foreign response journal")
        if verified_bytes(directory, row) is None:
            invalid.append(row["url"])
        else:
            pages.append(row)
    # Relevantnosť znamená platný profil interpreta. Počítanie podľa hashu nezahrnie obsahové
    # duplicity viackrát do cieľového objemu.
    unique_artists = {}
    for row in pages:
        if row.get("relevant") and row.get("valid") and row["status"] == 200 and row.get("mime") in HTML_MIMES:
            unique_artists.setdefault(row["sha256"], row)
    attempts = read_jsonl(directory / "http_attempts.jsonl")
    audit = [(datetime.fromisoformat(after["started_at"]).timestamp(), before["next_allowed_at"],
              datetime.fromisoformat(before["finished_at"]).timestamp())
             # Každá dvojica predstavuje dva susedné HTTP pokusy. Porovnáva sa začiatok ďalšieho s
             # koncom a povoleným časom predchádzajúceho.
             for before, after in zip(attempts, attempts[1:])]
    size = sum(row["bytes"] for row in unique_artists.values())
    target = int(state.get("target_bytes", 7000000000))
    return {"generated_at": utc_now(), "source_origin": ORIGIN, "quota_definition": "Unique original decompressed artist HTML response bytes",
            "target_bytes": target, "target_reached": size >= target,
            "unique_artist_pages": len(unique_artists), "artist_html_bytes": size,
            "artist_html_mb": round(size / 1000000, 3), "saved_page_urls": len(pages),
            "genre_pages": sum(row.get("valid") and row["kind"] == "genre" for row in pages),
            "error_pages": sum(not row.get("valid") for row in pages),
            "duplicate_content_pages": sum(bool(row.get("duplicate_of")) for row in pages),
            "redirect_aliases": sum(row.get("event") == "alias" for row in journal),
            "invalid_saved_files": invalid, "http_attempts_including_robots": len(attempts),
            "status_counts": dict(Counter(str(row["status"]) for row in attempts)),
            "section_counts": dict(Counter(row["section"] for row in pages)),
            "pending": len(state.get("pending", [])), "running": state.get("running", False),
            "phase": state.get("phase"), "stop_reason": state.get("stop_reason"),
            "pause_reason": state.get("pause_reason"), "pilot_verified": state.get("pilot_verified", False),
            "delay_seconds": state.get("delay_seconds", 1),
            "rate_limit_audit": {"checked_transitions": len(audit),
                "all_requests_after_next_allowed": all(start >= allowed for start, allowed, _ in audit),
                "minimum_seconds_after_previous_finish": min((start - finish for start, _, finish in audit), default=None)}}


# Pod zámkom korpusu overí zastavený pilotný zber: dostatok unikátnych profilov, počiatočné stránky,
# prechod na ďalších interpretov a žánre aj povolené GET s odstupmi. Pri úspechu zapíše pilot_verified
# a výsledok kontroly.
def verify_pilot(data_dir, min_artists=20):
    if min_artists < 1:
        raise ValueError("Pilot minimum must be positive")
    directory = Path(data_dir).resolve()
    with crawl_lock(directory):
        state = read_json(directory / "frontier.json")
        if state is None or state.get("running"):
            raise ValueError("Pilot must have a saved, stopped frontier")
        stats = collect_stats(directory)
        if stats["invalid_saved_files"] or stats["unique_artist_pages"] < min_artists:
            raise ValueError(f"Pilot needs {min_artists} valid unique artists; saved {stats['unique_artist_pages']}")
        if not stats["rate_limit_audit"]["all_requests_after_next_allowed"]:
            raise ValueError("Pilot HTTP cooldown audit failed")
        minimum_gap = stats["rate_limit_audit"]["minimum_seconds_after_previous_finish"]
        # Pilot musí reálne preukázať aspoň sekundový odstup, nestačí iba hodnota nastavená v
        # konfigurácii.
        if minimum_gap is None or minimum_gap < 1:
            raise ValueError("Pilot must demonstrate the one-second HTTP gap")
        for attempt in read_jsonl(directory / "http_attempts.jsonl"):
            if attempt.get("method") != "GET" or (attempt["url"] != ORIGIN + "/robots.txt" and normalize_url(attempt["url"]) is None):
                raise ValueError("Pilot contains an out-of-scope HTTP attempt")
        journal = [row for row in read_jsonl(directory / "crawl_metadata.jsonl") if row.get("event") == "page"]
        by_url = {alias: row for row in journal for alias in row.get("aliases", [])}
        for seed in state["seed_urls"]:
            if seed not in by_url or not by_url[seed].get("valid"):
                raise ValueError(f"Pilot seed did not produce valid HTML: {seed}")
        sections = set()
        for row in journal:
            if not row.get("valid"):
                continue
            content = verified_bytes(directory, row)
            text, _, _ = decode_page(content, row["content_type"], row["encoding"])
            if not valid_page(text, row["final_url"]):
                raise ValueError(f"Pilot structure verification failed: {row['url']}")
            sections.add(row["section"])
        if "seed" not in sections or not sections.intersection({"debuted_around", "similar_artists", "most_famous_artists", "more_artists"}):
            raise ValueError("Pilot did not demonstrate traversal beyond its seeds")
        if stats["genre_pages"] < 1:
            raise ValueError("Pilot did not verify an artist-to-genre HTML link")
        # Až po všetkých kontrolách vznikne trvalé potvrdenie pilotu. Skript run_corpus.ps1 ho používa
        # pri rozhodovaní o pokračovaní zberu.
        state["pilot_verified"] = True
        state["pilot_verified_at"] = utc_now()
        write_json(directory / "frontier.json", state)
        stats.update(pilot_verified=True, pilot_verified_at=state["pilot_verified_at"])
        write_json(directory / "pilot_verification.json", stats)
        return {"pilot_verified": True, "artist_pages": stats["unique_artist_pages"],
                "genre_pages": stats["genre_pages"], "artist_html_bytes": stats["artist_html_bytes"]}
