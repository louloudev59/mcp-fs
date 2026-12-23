"""Configuration et cycle de vie des serveurs MCP."""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import shlex
import time
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .database import Database
from .events import EventBus
from .gateway import LocalServer, Relay, Target, service_gateway
from .journal import Journal
from .mcp_probe import ProbeError, probe
from .paths import Paths
from .processes import (
    ManagedProcess,
    ProcessError,
    pick_free_port,
    port_is_free,
    port_is_listening,
    resolve_command,
)
from .secret_store import SecretError, SecretStore

STOPPED, STARTING, ACTIVE = "stopped", "starting", "active"
ERROR, STOPPING, DISCONNECTED = "error", "stopping", "disconnected"
RUNNING = (STARTING, ACTIVE, DISCONNECTED)

FIRST_PORT = 8006
MAX_RESTARTS = 5
STABLE_AFTER = 300
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
JSON_COLUMNS = ("args", "env", "secret_env")
BOOLEAN_COLUMNS = ("auth_required", "autostart", "auto_restart", "wanted")

Notifier = Callable[[str, str], None]


class ServiceError(RuntimeError):
    """Erreur attendue, dont le message est destiné à l'utilisateur."""


@dataclass
class Runtime:
    state: str = STOPPED
    error: str = ""
    started_at: float | None = None
    info: dict[str, Any] | None = None
    process: ManagedProcess | None = None
    gateway: LocalServer | None = None
    target: Target | None = None
    health_url: str = ""
    restarts: int = 0
    task: asyncio.Task[None] | None = None
    monitor: asyncio.Task[None] | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def slugify(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:40] or "service"


def secret_name(service_id: str, variable: str) -> str:
    return f"service/{service_id}/env/{variable}"


def upstream_secret(service_id: str) -> str:
    return f"service/{service_id}/authorization"


