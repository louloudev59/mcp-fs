"""Cycle de vie réel : processus, supergateway, protocole MCP et passerelle."""

import os
import signal
import socket

import pytest

from conftest import until
from localmcp.gateway import shared_router
from localmcp.mcp_probe import ACCEPT, ProbeError, _read_reply, probe
from localmcp.processes import marked_processes, pick_free_port, port_is_free
from localmcp.services import ServiceError


async def call_tool(http, url, raw_key, name, arguments):
    """Ouvre une session MCP par la passerelle et appelle un outil."""
    headers = {"Authorization": f"Bearer {raw_key}", "Accept": ACCEPT}

    async def send(message):
        async with http.post(url, json={"jsonrpc": "2.0", **message}, headers=headers) as response:
            if "id" not in message:
                return None
            assert response.status == 200, await response.text()
            if session := response.headers.get("Mcp-Session-Id"):
                headers["Mcp-Session-Id"] = session
            return (await _read_reply(response, message["id"]))["result"]

    await send(
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "client-de-test", "version": "9"},
            },
        }
    )
    await send({"method": "notifications/initialized"})
    result = await send(
        {"id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    )
    async with http.delete(url, headers=headers):
        pass
    return result["content"][0]["text"]


async def test_start_use_and_stop(core, http):
    service = core.add_stdio()
    await core.services.start(service["id"], wait=True)
    running = core.services.describe(service["id"])
    assert running["state"] == "active", running["error"]
    assert running["pid"] and running["started_at"]
    assert [tool["name"] for tool in running["info"]["tools"]] == ["echo", "read_env"]

    _, raw = core.keys.create("Test", service["id"])
    text = await call_tool(http, running["local_url"], raw, "echo", {"text": "bonjour é"})
    assert text == "bonjour é"
    assert core.db.one("SELECT name FROM clients")["name"] == "client-de-test"
    assert core.relay.active_clients() == 1
    assert (await core.services.test(service["id"]))["name"]

    await core.services.stop(service["id"])
    assert core.services.state(service["id"]) == "stopped"
    assert port_is_free(service["port"])
    assert marked_processes(core.scope) == []


async def test_gateway_refuses_unauthorized_requests(core, http):
    service = core.add_stdio()
    await core.services.start(service["id"], wait=True)
    url = service["local_url"]
    _, raw = core.keys.create("Test", service["id"])

    for headers in ({}, {"Authorization": "Bearer lmcp_faux"}, {"X-API-Key": "faux"}):
        with pytest.raises(ProbeError) as refused:
            await probe(http, url, headers)
        assert refused.value.status == 401
    with pytest.raises(ProbeError) as browser:
        await probe(http, url, {"X-API-Key": raw, "Origin": "https://exemple.fr"})
    assert browser.value.status == 403
    assert (await probe(http, url, {"X-API-Key": raw}))["tools"]
    assert raw not in str(core.journal.list())


async def test_open_service_still_refuses_tunnel_traffic(core, http):
    service = core.add_stdio(auth_required=False)
    await core.services.start(service["id"], wait=True)
    assert (await probe(http, service["local_url"]))["tools"]
    with pytest.raises(ProbeError) as remote:
        await probe(http, service["local_url"], {"X-Forwarded-For": "203.0.113.5"})
    assert remote.value.status == 403


async def test_rate_limit(make_core, http):
    core = make_core(requests_per_minute=2)
    service = core.add_stdio()
    await core.services.start(service["id"], wait=True)
    _, raw = core.keys.create("Test")
    statuses = []
    for _ in range(4):
        async with http.post(service["local_url"], data=b"{}", headers={"X-API-Key": raw}) as reply:
            statuses.append(reply.status)
    assert statuses[-1] == 429


async def test_shared_router(core, http):
    service = core.add_stdio(name="Mon service")
    await core.services.start(service["id"], wait=True)
    _, raw = core.keys.create("Test", service["id"])
    port = pick_free_port()
    router = shared_router(core.relay, core.services.target_for_slug, port)
    await router.start()
    try:
        url = f"http://127.0.0.1:{port}/mon-service/mcp"
        assert (await probe(http, url, {"X-API-Key": raw}))["tools"]
        with pytest.raises(ProbeError) as refused:
            await probe(http, url)
        assert refused.value.status == 401
    finally:
        await router.stop()


async def test_busy_port_is_reported(core):
    service = core.add_stdio()
    with socket.socket() as other:
        other.bind(("127.0.0.1", service["port"]))
        other.listen()
        await core.services.start(service["id"], wait=True)
    failed = core.services.describe(service["id"])
    assert failed["state"] == "error"
    assert "déjà utilisé" in failed["error"]
    assert core.notifications


@pytest.mark.parametrize(
    "changes",
    [
        {"command": "commande-qui-n-existe-pas"},
        {"args": ["-c", "raise SystemExit(3)"]},
        {"secret_env": ["TEST_SECRET"]},
        {"cwd": "/dossier/inexistant"},
    ],
)
async def test_broken_configuration_is_an_error(core, changes):
    service = core.add_stdio(**changes)
    await core.services.start(service["id"], wait=True)
    failed = core.services.describe(service["id"])
    assert failed["state"] == "error"
    assert failed["error"]
    assert marked_processes(core.scope) == []


async def test_secret_reaches_the_server_only(core, http):
    service = core.add_stdio(secret_env=["TEST_SECRET"])
    await core.services.set_secret(service["id"], "TEST_SECRET", "mot-de-passe-42")
    await core.services.start(service["id"], wait=True)
    _, raw = core.keys.create("Test", service["id"])
    text = await call_tool(http, service["local_url"], raw, "read_env", {})
    assert text == "mot-de-passe-42"
    assert "mot-de-passe-42" not in str(core.services.list()) + str(core.journal.list())


async def test_crash_is_detected_and_restarted(core):
    service = core.add_stdio()
    await core.services.start(service["id"], wait=True)
    pid = core.services.describe(service["id"])["pid"]
    os.kill(pid, signal.SIGKILL)

    def restarted():
        current = core.services.describe(service["id"])
        return current["state"] == "active" and current["pid"] not in (None, pid)

    await until(restarted)
    assert any("Arrêt inattendu" in event["message"] for event in core.journal.list())


async def test_crash_without_automatic_restart(core):
    service = core.add_stdio(auto_restart=False)
    await core.services.start(service["id"], wait=True)
    os.kill(core.services.describe(service["id"])["pid"], signal.SIGKILL)
    await until(lambda: core.services.state(service["id"]) == "error")
    assert marked_processes(core.scope) == []


async def test_manual_restart(core):
    service = core.add_stdio()
    await core.services.start(service["id"], wait=True)
    pid = core.services.describe(service["id"])["pid"]
    await core.services.restart(service["id"])
    await until(lambda: core.services.state(service["id"]) == "active")
    assert core.services.describe(service["id"])["pid"] != pid


async def test_detached_descendants_are_removed(core):
    service = core.add_stdio(env={"TEST_SPAWN_CHILD": "1"})
    await core.services.start(service["id"], wait=True)
    assert len(marked_processes(core.scope)) >= 2
    await core.services.stop(service["id"])
    assert marked_processes(core.scope) == []


async def test_missing_companion_is_disconnected_then_recovers(core):
    companion = pick_free_port()
    service = core.add_stdio(companion_port=companion, companion_label="Blender")
    await core.services.start(service["id"], wait=True)
    await until(lambda: core.services.state(service["id"]) == "disconnected")
    assert "Blender" in core.services.describe(service["id"])["error"]
    with socket.socket() as blender:
        blender.bind(("127.0.0.1", companion))
        blender.listen(50)
        await until(lambda: core.services.state(service["id"]) == "active")


async def test_server_is_not_contacted_before_its_application(core):
    problem = "Studio n'est pas ouvert."
    core.services._companion = lambda config: problem
    service = core.add_stdio()
    await core.services.start(service["id"], wait=True)
    described = core.services.describe(service["id"])
    assert (described["state"], described["error"], described["info"]) == ("disconnected", problem, None)
    problem = ""
    await until(lambda: core.services.state(service["id"]) == "active")
    assert core.services.describe(service["id"])["info"]["tools"]


async def test_http_service_has_no_second_bridge(core, http):
    source = core.add_stdio(name="Source")
    await core.services.start(source["id"], wait=True)
    _, source_key = core.keys.create("Source", source["id"])
    remote = core.services.create(
        {"name": "Distant", "kind": "http", "url": source["local_url"], "port": pick_free_port()}
    )
    await core.services.set_secret(remote["id"], None, f"Bearer {source_key}")
    await core.services.start(remote["id"], wait=True)
    described = core.services.describe(remote["id"])
    assert described["state"] == "active", described["error"]
    assert described["pid"] is None
    _, raw = core.keys.create("Distant", remote["id"])
    assert await call_tool(http, remote["local_url"], raw, "echo", {"text": "relais"}) == "relais"


async def test_services_come_back_after_manager_restart(make_core):
    before = make_core()
    wanted, unwanted = before.add_stdio(name="Voulu"), before.add_stdio(name="Arrêté")
    await before.services.start(wanted["id"], wait=True)
    await before.close()

    after = make_core()
    assert after.services.state(wanted["id"]) == "stopped"
    await after.services.restore()
    await until(lambda: after.services.state(wanted["id"]) == "active")
    assert after.services.state(unwanted["id"]) == "stopped"


async def test_configuration_rules(core):
    service = core.add_stdio()
    with pytest.raises(ServiceError, match="déjà attribué"):
        core.add_stdio(name="Doublon", port=service["port"])
    with pytest.raises(ServiceError, match="identifiants"):
        core.services.create({"name": "X", "kind": "http", "url": "https://a:b@exemple.fr/mcp"})
    with pytest.raises(ServiceError, match="variable"):
        core.add_stdio(name="Y", env={"NOM INVALIDE": "1"})
    await core.services.start(service["id"], wait=True)
    with pytest.raises(ServiceError, match="Arrête"):
        core.services.update(service["id"], {"name": "Autre"})
    await core.services.delete(service["id"])
    assert core.services.list() == []


async def test_server_without_tools_is_disconnected_until_they_arrive(core, tmp_path):
    gate = tmp_path / "application-ouverte"
    service = core.add_stdio(env={"TEST_TOOLS_FILE": str(gate)})
    await core.services.start(service["id"], wait=True)
    await until(lambda: core.services.state(service["id"]) == "disconnected")
    assert "aucun outil" in core.services.describe(service["id"])["error"]
    gate.touch()
    await until(lambda: core.services.state(service["id"]) == "active")
    assert len(core.services.describe(service["id"])["info"]["tools"]) == 2
