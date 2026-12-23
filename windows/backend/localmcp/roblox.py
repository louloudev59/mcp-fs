"""Lance le serveur MCP intégré à Roblox Studio.

Studio fournit %LOCALAPPDATA%/Roblox/mcp.bat. À défaut, StudioMCP.exe est cherché dans la
version la plus récente de Studio, à chaque lancement : son dossier change à chaque mise à jour.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import psutil

from .paths import local_app_data

STUDIO = "RobloxStudioBeta.exe"


def find_studio(local: Path | None = None) -> tuple[Path | None, str]:
    """Lanceur du serveur MCP de Studio, ou la raison de son absence."""
    roblox = (local or local_app_data()) / "Roblox"
    launcher = roblox / "mcp.bat"
    if launcher.is_file():
        return launcher, ""
    versions = list((roblox / "Versions").glob("*/StudioMCP.exe"))
    if versions:
        return max(versions, key=lambda path: path.stat().st_mtime), ""
    if roblox.is_dir():
        return None, "Roblox est présent, mais pas son serveur MCP : ouvre ou mets à jour Roblox Studio."
    return None, "Installe Roblox Studio, puis ouvre-le une première fois."


def studio_command(target: Path) -> list[str]:
    if target.suffix.lower() == ".bat":
        return [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(target)]
    return [str(target)]


def mcp_enabled(target: Path | None) -> bool:
    """Réglage « Enable Studio as MCP server », lu dans les préférences de Studio."""
    return target is not None and _enabled(local_app_data() / "Roblox" / "AssistantSettings")


def studio_running() -> bool:
    return any(process.info["name"] == STUDIO for process in psutil.process_iter(["name"]))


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


def main() -> int:
    target, problem = find_studio()
    if not target:
        print(problem, file=sys.stderr)
        return 1
    # L'entrée et la sortie standard sont transmises telles quelles au serveur de Studio.
    return subprocess.run(studio_command(target)).returncode


if __name__ == "__main__":
    sys.exit(main())
