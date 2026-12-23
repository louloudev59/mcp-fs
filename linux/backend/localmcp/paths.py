"""Emplacements des fichiers, selon la spécification XDG."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# backend/localmcp/paths.py -> racine de l'application
APP_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Paths:
    data: Path
    runtime: Path
    root: Path = APP_ROOT

    @classmethod
    def from_env(cls) -> "Paths":
        data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        data = Path(os.environ.get("LOCALMCP_DATA_DIR") or data_home / "localmcp-connector")
        runtime_home = os.environ.get("XDG_RUNTIME_DIR")
        default_runtime = Path(runtime_home) / "localmcp" if runtime_home else data / "run"
        runtime = Path(os.environ.get("LOCALMCP_RUNTIME_DIR") or default_runtime)
        return cls(data=data, runtime=runtime)

    def prepare(self) -> None:
        for directory in (self.data, self.runtime, self.bin):
            directory.mkdir(parents=True, exist_ok=True)
            directory.chmod(0o700)

    @property
    def database(self) -> Path:
        return self.data / "localmcp.sqlite3"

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
        return self.root / "gateway/node_modules/.bin/supergateway"

    @property
    def frontend(self) -> Path:
        return self.root / "frontend/dist"
