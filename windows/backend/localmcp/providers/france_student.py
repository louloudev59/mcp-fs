"""Client de l'API France Student, avec la session du compte de l'utilisateur.

Le jeton est la valeur du cookie next-auth.session-token de https://ia.francestudent.org. L'API
l'attend dans l'en-tête Authorization (schéma « sessionToken » de sa documentation).
Routes utilisées, toutes présentes dans https://api.francestudent.org/v3/api-docs :
GET /user/usage, GET /chats/agents et POST /chats/stream.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

import aiohttp

from .. import __version__
from ..journal import Redactor
from ..secret_store import SecretStore
from ..sse import sse_data
from .base import AIError, AIProvider, Chunk

API_URL = "https://api.francestudent.org"
SECRET_NAME = "ai/france-student/session"
COOKIE_NAME = re.compile(r"^(?:__Secure-)?next-auth\.session-token\s*[=:]\s*", re.I)
TOKEN = re.compile(r"[\w.\-~+/=]{20,}", re.ASCII)


def clean_token(value: str) -> str:
    """Accepte la valeur seule ou « next-auth.session-token=… ; ». Vide si le format est invalide."""
    value = COOKIE_NAME.sub("", value.strip()).split(";")[0].strip().strip("\"'")
    return value if TOKEN.fullmatch(value) else ""


class FranceStudentProvider(AIProvider):
    id, label = "france-student", "France Student"

    def __init__(
        self,
        http: aiohttp.ClientSession,
        secret_store: SecretStore,
        redact: Redactor,
        base_url: str = API_URL,
    ):
        self._http = http
        self._secrets = secret_store
        self._redact = redact
        self._base_url = base_url

    async def set_credentials(self, value: str) -> None:
        """Lie le compte. La session est vérifiée avant d'être enregistrée ; vide : délie le compte."""
        if not value.strip():
            await self._secrets.delete(SECRET_NAME)
            return
        token = clean_token(value)
        if not token:
            raise AIError("auth", "Ce n'est pas un jeton de session : copie toute la colonne « Valeur » du cookie.")
        self._redact.add(token)
        await self._get("/user/usage", token)
        await self._secrets.set(SECRET_NAME, token)

    async def configured(self) -> bool:
        return bool(await self._secrets.get(SECRET_NAME))

    async def _headers(self, token: str = "") -> dict[str, str]:
        token = token or await self._secrets.get(SECRET_NAME) or ""
        if not token:
            raise AIError("not_configured", "Lie ton compte France Student dans les paramètres.")
        self._redact.add(token)
        return {
            "Authorization": f"Bearer {token}",
            "User-Agent": f"localmcp-connector/{__version__}",
        }

    async def _raise_for_status(self, response: aiohttp.ClientResponse) -> None:
        if response.status == 200:
            return
        body = (await response.text())[:4000]
        detail = ""
        try:
            parsed = json.loads(body)
            error = parsed.get("error")
            nested = error.get("message") if isinstance(error, dict) else None
            detail = str(nested or parsed.get("message") or "")
        except (ValueError, AttributeError):
            if response.status == 403:
                raise AIError("forbidden", "Le pare-feu de France Student a bloqué la requête (réseau ou VPN).") from None
        detail = self._redact(detail.strip())[:300]
        code, message = {
            401: ("auth", "Session refusée ou expirée : lie de nouveau ton compte."),
            403: ("forbidden", "Accès refusé par France Student."),
            429: ("rate_limit", "Limite d'utilisation atteinte."),
        }.get(response.status, ("unavailable", f"France Student répond HTTP {response.status}."))
        raise AIError(code, f"{message} {detail}".strip())

    async def _get(self, path: str, token: str = "") -> Any:
        try:
            async with self._http.get(
                self._base_url + path,
                headers=await self._headers(token),
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as response:
                await self._raise_for_status(response)
                return json.loads(await response.text())
        except ValueError as error:
            raise AIError("protocol", "Réponse illisible de France Student.") from error
        except (aiohttp.ClientError, TimeoutError) as error:
            raise AIError("unavailable", "France Student est injoignable.") from error

    async def models(self) -> list[dict[str, str]]:
        """Agents du site. L'identifiant est celui attendu par /chats/stream."""
        entries = await self._get("/chats/agents")
        if not isinstance(entries, list):
            raise AIError("protocol", "La liste des modèles a un format inattendu.")
        return [
            {
                "id": str(entry["id"]),
                "name": str(entry.get("name") or entry.get("model") or entry["id"]),
                "owner": str(entry.get("modelProvider") or ""),
            }
            for entry in entries
            if isinstance(entry, dict) and entry.get("id") is not None and entry.get("isActive") is not False
        ]

    async def usage(self) -> dict[str, Any]:
        return {"limits": await self._get("/user/usage"), "errors": []}

    async def stream(
        self, prompt: str, model: str, previous_response_id: str = ""
    ) -> AsyncIterator[Chunk]:
        """`previous_response_id` est l'identifiant de la discussion France Student à poursuivre."""
        if not model.isdecimal():
            raise AIError("not_configured", "Choisis de nouveau un modèle dans les paramètres.")
        body: dict[str, Any] = {"agentId": int(model), "initialContent": prompt, "enableWebSearch": False}
        if previous_response_id:
            body["chatId"] = previous_response_id
        chat_id = previous_response_id
        try:
            async with self._http.post(
                self._base_url + "/chats/stream",
                json=body,
                headers={**await self._headers(), "Accept": "text/event-stream"},
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=150),
            ) as response:
                await self._raise_for_status(response)
                async for data in sse_data(response.content):
                    if data == "[DONE]":
                        continue
                    event = json.loads(data)
                    kind = event.get("type")
                    chat_id = event.get("chat_id") or chat_id
                    if kind == "response.output_text.delta":
                        yield Chunk(text=event.get("delta", ""))
                    elif kind == "completed":
                        yield Chunk(done=True, response_id=chat_id)
                        return
                    elif kind == "cancelled":
                        raise AIError("unavailable", "La génération a été annulée.")
                    elif kind in ("error", "response.failed"):
                        nested = (event.get("response") or {}).get("error") or {}
                        message = event.get("message") or nested.get("message") or "La génération a échoué."
                        raise AIError("unavailable", self._redact(str(message))[:500])
        except (ValueError, KeyError, AttributeError) as error:
            raise AIError("protocol", "Flux illisible de France Student.") from error
        except (aiohttp.ClientError, TimeoutError) as error:
            raise AIError("unavailable", "La connexion à France Student a été interrompue.") from error
        raise AIError("protocol", "Le flux s'est terminé sans événement final.")
