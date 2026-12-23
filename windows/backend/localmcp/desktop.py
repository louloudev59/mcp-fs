"""Notifications Windows et démarrage à l'ouverture de session."""

from __future__ import annotations

import asyncio
import os
import subprocess
import winreg

from . import APP_ID
from .paths import START_SCRIPT, python_executable
from .win32 import CREATE_NO_WINDOW

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "LocalMCP Connector"
_running: set[asyncio.Task[None]] = set()

# Le titre et le texte passent par l'environnement : ils ne sont jamais lus comme du code.
TOAST = """
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$kind = [Windows.UI.Notifications.ToastTemplateType]::ToastText02
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent($kind)
$texts = $xml.GetElementsByTagName('text')
[void]$texts.Item(0).AppendChild($xml.CreateTextNode($env:LOCALMCP_TITLE))
[void]$texts.Item(1).AppendChild($xml.CreateTextNode($env:LOCALMCP_BODY))
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:LOCALMCP_APP_ID).Show($toast)
"""


def notify(title: str, body: str) -> None:
    """Affiche une notification sans attendre ni bloquer l'appelant."""

    async def send() -> None:
        try:
            process = await asyncio.create_subprocess_exec(
                "powershell.exe", "-NoProfile", "-NonInteractive", "-Command", TOAST,
                env={
                    **os.environ,
                    "LOCALMCP_TITLE": title,
                    "LOCALMCP_BODY": body[:300],
                    "LOCALMCP_APP_ID": APP_ID,
                },
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
            )
            await process.wait()
        except OSError:
            pass  # PowerShell indisponible : l'événement reste dans le journal

    task = asyncio.get_running_loop().create_task(send())
    _running.add(task)
    task.add_done_callback(_running.discard)


def background_command() -> list[str]:
    """Commande qui lance le gestionnaire en arrière-plan, sans fenêtre."""
    return [python_executable(console=False), str(START_SCRIPT), "background"]


async def login_start_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, RUN_VALUE)[0])
    except FileNotFoundError:
        return False


async def set_login_start(enabled: bool) -> None:
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if enabled:
                command = subprocess.list2cmdline(background_command())
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, command)
            else:
                winreg.DeleteValue(key, RUN_VALUE)
    except FileNotFoundError:
        pass  # déjà désactivé
    except OSError as error:
        raise ValueError(f"Windows a refusé la modification : {error}") from error
