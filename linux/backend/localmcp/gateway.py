"""Passerelle HTTP authentifiée devant chaque service, et routeur commun."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import aiohttp
from aiohttp import web

from .database import Database
from .journal import Journal
from .keys import KeyManager

MAX_BODY = 10 * 1024 * 1024
FORWARDED_REQUEST = {"content-type", "accept", "last-event-id"}
FORWARDED_RESPONSE = {"content-type", "mcp-session-id", "mcp-protocol-version", "allow"}
PROXY_HEADERS = ("CF-Connecting-IP", "X-Forwarded-For", "X-Forwarded-Host", "Forwarded")
CLIENT_ACTIVE_WINDOW = 300
CHECK_HEADER = "X-LocalMCP-Check"
CHECK_PATH = "/_localmcp/check"
ROUTER_ID = "router"


@dataclass
class Target:
    """Destination d'une passerelle. `url` est vide tant que le service n'est pas prêt."""

    service_id: str
    name: str
    slug: str
    auth_required: bool
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)


class RateLimiter:
    """Seau à jetons par identité."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._buckets: dict[str, tuple[float, float]] = {}

    def allow(self, identity: str) -> bool:
        now = time.monotonic()
        tokens, updated = self._buckets.get(identity, (float(self.per_minute), now))
        tokens = min(self.per_minute, tokens + (now - updated) * self.per_minute / 60)
        allowed = tokens >= 1
        self._buckets[identity] = (tokens - 1 if allowed else tokens, now)
        if len(self._buckets) > 5000:
            self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < 60}
        return allowed


def presented_key(request: web.Request) -> str:
    scheme, _, value = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() == "bearer" and value:
        return value.strip()
    return request.headers.get("X-API-Key", "").strip()


def remote_address(request: web.Request) -> str:
    """Adresse indiquée par le tunnel. Sert au journal et à la limitation, jamais à autoriser."""
    forwarded = request.headers.get("CF-Connecting-IP") or request.headers.get("X-Forwarded-For")
    return (forwarded or request.remote or "inconnue").split(",")[0].strip()[:64]


def refuse(status: int, message: str, **headers: str) -> web.Response:
    return web.json_response(
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": message}},
        status=status,
        headers=headers,
    )


