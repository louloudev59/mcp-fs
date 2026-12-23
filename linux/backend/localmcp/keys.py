"""Clés d'accès aux services MCP. Seule leur empreinte est conservée."""

from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from typing import Any

from .database import Database

PREFIX = "lmcp_"
PUBLIC_COLUMNS = "id, name, prefix, service_id, created_at, last_used_at, revoked_at"
LAST_USED_PRECISION = 10  # secondes : évite une écriture par requête


def digest(raw: str) -> str:
    # La clé contient 256 bits aléatoires : SHA-256 suffit, sans hachage lent.
    return hashlib.sha256(raw.encode()).hexdigest()


class KeyManager:
    def __init__(self, db: Database):
        self._db = db

    def create(self, name: str, service_id: str | None = None) -> tuple[dict[str, Any], str]:
        """Crée une clé et renvoie (métadonnées, valeur). La valeur n'est plus récupérable ensuite."""
        name = name.strip()
        if not name:
            raise ValueError("Donne un nom à la clé.")
        if service_id and not self._db.one("SELECT id FROM services WHERE id = ?", (service_id,)):
            raise ValueError("Service inconnu.")
        raw = PREFIX + secrets.token_urlsafe(32)
        key_id = uuid.uuid4().hex
        self._db.insert(
            "api_keys",
            {
                "id": key_id,
                "name": name[:80],
                "prefix": raw[:10],
                "hash": digest(raw),
                "service_id": service_id,
                "created_at": time.time(),
            },
        )
        return self.get(key_id), raw

    def get(self, key_id: str) -> dict[str, Any]:
        key = self._db.one(f"SELECT {PUBLIC_COLUMNS} FROM api_keys WHERE id = ?", (key_id,))
        if not key:
            raise KeyError("Clé inconnue.")
        return key

    def list(self) -> list[dict[str, Any]]:
        return self._db.all(f"SELECT {PUBLIC_COLUMNS} FROM api_keys ORDER BY created_at DESC")

    def rename(self, key_id: str, name: str) -> dict[str, Any]:
        self.get(key_id)
        if not name.strip():
            raise ValueError("Donne un nom à la clé.")
        self._db.update("api_keys", key_id, {"name": name.strip()[:80]})
        return self.get(key_id)

    def revoke(self, key_id: str) -> dict[str, Any]:
        if self.get(key_id)["revoked_at"] is None:
            self._db.update("api_keys", key_id, {"revoked_at": time.time()})
        return self.get(key_id)

    def rotate(self, key_id: str) -> tuple[dict[str, Any], str]:
        """Remplace une clé : la nouvelle est créée avant la révocation de l'ancienne."""
        old = self.get(key_id)
        if old["revoked_at"] is not None:
            raise ValueError("Cette clé est déjà révoquée.")
        created = self.create(old["name"], old["service_id"])
        self.revoke(key_id)
        return created

    def verify(self, raw: str, service_id: str) -> dict[str, Any] | None:
        """Renvoie la clé si elle est valide pour ce service."""
        if not raw.startswith(PREFIX):
            return None
        key = self._db.one(
            f"SELECT {PUBLIC_COLUMNS} FROM api_keys WHERE hash = ? AND revoked_at IS NULL "
            "AND (service_id IS NULL OR service_id = ?)",
            (digest(raw), service_id),
        )
        if key and time.time() - (key["last_used_at"] or 0) > LAST_USED_PRECISION:
            self._db.update("api_keys", key["id"], {"last_used_at": time.time()})
        return key
