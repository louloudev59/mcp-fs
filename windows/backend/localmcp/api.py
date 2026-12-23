"""API locale de l'interface. Elle exige le jeton de session et n'écoute que sur 127.0.0.1."""

from __future__ import annotations

import asyncio
import hmac
import json
import re
from typing import TYPE_CHECKING, Any

from aiohttp import web
from aiohttp.web_fileresponse import CONTENT_TYPES

from . import __version__, desktop
from .cloudflared import InstallError, install_cloudflared
from .integrations import IntegrationError
from .processes import ProcessError
from .providers import AIError
from .secret_store import SecretError
from .services import ServiceError
from .tunnels import TunnelError

if TYPE_CHECKING:
    from .manager import Manager

EXPORT_VERSION = 1
EXPORTED_FIELDS = (
    "name", "slug", "description", "icon", "kind", "command", "args", "cwd", "env", "secret_env",
    "url", "port", "endpoint", "auth_required", "autostart", "auto_restart", "companion_port",
    "companion_label",
)
SENSITIVE_NAME = re.compile(r"TOKEN|KEY|SECRET|PASS|CREDENTIAL|COOKIE", re.I)
EXPECTED_ERRORS = (
    ServiceError, TunnelError, SecretError, ProcessError, InstallError, IntegrationError, ValueError,
)
CONTENT_POLICY = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


def failure(status: int, message: str, code: str = "error") -> web.Response:
    return web.json_response({"error": message, "code": code}, status=status)


async def read_body(request: web.Request) -> dict[str, Any]:
    body = await request.json() if request.can_read_body else {}
    if not isinstance(body, dict):
        raise ValueError("Le corps de la requête doit être un objet JSON.")
    return body


