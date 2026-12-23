"""TunnelManager : accès distant aux passerelles par ngrok ou Cloudflare."""

from __future__ import annotations

import asyncio
import json
import shutil
import re
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from .database import Database
from .events import EventBus
from .gateway import CHECK_HEADER, CHECK_PATH, ROUTER_ID, Relay
from .journal import Journal
from .paths import Paths
from .processes import ManagedProcess, ProcessError, resolve_command
from .secret_store import SecretError, SecretStore
from .services import ServiceManager

STOPPED, STARTING, ACTIVE = "stopped", "starting", "active"
ERROR, STOPPING, DISCONNECTED = "error", "stopping", "disconnected"
RUNNING = (STARTING, ACTIVE, DISCONNECTED)
MAX_RESTARTS = 5
STABLE_AFTER = 300
HOSTNAME = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")


class TunnelError(RuntimeError):
    """Erreur attendue, dont le message est destiné à l'utilisateur."""


@dataclass
class Signal:
    """Information extraite d'une ligne de sortie du fournisseur."""

    url: str = ""
    ready: bool = False
    error: str = ""


class TunnelProvider(ABC):
    id: str
    label: str
    binary: str
    needs_hostname = False
    secret_label = ""
    note = ""

    @abstractmethod
    def arguments(self, port: int, hostname: str, empty_config: str) -> list[str]: ...

    @abstractmethod
    def read(self, line: str) -> Signal: ...

    def environment(self, secret: str) -> dict[str, str]:
        return {}

    def secret_key(self, tunnel_id: str) -> str:
        return f"tunnel/{tunnel_id}/token"


class Ngrok(TunnelProvider):
    id, label, binary = "ngrok", "ngrok", "ngrok"
    secret_label = "Authtoken ngrok"
    note = "Offre gratuite : un seul domaine. Utilise le routeur commun pour plusieurs services."

    def arguments(self, port: int, hostname: str, empty_config: str) -> list[str]:
        address = ["--url", f"https://{hostname}"] if hostname else []
        return ["http", f"127.0.0.1:{port}", *address, "--log", "stdout", "--log-format", "json"]

    def environment(self, secret: str) -> dict[str, str]:
        return {"NGROK_AUTHTOKEN": secret}

    def secret_key(self, tunnel_id: str) -> str:
        return "tunnel/ngrok/authtoken"  # commun à tous les tunnels du compte

    def read(self, line: str) -> Signal:
        try:
            entry = json.loads(line)
        except ValueError:
            return Signal(error=line if "ERR_NGROK" in line else "")
        if not isinstance(entry, dict):
            return Signal()
        if entry.get("msg") == "started tunnel" and entry.get("url"):
            return Signal(url=str(entry["url"]), ready=True)
        error = str(entry.get("err") or "")
        failed = entry.get("lvl") in ("eror", "error", "crit") and error not in ("", "<nil>")
        return Signal(error=error if failed else "")


class Cloudflared(TunnelProvider):
    binary = "cloudflared"

    def read(self, line: str) -> Signal:
        ready = "Registered tunnel connection" in line
        return Signal(ready=ready, error=line if " ERR " in line else "")


class CloudflareNamed(Cloudflared):
    id, label = "cloudflare", "Cloudflare Tunnel"
    needs_hostname = True
    secret_label = "Jeton du tunnel"
    note = "Dans Cloudflare, fais pointer le nom d'hôte vers http://127.0.0.1:<port affiché>."

    def arguments(self, port: int, hostname: str, empty_config: str) -> list[str]:
        return ["tunnel", "--config", empty_config, "--no-autoupdate", "run"]

    def environment(self, secret: str) -> dict[str, str]:
        return {"TUNNEL_TOKEN": secret}


class CloudflareQuick(Cloudflared):
    id, label = "cloudflare-quick", "Cloudflare, tunnel rapide"
    note = "Pour les essais : l'adresse change à chaque démarrage et SSE n'est pas pris en charge."
    address = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")

    def arguments(self, port: int, hostname: str, empty_config: str) -> list[str]:
        url = f"http://127.0.0.1:{port}"
        return ["tunnel", "--config", empty_config, "--no-autoupdate", "--url", url]

    def read(self, line: str) -> Signal:
        signal = super().read(line)
        match = self.address.search(line)
        if match and match[0] != "https://api.trycloudflare.com":
            signal.url = match[0]
        return signal


