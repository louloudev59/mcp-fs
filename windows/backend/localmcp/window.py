"""Fenêtre WebView2 de l'interface. La fermer n'arrête ni le gestionnaire ni les services."""

from __future__ import annotations

import ctypes
import os
import subprocess
import threading
import winreg
from pathlib import Path
from typing import Any

from . import APP_ID
from .desktop import background_command
from .paths import APP_ROOT, Paths
from .session import read_session
from .win32 import SingleInstance, show_existing_window

TITLE = "LocalMCP Connector"
START_TIMEOUT = 40
WEBVIEW2 = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

PAGE = """<!doctype html><meta charset="utf-8"><style>
body{{margin:0;height:100vh;display:grid;place-items:center;background:#090B12;color:#F4F5FA;font:15px "Segoe UI",sans-serif}}
p{{max-width:34rem;text-align:center;line-height:1.6;color:#9299AB}}b{{color:#F4F5FA}}
</style><p>{text}</p>"""


def webview2_installed() -> bool:
    """Emplacements documentés par Microsoft pour détecter le runtime WebView2."""
    places = (
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{WEBVIEW2}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{WEBVIEW2}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\{WEBVIEW2}"),
    )
    for root, path in places:
        try:
            with winreg.OpenKey(root, path) as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def start_manager() -> None:
    subprocess.Popen(
        background_command(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def address(session: dict[str, Any]) -> str:
    return f"http://127.0.0.1:{session['port']}/#token={session['token']}"


def follow_manager(window: Any, paths: Paths, closed: threading.Event) -> None:
    """Charge l'interface, puis la recharge si le gestionnaire a redémarré."""
    current, waited = None, 0.0
    while not closed.is_set():
        session = read_session(paths)
        if session and session != current:
            current = session
            window.load_url(address(session))
        elif not session and not current:
            waited += 0.5
            if waited == START_TIMEOUT:
                text = f"<b>Le gestionnaire ne démarre pas.</b><br>Consulte son journal : {paths.manager_log}"
                window.load_html(PAGE.format(text=text))
        closed.wait(0.5)


def edge_path() -> Path | None:
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        edge = Path(os.environ.get(variable, "")) / "Microsoft/Edge/Application/msedge.exe"
        if edge.is_file():
            return edge
    return None


def open_with_edge(paths: Paths) -> int:
    """Secours sans WebView2 : une fenêtre d'application Edge, avec un profil séparé."""
    edge = edge_path()
    waiting = threading.Event()
    for _ in range(START_TIMEOUT * 2):
        if session := read_session(paths):
            break
        waiting.wait(0.5)
    else:
        return show_error(f"Le gestionnaire ne démarre pas. Consulte son journal :\n{paths.manager_log}")
    if not edge:
        return show_error("Installe « Microsoft Edge WebView2 Runtime » depuis le site de Microsoft.")
    subprocess.Popen(
        [
            str(edge),
            f"--app={address(session)}",
            f"--user-data-dir={paths.data / 'edge'}",
            "--no-first-run",
            "--window-size=1280,820",
        ]
    )
    return 0


def show_error(text: str) -> int:
    ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x10)
    return 1


def main() -> int:
    paths = Paths.from_env()
    paths.prepare()
    instance = SingleInstance(f"{paths.scope}-window")
    if not instance.acquired:
        show_existing_window(TITLE)
        return 0
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    if not read_session(paths):
        start_manager()
    if not webview2_installed():
        return open_with_edge(paths)

    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    closed = threading.Event()
    window = webview.create_window(
        TITLE,
        html=PAGE.format(text="Connexion au gestionnaire…"),
        width=1280,
        height=820,
        min_size=(900, 600),
        background_color="#090B12",
        text_select=True,
    )
    window.events.closed += closed.set
    webview.start(
        follow_manager,
        (window, paths, closed),
        gui="edgechromium",
        icon=str(APP_ROOT / "config" / "localmcp-connector.ico"),
        private_mode=False,
        storage_path=str(paths.data / "webview"),
    )
    closed.set()
    return 0
