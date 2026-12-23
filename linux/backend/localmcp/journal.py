"""Journal centralisé : masquage des secrets, persistance et diffusion."""

from __future__ import annotations

import re
import time
from typing import Any

from .database import Database
from .events import EventBus

LEVELS = ("DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR")
SOURCES = ("service", "tunnel", "routing", "app", "test")
MAX_MESSAGE = 4000
MAX_EVENTS = 20_000
PURGE_EVERY = 500

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
SECRET_PATTERNS = (
    re.compile(r"(?i)(\bbearer\s+)[^\s\"',;]+"),
    re.compile(
        r"(?i)([\"']?(?:x-api-key|api[_-]?key|authtoken|access[_-]?token|refresh[_-]?token|"
        r"session[_-]?token|password|passwd|secret|cookie)[\"']?\s*[:=]\s*[\"']?)[^\s\"',;}]+"
    ),
    re.compile(r"\b(lmcp_)[A-Za-z0-9_-]{8,}"),
    re.compile(r"\b(eyJ)[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"),
)


class Redactor:
    """Masque les secrets connus et les formats de secrets courants."""

    def __init__(self) -> None:
        self._values: set[str] = set()

    def add(self, value: str | None) -> None:
        if value and len(value) >= 6:
            self._values.add(value)

    def __call__(self, text: str) -> str:
        for value in sorted(self._values, key=len, reverse=True):
            text = text.replace(value, "***")
        for pattern in SECRET_PATTERNS:
            text = pattern.sub(r"\1***", text)
        return text


class Journal:
    def __init__(self, db: Database, bus: EventBus):
        self._db = db
        self._bus = bus
        self._since_purge = 0
        self.redact = Redactor()

    def log(
        self, level: str, source: str, message: str, service_id: str | None = None
    ) -> dict[str, Any]:
        if level not in LEVELS or source not in SOURCES:
            raise ValueError(f"Niveau ou source de journal inconnu : {level}, {source}")
        text = self.redact(ANSI.sub("", message)).strip()
        if len(text) > MAX_MESSAGE:
            text = text[:MAX_MESSAGE] + " […]"
        event: dict[str, Any] = {
            "ts": time.time(),
            "level": level,
            "source": source,
            "service_id": service_id,
            "message": text,
        }
        cursor = self._db.execute(
            "INSERT INTO events (ts, level, source, service_id, message) VALUES (?, ?, ?, ?, ?)",
            event.values(),
        )
        event["id"] = cursor.lastrowid
        self._purge()
        self._bus.publish("log", event)
        return event

    def _purge(self) -> None:
        self._since_purge += 1
        if self._since_purge >= PURGE_EVERY:
            self._since_purge = 0
            self._db.execute(
                "DELETE FROM events WHERE id <= (SELECT MAX(id) FROM events) - ?", (MAX_EVENTS,)
            )

    def list(
        self,
        *,
        service_id: str | None = None,
        source: str | None = None,
        level: str | None = None,
        search: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        conditions, params = [], []
        for column, value in (("service_id", service_id), ("source", source), ("level", level)):
            if value:
                conditions.append(f"{column} = ?")
                params.append(value)
        if search:
            conditions.append("instr(lower(message), lower(?)) > 0")
            params.append(search)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.append(max(1, min(limit, 5000)))
        rows = self._db.all(f"SELECT * FROM events {where} ORDER BY id DESC LIMIT ?", params)
        return rows[::-1]

    def clear(self) -> None:
        self._db.execute("DELETE FROM events")
        self._bus.publish("log_cleared", None)
