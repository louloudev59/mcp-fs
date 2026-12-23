"""Lien entre la fenêtre, le lanceur et le gestionnaire déjà en marche."""

from __future__ import annotations

import json
import time
import urllib.request
from typing import Any

import psutil

from .paths import Paths


def read_session(paths: Paths) -> dict[str, Any] | None:
    """Adresse et jeton du gestionnaire, si son processus existe encore."""
    try:
        session = json.loads(paths.session_file.read_text(encoding="utf-8"))
        return session if psutil.pid_exists(int(session["pid"])) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def stop_manager(paths: Paths, timeout: float = 45) -> bool:
    """Demande un arrêt propre et attend la fin du processus. Renvoie faux s'il résiste."""
    session = read_session(paths)
    if not session:
        return True
    request = urllib.request.Request(
        f"http://127.0.0.1:{session['port']}/api/app/stop",
        method="POST",
        headers={"Authorization": f"Bearer {session['token']}"},
    )
    try:
        # Sans proxy : un proxy système ne doit jamais recevoir le jeton local.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        opener.open(request, timeout=10).close()
    except OSError:
        return not psutil.pid_exists(session["pid"])
    deadline = time.monotonic() + timeout
    while psutil.pid_exists(session["pid"]):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.2)
    return True
