"""Notifications GNOME et service utilisateur systemd."""

from __future__ import annotations

import asyncio
import shutil

UNIT = "localmcp-connector.service"
_running: set[asyncio.Task[None]] = set()


async def _run(*command: str) -> tuple[int, str]:
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except OSError as error:
        return 1, str(error)
    output, _ = await process.communicate()
    return process.returncode or 0, output.decode("utf-8", "replace").strip()


def notify(title: str, body: str) -> None:
    """Affiche une notification sans attendre ni bloquer l'appelant."""
    if not shutil.which("notify-send"):
        return

    async def send() -> None:
        await _run("notify-send", "--app-name=LocalMCP Connector", "--", title, body[:300])

    task = asyncio.get_running_loop().create_task(send())
    _running.add(task)
    task.add_done_callback(_running.discard)


async def login_start_enabled() -> bool:
    code, _ = await _run("systemctl", "--user", "is-enabled", "--quiet", UNIT)
    return code == 0


async def set_login_start(enabled: bool) -> None:
    code, output = await _run("systemctl", "--user", "enable" if enabled else "disable", UNIT)
    if code:
        raise ValueError(f"systemd a refusé la modification : {output}")
