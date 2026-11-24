# ROZŠÍRENÁ ŠTATISTIKA: overená extrakcia + index + veľkosti + BPE tokeny.
# Slovné tokeny indexu a BPE tokeny tiktoken sú dva odlišné počty.
# REGEX tokeny slúžia na TF-IDF; cl100k_base slúži na bonusovú štatistiku.
# Do oboch vstupuje rovnaký povolený text, pri biografii len jeho prvý odsek.

"""Measured corpus/index statistics and BPE counts of the exact indexed text."""
from datetime import datetime, timezone
from importlib.metadata import version
import os
from pathlib import Path

from .extract import digest_file, read_tsv, write_tsv
from .index import check_extraction, indexed_text
from .storage import read_json, write_json


# Vráti a uloží analysis_stats.json. Základ vezme z overeného manifestu extrakcie a doplní uložený
# index a veľkosti odvodených súborov. Pri count_tokens=True prepočíta BPE po profiloch; inak použije
# platný už uložený súhrn.
def extended_stats(data_dir, count_tokens=False):
    directory = Path(data_dir)
    # Kópia manifestu zachová pôvodné počty z overenej extrakcie; nečíta sa opäť celý viacgigabajtový
    # korpus.
    result = dict(check_extraction(directory))
    result["index"] = read_json(directory / "index/manifest.json")
    result["measured_at"] = datetime.now(timezone.utc).isoformat()
    result["size_definition"] = "Sum of actual file lengths in bytes (not Windows allocated cluster size)"
    # Desiatkové GB používajú miliardu bajtov, GiB používa 1024 na tretiu. Ide o dĺžku súborov, nie
    # alokované diskové klastre.
    result["raw_html_gb_decimal"] = result["raw_html_bytes"] / 1_000_000_000
    result["raw_html_gib"] = result["raw_html_bytes"] / 1024 ** 3
    result["derived_bytes"] = {name: sum(p.stat().st_size for p in (directory / name).rglob("*") if p.is_file())
                               for name in ("extracted", "index")}
    if count_tokens:
        import tiktoken
        # Keep the vocabulary cache with the project for reproducible offline runs.
        cache = directory / "tokenizer_cache"
        cache.mkdir(exist_ok=True)
        os.environ["TIKTOKEN_CACHE_DIR"] = str(cache.absolute())
        # Používa sa konkrétne pomenované kódovanie, aby bol počet reprodukovateľný. Jeho slovník sa
        # uchováva v lokálnej cache korpusu.
        encoding = tiktoken.get_encoding("cl100k_base")
        rows = []
        for artist in read_tsv(directory / "extracted/artists.tsv"):
            # Rovnaký vstup ako v index.py: iba CONTENT_FIELDS. URL a hash sa nepočítajú, neskoršie
            # odseky biografie už v extrahovaných dátach nie sú.
            text = indexed_text(artist)
            # encode rozdelí text na BPE tokeny a len ich spočíta. Každý profil dostane vlastný riadok
            # tokens.tsv.
            rows.append({"artist_id": artist["artist_id"], "tiktoken_tokens": len(encoding.encode(text, disallowed_special=()))})
        (directory / "analysis").mkdir(exist_ok=True)
        write_tsv(directory / "analysis/tokens.tsv", ("artist_id", "tiktoken_tokens"), rows)
        token_summary = {"encoding": "cl100k_base", "tiktoken_version": version("tiktoken"), "documents": len(rows),
                         "total": sum(r["tiktoken_tokens"] for r in rows),
                         "input": "Exact indexed_text field allowlist; only first biography p; no technical metadata",
                         "artists_tsv_sha256": result["artists_tsv_sha256"]}
        write_json(directory / "analysis/token_summary.json", token_summary)
    else:
        token_summary = read_json(directory / "analysis/token_summary.json")
    # Starý súčet tokenov možno použiť iba vtedy, keď vznikol z presne rovnakej tabuľky interpretov.
    if token_summary and token_summary["artists_tsv_sha256"] == result["artists_tsv_sha256"]:
        result["bpe_tokens"] = token_summary
    # Aj príkaz stats ukladá aktualizovaný súhrn. Tento modul preto nie je iba formátovač výpisu.
    write_json(directory / "analysis_stats.json", result)
    return result
