"""Stockage des secrets dans le trousseau du système."""

from __future__ import annotations

import asyncio
from typing import Any, Protocol


class SecretError(RuntimeError):
    """Le trousseau est absent, verrouillé ou a refusé l'opération."""


class SecretStore(Protocol):
    async def get(self, name: str) -> str | None: ...
    async def set(self, name: str, value: str) -> None: ...
    async def delete(self, name: str) -> None: ...


class KeyringStore:
    """Service Secret de freedesktop (GNOME Keyring), par libsecret."""

    def __init__(self) -> None:
        self._schema: Any = None

    def _load(self) -> Any:
        try:
            import gi

            gi.require_version("Secret", "1")
            from gi.repository import Secret
        except (ImportError, ValueError) as error:
            raise SecretError(
                "libsecret est indisponible : installe python3-gi et gir1.2-secret-1."
            ) from error
        if self._schema is None:
            self._schema = Secret.Schema.new(
                "org.localmcp.Connector",
                Secret.SchemaFlags.NONE,
                {"name": Secret.SchemaAttributeType.STRING},
            )
        return Secret

    async def _call(self, operation: str, name: str, value: str = "") -> Any:
        def run() -> Any:
            secret = self._load()
            attributes = {"name": name}
            try:
                if operation == "get":
                    return secret.password_lookup_sync(self._schema, attributes, None)
                if operation == "set":
                    return secret.password_store_sync(
                        self._schema,
                        attributes,
                        secret.COLLECTION_DEFAULT,
                        f"LocalMCP Connector : {name}",
                        value,
                        None,
                    )
                return secret.password_clear_sync(self._schema, attributes, None)
            except Exception as error:  # GLib.Error, dont le module est chargé tardivement
                raise SecretError(f"Le trousseau a refusé l'opération : {error}") from error

        return await asyncio.to_thread(run)

    async def get(self, name: str) -> str | None:
        return await self._call("get", name)

    async def set(self, name: str, value: str) -> None:
        if not await self._call("set", name, value):
            raise SecretError("Le trousseau n'a pas enregistré le secret.")

    async def delete(self, name: str) -> None:
        await self._call("delete", name)


class MemoryStore:
    """Stockage non persistant, réservé aux tests."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def get(self, name: str) -> str | None:
        return self.values.get(name)

    async def set(self, name: str, value: str) -> None:
        self.values[name] = value

    async def delete(self, name: str) -> None:
        self.values.pop(name, None)
