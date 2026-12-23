"""Gestionnaire complet et API locale, avec des secrets en mémoire."""

import asyncio
import json
import sys

import pytest

from conftest import STDIO_SERVER, until
from localmcp import desktop, roblox
from localmcp.manager import AlreadyRunning, Manager
from localmcp.paths import Paths
from localmcp.processes import pick_free_port
from localmcp.providers import AIError, Chunk
from localmcp.roblox import companion_problem, find_studio, mcp_enabled, studio_command
from localmcp.secret_store import MemoryStore


@pytest.fixture
async def manager(tmp_path, monkeypatch):
    async def disabled():
        return False

    monkeypatch.setattr(desktop, "login_start_enabled", disabled)
    monkeypatch.setattr(desktop, "notify", lambda title, body: None)
    paths = Paths(data=tmp_path / "data", runtime=tmp_path / "run")
    running = Manager(paths, secret_store=MemoryStore(), router_port=pick_free_port())
    await running.start()
    yield running
    await running.stop()


@pytest.fixture
def call(manager, http):
    async def send(method, path, body=None, expected=200, **headers):
        url = f"http://127.0.0.1:{manager.port}{path}"
        sent = {"Authorization": f"Bearer {manager.token}", **headers}
        async with http.request(method, url, json=body, headers=sent) as response:
            text = await response.text()
            assert response.status == expected, text
            return json.loads(text)

    return send


def service(**changes):
    return {
        "name": "Essai",
        "command": sys.executable,
        "args": [str(STDIO_SERVER)],
        "port": pick_free_port(),
        **changes,
    }


async def test_local_api_is_protected(manager, call):
    await call("GET", "/api/state", expected=401, Authorization="Bearer faux")
    await call("GET", "/api/state", expected=403, Origin="https://exemple.fr")
    await call("GET", "/api/state", expected=403, Host="exemple.fr")
    assert (await call("GET", "/api/state"))["services"] == []


async def test_single_instance(manager):
    with pytest.raises(AlreadyRunning):
        Manager(manager.paths, secret_store=MemoryStore())


async def test_service_lifecycle(manager, call):
    created = await call("POST", "/api/services", service(), expected=201)
    path = f"/api/services/{created['id']}"
    await call("POST", f"{path}/start")
    await until(lambda: manager.services.state(created["id"]) == "active")
    assert len((await call("POST", f"{path}/test"))["tools"]) == 2
    await call("PATCH", path, {"name": "Autre"}, expected=400)
    await call("POST", "/api/services/all/stop")
    assert manager.services.state(created["id"]) == "stopped"
    assert (await call("PATCH", path, {"name": "Autre"}))["name"] == "Autre"
    await call("DELETE", path)
    await call("POST", f"{path}/start", expected=404)


async def test_events_are_streamed(manager, http):
    url = f"http://127.0.0.1:{manager.port}/api/events"
    async with http.get(url, headers={"Authorization": f"Bearer {manager.token}"}) as response:
        await response.content.readuntil(b"\n\n")
        manager.journal.log("INFO", "app", "événement en direct")
        data = await asyncio.wait_for(response.content.readuntil(b"\n\n"), 5)
    assert json.loads(data.decode().removeprefix("data: "))["data"]["message"] == "événement en direct"


async def test_key_value_is_shown_once(call):
    key = await call("POST", "/api/keys", {"name": "Client"}, expected=201)
    assert key["value"].startswith("lmcp_")
    state = await call("GET", "/api/state")
    assert key["value"] not in json.dumps(state)
    rotated = await call("POST", f"/api/keys/{key['id']}/rotate")
    assert rotated["value"] != key["value"]
    assert (await call("POST", f"/api/keys/{rotated['id']}/revoke"))["revoked_at"]


async def test_exposed_service_keeps_its_authentication(call):
    created = await call("POST", "/api/services", service(), expected=201)
    tunnel = {"provider": "ngrok", "service_id": created["id"]}
    await call("POST", "/api/tunnels", tunnel, expected=201)
    path = f"/api/services/{created['id']}"
    await call("PATCH", path, {"auth_required": False}, expected=400)
    await call("DELETE", path)
    assert (await call("GET", "/api/state"))["tunnels"] == []


