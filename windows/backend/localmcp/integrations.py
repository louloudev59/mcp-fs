"""Intégrations guidées : Blender et Roblox Studio."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from .journal import Journal
from .paths import APP_ROOT, python_executable
from .processes import ProcessError, child_environment, port_is_listening, resolve_command, search_path
from .roblox import find_studio, mcp_enabled, studio_running
from .services import ServiceManager
from .win32 import CREATE_NO_WINDOW

BLENDER_PORT = 9876
ADDON_TIMEOUT = 300


class IntegrationError(RuntimeError):
    """Erreur attendue, dont le message est destiné à l'utilisateur."""


def uvx_path() -> str:
    """uvx du système, sinon celui installé avec l'application."""
    try:
        return resolve_command("uvx")
    except ProcessError:
        bundled = Path(sys.executable).parent / "uvx.exe"
        return str(bundled) if bundled.is_file() else ""


def blender_installed() -> bool:
    if shutil.which("blender", path=search_path()):
        return True
    programs = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
    return any((programs / "Blender Foundation").glob("*/blender.exe"))


def step(label: str, done: bool, hint: str = "") -> dict[str, Any]:
    return {"label": label, "done": done, "hint": "" if done else hint}


class Integrations:
    def __init__(self, services: ServiceManager, journal: Journal):
        self._services = services
        self._journal = journal

    def _service_id(self, slug: str) -> str | None:
        target = self._services.target_for_slug(slug)
        return target.service_id if target else None

    def _has_tools(self, slug: str) -> bool:
        service_id = self._service_id(slug)
        if not service_id:
            return False
        service = self._services.describe(service_id)
        return service["state"] == "active" and bool((service["info"] or {}).get("tools"))

    def list(self) -> list[dict[str, Any]]:
        studio, problem = find_studio()
        return [
            {
                "id": "blender",
                "name": "Blender",
                "experimental": False,
                "service_id": self._service_id("blender"),
                "actions": ["install-addon"],
                "steps": [
                    step("Lanceur uvx disponible", bool(uvx_path()), "Relance install.cmd."),
                    step("Blender installé", blender_installed(), "Installe Blender 3.0 ou plus récent."),
                    step(
                        "Add-on démarré dans Blender",
                        port_is_listening(BLENDER_PORT),
                        "Active « MCP for Blender » dans les préférences, puis Start MCP Server (panneau N).",
                    ),
                ],
                "note": "Le mode protégé du connecteur est activé : il contrôle les scripts avant exécution.",
            },
            {
                "id": "roblox",
                "name": "Roblox Studio",
                "experimental": False,
                "service_id": self._service_id("roblox"),
                "actions": [],
                "steps": [
                    step("Serveur MCP de Studio trouvé", studio is not None, problem),
                    step(
                        "Serveur MCP activé dans Studio",
                        mcp_enabled(studio),
                        "Dans Studio : Assistant, Manage MCP Servers, Enable Studio as MCP server.",
                    ),
                    step("Studio ouvert", studio_running(), "Ouvre Studio, puis une place."),
                    step(
                        "Outils de Studio reçus",
                        self._has_tools("roblox"),
                        "Ajoute et démarre ce service, avec une place ouverte dans Studio.",
                    ),
                ],
                "note": "Garde ta place ouverte dans Studio et ne lance pas mcp.bat à la main en parallèle.",
            },
        ]

    def add(self, integration: str) -> dict[str, Any]:
        """Crée le service de l'intégration. Il n'est pas démarré."""
        if integration not in ("blender", "roblox"):
            raise KeyError("Intégration inconnue.")
        if self._service_id(integration):
            raise IntegrationError("Ce service existe déjà.")
        if integration == "blender":
            uvx = uvx_path()
            if not uvx:
                raise IntegrationError("uvx est introuvable : relance install.cmd.")
            return self._services.create(
                {
                    "name": "Blender",
                    "description": "Pilotage de Blender par le connecteur MCP for Blender",
                    "icon": "blender",
                    "kind": "stdio",
                    "command": uvx,
                    "args": ["mcp-for-blender"],
                    "env": {"BLENDER_MCP_SAFE_MODE": "1"},
                    "port": 8005,
                    "companion_port": BLENDER_PORT,
                    "companion_label": "L'add-on Blender",
                }
            )
        return self._services.create(
            {
                "name": "Roblox Studio",
                "slug": "roblox",
                "description": "Pilotage de Roblox Studio par son serveur MCP intégré",
                "icon": "roblox",
                "kind": "stdio",
                "command": python_executable(console=True),
                "args": ["-m", "localmcp.roblox"],
                "cwd": str(APP_ROOT / "backend"),
                "port": 8004,
            }
        )

    async def run(self, integration: str, action: str) -> str:
        if (integration, action) != ("blender", "install-addon"):
            raise KeyError("Action inconnue.")
        uvx = uvx_path()
        if not uvx:
            raise IntegrationError("uvx est introuvable : relance install.cmd.")
        self._journal.log("INFO", "app", "Installation de l'add-on Blender")
        process = await asyncio.create_subprocess_exec(
            uvx,
            "mcp-for-blender",
            "install-addon",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=child_environment(None),
            creationflags=CREATE_NO_WINDOW,
        )
        try:
            output, _ = await asyncio.wait_for(process.communicate(), ADDON_TIMEOUT)
        except (TimeoutError, asyncio.CancelledError) as error:
            process.kill()
            await process.wait()
            if isinstance(error, asyncio.CancelledError):
                raise
            raise IntegrationError("L'installation de l'add-on a dépassé le délai.") from error
        text = output.decode("utf-8", "replace").strip()
        succeeded = process.returncode == 0
        self._journal.log("SUCCESS" if succeeded else "ERROR", "app", text or "Aucune sortie")
        if not succeeded:
            raise IntegrationError(f"L'installation a échoué : {text[-400:]}")
        return text[-1000:]
