"""Points propres à Windows : jobs, ligne de commande, secrets, démarrage automatique."""

import asyncio
import json
import os
import subprocess
import sys
import uuid

import psutil
import pytest

from conftest import STDIO_SERVER, until
from localmcp import desktop, secret_store, win32
from localmcp.paths import START_SCRIPT, Paths
from localmcp.processes import pick_free_port, port_is_free, port_is_listening, resolve_command, shell_command
from localmcp.secret_store import CredentialStore, SecretError
from localmcp.session import read_session, stop_manager

ARGUMENTS = ["simple", "deux mots", 'gui"llemets', "a&b|c>d", "%PATH%", "fin\\", "é^!", "", "x (1)"]
PRINT = "import json, sys; print(json.dumps(sys.argv[1:]))"
SPAWN = "require('child_process').spawn(process.argv[1], {shell: true, stdio: 'inherit'})"


def through_node(argv):
    """Même lancement que supergateway : spawn avec shell: true."""
    node = resolve_command("node")
    output = subprocess.run([node, "-e", SPAWN, shell_command(argv)], capture_output=True, timeout=60)
    assert output.stdout, output.stderr
    return json.loads(output.stdout)


def test_arguments_survive_the_shell(tmp_path):
    script = tmp_path / "un dossier" / "print.py"
    script.parent.mkdir()
    script.write_text(PRINT)
    assert through_node([sys.executable, str(script), *ARGUMENTS]) == ARGUMENTS


def test_arguments_survive_a_batch_launcher(tmp_path):
    (tmp_path / "print.py").write_text(PRINT)
    launcher = tmp_path / "lance.cmd"
    launcher.write_text(f'@"{sys.executable}" "%~dp0print.py" %*\n')
    assert through_node([str(launcher), *ARGUMENTS]) == ARGUMENTS


async def test_credential_manager():
    store, name = CredentialStore(), f"test/{uuid.uuid4().hex}"
    assert await store.get(name) is None
    try:
        await store.set(name, "clé très secrète")
        assert await store.get(name) == "clé très secrète"
        with pytest.raises(SecretError, match="trop long"):
            await store.set(name, "x" * (win32.MAX_CREDENTIAL + 1))
    finally:
        await store.delete(name)
    assert await store.get(name) is None
    await store.delete(name)


async def test_all_secrets_can_be_forgotten(monkeypatch):
    monkeypatch.setattr(secret_store, "PREFIX", f"LocalMCP test {uuid.uuid4().hex}/")
    store = CredentialStore()
    await store.set("un", "1")
    await store.set("deux", "2")
    secret_store.forget_all()
    assert await store.get("un") is None and await store.get("deux") is None
    secret_store.forget_all()


async def test_login_start(monkeypatch):
    monkeypatch.setattr(desktop, "RUN_VALUE", f"LocalMCP test {uuid.uuid4().hex}")
    assert not await desktop.login_start_enabled()
    await desktop.set_login_start(True)
    assert await desktop.login_start_enabled()
    await desktop.set_login_start(False)
    await desktop.set_login_start(False)
    assert not await desktop.login_start_enabled()


def test_single_instance():
    name = uuid.uuid4().hex
    first = win32.SingleInstance(name)
    second = win32.SingleInstance(name)
    assert first.acquired and not second.acquired
    first.release()
    second.release()
    third = win32.SingleInstance(name)
    assert third.acquired
    third.release()


@pytest.fixture
async def background(tmp_path, monkeypatch):
    """Vrai gestionnaire, lancé par son surveillant dans des processus séparés."""
    monkeypatch.setenv("LOCALMCP_DATA_DIR", str(tmp_path / "data"))
    paths = Paths.from_env()
    process = subprocess.Popen([sys.executable, str(START_SCRIPT), "background"])
    await until(lambda: read_session(paths), 60)
    yield paths, process
    await asyncio.to_thread(stop_manager, paths)
    process.wait(30)


async def request(http, session, method, path, body=None):
    url = f"http://127.0.0.1:{session['port']}{path}"
    headers = {"Authorization": f"Bearer {session['token']}"}
    async with http.request(method, url, json=body, headers=headers) as response:
        assert response.status < 300, await response.text()
        return await response.json()


async def test_killed_manager_leaves_no_orphan_and_comes_back(background, http):
    paths, supervisor = background
    session = read_session(paths)
    port = pick_free_port()
    service = {"name": "Essai", "command": sys.executable, "args": [str(STDIO_SERVER)], "port": port}
    created = await request(http, session, "POST", "/api/services", service)
    await request(http, session, "POST", f"/api/services/{created['id']}/start")
    await until(lambda: port_is_listening(port), 60)
    await asyncio.sleep(3)
    children = psutil.Process(session["pid"]).children(recursive=True)
    assert children

    os.kill(session["pid"], 9)
    await until(lambda: not any(child.is_running() for child in children))
    await until(lambda: (read_session(paths) or session)["pid"] != session["pid"], 60)
    await until(lambda: port_is_listening(port), 60)

    assert await asyncio.to_thread(stop_manager, paths)
    assert supervisor.wait(30) == 0
    assert port_is_free(port)
    assert read_session(paths) is None


async def test_roblox_launcher_chain(core, tmp_path):
    """mcp.bat, lancé comme par l'intégration : module Python, cmd.exe, puis serveur STDIO."""
    (tmp_path / "Roblox").mkdir()
    (tmp_path / "Roblox/mcp.bat").write_text(f'@echo off\n"{sys.executable}" "{STDIO_SERVER}" %*\n')
    service = core.add_stdio(
        name="Roblox Studio",
        args=["-m", "localmcp.roblox"],
        cwd=str(START_SCRIPT.parent),
        env={"LOCALAPPDATA": str(tmp_path)},
    )
    await core.services.start(service["id"], wait=True)
    started = core.services.describe(service["id"])
    assert started["state"] == "active", started["error"]
    assert len(started["info"]["tools"]) == 2
