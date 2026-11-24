# UKLADANIE: spoločné čítanie JSON a odolné zápisy kontrolných bodov a denníkov.
# JSON je jeden dokument; JSONL je postupnosť samostatných JSON záznamov po riadkoch.
# Kontrolné body sa najskôr zapíšu do .tmp a až hotový súbor nahradí pôvodný.
# flush a fsync odovzdajú dokončený zápis operačnému systému pred premenovaním.

"""Atomic checkpoints and durable UTF-8 response journals."""

import json
import os
import time
from pathlib import Path


# Nahradí pôvodný súbor hotovým dočasným súborom cez os.replace. Pri známych prechodných blokovaniach
# Windows pokus krátko opakuje; iné chyby neukrýva.
def _replace_checkpoint(temporary, path):
    # Windows readers or antivirus can briefly deny an otherwise atomic rename.
    for attempt in range(11):
        try:
            # Premenovanie nahradí cieľ až hotovým súborom. Čitateľ tak nedostane rozpracovanú
            # polovicu nového kontrolného bodu.
            os.replace(temporary, path)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in {5, 32, 33} or attempt == 10:
                raise
            time.sleep(min(0.05 * 2 ** attempt, 0.5))


# Načíta existujúci JSON v UTF-8. Ak cesta neexistuje, vráti dodanú predvolenú hodnotu; poškodený
# existujúci JSON vyvolá chybu.
def read_json(path, default=None):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


# Vytvorí rodičovský priečinok, zapíše celý nový JSON do dočasného súboru a po flush/fsync ho presunie
# na finálnu cestu. ensure_ascii=False zachová čitateľnú diakritiku.
def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    _replace_checkpoint(temporary, path)


# Pred ďalším dopísaním JSONL skontroluje posledný riadok. Platnému záznamu doplní chýbajúci nový
# riadok; nedokončený posledný záznam odstráni. Staršie úplné riadky zostanú zachované.
def _repair_tail(stream):
    stream.seek(0, os.SEEK_END)
    end = stream.tell()
    if not end:
        return
    stream.seek(end - 1)
    if stream.read(1) == b"\n":
        return
    # Read backwards to find only the interrupted final append.
    position, chunks = end, []
    while position:
        size = min(position, 65536)
        position -= size
        stream.seek(position)
        chunk = stream.read(size)
        # Hľadanie od konca číta po blokoch najviac 64 KiB, nie celý rastúci denník. Zaujíma nás iba
        # posledný nedokončený riadok.
        newline = chunk.rfind(b"\n")
        if newline >= 0:
            chunks.insert(0, chunk[newline + 1:])
            position += newline + 1
            break
        chunks.insert(0, chunk)
    try:
        json.loads(b"".join(chunks))
    except (ValueError, UnicodeDecodeError):
        stream.seek(position)
        stream.truncate()
    else:
        stream.seek(0, os.SEEK_END)
        stream.write(b"\n")


# Dopíše jeden trvalo uložený UTF-8 záznam na koniec denníka. Pred zápisom opraví prípadný posledný
# riadok prerušený pádom.
def append_jsonl(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        _repair_tail(stream)
        stream.seek(0, os.SEEK_END)
        stream.write((json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8"))
        stream.flush()
        os.fsync(stream.fileno())


# Prečíta postupnosť JSONL záznamov a preskočí prázdne riadky. Toleruje iba neúplný posledný záznam;
# poškodenie uprostred denníka vyvolá chybu.
def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    lines = path.read_bytes().splitlines()
    records = []
    for number, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except (json.JSONDecodeError, UnicodeDecodeError):
            # Výnimka pri vnútornom riadku je skutočné poškodenie denníka. Iba posledný riadok mohol
            # vzniknúť prerušeným append.
            if number != len(lines) - 1:
                raise
            # The next append repairs this incomplete tail.
    return records


# Rovnako ako write_json bezpečne zapíše ľubovoľné bajty, napríklad pôvodné HTML. Obsah sa
# nekonvertuje na text a späť.
def write_bytes(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    _replace_checkpoint(temporary, path)
