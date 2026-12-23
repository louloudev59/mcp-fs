"""SQLite, journal et clés d'accès."""

import sqlite3

import pytest

from localmcp.database import MIGRATIONS, Database


def test_migrations_and_persistence(tmp_path):
    path = tmp_path / "base.sqlite3"
    first = Database(path)
    first.set_setting("theme", {"dense": True})
    first.close()

    second = Database(path)
    assert second.version == len(MIGRATIONS)
    assert second.get_setting("theme") == {"dense": True}
    assert path.stat().st_mode & 0o777 == 0o600
    second.close()


def test_newer_database_is_refused(tmp_path):
    path = tmp_path / "base.sqlite3"
    raw = sqlite3.connect(path)
    raw.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
    raw.close()
    with pytest.raises(RuntimeError, match="plus récente"):
        Database(path)


async def test_journal_masks_secrets_and_filters(core):
    core.journal.redact.add("valeur-tres-secrete")
    core.journal.log("INFO", "app", "jeton valeur-tres-secrete")
    core.journal.log("ERROR", "tunnel", "Authorization: Bearer abcdef123456")
    core.journal.log("DEBUG", "app", "\x1b[31mapi_key=xyz987654\x1b[0m")

    text = " ".join(event["message"] for event in core.journal.list())
    for secret in ("valeur-tres-secrete", "abcdef123456", "xyz987654", "\x1b"):
        assert secret not in text
    assert len(core.journal.list(level="ERROR")) == 1
    assert len(core.journal.list(source="tunnel")) == 1
    assert len(core.journal.list(search="JETON")) == 1

    core.journal.clear()
    assert core.journal.list() == []


async def test_keys_are_hashed_scoped_and_revocable(core):
    first, second = core.add_stdio(name="Un"), core.add_stdio(name="Deux")
    key, raw = core.keys.create("Client", first["id"])

    stored = core.db.one("SELECT * FROM api_keys WHERE id = ?", (key["id"],))
    assert raw not in str(stored)
    assert "hash" not in key
    assert core.keys.verify(raw, first["id"])
    assert core.keys.verify(raw, second["id"]) is None
    assert core.keys.get(key["id"])["last_used_at"]

    rotated, new_raw = core.keys.rotate(key["id"])
    assert core.keys.verify(raw, first["id"]) is None
    assert core.keys.verify(new_raw, first["id"])
    core.keys.revoke(rotated["id"])
    assert core.keys.verify(new_raw, first["id"]) is None