class ServiceManager:
    def __init__(
        self,
        *,
        db: Database,
        bus: EventBus,
        journal: Journal,
        secret_store: SecretStore,
        relay: Relay,
        http: aiohttp.ClientSession,
        paths: Paths,
        scope: str,
        notify: Notifier = lambda title, body: None,
        companion: Callable[[dict[str, Any]], str] = lambda config: "",
        start_timeout: float = 120,
        check_interval: float = 10,
        restart_delay: float = 2,
        reserved_ports: tuple[int, ...] = (),
    ):
        self._db = db
        self._bus = bus
        self._journal = journal
        self._secrets = secret_store
        self._relay = relay
        self._http = http
        self._paths = paths
        self._scope = scope
        self._notify = notify
        self._companion = companion
        self._start_timeout = start_timeout
        self._check_interval = check_interval
        self._restart_delay = restart_delay
        self._reserved_ports = reserved_ports
        self._runtimes: dict[str, Runtime] = {}

    # ── Configuration ────────────────────────────────────────────────────────

    def config(self, service_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM services WHERE id = ?", (service_id,))
        if not row:
            raise KeyError("Service inconnu.")
        for column in JSON_COLUMNS:
            row[column] = json.loads(row[column])
        for column in BOOLEAN_COLUMNS:
            row[column] = bool(row[column])
        return row

    def ids(self) -> list[str]:
        return [row["id"] for row in self._db.all("SELECT id FROM services ORDER BY created_at, name")]

    def _runtime(self, service_id: str) -> Runtime:
        return self._runtimes.setdefault(service_id, Runtime())

    def describe(self, service_id: str) -> dict[str, Any]:
        """Configuration et état réel, sans aucune valeur secrète."""
        config, runtime = self.config(service_id), self._runtime(service_id)
        return {
            **config,
            "state": runtime.state,
            "error": runtime.error,
            "started_at": runtime.started_at,
            "pid": runtime.process.pid if runtime.process and runtime.process.alive else None,
            "info": runtime.info,
            "local_url": f"http://127.0.0.1:{config['port']}{config['endpoint']}",
        }

    def list(self) -> list[dict[str, Any]]:
        return [self.describe(service_id) for service_id in self.ids()]

    def state(self, service_id: str) -> str:
        return self._runtime(service_id).state

    def target_for_slug(self, slug: str) -> Target | None:
        row = self._db.one("SELECT id FROM services WHERE slug = ?", (slug,))
        if not row:
            return None
        config = self.config(row["id"])
        return self._runtime(row["id"]).target or self._target(config)

    @staticmethod
    def _target(config: dict[str, Any]) -> Target:
        return Target(config["id"], config["name"], config["slug"], config["auth_required"])

    def _next_port(self) -> int:
        used = {row["port"] for row in self._db.all("SELECT port FROM services")}
        port = FIRST_PORT
        while port in used or port in self._reserved_ports or not port_is_free(port):
            port += 1
        return port

    def _validate(self, data: dict[str, Any], service_id: str | None) -> dict[str, Any]:
        def text(key: str, limit: int = 500) -> str:
            value = data.get(key) or ""
            if not isinstance(value, str) or "\0" in value:
                raise ServiceError(f"Champ invalide : {key}.")
            return value.strip()[:limit]

        name, kind = text("name", 80), data.get("kind", "stdio")
        if not name:
            raise ServiceError("Donne un nom au service.")
        if kind not in ("stdio", "http", "sse"):
            raise ServiceError("Type de transport inconnu.")

        args, env = data.get("args") or [], data.get("env") or {}
        secret_env = data.get("secret_env") or []
        if not isinstance(args, list) or not all(isinstance(a, str) and "\0" not in a for a in args):
            raise ServiceError("Les arguments doivent être une liste de textes.")
        if not isinstance(env, dict) or not all(isinstance(v, str) for v in env.values()):
            raise ServiceError("Les variables d'environnement sont invalides.")
        if not isinstance(secret_env, list):
            raise ServiceError("La liste des variables secrètes est invalide.")
        for variable in (*env, *secret_env):
            if not isinstance(variable, str) or not ENV_NAME.fullmatch(variable):
                raise ServiceError(f"Nom de variable invalide : {variable}")

        url = text("url", 2000)
        if kind != "stdio":
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise ServiceError("Indique une URL http:// ou https:// complète.")
            if parts.username or parts.password:
                raise ServiceError("Ne mets pas d'identifiants dans l'URL : utilise le champ d'autorisation.")

        endpoint = text("endpoint", 200) or "/mcp"
        if not re.fullmatch(r"/[A-Za-z0-9/_.-]*", endpoint):
            raise ServiceError("L'endpoint doit commencer par / et ne contenir que des caractères simples.")

        port = data.get("port") or self._next_port()
        if not isinstance(port, int) or not 1024 <= port <= 65535:
            raise ServiceError("Le port doit être compris entre 1024 et 65535.")
        if port in self._reserved_ports:
            raise ServiceError(f"Le port {port} est réservé à l'application.")
        taken = self._db.one("SELECT name FROM services WHERE port = ? AND id IS NOT ?", (port, service_id))
        if taken:
            raise ServiceError(f"Le port {port} est déjà attribué à {taken['name']}.")

        companion = data.get("companion_port")
        if companion is not None and (not isinstance(companion, int) or not 1 <= companion <= 65535):
            raise ServiceError("Le port de l'application compagnon est invalide.")

        return {
            "name": name,
            "description": text("description"),
            "icon": text("icon", 40) or "server",
            "kind": kind,
            "command": text("command", 2000),
            "args": json.dumps(args),
            "cwd": text("cwd", 2000),
            "env": json.dumps(env),
            "secret_env": json.dumps(sorted(set(secret_env))),
            "url": url,
            "port": port,
            "endpoint": endpoint,
            "auth_required": int(data.get("auth_required", True)),
            "autostart": int(data.get("autostart", False)),
            "auto_restart": int(data.get("auto_restart", True)),
            "companion_port": companion,
            "companion_label": text("companion_label", 80),
        }

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        values = self._validate(data, None)
        base = slug = slugify(data.get("slug") or values["name"])
        suffix = 2
        while self._db.one("SELECT id FROM services WHERE slug = ?", (slug,)):
            slug, suffix = f"{base}-{suffix}", suffix + 1
        service_id, now = uuid.uuid4().hex, time.time()
        self._db.insert(
            "services", {"id": service_id, "slug": slug, **values, "created_at": now, "updated_at": now}
        )
        self._journal.log("INFO", "app", f"Service ajouté : {values['name']}", service_id)
        self._changed(service_id)
        return self.describe(service_id)

    def update(self, service_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        if self.state(service_id) in (*RUNNING, STOPPING):
            raise ServiceError("Arrête le service avant de modifier sa configuration.")
        values = self._validate({**self.config(service_id), **changes}, service_id)
        self._db.update("services", service_id, {**values, "updated_at": time.time()})
        self._changed(service_id)
        return self.describe(service_id)

    async def delete(self, service_id: str) -> None:
        config = self.config(service_id)
        await self.stop(service_id)
        for variable in config["secret_env"]:
            await self._secrets.delete(secret_name(service_id, variable))
        if config["kind"] != "stdio":
            await self._secrets.delete(upstream_secret(service_id))
        self._db.execute("DELETE FROM services WHERE id = ?", (service_id,))
        self._runtimes.pop(service_id, None)
        self._journal.log("INFO", "app", f"Service supprimé : {config['name']}")
        self._bus.publish("service_deleted", service_id)

    async def set_secret(self, service_id: str, variable: str | None, value: str) -> None:
        """Enregistre une variable secrète, ou l'autorisation du serveur distant si `variable` est nul."""
        config = self.config(service_id)
        if variable is None:
            name = upstream_secret(service_id)
        elif variable in config["secret_env"]:
            name = secret_name(service_id, variable)
        else:
            raise ServiceError("Cette variable n'est pas déclarée comme secrète.")
        if value:
            await self._secrets.set(name, value)
        else:
            await self._secrets.delete(name)

    # ── Cycle de vie ─────────────────────────────────────────────────────────

    def _changed(self, service_id: str) -> None:
        self._bus.publish("service", self.describe(service_id))

    def _set_state(self, service_id: str, state: str, error: str = "") -> None:
        runtime = self._runtime(service_id)
        if (runtime.state, runtime.error) != (state, error):
            runtime.state, runtime.error = state, error
            self._changed(service_id)

    async def start(self, service_id: str, *, wait: bool = False) -> None:
        config, runtime = self.config(service_id), self._runtime(service_id)
        async with runtime.lock:
            if runtime.state in RUNNING:
                return
            await self._cancel(runtime)
            self._db.update("services", service_id, {"wanted": 1})
            runtime.restarts = 0
            self._journal.log("INFO", "service", f"Démarrage de {config['name']}", service_id)
            self._set_state(service_id, STARTING)
            runtime.task = asyncio.create_task(self._launch(service_id))
        if wait:
            await asyncio.gather(runtime.task, return_exceptions=True)

    async def stop(self, service_id: str, *, forget: bool = True) -> None:
        """Arrête un service. `forget=False` conserve l'intention de le relancer au prochain démarrage."""
        config, runtime = self.config(service_id), self._runtime(service_id)
        async with runtime.lock:
            if forget:
                self._db.update("services", service_id, {"wanted": 0})
            if runtime.state == STOPPED:
                return
            was_running = runtime.state in RUNNING
            self._set_state(service_id, STOPPING)
            await self._cancel(runtime)
            await self._teardown(runtime)
            self._set_state(service_id, STOPPED)
            if was_running:
                self._journal.log("INFO", "service", f"{config['name']} est arrêté", service_id)

    async def restart(self, service_id: str) -> None:
        await self.stop(service_id)
        await self.start(service_id)

    async def restore(self) -> None:
        """Relance les services automatiques et ceux qui tournaient avant l'arrêt du gestionnaire."""
        for service_id in self.ids():
            config = self.config(service_id)
            if config["autostart"] or config["wanted"]:
                await self.start(service_id)

    async def shutdown(self) -> None:
        await asyncio.gather(*(self.stop(service_id, forget=False) for service_id in self.ids()))

    @staticmethod
    async def _cancel(runtime: Runtime) -> None:
        tasks = [task for task in (runtime.task, runtime.monitor) if task and not task.done()]
        runtime.task = runtime.monitor = None
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @staticmethod
    async def _teardown(runtime: Runtime) -> None:
        gateway, process = runtime.gateway, runtime.process
        runtime.gateway = runtime.process = runtime.target = None
        runtime.started_at = runtime.info = None
        if gateway:
            await gateway.stop()
        if process:
            await process.stop()

    async def _launch(self, service_id: str) -> None:
        config, runtime = self.config(service_id), self._runtime(service_id)
        try:
            if not port_is_free(config["port"]):
                raise ServiceError(f"Le port {config['port']} est déjà utilisé par un autre programme.")
            target = self._target(config)
            if config["kind"] == "http":
                url, runtime.health_url = config["url"], ""
                if authorization := await self._secrets.get(upstream_secret(service_id)):
                    self._journal.redact.add(authorization)
                    target.headers["Authorization"] = authorization
            else:
                url = await self._start_supergateway(config, runtime, target)
            # Sans son application, le serveur ne peut pas répondre : le contrôle régulier s'y reliera.
            missing = self._companion(config)
            await self._wait_until_ready(runtime)
            if not missing:
                runtime.info = await probe(self._http, url, target.headers, timeout=self._start_timeout)
            target.url = url
            gateway = service_gateway(self._relay, target, config["port"], config["endpoint"])
            try:
                await gateway.start()
            except OSError as error:
                raise ServiceError(f"Écoute impossible sur le port {config['port']} : {error}") from error
            runtime.gateway, runtime.target, runtime.started_at = gateway, target, time.time()
        except asyncio.CancelledError:
            await self._teardown(runtime)
            raise
        except (ServiceError, ProcessError, ProbeError, SecretError) as error:
            await self._teardown(runtime)
            self._failed(service_id, config, str(error))
            return
        except Exception as error:
            await self._teardown(runtime)
            self._failed(service_id, config, f"Erreur interne : {type(error).__name__}: {error}")
            return
        runtime.monitor = asyncio.create_task(self._monitor(service_id))
        if missing:
            self._set_state(service_id, DISCONNECTED, missing)
            self._journal.log("WARNING", "service", f"{config['name']} : {missing}", service_id)
            return
        self._set_state(service_id, ACTIVE)
        self._journal.log(
            "SUCCESS",
            "service",
            f"{config['name']} répond sur le port {config['port']} ({len(runtime.info['tools'])} outils)",
            service_id,
        )

    async def _start_supergateway(
        self, config: dict[str, Any], runtime: Runtime, target: Target
    ) -> str:
        service_id = config["id"]
        if not self._paths.supergateway.exists():
            raise ServiceError("supergateway n'est pas installé : relance install.sh.")
        node = resolve_command("node")
        port, internal_key = pick_free_port(), secrets.token_urlsafe(32)
        self._journal.redact.add(internal_key)
        env = dict(config["env"])
        for variable in config["secret_env"]:
            value = await self._secrets.get(secret_name(service_id, variable))
            if value is None:
                raise ServiceError(f"La variable secrète {variable} n'a pas de valeur.")
            self._journal.redact.add(value)
            env[variable] = value
        env["SUPERGATEWAY_API_KEY"] = internal_key

        if config["kind"] == "stdio":
            command = resolve_command(config["command"], env.get("PATH"))
            source = ["--stdio", shlex.join([command, *config["args"]])]
        else:
            source = ["--sse", config["url"]]
            if authorization := await self._secrets.get(upstream_secret(service_id)):
                self._journal.redact.add(authorization)
                source += ["--header", f"Authorization: {authorization}"]

        cwd = str(Path(config["cwd"]).expanduser()) if config["cwd"] else str(Path.home())
        if not Path(cwd).is_dir():
            raise ServiceError(f"Répertoire de travail introuvable : {cwd}")

        def on_line(stream: str, line: str) -> None:
            lowered = line.lower()
            failed = stream == "stderr" and any(word in lowered for word in ("error", "traceback", "fatal"))
            self._journal.log("ERROR" if failed else "DEBUG", "service", line, service_id)

        def on_exit(code: int) -> None:
            if runtime.state in (ACTIVE, DISCONNECTED):
                runtime.task = asyncio.create_task(self._crashed(service_id, code))

        runtime.process = ManagedProcess(f"{self._scope}:{service_id}", on_line, on_exit)
        await runtime.process.start(
            [
                node, str(self._paths.supergateway), *source,
                "--outputTransport", "streamableHttp", "--stateful", "--sessionTimeout", "3600000",
                "--host", "127.0.0.1", "--port", str(port), "--healthEndpoint", "/healthz",
            ],
            env=env,
            cwd=cwd,
        )
        target.headers["Authorization"] = f"Bearer {internal_key}"
        runtime.health_url = f"http://127.0.0.1:{port}/healthz"
        return f"http://127.0.0.1:{port}/mcp"

    async def _wait_until_ready(self, runtime: Runtime) -> None:
        deadline = time.monotonic() + self._start_timeout
        while runtime.process and not await self._healthy(runtime.health_url):
            if not runtime.process.alive:
                raise ServiceError(
                    f"Le processus s'est arrêté au démarrage (code {runtime.process.returncode}). Consulte le journal."
                )
            if time.monotonic() > deadline:
                raise ServiceError("La passerelle n'a pas démarré à temps.")
            await asyncio.sleep(0.2)

    async def _healthy(self, url: str) -> bool:
        try:
            async with self._http.get(url, timeout=aiohttp.ClientTimeout(total=3)) as response:
                return response.status == 200
        except (aiohttp.ClientError, TimeoutError):
            return False

    async def _monitor(self, service_id: str) -> None:
        """Contrôle régulier de la passerelle, du serveur distant et de l'application compagnon."""
        runtime, failures = self._runtime(service_id), 0
        while True:
            config, problem = self.config(service_id), ""
            if runtime.health_url:
                reachable = await self._healthy(runtime.health_url)
            else:
                parts = urlsplit(config["url"])
                reachable = await self._reachable(
                    parts.hostname or "", parts.port or (443 if parts.scheme == "https" else 80)
                )
            failures = 0 if reachable else failures + 1
            if failures >= 2:
                problem = "Le serveur MCP ne répond plus."
            elif config["companion_port"] and not port_is_listening(config["companion_port"]):
                label = config["companion_label"] or "L'application compagnon"
                problem = f"{label} ne répond pas sur le port {config['companion_port']}."
            elif missing := self._companion(config):
                problem = missing
            elif not runtime.info or (runtime.info["expects_tools"] and not runtime.info["tools"]):
                problem = await self._look_for_tools(service_id, runtime)

            if problem and runtime.state == ACTIVE:
                self._journal.log("WARNING", "service", f"{config['name']} : {problem}", service_id)
                self._set_state(service_id, DISCONNECTED, problem)
            elif not problem and not failures and runtime.state == DISCONNECTED:
                self._journal.log("SUCCESS", "service", f"{config['name']} est de nouveau joignable", service_id)
                self._set_state(service_id, ACTIVE)
            await asyncio.sleep(self._check_interval)

    async def _look_for_tools(self, service_id: str, runtime: Runtime) -> str:
        """Un serveur sans outil attend souvent son application : on lui redemande sa liste."""
        target = runtime.target
        if not target:
            return ""
        try:
            info = await probe(self._http, target.url, target.headers, timeout=60)
        except ProbeError as error:
            return self._journal.redact(str(error))
        if not info["tools"]:
            return "Le serveur répond, mais n'annonce aucun outil : l'application qu'il pilote n'est pas reliée."
        runtime.info = info
        self._changed(service_id)
        return ""

    @staticmethod
    async def _reachable(host: str, port: int) -> bool:
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
        except (OSError, TimeoutError):
            return False
        writer.close()
        return True

    async def _crashed(self, service_id: str, code: int) -> None:
        config, runtime = self.config(service_id), self._runtime(service_id)
        if runtime.monitor:
            runtime.monitor.cancel()
        if runtime.started_at and time.time() - runtime.started_at > STABLE_AFTER:
            runtime.restarts = 0
        await self._teardown(runtime)
        self._failed(service_id, config, f"Arrêt inattendu du processus (code {code}).")
        if not config["auto_restart"]:
            return
        while runtime.state == ERROR and runtime.restarts < MAX_RESTARTS:
            delay = self._restart_delay * 2**runtime.restarts
            runtime.restarts += 1
            self._journal.log(
                "INFO",
                "service",
                f"{config['name']} : relance {runtime.restarts}/{MAX_RESTARTS} dans {delay:g} s",
                service_id,
            )
            await asyncio.sleep(delay)
            self._set_state(service_id, STARTING)
            await self._launch(service_id)

    def _failed(self, service_id: str, config: dict[str, Any], message: str) -> None:
        message = self._journal.redact(message)
        self._set_state(service_id, ERROR, message)
        self._journal.log("ERROR", "service", f"{config['name']} : {message}", service_id)
        self._notify(f"{config['name']} est en erreur", message)

    # ── Test à la demande ────────────────────────────────────────────────────

    async def test(self, service_id: str) -> dict[str, Any]:
        """Teste le serveur MCP derrière la passerelle, avec une nouvelle session."""
        config, runtime = self.config(service_id), self._runtime(service_id)
        if not runtime.target or not runtime.target.url:
            raise ServiceError("Démarre le service avant de le tester.")
        self._journal.log("INFO", "test", f"Test MCP de {config['name']}", service_id)
        try:
            result = await probe(self._http, runtime.target.url, runtime.target.headers)
        except ProbeError as error:
            self._journal.log("ERROR", "test", f"{config['name']} : {error}", service_id)
            raise ServiceError(self._journal.redact(str(error))) from error
        self._journal.log(
            "SUCCESS",
            "test",
            f"{config['name']} : {len(result['tools'])} outils, {result['latency_ms']} ms",
            service_id,
        )
        runtime.info = result
        self._changed(service_id)
        return result
