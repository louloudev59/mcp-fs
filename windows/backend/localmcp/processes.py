"""Lancement et arrêt fiables de processus Windows, enfants compris."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

from .paths import local_app_data
from .win32 import CREATE_NO_WINDOW, CREATE_SUSPENDED, Job, listening_ports

MAX_LINE = 64 * 1024
PLAIN_ARGUMENT = re.compile(r"[\w\-./:\\=@+]+", re.ASCII)
SHELL_CHARACTERS = re.compile(r'([()\[\]%!^"`<>&|;, *?])')

LineHandler = Callable[[str, str], None]
ExitHandler = Callable[[int], None]

# Un job par processus lancé, indexé par sa marque.
_jobs: dict[str, Job] = {}


class ProcessError(RuntimeError):
    pass


def search_path(extra: str | None = None) -> str:
    """PATH complété : un programme installé après l'ouverture de session n'y figure pas encore."""
    home, local = Path.home(), local_app_data()
    candidates = [
        *(extra or os.environ.get("PATH", "")).split(os.pathsep),
        str(home / ".local" / "bin"),
        str(home / ".cargo" / "bin"),
        str(Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "npm"),
        str(Path(os.environ.get("ProgramFiles") or r"C:\Program Files") / "nodejs"),
        str(local / "Programs" / "uv"),
        str(local / "Microsoft" / "WinGet" / "Links"),
        str(local / "Microsoft" / "WindowsApps"),
    ]
    return os.pathsep.join(dict.fromkeys(path for path in candidates if path))


def resolve_command(command: str, path: str | None = None) -> str:
    expanded = os.path.expandvars(os.path.expanduser(command.strip().strip('"')))
    if not expanded:
        raise ProcessError("Aucune commande n'est configurée.")
    found = shutil.which(expanded, path=search_path(path))
    if not found:
        raise ProcessError(f"Commande introuvable ou non exécutable : {command}")
    return os.path.abspath(found)


def shell_command(argv: Sequence[str]) -> str:
    """Ligne de commande pour cmd.exe, que supergateway utilise pour lancer un serveur STDIO.

    Chaque caractère spécial est précédé de ^ : cmd.exe ne peut ni l'interpréter, ni développer
    une variable. Un script .cmd ou .bat relit ses arguments, d'où le second passage.
    """
    program, *arguments = argv
    batch = program.lower().endswith((".cmd", ".bat"))

    def escape(argument: str) -> str:
        if PLAIN_ARGUMENT.fullmatch(argument):
            return argument
        quoted = re.sub(r'(\\*)"', r'\1\1\\"', argument)
        quoted = '"' + re.sub(r"(\\+)$", r"\1\1", quoted) + '"'
        for _ in range(2 if batch else 1):
            quoted = SHELL_CHARACTERS.sub(r"^\1", quoted)
        return quoted

    return " ".join([SHELL_CHARACTERS.sub(r"^\1", program), *map(escape, arguments)])


def port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        # Sous Windows, SO_REUSEADDR autoriserait à voler un port déjà écouté.
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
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
    return port in listening_ports()


def marked_processes(prefix: str) -> list[int]:
    """Processus en vie, descendants compris, dont la marque commence par `prefix`."""
    return [pid for marker, job in list(_jobs.items()) if marker.startswith(prefix) for pid in job.pids()]


async def kill_marked(prefix: str, grace: float = 5.0) -> int:
    """Arrête les processus marqués et tous leurs descendants."""
    count = len(marked_processes(prefix))
    selected = [marker for marker in _jobs if marker.startswith(prefix)]
    for marker in selected:
        _jobs[marker].terminate()
    deadline = time.monotonic() + grace
    while marked_processes(prefix) and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
    for marker in selected:
        if job := _jobs.pop(marker, None):
            job.close()
    return count


def child_environment(changes: dict[str, str] | None) -> dict[str, str]:
    """Les noms de variables ne distinguent pas la casse : Path et PATH sont la même."""
    environment = {name.upper(): value for name, value in os.environ.items()}
    environment.setdefault("PYTHONUTF8", "1")  # sinon Python écrit ses journaux en cp1252
    environment.update({name.upper(): value for name, value in (changes or {}).items()})
    environment["PATH"] = search_path(environment.get("PATH"))
    return environment


class ManagedProcess:
    """Un processus et tous ses descendants, réunis dans un job Windows."""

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
        job = None
        try:
            job = Job()
            # Suspendu jusqu'à son entrée dans le job : aucun enfant ne peut y échapper.
            self._process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=cwd or None,
                env=child_environment(env),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW | CREATE_SUSPENDED,
            )
            job.adopt(self._process.pid)
        except OSError as error:
            if self._process and self._process.returncode is None:
                self._process.kill()
                await self._process.wait()
            if job:
                job.close()
            raise ProcessError(f"Impossible de lancer {argv[0]} : {error.strerror or error}") from error
        _jobs[self.marker] = job
        self._watcher = asyncio.create_task(self._watch())

    async def _watch(self) -> None:
        assert self._process
        readers = [
            asyncio.create_task(self._read(self._process.stdout, "stdout")),
            asyncio.create_task(self._read(self._process.stderr, "stderr")),
        ]
        # wait() attendrait aussi la fermeture des sorties, qu'un enfant survivant peut garder ouvertes.
        while (code := self._process.returncode) is None:
            await asyncio.sleep(0.2)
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
        """Termine tout le job : Windows n'a pas de SIGTERM pour un programme sans fenêtre."""
        self._stopping = True
        await kill_marked(self.marker, grace)
        if self.alive:
            assert self._process
            await asyncio.wait_for(self._process.wait(), grace)
        if self._watcher:
            await asyncio.gather(self._watcher, return_exceptions=True)
