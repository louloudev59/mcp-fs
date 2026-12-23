"""Gestionnaire : assemble les modules et vit indépendamment de l'interface."""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import os
import secrets
import signal
import sys
from typing import IO

import aiohttp

from . import __version__, desktop
from .api import create_api
from .assistant import Assistant
from .database import Database
from .events import EventBus
from .gateway import LocalServer, Relay, shared_router
from .integrations import Integrations
from .journal import Journal
from .keys import KeyManager
from .paths import Paths
from .processes import kill_marked, pick_free_port
from .providers import AIProvider, FranceStudentProvider
from .roblox import companion_problem
from .secret_store import KeyringStore, SecretStore
from .services import ServiceManager
from .tunnels import TunnelManager

ROUTER_PORT = 8010


class AlreadyRunning(RuntimeError):
    pass


class Manager:
    def __init__(
        self,
        paths: Paths,
        *,
        secret_store: SecretStore | None = None,
        router_port: int = ROUTER_PORT,
    ):
        paths.prepare()
        self._lock = self._acquire_lock(paths)
        self.paths = paths
        self.router_port = router_port
        self.token = secrets.token_urlsafe(32)
        self.port = 0
        self.secrets = secret_store or KeyringStore()
        self.db = Database(paths.database)
        self.bus = EventBus()
        self.journal = Journal(self.db, self.bus)
        self.journal.redact.add(self.token)
        self.keys = KeyManager(self.db)
        # Stable d'un lancement à l'autre, pour retrouver les processus d'une instance interrompue.
        self.scope = "localmcp-" + hashlib.sha256(str(paths.data).encode()).hexdigest()[:16]
        self._servers: list[LocalServer] = []

    @staticmethod
    def _acquire_lock(paths: Paths) -> IO[str]:
        lock = open(paths.data / "manager.lock", "w", encoding="utf-8")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            lock.close()
            raise AlreadyRunning("LocalMCP Connector est déjà lancé.") from error
        return lock

    def notify(self, title: str, body: str) -> None:
        if self.db.get_setting("notifications", True):
            desktop.notify(title, body)

    async def start(self) -> None:
        leftovers = await kill_marked(self.scope)
        if leftovers:
            self.journal.log("WARNING", "app", f"{leftovers} processus d'une session interrompue arrêtés")
        self.http = aiohttp.ClientSession()
        self.relay = Relay(self.db, self.keys, self.journal, self.http)
        self.services = ServiceManager(
            db=self.db,
            bus=self.bus,
            journal=self.journal,
            secret_store=self.secrets,
            relay=self.relay,
            http=self.http,
            paths=self.paths,
            scope=self.scope,
            notify=self.notify,
            companion=companion_problem,
            reserved_ports=(self.router_port,),
        )
        self.tunnels = TunnelManager(
            db=self.db,
            bus=self.bus,
            journal=self.journal,
            secret_store=self.secrets,
            services=self.services,
            relay=self.relay,
            http=self.http,
            paths=self.paths,
            scope=self.scope,
            router_port=self.router_port,
            notify=self.notify,
        )
        self.integrations = Integrations(self.services, self.journal)
        self.ai: AIProvider = FranceStudentProvider(self.http, self.secrets, self.journal.redact)
        self.assistant = Assistant(self.db, self.journal, self.services, self.ai)

        router = shared_router(self.relay, self.services.target_for_slug, self.router_port)
        try:
            await router.start()
            self._servers.append(router)
        except OSError as error:
            self.journal.log("ERROR", "routing", f"Routeur commun indisponible : {error}")

        self.port = pick_free_port()
        api = LocalServer(create_api(self), self.port)
        await api.start()
        self._servers.append(api)
        self._write_session()
        self.journal.log("SUCCESS", "app", f"LocalMCP Connector {__version__} est démarré")
        await self.services.restore()
        await self.tunnels.restore()

    def _write_session(self) -> None:
        temporary = self.paths.session_file.with_suffix(".tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump({"port": self.port, "token": self.token, "pid": os.getpid()}, output)
        os.replace(temporary, self.paths.session_file)

    async def stop(self) -> None:
        self.paths.session_file.unlink(missing_ok=True)
        await self.tunnels.shutdown()
        await self.services.shutdown()
        for server in reversed(self._servers):
            await server.stop()
        await self.http.close()
        self.journal.log("INFO", "app", "LocalMCP Connector est arrêté")
        self.db.close()
        self._lock.close()


async def serve() -> None:
    manager = Manager(Paths.from_env())
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stopping.set)
    await manager.start()
    try:
        await stopping.wait()
    finally:
        await manager.stop()


def main() -> None:
    try:
        asyncio.run(serve())
    except AlreadyRunning as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
