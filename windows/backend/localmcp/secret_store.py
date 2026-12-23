"""Stockage des secrets dans le Gestionnaire d'identification de Windows."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, Protocol

from . import win32

PREFIX = "LocalMCP Connector/"


class SecretError(RuntimeError):
    """Le Gestionnaire d'identification a refusé l'opération."""


class SecretStore(Protocol):
    async def get(self, name: str) -> str | None: ...
    async def set(self, name: str, value: str) -> None: ...
    async def delete(self, name: str) -> None: ...


class CredentialStore:
    """Informations d'identification génériques, protégées par Windows pour l'utilisateur."""

    async def _call(self, function: Callable[..., Any], *arguments: str) -> Any:
        try:
            return await asyncio.to_thread(function, *arguments)
        except (OSError, UnicodeDecodeError) as error:
            raise SecretError(f"Windows a refusé l'accès au secret : {error}") from error

    async def get(self, name: str) -> str | None:
        return await self._call(win32.read_credential, PREFIX + name)

    async def set(self, name: str, value: str) -> None:
        if len(value.encode("utf-8")) > win32.MAX_CREDENTIAL:
            raise SecretError(f"Secret trop long : Windows accepte {win32.MAX_CREDENTIAL} octets au maximum.")
        await self._call(win32.write_credential, PREFIX + name, value)

    async def delete(self, name: str) -> None:
        await self._call(win32.delete_credential, PREFIX + name)


def forget_all() -> None:
    """Supprime tous les secrets de l'application, à la désinstallation complète."""
    for target in win32.list_credentials(PREFIX):
        win32.delete_credential(target)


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
