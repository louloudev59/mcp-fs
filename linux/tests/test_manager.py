"""Gestionnaire complet et API locale, avec un trousseau en mémoire."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

from conftest import STDIO_SERVER, until
from localmcp import desktop, roblox
from localmcp.manager import AlreadyRunning, Manager
from localmcp.paths import Paths
from localmcp.processes import pick_free_port
from localmcp.providers import AIError, Chunk
from localmcp.roblox import companion_problem, find_studio, mcp_enabled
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
    assert manager.paths.session_file.stat().st_mode & 0o777 == 0o600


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
    assert "Vinegar n'est pas installé" in find_studio(tmp_path)[1]
    data = tmp_path / ".var/app/org.vinegarhq.Vinegar/data/vinegar"
    for name in ("versions/version-1/StudioMCP.exe", "kombucha/bin/wine", "prefixes/studio/system.reg"):
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        (data / name).touch()
    studio, problem = find_studio(tmp_path)
    assert not problem and studio.flatpak
    assert studio.command(4242)[:3] == ["flatpak", "enter", "4242"]  # jamais un second bac à sable
    assert not mcp_enabled(studio)
    settings = data / "appdata/Roblox/AssistantSettings/1.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"mcp-server": {"enabled": false}}')
    assert not mcp_enabled(studio)
    settings.write_text('{"mcp-server": {"enabled": true}}')
    assert mcp_enabled(studio)


def test_nothing_is_launched_while_studio_is_closed(monkeypatch):
    launched = []
    monkeypatch.setattr(roblox, "find_studio", lambda: (roblox.Studio(*[Path("/x")] * 3, True, Path("/x")), ""))
    monkeypatch.setattr(roblox, "studio_pid", lambda: None)
    monkeypatch.setattr(roblox.os, "execvpe", lambda *args: launched.append(args))
    with pytest.raises(SystemExit, match="pas ouvert"):
        roblox.main()
    assert launched == []


def test_closed_studio_is_reported(monkeypatch):
    monkeypatch.setattr(roblox, "studio_running", lambda: False)
    assert "pas ouvert" in companion_problem({"args": ["-m", "localmcp.roblox"]})
    assert companion_problem({"args": ["autre"]}) == ""
    monkeypatch.setattr(roblox, "studio_running", lambda: True)
    assert companion_problem({"args": ["-m", "localmcp.roblox"]}) == ""
