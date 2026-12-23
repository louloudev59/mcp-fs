from __future__ import annotations

import asyncio
import sys
import time
import uuid
from pathlib import Path

import aiohttp
import pytest

from localmcp.database import Database
from localmcp.events import EventBus
from localmcp.gateway import Relay
from localmcp.journal import Journal
from localmcp.keys import KeyManager
from localmcp.paths import Paths
from localmcp.processes import kill_marked, pick_free_port
from localmcp.secret_store import MemoryStore
from localmcp.services import ServiceManager

STDIO_SERVER = Path(__file__).parent / "fixtures/stdio_server.py"


async def until(condition, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "Condition non atteinte à temps"
        await asyncio.sleep(0.05)


class Harness:
    """Cœur complet de l'application, avec un trousseau en mémoire."""

    def __init__(self, data: Path, http: aiohttp.ClientSession, secrets: MemoryStore, **relay):
        self.paths = Paths(data=data, runtime=data / "run")
        self.paths.prepare()
        self.scope = f"test-{uuid.uuid4().hex}"
        self.http = http
        self.secrets = secrets
        self.notifications: list[tuple[str, str]] = []
        self.db = Database(self.paths.database)
        self.bus = EventBus()
        self.journal = Journal(self.db, self.bus)
        self.keys = KeyManager(self.db)
        self.relay = Relay(self.db, self.keys, self.journal, http, **relay)
        self.services = ServiceManager(
            db=self.db,
            bus=self.bus,
            journal=self.journal,
            secret_store=secrets,
            relay=self.relay,
            http=http,
            paths=self.paths,
            scope=self.scope,
            notify=lambda title, body: self.notifications.append((title, body)),
            start_timeout=30,
            check_interval=0.2,
            restart_delay=0.1,
        )

    def add_stdio(self, **changes) -> dict:
        return self.services.create(
            {
                "name": "Service de test",
                "kind": "stdio",
                "command": sys.executable,
                "args": [str(STDIO_SERVER)],
                "port": pick_free_port(),
                **changes,
            }
        )

    async def close(self) -> None:
        await self.services.shutdown()
        await kill_marked(self.scope, grace=1)
        self.db.close()


@pytest.fixture
async def http():
    async with aiohttp.ClientSession() as session:
        yield session


@pytest.fixture
async def make_core(tmp_path, http):
    opened: list[Harness] = []
    secrets = MemoryStore()

    def make(**relay) -> Harness:
        core = Harness(tmp_path / "data", http, secrets, **relay)
        opened.append(core)
        return core

    yield make
    for core in opened:
        try:
            await core.close()
        except Exception as error:  # déjà fermé par le test
            if "closed database" not in str(error):
                raise


@pytest.fixture
def core(make_core):
    return make_core()
