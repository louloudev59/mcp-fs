"""FranceStudentProvider face à un serveur simulé, et test réel facultatif."""

import json
import os

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from localmcp.journal import Redactor
from localmcp.providers import AIError, FranceStudentProvider
from localmcp.secret_store import MemoryStore

KEY = "jeton-de-session-1234567890"


def event(kind, **fields):
    return f"event: {kind}\ndata: {json.dumps({'type': kind, **fields})}\n\n".encode()


@pytest.fixture
async def fake(http):
    """Renvoie (fournisseur, comportement modifiable, requêtes reçues)."""
    behaviour = {"status": 200, "events": []}
    received = []

    async def models(request):
        if request.headers.get("Authorization") != f"Bearer {KEY}":
            return web.Response(status=401, text="Missing bearer")
        return web.json_response([{"id": 7, "name": "GPT-5", "modelProvider": "openai", "isActive": True}, {"id": 8, "name": "Ancien", "isActive": False}])

    async def responses(request):
        received.append(await request.json())
        if behaviour["status"] != 200:
            body = {"error": {"message": f"refus pour {KEY}"}}
            return web.json_response(body, status=behaviour["status"])
        reply = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await reply.prepare(request)
        for item in behaviour["events"]:
            await reply.write(item)
        return reply

    async def usage(request):
        if request.headers.get("Authorization") != f"Bearer {KEY}":
            return web.Response(status=401)
        return web.json_response({"rateLimits": []})

    app = web.Application()
    app.router.add_get("/chats/agents", models)
    app.router.add_post("/chats/stream", responses)
    app.router.add_get("/user/usage", usage)
    server = TestServer(app)
    await server.start_server()
    provider = FranceStudentProvider(
        http, MemoryStore(), Redactor(), str(server.make_url("")).rstrip("/")
    )
    yield provider, behaviour, received
    await server.close()


async def collect(provider, *args):
    return [chunk async for chunk in provider.stream(*args)]


async def test_credentials_and_models(fake):
    provider, _, _ = fake
    with pytest.raises(AIError) as missing:
        await provider.models()
    assert missing.value.code == "not_configured"
    for wrong, message in (("trop-court", "colonne"), ("mauvais-jeton-de-session-123", "refusée")):
        with pytest.raises(AIError, match=message) as refused:
            await provider.set_credentials(wrong)
        assert refused.value.code == "auth"
        assert not await provider.configured()
    await provider.set_credentials(f"next-auth.session-token={KEY};")
    assert await provider.models() == [{"id": "7", "name": "GPT-5", "owner": "openai"}]
    await provider.set_credentials("")
    assert not await provider.configured()


async def test_stream_and_conversation(fake):
    provider, behaviour, received = fake
    await provider.set_credentials(KEY)
    long_text = "é" * 300_000  # dépasse la limite de ligne d'aiohttp
    behaviour["events"] = [
        b":keepalive\n\n",
        event("response.created", chat_id="chat-1"),
        event("response.output_text.delta", delta="Bon"),
        event("response.output_text.delta", delta=long_text),
        event("completed", chat_id="chat-1"),
    ]
    chunks = await collect(provider, "Salut", "7", "chat-1")
    assert "".join(chunk.text for chunk in chunks) == "Bon" + long_text
    assert chunks[-1].done and chunks[-1].response_id == "chat-1"
    assert received[0] == {
        "agentId": 7, "initialContent": "Salut", "enableWebSearch": False, "chatId": "chat-1"
    }


@pytest.mark.parametrize("status, code", [(401, "auth"), (403, "forbidden"), (429, "rate_limit"), (500, "unavailable")])
async def test_http_errors_hide_the_key(fake, status, code):
    provider, behaviour, _ = fake
    await provider.set_credentials(KEY)
    behaviour["status"] = status
    with pytest.raises(AIError) as failed:
        await collect(provider, "Salut", "7")
    assert failed.value.code == code
    assert KEY not in str(failed.value)


async def test_failed_and_truncated_streams(fake):
    provider, behaviour, _ = fake
    await provider.set_credentials(KEY)
    behaviour["events"] = [event("error", code="UPSTREAM", message="modèle occupé", retryable=True)]
    with pytest.raises(AIError, match="modèle occupé"):
        await collect(provider, "Salut", "7")
    behaviour["events"] = [event("response.output_text.delta", delta="coupé")]
    with pytest.raises(AIError) as truncated:
        await collect(provider, "Salut", "7")
    assert truncated.value.code == "protocol"


async def test_usage(fake):
    provider, _, _ = fake
    await provider.set_credentials(KEY)
    usage = await provider.usage()
    assert usage["limits"] == {"rateLimits": []}


@pytest.mark.skipif(not os.environ.get("FRANCE_STUDENT_SESSION"), reason="aucune session réelle fournie")
async def test_real_api(http):
    provider = FranceStudentProvider(http, MemoryStore(), Redactor())
    await provider.set_credentials(os.environ["FRANCE_STUDENT_SESSION"])
    assert await provider.models()