async def test_export_has_no_secret_and_can_be_imported(call):
    values = service(env={"API_TOKEN": "a-cacher", "MODE": "test"}, secret_env=["PRIVE"], autostart=True)
    created = await call("POST", "/api/services", values, expected=201)
    secret = {"variable": "PRIVE", "value": "tres-prive"}
    await call("PUT", f"/api/services/{created['id']}/secret", secret)
    exported = await call("GET", "/api/export")
    assert "a-cacher" not in json.dumps(exported) and "tres-prive" not in json.dumps(exported)
    assert exported["services"][0]["env"]["MODE"] == "test"

    assert (await call("POST", "/api/import", exported))["created"] == ["Essai"]
    first, second = (await call("GET", "/api/state"))["services"]
    assert first["port"] != second["port"]
    assert second["autostart"] is False
    await call("POST", "/api/import", {"services": []}, expected=400)


async def test_assistant_streams_and_hides_secrets(manager, call, http, monkeypatch):
    created = await call("POST", "/api/services", service(), expected=201)
    manager.journal.redact.add("secret-connu")
    prompts = []

    async def stream(prompt, model, previous_response_id=""):
        prompts.append(prompt)
        yield Chunk(text="Bon")
        yield Chunk(text="jour")
        yield Chunk(done=True, response_id="resp_1")

    monkeypatch.setattr(manager.ai, "stream", stream)
    question = {"task": "diagnose", "question": "secret-connu ?", "service_id": created["id"]}
    await call("POST", "/api/ai/ask", question, expected=502)
    await call("PUT", "/api/ai/model", {"model": "gpt-5"})
    url = f"http://127.0.0.1:{manager.port}/api/ai/ask"
    headers = {"Authorization": f"Bearer {manager.token}"}
    async with http.post(url, json=question, headers=headers) as response:
        lines = [json.loads(line) for line in (await response.text()).splitlines()]
    assert "".join(line["text"] for line in lines) == "Bonjour"
    assert "secret-connu" not in prompts[0]
    assert (await call("GET", "/api/ai/history"))[0]["answer"] == "Bonjour"


async def test_ai_failure_does_not_affect_services(manager, call, monkeypatch):
    async def models():
        raise AIError("unavailable", "France Student est injoignable.")

    monkeypatch.setattr(manager.ai, "models", models)
    created = await call("POST", "/api/services", service(), expected=201)
    await call("GET", "/api/ai/models", expected=502)
    await call("POST", f"/api/services/{created['id']}/start")
    await until(lambda: manager.services.state(created["id"]) == "active")


async def test_integrations_are_added_without_starting(manager, call):
    blender = await call("POST", "/api/integrations/blender", expected=201)
    assert (blender["port"], blender["state"]) == (8005, "stopped")
    assert blender["args"] == ["mcp-for-blender"]
    roblox = await call("POST", "/api/integrations/roblox", expected=201)
    assert (roblox["port"], roblox["slug"]) == (8004, "roblox")
    await call("POST", "/api/integrations/blender", expected=400)


def test_roblox_detection(tmp_path):
    assert "Installe Roblox Studio" in find_studio(tmp_path)[1]
    for name in ("version-1", "version-2"):
        (tmp_path / "Roblox/Versions" / name).mkdir(parents=True)
    assert "ouvre ou mets à jour" in find_studio(tmp_path)[1]
    server = tmp_path / "Roblox/Versions/version-2/StudioMCP.exe"
    server.touch()
    assert find_studio(tmp_path) == (server, "")
    assert studio_command(server) == [str(server)]
    launcher = tmp_path / "Roblox/mcp.bat"
    launcher.touch()
    assert find_studio(tmp_path) == (launcher, "")
    assert studio_command(launcher)[1:] == ["/d", "/c", str(launcher)]


def test_roblox_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    settings = tmp_path / "Roblox/AssistantSettings/1.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"mcp-server": {"enabled": false}}')
    assert not mcp_enabled(settings)
    settings.write_text('{"mcp-server": {"enabled": true}}')
    assert mcp_enabled(settings) and not mcp_enabled(None)


def test_closed_studio_is_reported(monkeypatch):
    monkeypatch.setattr(roblox, "studio_running", lambda: False)
    assert "pas ouvert" in companion_problem({"args": ["-m", "localmcp.roblox"]})
    assert companion_problem({"args": ["autre"]}) == ""
    monkeypatch.setattr(roblox, "studio_running", lambda: True)
    assert companion_problem({"args": ["-m", "localmcp.roblox"]}) == ""