PROVIDERS: dict[str, TunnelProvider] = {
    provider.id: provider for provider in (Ngrok(), CloudflareNamed(), CloudflareQuick())
}


@dataclass
class TunnelRuntime:
    state: str = STOPPED
    error: str = ""
    url: str = ""
    ready: bool = False
    provider_error: str = ""
    started_at: float | None = None
    restarts: int = 0
    process: ManagedProcess | None = None
    task: asyncio.Task[None] | None = None
    monitor: asyncio.Task[None] | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class TunnelManager:
    def __init__(
        self,
        *,
        db: Database,
        bus: EventBus,
        journal: Journal,
        secret_store: SecretStore,
        services: ServiceManager,
        relay: Relay,
        http: aiohttp.ClientSession,
        paths: Paths,
        scope: str,
        router_port: int,
        notify: Callable[[str, str], None] = lambda title, body: None,
        start_timeout: float = 45,
        check_interval: float = 30,
        restart_delay: float = 3,
    ):
        self._db = db
        self._bus = bus
        self._journal = journal
        self._secrets = secret_store
        self._services = services
        self._relay = relay
        self._http = http
        self._paths = paths
        self._scope = scope
        self._router_port = router_port
        self._notify = notify
        self._start_timeout = start_timeout
        self._check_interval = check_interval
        self._restart_delay = restart_delay
        self._runtimes: dict[str, TunnelRuntime] = {}

    # ── Configuration ────────────────────────────────────────────────────────

    def config(self, tunnel_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM tunnels WHERE id = ?", (tunnel_id,))
        if not row:
            raise KeyError("Tunnel inconnu.")
        row["autostart"], row["wanted"] = bool(row["autostart"]), bool(row["wanted"])
        return row

    def ids(self) -> list[str]:
        return [row["id"] for row in self._db.all("SELECT id FROM tunnels ORDER BY created_at")]

    def _runtime(self, tunnel_id: str) -> TunnelRuntime:
        return self._runtimes.setdefault(tunnel_id, TunnelRuntime())

    def state(self, tunnel_id: str) -> str:
        return self._runtime(tunnel_id).state

    def _port(self, config: dict[str, Any]) -> int:
        if config["service_id"]:
            return self._services.config(config["service_id"])["port"]
        return self._router_port

    def _endpoints(self, config: dict[str, Any], url: str) -> list[dict[str, str]]:
        """Adresses MCP publiques réellement servies par ce tunnel."""
        if not url:
            return []
        if config["service_id"]:
            service = self._services.config(config["service_id"])
            return [{"service_id": service["id"], "url": url + service["endpoint"]}]
        return [
            {"service_id": service["id"], "url": f"{url}/{service['slug']}/mcp"}
            for service in map(self._services.config, self._services.ids())
            if service["auth_required"]
        ]

    def describe(self, tunnel_id: str) -> dict[str, Any]:
        config, runtime = self.config(tunnel_id), self._runtime(tunnel_id)
        return {
            **config,
            "provider_label": PROVIDERS[config["provider"]].label,
            "state": runtime.state,
            "error": runtime.error,
            "url": runtime.url,
            "started_at": runtime.started_at,
            "port": self._port(config),
            "endpoints": self._endpoints(config, runtime.url),
        }

    def list(self) -> list[dict[str, Any]]:
        return [self.describe(tunnel_id) for tunnel_id in self.ids()]

    async def providers(self) -> list[dict[str, Any]]:
        result = []
        for provider in PROVIDERS.values():
            try:
                installed = bool(self._binary(provider))
            except ProcessError:
                installed = False
            result.append(
                {
                    "id": provider.id,
                    "label": provider.label,
                    "installed": installed,
                    "needs_hostname": provider.needs_hostname,
                    "secret_label": provider.secret_label,
                    "note": provider.note,
                }
            )
        return result

    def _binary(self, provider: TunnelProvider) -> str:
        bundled = shutil.which(str(self._paths.bin / provider.binary))
        return bundled or resolve_command(provider.binary)

    def _check_service(self, service_id: str | None) -> None:
        if service_id and not self._services.config(service_id)["auth_required"]:
            raise TunnelError("Active l'authentification du service avant de l'exposer.")

    async def create(self, data: dict[str, Any]) -> dict[str, Any]:
        provider = PROVIDERS.get(str(data.get("provider")))
        if not provider:
            raise TunnelError("Fournisseur de tunnel inconnu.")
        name = str(data.get("name") or "").strip()[:80] or provider.label
        hostname = str(data.get("hostname") or "").strip().lower()
        hostname = hostname.removeprefix("https://").rstrip("/")
        if hostname and not HOSTNAME.fullmatch(hostname):
            raise TunnelError("Le nom d'hôte est invalide. Exemple : mcp.mon-domaine.fr")
        if provider.needs_hostname and not hostname:
            raise TunnelError("Ce fournisseur demande un nom d'hôte.")
        service_id = data.get("service_id") or None
        self._check_service(service_id)

        tunnel_id = uuid.uuid4().hex
        if secret := str(data.get("secret") or "").strip():
            self._journal.redact.add(secret)
            await self._secrets.set(provider.secret_key(tunnel_id), secret)
        self._db.insert(
            "tunnels",
            {
                "id": tunnel_id,
                "name": name,
                "provider": provider.id,
                "service_id": service_id,
                "hostname": hostname,
                "autostart": int(bool(data.get("autostart"))),
                "created_at": time.time(),
            },
        )
        self._journal.log("INFO", "tunnel", f"Tunnel ajouté : {name}", service_id)
        self._changed(tunnel_id)
        return self.describe(tunnel_id)

    async def set_secret(self, tunnel_id: str, value: str) -> None:
        provider = PROVIDERS[self.config(tunnel_id)["provider"]]
        if not provider.secret_label or not value.strip():
            raise TunnelError("Aucun identifiant à enregistrer.")
        self._journal.redact.add(value.strip())
        await self._secrets.set(provider.secret_key(tunnel_id), value.strip())

    async def delete(self, tunnel_id: str) -> None:
        config = self.config(tunnel_id)
        await self.stop(tunnel_id)
        await self._secrets.delete(f"tunnel/{tunnel_id}/token")
        self._db.execute("DELETE FROM tunnels WHERE id = ?", (tunnel_id,))
        self._runtimes.pop(tunnel_id, None)
        self._journal.log("INFO", "tunnel", f"Tunnel supprimé : {config['name']}")
        self._bus.publish("tunnel_deleted", tunnel_id)

    async def detach_service(self, service_id: str) -> None:
        """À appeler avant de supprimer un service : ses tunnels disparaissent avec lui."""
        for tunnel_id in self.ids():
            if self.config(tunnel_id)["service_id"] == service_id:
                await self.delete(tunnel_id)

    # ── Cycle de vie ─────────────────────────────────────────────────────────

    def _changed(self, tunnel_id: str) -> None:
        self._bus.publish("tunnel", self.describe(tunnel_id))

    def _set_state(self, tunnel_id: str, state: str, error: str = "") -> None:
        runtime = self._runtime(tunnel_id)
        if (runtime.state, runtime.error) != (state, error):
            runtime.state, runtime.error = state, error
            self._changed(tunnel_id)

    async def start(self, tunnel_id: str, *, wait: bool = False) -> None:
        config, runtime = self.config(tunnel_id), self._runtime(tunnel_id)
        async with runtime.lock:
            if runtime.state in RUNNING:
                return
            self._check_service(config["service_id"])
            await self._cancel(runtime)
            self._db.update("tunnels", tunnel_id, {"wanted": 1})
            runtime.restarts = 0
            self._journal.log("INFO", "tunnel", f"Démarrage de {config['name']}", config["service_id"])
            self._set_state(tunnel_id, STARTING)
            runtime.task = asyncio.create_task(self._launch(tunnel_id))
        if wait:
            await asyncio.gather(runtime.task, return_exceptions=True)

    async def stop(self, tunnel_id: str, *, forget: bool = True) -> None:
        config, runtime = self.config(tunnel_id), self._runtime(tunnel_id)
        async with runtime.lock:
            if forget:
                self._db.update("tunnels", tunnel_id, {"wanted": 0})
            if runtime.state == STOPPED:
                return
            self._set_state(tunnel_id, STOPPING)
            await self._cancel(runtime)
            await self._teardown(runtime)
            self._set_state(tunnel_id, STOPPED)
            self._journal.log("INFO", "tunnel", f"{config['name']} est arrêté", config["service_id"])

    async def restart(self, tunnel_id: str) -> None:
        await self.stop(tunnel_id)
        await self.start(tunnel_id)

    async def restore(self) -> None:
        for tunnel_id in self.ids():
            config = self.config(tunnel_id)
            if config["autostart"] or config["wanted"]:
                try:
                    await self.start(tunnel_id)
                except TunnelError as error:
                    self._failed(tunnel_id, config, str(error))

    async def shutdown(self) -> None:
        await asyncio.gather(*(self.stop(tunnel_id, forget=False) for tunnel_id in self.ids()))

    @staticmethod
    async def _cancel(runtime: TunnelRuntime) -> None:
        tasks = [task for task in (runtime.task, runtime.monitor) if task and not task.done()]
        runtime.task = runtime.monitor = None
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @staticmethod
    async def _teardown(runtime: TunnelRuntime) -> None:
        process, runtime.process = runtime.process, None
        runtime.url, runtime.ready, runtime.started_at = "", False, None
        if process:
            await process.stop()

    async def _launch(self, tunnel_id: str) -> None:
        config, runtime = self.config(tunnel_id), self._runtime(tunnel_id)
        provider = PROVIDERS[config["provider"]]
        runtime.provider_error = ""
        try:
            await self._spawn(config, runtime, provider)
            deadline = time.monotonic() + self._start_timeout
            while not (runtime.url and runtime.ready):
                if not runtime.process or not runtime.process.alive:
                    raise TunnelError(runtime.provider_error or f"{provider.label} s'est arrêté.")
                if time.monotonic() > deadline:
                    raise TunnelError(runtime.provider_error or "Le tunnel n'a pas démarré à temps.")
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            await self._teardown(runtime)
            raise
        except (TunnelError, ProcessError, SecretError, OSError) as error:
            await self._teardown(runtime)
            self._failed(tunnel_id, config, str(error))
            return
        runtime.started_at = time.time()
        self._db.update(
            "tunnels", tunnel_id, {"last_url": runtime.url, "last_started_at": runtime.started_at}
        )
        self._changed(tunnel_id)
        runtime.monitor = asyncio.create_task(self._monitor(tunnel_id))

    async def _spawn(
        self, config: dict[str, Any], runtime: TunnelRuntime, provider: TunnelProvider
    ) -> None:
        secret = ""
        if provider.secret_label:
            secret = await self._secrets.get(provider.secret_key(config["id"])) or ""
            if not secret:
                raise TunnelError(f"Identifiant manquant : {provider.secret_label}.")
            self._journal.redact.add(secret)
        # Un fichier vide évite d'hériter d'une configuration cloudflared personnelle.
        empty_config = self._paths.runtime / "cloudflared-empty.yml"
        empty_config.touch(mode=0o600)
        if provider.needs_hostname:
            runtime.url = f"https://{config['hostname']}"

        def on_line(stream: str, line: str) -> None:
            signal = provider.read(line)
            runtime.url = signal.url or runtime.url
            runtime.ready = runtime.ready or signal.ready
            if signal.error:
                runtime.provider_error = self._journal.redact(signal.error)[:500]
            level = "WARNING" if signal.error else "DEBUG"
            self._journal.log(level, "tunnel", line, config["service_id"])

        def on_exit(code: int) -> None:
            if runtime.started_at and runtime.state in RUNNING:
                runtime.task = asyncio.create_task(self._crashed(config["id"], code))

        runtime.process = ManagedProcess(f"{self._scope}:tunnel-{config['id']}", on_line, on_exit)
        arguments = provider.arguments(self._port(config), config["hostname"], str(empty_config))
        await runtime.process.start(
            [self._binary(provider), *arguments], env=provider.environment(secret)
        )

    async def check(self, tunnel_id: str) -> str:
        """Appelle l'URL publique et renvoie le problème constaté, ou une chaîne vide."""
        config, runtime = self.config(tunnel_id), self._runtime(tunnel_id)
        if not runtime.url:
            return "Le tunnel n'a pas d'adresse publique."
        if config["service_id"]:
            path = self._services.config(config["service_id"])["endpoint"]
        else:
            path = CHECK_PATH
        headers = {CHECK_HEADER: self._relay.check_token, "ngrok-skip-browser-warning": "1"}
        try:
            async with self._http.get(
                runtime.url + path,
                headers=headers,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                if response.status != 200:
                    return f"L'adresse publique répond HTTP {response.status}. Le service est-il démarré ?"
                answer = await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            return f"L'adresse publique est injoignable ({type(error).__name__})."
        expected = config["service_id"] or ROUTER_ID
        if not isinstance(answer, dict) or answer.get("target") != expected:
            return "L'adresse publique n'aboutit pas au bon service."
        return "" if answer.get("ready") else "Le service n'est pas prêt."

    async def test(self, tunnel_id: str) -> dict[str, Any]:
        config = self.config(tunnel_id)
        problem = await self.check(tunnel_id)
        self._journal.log(
            "ERROR" if problem else "SUCCESS",
            "test",
            f"{config['name']} : {problem or 'adresse publique joignable'}",
            config["service_id"],
        )
        return {"ok": not problem, "message": problem or "L'adresse publique aboutit à la passerelle."}

    async def _monitor(self, tunnel_id: str) -> None:
        config, runtime, failures = self.config(tunnel_id), self._runtime(tunnel_id), 0
        while True:
            problem = await self.check(tunnel_id)
            failures = failures + 1 if problem else 0
            if not problem and runtime.state != ACTIVE:
                self._set_state(tunnel_id, ACTIVE)
                self._journal.log(
                    "SUCCESS", "tunnel", f"{config['name']} : {runtime.url}", config["service_id"]
                )
            # Une adresse neuve met parfois quelques secondes à répondre.
            elif problem and failures >= (5 if runtime.state == STARTING else 2):
                if runtime.state != DISCONNECTED:
                    self._journal.log(
                        "WARNING", "tunnel", f"{config['name']} : {problem}", config["service_id"]
                    )
                self._set_state(tunnel_id, DISCONNECTED, problem)
            waiting = runtime.state == STARTING or failures == 1
            await asyncio.sleep(min(2, self._check_interval) if waiting else self._check_interval)

    async def _crashed(self, tunnel_id: str, code: int) -> None:
        config, runtime = self.config(tunnel_id), self._runtime(tunnel_id)
        if runtime.monitor:
            runtime.monitor.cancel()
        if runtime.started_at and time.time() - runtime.started_at > STABLE_AFTER:
            runtime.restarts = 0
        await self._teardown(runtime)
        self._failed(tunnel_id, config, f"Le tunnel s'est interrompu (code {code}).")
        while runtime.state == ERROR and runtime.restarts < MAX_RESTARTS:
            delay = self._restart_delay * 2**runtime.restarts
            runtime.restarts += 1
            await asyncio.sleep(delay)
            self._set_state(tunnel_id, STARTING)
            await self._launch(tunnel_id)

    def _failed(self, tunnel_id: str, config: dict[str, Any], message: str) -> None:
        message = self._journal.redact(message)
        self._set_state(tunnel_id, ERROR, message)
        self._journal.log("ERROR", "tunnel", f"{config['name']} : {message}", config["service_id"])
        self._notify(f"Tunnel {config['name']} en erreur", message)