class Api:
    def __init__(self, manager: Manager):
        self.m = manager

    @web.middleware
    async def guard(self, request: web.Request, handler: Any) -> web.StreamResponse:
        hosts = (f"127.0.0.1:{self.m.port}", f"localhost:{self.m.port}")
        origin = request.headers.get("Origin")
        # Bloque les pages web et le DNS rebinding, même si le jeton venait à fuiter.
        if request.host not in hosts or (origin and origin not in [f"http://{h}" for h in hosts]):
            return failure(403, "Origine refusée.")
        if request.path.startswith("/api/"):
            presented = request.headers.get("Authorization", "").removeprefix("Bearer ")
            if not hmac.compare_digest(presented.encode(), self.m.token.encode()):
                return failure(401, "Session locale invalide.")
        try:
            response = await handler(request)
        except AIError as error:
            return failure(502, str(error), error.code)
        except KeyError as error:
            return failure(404, str(error.args[0]) if error.args else "Introuvable.")
        except EXPECTED_ERRORS as error:
            return failure(400, self.m.journal.redact(str(error)))
        if not response.prepared:
            response.headers["Content-Security-Policy"] = CONTENT_POLICY
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Cache-Control"] = "no-store"
        return response

    # ── État général ─────────────────────────────────────────────────────────

    async def state(self, request: web.Request) -> web.Response:
        try:
            ai_configured, keyring_error = await self.m.ai.configured(), ""
        except SecretError as error:
            ai_configured, keyring_error = False, str(error)
        return web.json_response(
            {
                "version": __version__,
                "services": self.m.services.list(),
                "tunnels": self.m.tunnels.list(),
                "tunnel_providers": await self.m.tunnels.providers(),
                "router_port": self.m.router_port,
                "keys": self.m.keys.list(),
                "clients": self.m.db.all("SELECT * FROM clients ORDER BY last_seen DESC LIMIT 100"),
                "active_clients": self.m.relay.active_clients(),
                "integrations": self.m.integrations.list(),
                "keyring_error": keyring_error,
                "ai": {
                    "label": self.m.ai.label,
                    "configured": ai_configured,
                    "model": self.m.db.get_setting("ai_model", ""),
                    "model_name": self.m.db.get_setting("ai_model_name", ""),
                },
                "settings": {
                    "notifications": self.m.db.get_setting("notifications", True),
                    "login_start": await desktop.login_start_enabled(),
                },
            }
        )

    async def settings(self, request: web.Request) -> web.Response:
        body = await read_body(request)
        if "notifications" in body:
            self.m.db.set_setting("notifications", bool(body["notifications"]))
        if "login_start" in body:
            await desktop.set_login_start(bool(body["login_start"]))
        return web.json_response({"ok": True})

    async def stop_app(self, request: web.Request) -> web.Response:
        """Utilisé par la mise à jour et la désinstallation."""
        self.m.stopping.set()
        return web.json_response({"ok": True})

    async def events(self, request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(
            headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"}
        )
        with self.m.bus.subscribe() as queue:
            await response.prepare(request)
            await response.write(b": connected\n\n")
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), 15)
                    data = f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode()
                except TimeoutError:
                    data = b": keepalive\n\n"
                try:
                    await response.write(data)
                except ConnectionResetError:
                    return response

    # ── Services ─────────────────────────────────────────────────────────────

    async def create_service(self, request: web.Request) -> web.Response:
        return web.json_response(self.m.services.create(await read_body(request)), status=201)

    async def update_service(self, request: web.Request) -> web.Response:
        service_id, body = request.match_info["id"], await read_body(request)
        exposed = any(tunnel["service_id"] == service_id for tunnel in self.m.tunnels.list())
        if exposed and body.get("auth_required") is False:
            raise ServiceError("Supprime le tunnel de ce service avant de désactiver l'authentification.")
        return web.json_response(self.m.services.update(service_id, body))

    async def delete_service(self, request: web.Request) -> web.Response:
        await self.m.tunnels.detach_service(request.match_info["id"])
        await self.m.services.delete(request.match_info["id"])
        return web.json_response({"ok": True})

    async def service_action(self, request: web.Request) -> web.Response:
        service_id, action = request.match_info["id"], request.match_info["action"]
        services = self.m.services
        if action == "test":
            return web.json_response(await services.test(service_id))
        await {"start": services.start, "stop": services.stop, "restart": services.restart}[action](service_id)
        return web.json_response(services.describe(service_id))

    async def all_services(self, request: web.Request) -> web.Response:
        services = self.m.services
        action = services.start if request.match_info["action"] == "start" else services.stop
        await asyncio.gather(*(action(service_id) for service_id in services.ids()))
        return web.json_response(services.list())

    async def service_secret(self, request: web.Request) -> web.Response:
        body = await read_body(request)
        await self.m.services.set_secret(
            request.match_info["id"], body.get("variable"), str(body.get("value") or "")
        )
        return web.json_response({"ok": True})

    async def add_integration(self, request: web.Request) -> web.Response:
        return web.json_response(self.m.integrations.add(request.match_info["id"]), status=201)

    async def run_integration(self, request: web.Request) -> web.Response:
        output = await self.m.integrations.run(request.match_info["id"], request.match_info["action"])
        return web.json_response({"output": output})

    # ── Tunnels ──────────────────────────────────────────────────────────────

    async def create_tunnel(self, request: web.Request) -> web.Response:
        return web.json_response(await self.m.tunnels.create(await read_body(request)), status=201)

    async def delete_tunnel(self, request: web.Request) -> web.Response:
        await self.m.tunnels.delete(request.match_info["id"])
        return web.json_response({"ok": True})

    async def tunnel_action(self, request: web.Request) -> web.Response:
        tunnel_id, action = request.match_info["id"], request.match_info["action"]
        tunnels = self.m.tunnels
        if action == "test":
            return web.json_response(await tunnels.test(tunnel_id))
        await {"start": tunnels.start, "stop": tunnels.stop, "restart": tunnels.restart}[action](tunnel_id)
        return web.json_response(tunnels.describe(tunnel_id))

    async def tunnel_secret(self, request: web.Request) -> web.Response:
        body = await read_body(request)
        await self.m.tunnels.set_secret(request.match_info["id"], str(body.get("value") or ""))
        return web.json_response({"ok": True})

    async def install_cloudflared(self, request: web.Request) -> web.Response:
        version = await install_cloudflared(self.m.http, self.m.paths.bin)
        self.m.journal.log("SUCCESS", "tunnel", f"cloudflared {version} est installé")
        return web.json_response({"version": version})

    # ── Clés ─────────────────────────────────────────────────────────────────

    async def create_key(self, request: web.Request) -> web.Response:
        body = await read_body(request)
        key, raw = self.m.keys.create(str(body.get("name") or ""), body.get("service_id") or None)
        self.m.journal.log("INFO", "app", f"Clé créée : {key['name']}", key["service_id"])
        return web.json_response({**key, "value": raw}, status=201)

    async def rename_key(self, request: web.Request) -> web.Response:
        name = str((await read_body(request)).get("name") or "")
        return web.json_response(self.m.keys.rename(request.match_info["id"], name))

    async def rotate_key(self, request: web.Request) -> web.Response:
        key, raw = self.m.keys.rotate(request.match_info["id"])
        self.m.journal.log("INFO", "app", f"Clé remplacée : {key['name']}", key["service_id"])
        return web.json_response({**key, "value": raw})

    async def revoke_key(self, request: web.Request) -> web.Response:
        key = self.m.keys.revoke(request.match_info["id"])
        self.m.journal.log("INFO", "app", f"Clé révoquée : {key['name']}", key["service_id"])
        return web.json_response(key)

    # ── Journal ──────────────────────────────────────────────────────────────

    async def logs(self, request: web.Request) -> web.Response:
        query = request.query
        return web.json_response(
            self.m.journal.list(
                service_id=query.get("service_id"),
                source=query.get("source"),
                level=query.get("level"),
                search=query.get("search"),
                limit=int(query.get("limit", 1000)),
            )
        )

    async def clear_logs(self, request: web.Request) -> web.Response:
        self.m.journal.clear()
        return web.json_response({"ok": True})

    # ── Intelligence artificielle ────────────────────────────────────────────

    async def ai_credentials(self, request: web.Request) -> web.Response:
        await self.m.ai.set_credentials(str((await read_body(request)).get("value") or ""))
        return web.json_response({"configured": await self.m.ai.configured()})

    async def ai_models(self, request: web.Request) -> web.Response:
        return web.json_response(await self.m.ai.models())

    async def ai_usage(self, request: web.Request) -> web.Response:
        return web.json_response(await self.m.ai.usage())

    async def ai_model(self, request: web.Request) -> web.Response:
        body = await read_body(request)
        model = str(body.get("model") or "")[:200]
        self.m.db.set_setting("ai_model", model)
        self.m.db.set_setting("ai_model_name", str(body.get("name") or "")[:200])
        return web.json_response({"model": model})

    async def ai_history(self, request: web.Request) -> web.Response:
        return web.json_response(self.m.assistant.history())

    async def ai_ask(self, request: web.Request) -> web.StreamResponse:
        """Réponse progressive : un objet JSON par ligne."""
        body = await read_body(request)
        chunks = self.m.assistant.ask(
            str(body.get("task") or "question"),
            str(body.get("question") or ""),
            body.get("service_id") or None,
            str(body.get("previous_response_id") or ""),
        )
        response = web.StreamResponse(headers={"Content-Type": "application/x-ndjson"})

        async def send(item: dict[str, Any]) -> None:
            if not response.prepared:
                await response.prepare(request)
            await response.write(json.dumps(item, ensure_ascii=False).encode() + b"\n")

        try:
            async for chunk in chunks:
                await send({"text": chunk.text, "done": chunk.done, "response_id": chunk.response_id})
        except AIError as error:
            if not response.prepared:
                raise
            await send({"error": str(error)})
        return response

    # ── Export et import ─────────────────────────────────────────────────────

    async def export(self, request: web.Request) -> web.Response:
        services = []
        for service_id in self.m.services.ids():
            config = self.m.services.config(service_id)
            item = {name: config[name] for name in EXPORTED_FIELDS}
            item["env"] = {
                name: "" if SENSITIVE_NAME.search(name) else value for name, value in config["env"].items()
            }
            services.append(item)
        return web.json_response({"version": EXPORT_VERSION, "services": services})

    async def import_(self, request: web.Request) -> web.Response:
        body = await read_body(request)
        items = body.get("services")
        if body.get("version") != EXPORT_VERSION or not isinstance(items, list):
            raise ValueError("Ce fichier n'est pas un export LocalMCP Connector.")
        used = {service["port"] for service in self.m.services.list()}
        created, errors = [], []
        for item in items:
            if not isinstance(item, dict):
                errors.append("Entrée ignorée : format invalide.")
                continue
            data = {name: item[name] for name in EXPORTED_FIELDS if name in item}
            data["autostart"] = False  # une configuration importée ne se lance jamais seule
            if data.get("port") in used:
                data.pop("port")
            try:
                service = self.m.services.create(data)
            except ServiceError as error:
                errors.append(f"{data.get('name', '?')} : {error}")
                continue
            used.add(service["port"])
            created.append(service["name"])
        return web.json_response({"created": created, "errors": errors})

    # ── Interface ────────────────────────────────────────────────────────────

    async def index(self, request: web.Request) -> web.StreamResponse:
        page = self.m.paths.frontend / "index.html"
        if not page.is_file():
            return web.Response(status=503, text="L'interface n'est pas construite : relance install.cmd.")
        return web.FileResponse(page)


