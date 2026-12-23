"""Emplacements des fichiers sous Windows : tout reste dans le profil de l'utilisateur."""

from __future__ import annotations

import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path

# backend/localmcp/paths.py -> racine de l'application
APP_ROOT = Path(__file__).resolve().parents[2]
START_SCRIPT = APP_ROOT / "backend" / "start.pyw"


def local_app_data() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")


def python_executable(*, console: bool) -> str:
    """python.exe pour les programmes à sortie redirigée, pythonw.exe pour ne rien afficher."""
    current = Path(sys.executable)
    wanted = current.with_name("python.exe" if console else "pythonw.exe")
    return str(wanted if wanted.is_file() else current)


@dataclass(frozen=True)
class Paths:
    data: Path
    runtime: Path
    root: Path = APP_ROOT

    @classmethod
    def from_env(cls) -> "Paths":
        data = Path(os.environ.get("LOCALMCP_DATA_DIR") or local_app_data() / "localmcp-connector")
        runtime = Path(os.environ.get("LOCALMCP_RUNTIME_DIR") or data / "run")
        return cls(data=data, runtime=runtime)

    def prepare(self) -> None:
        # %LOCALAPPDATA% n'est déjà accessible qu'à l'utilisateur et aux administrateurs.
        for directory in (self.data, self.runtime, self.bin):
            directory.mkdir(parents=True, exist_ok=True)

    @property
    def scope(self) -> str:
        """Identifiant stable de cette installation, dérivé de son dossier de données."""
        return "localmcp-" + hashlib.sha256(str(self.data).encode()).hexdigest()[:16]

    @property
    def database(self) -> Path:
        return self.data / "localmcp.sqlite3"

    @property
    def manager_log(self) -> Path:
        """Sortie brute du gestionnaire : utile quand il ne démarre pas."""
        return self.data / "manager.log"

    @property
    def bin(self) -> Path:
        """Binaires téléchargés par l'application (cloudflared)."""
        return self.data / "bin"

    @property
    def session_file(self) -> Path:
        """Adresse et jeton de l'API locale, lisibles par l'utilisateur seul."""
        return self.runtime / "session.json"

    @property
    def supergateway(self) -> Path:
        # Le point d'entrée JavaScript : les lanceurs de .bin sont des scripts, pas du code Node.
        return self.root / "gateway/node_modules/supergateway/dist/index.js"

    @property
    def frontend(self) -> Path:
        return self.root / "frontend/dist"
