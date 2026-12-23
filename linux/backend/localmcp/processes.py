"""Lancement et arrêt fiables de processus, enfants compris."""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import socket
import time
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

MARKER = "LOCALMCP_INSTANCE"
MAX_LINE = 64 * 1024

LineHandler = Callable[[str, str], None]
ExitHandler = Callable[[int], None]


class ProcessError(RuntimeError):
    pass


def search_path(extra: str | None = None) -> str:
    """PATH complet : une session graphique ignore souvent les dossiers de l'utilisateur."""
    home = Path.home()
    candidates = [
        *(extra or os.environ.get("PATH", "")).split(os.pathsep),
        str(home / ".local/bin"),
        str(home / ".cargo/bin"),
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/snap/bin",
    ]
    return os.pathsep.join(dict.fromkeys(path for path in candidates if path))


def resolve_command(command: str, path: str | None = None) -> str:
    expanded = os.path.expanduser(command.strip())
    if not expanded:
        raise ProcessError("Aucune commande n'est configurée.")
    found = shutil.which(expanded, path=search_path(path))
    if not found:
        raise ProcessError(f"Commande introuvable ou non exécutable : {command}")
    return os.path.abspath(found)


def port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        # Sous Linux, SO_REUSEADDR ignore TIME_WAIT mais refuse un port réellement écouté.
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def port_is_listening(port: int) -> bool:
    """Contrôle passif : certaines applications n'acceptent qu'une connexion à la fois."""
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            columns = line.split()
            if columns[3] == "0A" and int(columns[1].rsplit(":", 1)[1], 16) == port:
                return True
    return False


def marked_processes(prefix: str) -> list[int]:
    """Processus de l'utilisateur dont la marque d'environnement commence par `prefix`."""
    needle = f"{MARKER}={prefix}".encode()
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            environment = (entry / "environ").read_bytes()
        except OSError:
            continue  # processus terminé ou appartenant à un autre utilisateur
        if any(item.startswith(needle) for item in environment.split(b"\0")):
            found.append(int(entry.name))
    return found


def send_signal(pids: Sequence[int], signum: signal.Signals) -> None:
    for pid in pids:
        try:
            os.kill(pid, signum)
        except (ProcessLookupError, PermissionError):
            pass


async def kill_marked(prefix: str, grace: float = 5.0) -> int:
    """Arrête les processus marqués, avec SIGKILL pour ceux qui résistent."""
    pids = marked_processes(prefix)
    send_signal(pids, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while marked_processes(prefix):
        if time.monotonic() > deadline:
            send_signal(marked_processes(prefix), signal.SIGKILL)
            break
        await asyncio.sleep(0.1)
    return len(pids)


class ManagedProcess:
    """Un processus, son groupe et tous ses descendants."""

    def __init__(self, scope: str, on_line: LineHandler, on_exit: ExitHandler | None = None):
        self.marker = f"{scope}:{uuid.uuid4().hex}"
        self._on_line = on_line
        self._on_exit = on_exit
        self._process: asyncio.subprocess.Process | None = None
        self._watcher: asyncio.Task[None] | None = None
        self._stopping = False

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process else None

    @property
    def alive(self) -> bool:
        return self._process is not None and self._process.returncode is None

    @property
    def returncode(self) -> int | None:
        return self._process.returncode if self._process else None

    async def start(
        self, argv: Sequence[str], *, env: dict[str, str] | None = None, cwd: str | None = None
    ) -> None:
        if self._process:
            raise ProcessError("Ce processus a déjà été lancé.")
        environment = {**os.environ, **(env or {}), MARKER: self.marker}
        environment["PATH"] = search_path(environment.get("PATH"))
        try:
            self._process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=cwd or None,
                env=environment,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
        except OSError as error:
            raise ProcessError(f"Impossible de lancer {argv[0]} : {error.strerror}") from error
        self._watcher = asyncio.create_task(self._watch())

    async def _watch(self) -> None:
        assert self._process
        readers = [
            asyncio.create_task(self._read(self._process.stdout, "stdout")),
            asyncio.create_task(self._read(self._process.stderr, "stderr")),
        ]
        code = await self._process.wait()
        # Un enfant peut garder la sortie ouverte : ne pas l'attendre indéfiniment.
        _, pending = await asyncio.wait(readers, timeout=1)
        for task in pending:
            task.cancel()
        if not self._stopping and self._on_exit:
            self._on_exit(code)

    async def _read(self, stream: asyncio.StreamReader | None, name: str) -> None:
        assert stream
        buffer = b""
        while chunk := await stream.read(8192):
            *lines, buffer = (buffer + chunk).split(b"\n")
            if len(buffer) > MAX_LINE:
                lines.append(buffer)
                buffer = b""
            for line in lines:
                self._emit(name, line)
        self._emit(name, buffer)

    def _emit(self, name: str, line: bytes) -> None:
        text = line.decode("utf-8", "replace").rstrip()
        if text:
            self._on_line(name, text)

    async def stop(self, grace: float = 8.0) -> None:
        self._stopping = True
        if self.alive:
            assert self._process
            # Le processus principal d'abord : il peut fermer proprement ses enfants.
            send_signal([self._process.pid], signal.SIGTERM)
            try:
                await asyncio.wait_for(self._process.wait(), grace)
            except TimeoutError:
                send_signal([self._process.pid], signal.SIGKILL)
                await self._process.wait()
        await kill_marked(self.marker, grace=2.0)
        if self._watcher:
            await asyncio.gather(self._watcher, return_exceptions=True)
