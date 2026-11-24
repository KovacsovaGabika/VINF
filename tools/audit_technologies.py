# POMOCNÁ STATICKÁ KONTROLA POVOLENÝCH TECHNOLÓGIÍ.
# AST odlíši skutočný import od zmienky v komentári alebo dokumentácii.
# Kontrolujú sa aj requirements, pyproject, databázové prípony a obsah odovzdávacieho ZIP.
# --environment preverí nainštalované balíky. --strict vyžaduje povolený zoznam.
# Bez --output sa výsledok iba vypíše; s --output sa uloží JSON protokol.

"""Static and environment audit; no source files are executed during inspection."""
import argparse
import ast
import importlib.metadata
import json
import re
import sys
import tomllib
import zipfile
from pathlib import Path

FORBIDDEN = {"pandas", "nltk", "sqlite", "sqlite3", "sqlalchemy", "psycopg", "psycopg2", "pymysql", "mysql", "duckdb", "pyodbc", "sqlmodel", "peewee", "asyncpg", "aiosqlite"}
ALLOWED_EXTERNAL = {"requests", "tiktoken", "pytest", "reportlab", "singerbio"}
ALLOWED_PACKAGES = {"requests", "urllib3", "certifi", "charset-normalizer", "idna", "tiktoken", "regex", "pytest", "pluggy", "packaging", "iniconfig", "pygments", "colorama", "pip", "setuptools", "wheel", "singerbio-html-crawler"}
SKIP = {".venv", "__pycache__", ".pytest_cache", ".verification", ".buildtmp", "data", "backups", "previews", "singerbio_html_crawler.egg-info"}
DATABASE_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".sql"}


# Prečíta deklarované závislosti z TOML alebo requirements. Názov balíka normalizuje a prípadný zákaz
# alebo nepovolený balík pridá do spoločného zoznamu findings.
def inspect_dependencies(label, source, strict, findings):
    if label.endswith("pyproject.toml"):
        config = tomllib.loads(source)
        requirements = list(config.get("project", {}).get("dependencies", []))
        requirements += list(config.get("build-system", {}).get("requires", []))
        for group in config.get("project", {}).get("optional-dependencies", {}).values():
            requirements += group
    else:
        requirements = [line.strip() for line in source.splitlines() if line.strip() and not line.lstrip().startswith(("#", "-"))]
    for requirement in requirements:
        match = re.match(r"([A-Za-z0-9_.-]+)", requirement)
        if not match:
            continue
        name = match[1].lower().replace("_", "-")
        if name in FORBIDDEN or strict and name not in ALLOWED_PACKAGES | {"reportlab"}:
            findings.append({"file": label, "dependency": requirement})


# Rozparsuje zdroj ako Python AST bez jeho vykonania. Zaujímajú ho uzly import a absolútne from
# import; relatívne importy patria do vlastného balíka.
def inspect_source(label, source, strict, findings, extras):
    # Zdroj sa len syntakticky číta. Audit nespustí cudzie funkcie a obyčajný text napríklad o pandas
    # nepovažuje za jeho použitie.
    tree = ast.parse(source, filename=label)
    for node in ast.walk(tree):
        names = ([item.name for item in node.names] if isinstance(node, ast.Import)
                 else [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else [])
        for name in names:
            root = name.split(".")[0]
            entry = {"file": label, "line": node.lineno, "import": name}
            if root in FORBIDDEN:
                findings.append(entry)
            elif root not in sys.stdlib_module_names | ALLOWED_EXTERNAL | {"__future__"}:
                extras.append(entry)
                if strict:
                    findings.append(entry)


# Prejde súbory projektu, povolené zdroje aj odovzdávací archív. Obnoviteľné prostredia a testovacie
# pomocné priečinky vynechá; SQL artefakty v dátach naďalej kontroluje. Vráti štruktúrovaný výsledok a
# zoznam problémov.
def audit(root, strict=False, environment=False):
    root = Path(root)
    findings, extras, errors, files = [], [], [], []
    for path in sorted(root.rglob("*")):
        parts = set(path.relative_to(root).parts)
        if parts & SKIP:
            if "data" in parts and not parts & (SKIP - {"data"}) and path.suffix.lower() in DATABASE_SUFFIXES and path.is_file():
                findings.append({"file": path.relative_to(root).as_posix(), "reason": "SQL/database artifact"})
            continue
        if not path.is_file():
            continue
        label = path.relative_to(root).as_posix()
        try:
            if path.suffix == ".py":
                inspect_source(label, path.read_text(encoding="utf-8-sig"), strict, findings, extras)
                files.append(label)
            elif (path.name.startswith("requirements") and path.suffix == ".txt") or path.name == "pyproject.toml":
                source = path.read_text(encoding="utf-8-sig")
                inspect_dependencies(label, source, strict, findings)
                files.append(label)
            elif path.suffix.lower() in DATABASE_SUFFIXES:
                findings.append({"file": label, "reason": "SQL/database artifact"})
            elif path.suffix == ".zip" and "submission" in path.name.lower():
                # Nestačí preveriť pracovný priečinok: odovzdávaný ZIP môže obsahovať starší alebo iný
                # kód, preto sa kontroluje samostatne.
                with zipfile.ZipFile(path) as archive:
                    for name in archive.namelist():
                        if name.endswith(".py"):
                            inspect_source(label + "!" + name, archive.read(name).decode("utf-8-sig"), strict, findings, extras)
                        elif Path(name).suffix.lower() in DATABASE_SUFFIXES:
                            findings.append({"file": label + "!" + name, "reason": "SQL/database artifact"})
                        elif Path(name).name.startswith("requirements") and name.endswith(".txt") or name.endswith("pyproject.toml"):
                            inspect_dependencies(label + "!" + name, archive.read(name).decode("utf-8-sig"), strict, findings)
        except (OSError, SyntaxError, UnicodeError, zipfile.BadZipFile) as error:
            errors.append({"file": label, "error": str(error)})
    packages = sorted(d.metadata["Name"] for d in importlib.metadata.distributions()) if environment else []
    unexpected = [p for p in packages if p.lower().replace("_", "-") not in ALLOWED_PACKAGES]
    return {"passed": not findings and not errors and not (strict and unexpected),
            "strict_allowlist": strict, "files_checked": len(files), "findings": findings,
            "additional_external_imports": extras, "errors": errors,
            "environment_packages": packages, "unexpected_environment_packages": unexpected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--environment", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = audit(args.root, args.strict, args.environment)
    output = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    print(output)
    sys.exit(0 if result["passed"] else 1)