class Relay:
    """Contrôle une requête puis la relaie vers le serveur MCP."""

    def __init__(
        self,
        db: Database,
        keys: KeyManager,
        journal: Journal,
        http: aiohttp.ClientSession,
        *,
        requests_per_minute: int = 600,
        failures_per_minute: int = 20,
    ):
        self._db = db
        self._keys = keys
        self._journal = journal
        self._http = http
        self._requests = RateLimiter(requests_per_minute)
        self._failures = RateLimiter(failures_per_minute)
        self._logged_failures = RateLimiter(6)
        # Prouve qu'une URL publique aboutit à cette instance. Ne donne accès à aucun outil.
        self.check_token = secrets.token_urlsafe(24)

    def is_check(self, request: web.Request) -> bool:
        presented = request.headers.get(CHECK_HEADER, "")
        return hmac.compare_digest(presented.encode(), self.check_token.encode())

    def _reject(self, request: web.Request, target: Target, status: int, message: str) -> web.Response:
        address = remote_address(request)
        if self._logged_failures.allow(address):
            self._journal.log(
                "WARNING", "routing", f"{target.name} : accès refusé à {address} ({message})", target.service_id
            )
        if not self._failures.allow(address):
            return refuse(429, "Trop de tentatives refusées.", **{"Retry-After": "60"})
        extra = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
        return refuse(status, message, **extra)

    async def handle(self, request: web.Request, target: Target) -> web.StreamResponse:
        if self.is_check(request):
            return web.json_response({"target": target.service_id, "ready": bool(target.url)})
        if "Origin" in request.headers:
            return self._reject(request, target, 403, "Requête de navigateur refusée")

        key: dict[str, Any] | None = None
        if target.auth_required:
            key = self._keys.verify(presented_key(request), target.service_id)
            if not key:
                return self._reject(request, target, 401, "Clé absente ou invalide")
        else:
            host = (request.url.host or "").lower()
            if host not in ("127.0.0.1", "localhost") or any(h in request.headers for h in PROXY_HEADERS):
                return self._reject(request, target, 403, "Accès distant sans authentification")

        identity = key["id"] if key else "local"
        if not self._requests.allow(f"{target.service_id}:{identity}"):
            return refuse(429, "Limite de requêtes atteinte.", **{"Retry-After": "10"})
        if not target.url:
            return refuse(503, "Le service n'est pas démarré.")

        body = await request.read() if request.method == "POST" else None
        self._record_client(request, target, key, body)
        return await self._forward(request, target, body)

    async def _forward(
        self, request: web.Request, target: Target, body: bytes | None
    ) -> web.StreamResponse:
        headers = {
            name: value
            for name, value in request.headers.items()
            if name.lower() in FORWARDED_REQUEST or name.lower().startswith("mcp-")
        }
        headers.update(target.headers)
        headers["Accept-Encoding"] = "identity"
        response: web.StreamResponse | None = None
        try:
            async with self._http.request(
                request.method,
                target.url,
                data=body,
                headers=headers,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=5),
            ) as upstream:
                response = web.StreamResponse(status=upstream.status)
                for name, value in upstream.headers.items():
                    if name.lower() in FORWARDED_RESPONSE:
                        response.headers[name] = value
                response.headers["Cache-Control"] = "no-store"
                response.headers["X-Accel-Buffering"] = "no"
                await response.prepare(request)
                async for chunk in upstream.content.iter_any():
                    await response.write(chunk)
                await response.write_eof()
                return response
        except ConnectionResetError:
            if response is None:
                return refuse(502, "Le serveur MCP a fermé la connexion.")
            return response  # le client est parti
        except (aiohttp.ClientError, TimeoutError) as error:
            self._journal.log(
                "ERROR", "routing", f"{target.name} : relais interrompu ({error})", target.service_id
            )
            if response is None or not response.prepared:
                return refuse(502, "Le serveur MCP ne répond pas.")
            return response

    def _record_client(
        self, request: web.Request, target: Target, key: dict[str, Any] | None, body: bytes | None
    ) -> None:
        name, version, is_new_session = "", "", False
        if body and b'"initialize"' in body:
            try:
                message = json.loads(body)
                if isinstance(message, dict) and message.get("method") == "initialize":
                    info = message["params"]["clientInfo"]
                    name, version = str(info["name"])[:80], str(info.get("version", ""))[:40]
                    is_new_session = True
            except (ValueError, KeyError, TypeError):
                pass
        key_id = key["id"] if key else None
        now = time.time()
        if not is_new_session:
            # Rattachée au dernier client connu de cette clé.
            self._db.execute(
                "UPDATE clients SET last_seen = ?, requests = requests + 1 WHERE id = ("
                "SELECT id FROM clients WHERE service_id = ? AND key_id IS ? "
                "ORDER BY last_seen DESC LIMIT 1)",
                (now, target.service_id, key_id),
            )
            return
        client_id = hashlib.sha256(f"{target.service_id}|{key_id}|{name}".encode()).hexdigest()[:32]
        self._db.execute(
            "INSERT INTO clients (id, service_id, key_id, name, version, first_seen, last_seen, requests) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 1) ON CONFLICT (id) DO UPDATE SET "
            "version = excluded.version, last_seen = excluded.last_seen, requests = requests + 1",
            (client_id, target.service_id, key_id, name, version, now, now),
        )
        self._journal.log(
            "INFO",
            "routing",
            f"{target.name} : session ouverte par {name} {version} ({remote_address(request)})",
            target.service_id,
        )

    def active_clients(self) -> int:
        row = self._db.one(
            "SELECT COUNT(*) AS total FROM clients WHERE last_seen > ?",
            (time.time() - CLIENT_ACTIVE_WINDOW,),
        )
        return row["total"] if row else 0


class LocalServer:
    """Petit serveur aiohttp, limité à 127.0.0.1."""

    def __init__(self, app: web.Application, port: int):
        self.port = port
        # handler_cancellation : libère le flux amont dès que le client se déconnecte.
        self._runner = web.AppRunner(app, access_log=None, handler_cancellation=True, shutdown_timeout=2)

    async def start(self) -> None:
        await self._runner.setup()
        try:
            await web.TCPSite(self._runner, "127.0.0.1", self.port).start()
        except OSError:
            await self._runner.cleanup()
            raise

    async def stop(self) -> None:
        await self._runner.cleanup()


def service_gateway(relay: Relay, target: Target, port: int, endpoint: str) -> LocalServer:
    async def handler(request: web.Request) -> web.StreamResponse:
        return await relay.handle(request, target)

    app = web.Application(client_max_size=MAX_BODY)
    for method in ("GET", "POST", "DELETE"):
        app.router.add_route(method, endpoint, handler)
    return LocalServer(app, port)


def shared_router(relay: Relay, find: Callable[[str], Target | None], port: int) -> LocalServer:
    """Expose tous les services sur un seul port : /<service>/mcp."""

    async def handler(request: web.Request) -> web.StreamResponse:
        target = find(request.match_info["slug"])
        if not target:
            return refuse(404, "Service inconnu.")
        if not target.auth_required:
            return refuse(403, "Ce service n'accepte pas l'accès par le routeur commun.")
        return await relay.handle(request, target)

    app = web.Application(client_max_size=MAX_BODY)
    for method in ("GET", "POST", "DELETE"):
        app.router.add_route(method, "/{slug}/mcp", handler)

    async def check(request: web.Request) -> web.Response:
        if not relay.is_check(request):
            return refuse(404, "Introuvable.")
        return web.json_response({"target": ROUTER_ID, "ready": True})

    app.router.add_get(CHECK_PATH, check)
    return LocalServer(app, port)
