"""Lanceur expérimental du serveur MCP de Roblox Studio sous Vinegar.

Roblox ne publie pas Studio pour Linux. Ce module cherche StudioMCP.exe dans les données de
Vinegar, puis l'exécute avec le Wine de Vinegar et le préfixe de Studio. La recherche a lieu à
chaque démarrage, car le dossier change avec les mises à jour de Studio.

En Flatpak, StudioMCP.exe doit tourner dans le bac à sable de Studio. Un second bac à sable
partagerait le même wineserver sans partager les numéros de processus : Studio ne répond alors
plus, puis se ferme. Rien n'est donc lancé tant que Studio est fermé.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FLATPAK_ID = "org.vinegarhq.Vinegar"


@dataclass(frozen=True)
class Studio:
    executable: Path
    wine: Path
    prefix: Path
    flatpak: bool
    data: Path

    def command(self, studio_pid: int) -> list[str]:
        if not self.flatpak:
            return [str(self.wine), str(self.executable)]
        return [
            "flatpak",
            "enter",
            str(studio_pid),
            "env",
            f"WINEPREFIX={self.prefix}",
            "WINEDEBUG=-all",
            str(self.wine),
            str(self.executable),
        ]


def data_directories(home: Path) -> list[tuple[Path, bool]]:
    return [
        (home / ".local/share/vinegar", False),
        (home / ".var/app" / FLATPAK_ID / "data/vinegar", True),
    ]


def find_studio(home: Path | None = None) -> tuple[Studio | None, str]:
    """Renvoie l'installation trouvée, ou la raison de l'échec."""
    found_vinegar = False
    for data, flatpak in data_directories(home or Path.home()):
        if not data.is_dir():
            continue
        found_vinegar = True
        executables = sorted(data.rglob("StudioMCP.exe"), key=lambda path: path.stat().st_mtime)
        wine, prefix = data / "kombucha/bin/wine", data / "prefixes/studio"
        if executables and wine.exists() and prefix.is_dir():
            return Studio(executables[-1], wine, prefix, flatpak, data), ""
    if found_vinegar:
        return None, "Vinegar est présent, mais StudioMCP.exe, son Wine ou son préfixe est introuvable."
    return None, "Vinegar n'est pas installé. Roblox Studio n'existe pas en version Linux native."


def mcp_enabled(studio: Studio | None) -> bool:
    """Réglage « Enable Studio as MCP server », lu dans les préférences de Studio."""
    return studio is not None and _enabled(studio.data / "appdata/Roblox/AssistantSettings")


def studio_pid() -> int | None:
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                program = (entry / "cmdline").read_bytes().split(b"\0")[0]
            except OSError:
                continue
            if program.endswith(b"RobloxStudioBeta.exe"):
                return int(entry.name)
    return None


def studio_running() -> bool:
    return studio_pid() is not None


def companion_problem(config: dict[str, Any]) -> str:
    """Raison pour laquelle Studio ne peut pas répondre au service Roblox, ou une chaîne vide."""
    if "localmcp.roblox" in config["args"] and not studio_running():
        return "Roblox Studio n'est pas ouvert."
    return ""


def _enabled(settings: Path) -> bool:
    for file in settings.glob("*.json"):
        try:
            if json.loads(file.read_text(encoding="utf-8"))["mcp-server"]["enabled"] is True:
                return True
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return False


def main() -> None:
    studio, problem = find_studio()
    if not studio:
        sys.exit(problem)
    pid = studio_pid()
    if pid is None:
        sys.exit("Roblox Studio n'est pas ouvert.")
    command = studio.command(pid)
    if not shutil.which(command[0]):
        sys.exit(f"Commande introuvable : {command[0]}")
    environment = {**os.environ, "WINEPREFIX": str(studio.prefix), "WINEDEBUG": "-all"}
    os.execvpe(command[0], command, environment)


if __name__ == "__main__":
    main()
