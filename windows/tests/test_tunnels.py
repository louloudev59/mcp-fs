"""TunnelManager, avec un faux agent ngrok local : aucun fournisseur externe n'est contacté."""

import os
import sys

import pytest

from conftest import until
from localmcp.cloudflared import published_checksum
from localmcp.gateway import shared_router
from localmcp.mcp_probe import ProbeError, probe
from localmcp.processes import marked_processes, pick_free_port
from localmcp.tunnels import PROVIDERS, TunnelError, TunnelManager

FAKE_NGROK = """import json, os, sys, time
if os.environ.get("NGROK_AUTHTOKEN") != "jeton-valide":
    print(json.dumps({"lvl": "eror", "msg": "session closed", "err": "ERR_NGROK_4018"}), flush=True)
    sys.exit(1)
print(json.dumps({"lvl": "info", "msg": "started tunnel", "url": "http://" + sys.argv[2]}), flush=True)
time.sleep(300)
"""


@pytest.fixture
async def tunnels(core, http):
    (core.paths.bin / "agent.py").write_text(FAKE_NGROK)
    launcher = f'@"{sys.executable}" "%~dp0agent.py" %*\n'
    (core.paths.bin / "ngrok.cmd").write_text(launcher)
    manager = TunnelManager(
        db=core.db,
        bus=core.bus,
        journal=core.journal,
        secret_store=core.secrets,
        services=core.services,
        relay=core.relay,
        http=http,
        paths=core.paths,
        scope=core.scope,
        router_port=pick_free_port(),
        start_timeout=10,
        check_interval=0.1,
        restart_delay=0.1,
    )
    yield manager
    await manager.shutdown()


async def test_tunnel_follows_the_real_service(core, http, tunnels):
    service = core.add_stdio()
    await core.services.start(service["id"], wait=True)
    tunnel = await tunnels.create(
        {"provider": "ngrok", "service_id": service["id"], "secret": "jeton-valide"}
    )
    await tunnels.start(tunnel["id"], wait=True)
    await until(lambda: tunnels.state(tunnel["id"]) == "active")
    url = tunnels.describe(tunnel["id"])["endpoints"][0]["url"]
    assert url.endswith("/mcp")
    assert (await tunnels.test(tunnel["id"]))["ok"]
    with pytest.raises(ProbeError) as refused:
        await probe(http, url)
    assert refused.value.status == 401

    await core.services.stop(service["id"])
    await until(lambda: tunnels.state(tunnel["id"]) == "disconnected")
    await core.services.start(service["id"], wait=True)
    await until(lambda: tunnels.state(tunnel["id"]) == "active")

    await tunnels.stop(tunnel["id"])
    assert tunnels.describe(tunnel["id"])["url"] == ""
    assert marked_processes(f"{core.scope}:tunnel-") == []
    assert "jeton-valide" not in str(core.journal.list()) + str(tunnels.list())


async def test_wrong_token_is_reported(core, tunnels):
    service = core.add_stdio()
    tunnel = await tunnels.create(
        {"provider": "ngrok", "service_id": service["id"], "secret": "jeton-faux"}
    )
    await tunnels.start(tunnel["id"], wait=True)
    described = tunnels.describe(tunnel["id"])
    assert described["state"] == "error"
    assert "ERR_NGROK_4018" in described["error"]


async def test_interrupted_tunnel_restarts(core, tunnels):
    service = core.add_stdio()
    await core.services.start(service["id"], wait=True)
    tunnel = await tunnels.create(
        {"provider": "ngrok", "service_id": service["id"], "secret": "jeton-valide"}
    )
    await tunnels.start(tunnel["id"], wait=True)
    await until(lambda: tunnels.state(tunnel["id"]) == "active")
    pid = tunnels._runtime(tunnel["id"]).process.pid
    os.kill(pid, 9)
    await until(
        lambda: tunnels.state(tunnel["id"]) == "active"
        and tunnels._runtime(tunnel["id"]).process.pid not in (None, pid)
    )


async def test_shared_tunnel_lists_protected_services(core, tunnels):
    core.add_stdio(name="Blender")
    core.add_stdio(name="Ouvert", auth_required=False)
    router = shared_router(core.relay, core.services.target_for_slug, tunnels._router_port)
    await router.start()
    try:
        tunnel = await tunnels.create({"provider": "ngrok", "secret": "jeton-valide"})
        await tunnels.start(tunnel["id"], wait=True)
        await until(lambda: tunnels.state(tunnel["id"]) == "active")
        endpoints = tunnels.describe(tunnel["id"])["endpoints"]
        assert [item["url"].rsplit("/", 2)[1] for item in endpoints] == ["blender"]
    finally:
        await router.stop()


async def test_unprotected_service_cannot_be_exposed(core, tunnels):
    service = core.add_stdio(auth_required=False)
    with pytest.raises(TunnelError, match="authentification"):
        await tunnels.create({"provider": "ngrok", "service_id": service["id"]})
    with pytest.raises(TunnelError, match="nom d'hôte"):
        await tunnels.create({"provider": "cloudflare"})


def test_cloudflare_output_and_checksum():
    quick = PROVIDERS["cloudflare-quick"]
    assert quick.read("INF |  https://un-deux.trycloudflare.com  |").url == (
        "https://un-deux.trycloudflare.com"
    )
    assert quick.read("INF Registered tunnel connection connIndex=0").ready
    assert not quick.read("POST https://api.trycloudflare.com/tunnel").url
    assert published_checksum(f"x\ncloudflared-windows-amd64.exe: {'a' * 64}\n") == "a" * 64
    assert published_checksum("aucune empreinte") is None
