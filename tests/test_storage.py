# TESTY ODOLNOSTI ZÁPISU KONTROLNÝCH BODOV VO WINDOWS.
# monkeypatch nahradí premenovanie alebo čakanie a simuluje presné chyby systému.
# Pôvodný kontrolný bod musí zostať celý aj pri trvalom blokovaní nového zápisu.

import pytest

from singerbio import storage


# Pripraví PermissionError s konkrétnym Windows kódom na odlíšenie prechodného zámku od iných chýb.
def windows_lock_error():
    error = PermissionError("checkpoint is temporarily open in another reader")
    error.winerror = 32
    return error


@pytest.mark.parametrize("writer,value", [(storage.write_json, {"target_bytes": 7000000000}),
                                        (storage.write_bytes, b"original HTML")])
# Krátkodobý zámok vyvolá opakovanie premenovania a nový kontrolný bod sa nakoniec úspešne uloží.
def test_checkpoint_survives_transient_windows_lock(tmp_path, monkeypatch, writer, value):
    target = tmp_path / "checkpoint"
    target.write_bytes(b"previous checkpoint")
    original_replace = storage.os.replace
    calls = []

    def replace(source, destination):
        calls.append(True)
        if len(calls) <= 2:
            assert target.read_bytes() == b"previous checkpoint"
            raise windows_lock_error()
        original_replace(source, destination)

    monkeypatch.setattr(storage.os, "replace", replace)
    monkeypatch.setattr(storage.time, "sleep", lambda seconds: None)
    writer(target, value)
    assert len(calls) == 3
    if writer is storage.write_json:
        assert storage.read_json(target) == value
    else:
        assert target.read_bytes() == value
    assert not target.with_name("checkpoint.tmp").exists()


# Po vyčerpaní pokusov sa chyba odovzdá a pôvodný kontrolný bod zostane zachovaný.
def test_persistent_lock_keeps_previous_checkpoint(tmp_path, monkeypatch):
    target = tmp_path / "checkpoint.json"
    target.write_bytes(b"previous checkpoint")
    calls = []

    def replace(source, destination):
        calls.append(True)
        raise windows_lock_error()

    monkeypatch.setattr(storage.os, "replace", replace)
    monkeypatch.setattr(storage.time, "sleep", lambda seconds: None)
    with pytest.raises(PermissionError):
        storage.write_json(target, {"new": "checkpoint"})
    assert len(calls) == 11
    assert target.read_bytes() == b"previous checkpoint"
    assert storage.read_json(target.with_name("checkpoint.json.tmp")) == {"new": "checkpoint"}


# Iná chyba oprávnenia sa nesmie mylne považovať za prechodný zámok a opakovane čakať.
def test_other_permission_errors_fail_immediately(tmp_path, monkeypatch):
    def replace(source, destination):
        raise PermissionError("unrelated permission failure")

    def unexpected_wait(seconds):
        pytest.fail("Do not retry unrelated permission errors")

    monkeypatch.setattr(storage.os, "replace", replace)
    monkeypatch.setattr(storage.time, "sleep", unexpected_wait)
    with pytest.raises(PermissionError):
        storage.write_json(tmp_path / "checkpoint.json", {"new": "checkpoint"})
