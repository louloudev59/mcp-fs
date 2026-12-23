"""Contrat commun aux fournisseurs d'IA. Le reste de l'application ne dépend que de lui."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any


class AIError(RuntimeError):
    """`code` : not_configured, auth, forbidden, rate_limit, unavailable ou protocol."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Chunk:
    """Morceau de réponse. Le dernier porte `done` et l'identifiant de conversation."""

    text: str = ""
    done: bool = False
    response_id: str = ""


class AIProvider(ABC):
    id: str
    label: str

    @abstractmethod
    async def set_credentials(self, value: str) -> None: ...

    @abstractmethod
    async def configured(self) -> bool: ...

    @abstractmethod
    async def models(self) -> list[dict[str, str]]:
        """Modèles sous la forme id, name et owner."""


    @abstractmethod
    async def usage(self) -> dict[str, Any]: ...

    @abstractmethod
    def stream(
        self, prompt: str, model: str, previous_response_id: str = ""
    ) -> AsyncIterator[Chunk]: ...
