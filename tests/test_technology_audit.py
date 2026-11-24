# TESTY TECHNOLOGICKÉHO AUDITU.
# Zámerne zakázané ukážky vznikajú iba v dočasnom priečinku testu.
# Nie sú súčasťou aplikačného úložiska ani používanou závislosťou.
# Overuje sa obsah kódu a balíkov, nie iba výskyt zakázaného slova v dokumentácii.

import importlib.util
from pathlib import Path
import zipfile

SPEC = importlib.util.spec_from_file_location("technology_audit", Path(__file__).parents[1] / "tools/audit_technologies.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


# Textová zmienka o pandas v komentári sa odlíši od skutočného importu.
def test_audit_distinguishes_source_mentions_from_imports(tmp_path):
    (tmp_path / "safe.py").write_text('# pandas and SQL are prohibited\nimport re\nimport requests\n', encoding="utf-8")
    assert MODULE.audit(tmp_path, strict=True)["passed"]
    (tmp_path / "bad.py").write_text('import pandas as pd\n', encoding="utf-8")
    assert not MODULE.audit(tmp_path, strict=True)["passed"]


# SQL súbor a závislosť mimo povoleného zoznamu musia vyvolať nález.
def test_database_files_and_unknown_dependency_are_rejected(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/hidden.sqlite").write_bytes(b"database")
    (tmp_path / "requirements.txt").write_text("unapproved-package==1.0\n", encoding="utf-8")
    result = MODULE.audit(tmp_path, strict=True)
    assert len(result["findings"]) == 2
    assert not result["passed"]


# Kontrola musí otvoriť aj odovzdávací ZIP a preveriť jeho zdrojové súbory a závislosti.
def test_archive_code_and_dependencies_are_audited(tmp_path):
    with zipfile.ZipFile(tmp_path / "submission.zip", "w") as archive:
        archive.writestr("project.py", "import sqlite3\n")
        archive.writestr("requirements.txt", "nltk==1.0\n")
    result = MODULE.audit(tmp_path, strict=True)
    assert len(result["findings"]) == 2
    assert not result["passed"]


# Dočasný testovací súbor mimo odovzdávaného projektu sa nesmie označiť ako skutočná použitá databáza
# aplikácie.
def test_unshipped_test_scratch_is_not_application_storage(tmp_path):
    scratch = tmp_path / ".verification/example/data"
    scratch.mkdir(parents=True)
    (scratch / "negative-test.sqlite").write_bytes(b"not a real database")
    assert MODULE.audit(tmp_path, strict=True)["passed"]
