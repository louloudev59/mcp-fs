"""Vérification d'un endpoint MCP par une vraie poignée de main Streamable HTTP."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import aiohttp

from . import __version__
from .sse import sse_data

PROTOCOL_VERSION = "2025-06-18"
ACCEPT = "application/json, text/event-stream"


class ProbeError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


async def _read_reply(response: aiohttp.ClientResponse, request_id: int) -> dict[str, Any]:
    if "text/event-stream" not in response.headers.get("Content-Type", ""):
        try:
            return json.loads(await response.text())
        except ValueError as error:
            raise ProbeError("La réponse n'est pas du JSON valide.") from error
    async for data in sse_data(response.content):
        try:
            message = json.loads(data)
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("id") == request_id:
            return message
    raise ProbeError("Le flux s'est terminé sans réponse MCP.")


async def probe(
    http: aiohttp.ClientSession,
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 30,
) -> dict[str, Any]:
    """Exécute initialize puis tools/list. Lève ProbeError si l'endpoint n'est pas utilisable."""
    base = {**(headers or {}), "Accept": ACCEPT, "Content-Type": "application/json"}
    session: dict[str, str] = {}
    started = time.monotonic()

    async def call(request_id: int, method: str, params: dict[str, Any]) -> dict[str, Any]:
        body = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        async with http.post(
            url, json=body, headers={**base, **session}, allow_redirects=False
        ) as response:
            if response.status != 200:
                detail = (await response.text())[:200].strip()
                raise ProbeError(
                    f"HTTP {response.status} sur {method}" + (f" : {detail}" if detail else ""),
                    response.status,
                )
            if session_id := response.headers.get("Mcp-Session-Id"):
                session["Mcp-Session-Id"] = session_id
            message = await _read_reply(response, request_id)
        if not isinstance(message, dict):
            raise ProbeError(f"Réponse inattendue sur {method}.")
        if error := message.get("error"):
            raise ProbeError(f"{method} : {error.get('message', 'erreur MCP')}")
        if not isinstance(message.get("result"), dict):
            raise ProbeError(f"Réponse MCP sans résultat sur {method}.")
        return message["result"]

    try:
        async with asyncio.timeout(timeout):
            try:
                hello = await call(
                    1,
                    "initialize",
                    {
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {},
                        "clientInfo": {"name": "localmcp-connector", "version": __version__},
                    },
                )
                session["MCP-Protocol-Version"] = hello.get("protocolVersion", PROTOCOL_VERSION)
                async with http.post(
                    url,
                    json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                    headers={**base, **session},
                ) as response:
                    await response.read()
                tools = []
                if "tools" in hello.get("capabilities", {}):
                    tools = (await call(2, "tools/list", {})).get("tools", [])
            finally:
                if "Mcp-Session-Id" in session:
                    try:
                        async with asyncio.timeout(3):
                            async with http.delete(url, headers={**base, **session}):
                                pass
                    except (aiohttp.ClientError, TimeoutError):
                        pass  # la session expirera d'elle-même
    except TimeoutError as error:
        raise ProbeError(f"Aucune réponse MCP en {timeout:.0f} s.") from error
    except aiohttp.ClientError as error:
        raise ProbeError(f"Endpoint injoignable : {error}") from error

    server = hello.get("serverInfo", {})
    return {
        "name": server.get("name", ""),
        "version": server.get("version", ""),
        "protocol": hello.get("protocolVersion", ""),
        "tools": [
            {"name": tool.get("name", ""), "description": tool.get("description", "")}
            for tool in tools
        ],
        "expects_tools": "tools" in hello.get("capabilities", {}),
        "latency_ms": round((time.monotonic() - started) * 1000),
    }