def create_api(manager: Manager) -> web.Application:
    # Le registre de Windows peut associer .js à text/plain : la page resterait vide.
    for suffix, kind in ((".js", "text/javascript"), (".css", "text/css"), (".svg", "image/svg+xml")):
        CONTENT_TYPES.add_type(kind, suffix)
    api = Api(manager)
    app = web.Application(middlewares=[api.guard], client_max_size=5 * 1024 * 1024)
    actions = "{action:start|stop|restart|test}"
    app.add_routes(
        [
            web.get("/", api.index),
            web.get("/api/state", api.state),
            web.put("/api/settings", api.settings),
            web.post("/api/app/stop", api.stop_app),
            web.get("/api/events", api.events),
            web.post("/api/services", api.create_service),
            web.post("/api/services/all/{action:start|stop}", api.all_services),
            web.patch("/api/services/{id}", api.update_service),
            web.delete("/api/services/{id}", api.delete_service),
            web.put("/api/services/{id}/secret", api.service_secret),
            web.post("/api/services/{id}/" + actions, api.service_action),
            web.post("/api/integrations/{id}", api.add_integration),
            web.post("/api/integrations/{id}/{action}", api.run_integration),
            web.post("/api/tunnels", api.create_tunnel),
            web.post("/api/cloudflared", api.install_cloudflared),
            web.delete("/api/tunnels/{id}", api.delete_tunnel),
            web.put("/api/tunnels/{id}/secret", api.tunnel_secret),
            web.post("/api/tunnels/{id}/" + actions, api.tunnel_action),
            web.post("/api/keys", api.create_key),
            web.patch("/api/keys/{id}", api.rename_key),
            web.post("/api/keys/{id}/rotate", api.rotate_key),
            web.post("/api/keys/{id}/revoke", api.revoke_key),
            web.get("/api/logs", api.logs),
            web.delete("/api/logs", api.clear_logs),
            web.put("/api/ai/credentials", api.ai_credentials),
            web.get("/api/ai/models", api.ai_models),
            web.get("/api/ai/usage", api.ai_usage),
            web.put("/api/ai/model", api.ai_model),
            web.get("/api/ai/history", api.ai_history),
            web.post("/api/ai/ask", api.ai_ask),
            web.get("/api/export", api.export),
            web.post("/api/import", api.import_),
        ]
    )
    assets = manager.paths.frontend / "assets"
    if assets.is_dir():
        app.router.add_static("/assets", assets)
    return app
