"""Persistance SQLite et migrations."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

# Une migration publiée ne doit plus être modifiée : en ajouter une nouvelle.
MIGRATIONS: list[tuple[str, ...]] = [
    (
        """CREATE TABLE services (
            id TEXT PRIMARY KEY,
            slug TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            icon TEXT NOT NULL DEFAULT 'server',
            kind TEXT NOT NULL CHECK (kind IN ('stdio', 'http', 'sse')),
            command TEXT NOT NULL DEFAULT '',
            args TEXT NOT NULL DEFAULT '[]',
            cwd TEXT NOT NULL DEFAULT '',
            env TEXT NOT NULL DEFAULT '{}',
            secret_env TEXT NOT NULL DEFAULT '[]',
            url TEXT NOT NULL DEFAULT '',
            port INTEGER NOT NULL UNIQUE,
            endpoint TEXT NOT NULL DEFAULT '/mcp',
            auth_required INTEGER NOT NULL DEFAULT 1,
            autostart INTEGER NOT NULL DEFAULT 0,
            auto_restart INTEGER NOT NULL DEFAULT 1,
            companion_port INTEGER,
            companion_label TEXT NOT NULL DEFAULT '',
            wanted INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )""",
        "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        """CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            level TEXT NOT NULL,
            source TEXT NOT NULL,
            service_id TEXT,
            message TEXT NOT NULL
        )""",
        "CREATE INDEX events_service ON events (service_id, id)",
        """CREATE TABLE api_keys (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            prefix TEXT NOT NULL,
            hash TEXT NOT NULL UNIQUE,
            service_id TEXT REFERENCES services(id) ON DELETE CASCADE,
            created_at REAL NOT NULL,
            last_used_at REAL,
            revoked_at REAL
        )""",
        """CREATE TABLE clients (
            id TEXT PRIMARY KEY,
            service_id TEXT NOT NULL REFERENCES services(id) ON DELETE CASCADE,
            key_id TEXT,
            name TEXT NOT NULL,
            version TEXT NOT NULL DEFAULT '',
            first_seen REAL NOT NULL,
            last_seen REAL NOT NULL,
            requests INTEGER NOT NULL DEFAULT 0
        )""",
        """CREATE TABLE tunnels (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            provider TEXT NOT NULL,
            service_id TEXT REFERENCES services(id) ON DELETE CASCADE,
            hostname TEXT NOT NULL DEFAULT '',
            autostart INTEGER NOT NULL DEFAULT 0,
            wanted INTEGER NOT NULL DEFAULT 0,
            last_url TEXT NOT NULL DEFAULT '',
            last_started_at REAL,
            created_at REAL NOT NULL
        )""",
        """CREATE TABLE ai_exchanges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            task TEXT NOT NULL,
            prompt TEXT NOT NULL,
            answer TEXT NOT NULL,
            response_id TEXT NOT NULL DEFAULT ''
        )""",
    ),
]


class Database:
    """Accès sérialisé à SQLite. Les requêtes sont courtes et locales."""

    def __init__(self, path: Path | str):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        self._db.execute("PRAGMA foreign_keys = ON")
        self._migrate()
        if str(path) != ":memory:":
            Path(path).chmod(0o600)

    @property
    def version(self) -> int:
        return self._db.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self) -> None:
        current = self.version
        if current > len(MIGRATIONS):
            raise RuntimeError(
                f"La base (version {current}) provient d'une version plus récente de l'application."
            )
        for number, statements in enumerate(MIGRATIONS[current:], start=current + 1):
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for statement in statements:
                    self._db.execute(statement)
                self._db.execute(f"PRAGMA user_version = {number}")
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, tuple(params))

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(sql, tuple(params)).fetchone()
        return dict(row) if row else None

    def insert(self, table: str, values: dict[str, Any]) -> None:
        columns = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        self.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", values.values())

    def update(self, table: str, row_id: str, values: dict[str, Any]) -> None:
        assignments = ", ".join(f"{column} = ?" for column in values)
        self.execute(f"UPDATE {table} SET {assignments} WHERE id = ?", (*values.values(), row_id))

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE key = ?", (key,))
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value)),
        )

    def close(self) -> None:
        with self._lock:
            self._db.close()
