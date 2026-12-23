"""Contrôle de bout en bout de l'application installée, avec des données temporaires.

Usage : python scripts/check_app.py <dossier de l'application> <dossier des captures>
Nécessite Google Chrome et une session graphique. Le connecteur Blender est téléchargé par uvx.
"""

import asyncio
import base64
import itertools
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import aiohttp

APP, SHOTS = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
SERVER = Path(__file__).resolve().parents[1] / "tests/fixtures/stdio_server.py"
PAGES = {
    "Tableau de bord": "Tableau de bord",
    "Tous les services": "Services",
    "Roblox Studio": "Roblox Studio",
    "Blender": "Blender",
    "Clés API": "Clés API",
    "Clients MCP": "Clients MCP",
    "Tunnels": "Tunnels",
    "Journal": "Journal",
    "Assistant": "Assistant",
    "Paramètres": "Paramètres",
}
failures = []


def report(label, passed, detail=""):
    print("OK   " if passed else "ÉCHEC", label, detail)
    if not passed:
        failures.append(label)


async def wait_for(condition, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if value := await condition():
            return value
        await asyncio.sleep(0.2)
    return None


class Browser:
    def __init__(self, socket):
        self.socket = socket
        self.ids = itertools.count(1)
        self.errors = []

    async def send(self, method, **params):
        request_id = next(self.ids)
        await self.socket.send_json({"id": request_id, "method": method, "params": params})
        while True:
            message = await self.socket.receive_json(timeout=30)
            if message.get("method") == "Runtime.exceptionThrown":
                self.errors.append(json.dumps(message["params"])[:400])
            if message.get("method") == "Log.entryAdded" and message["params"]["entry"]["level"] == "error":
                self.errors.append(str(message["params"]["entry"].get("url")) + " " + message["params"]["entry"]["text"][:400])
            if message.get("id") == request_id:
                return message.get("result", {})

    async def eval(self, code):
        answer = await self.send("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True)
        return answer.get("result", {}).get("value")

    async def click(self, text, scope="main"):
        return await self.eval(
            f"(() => {{ const b = [...document.querySelectorAll('{scope} button')]"
            f".find(b => b.textContent.trim().startsWith({json.dumps(text)}) && !b.disabled);"
            " if (b) b.click(); return !!b; })()"
        )

    async def shot(self, name):
        data = await self.send("Page.captureScreenshot", format="png")
        (SHOTS / f"{name}.png").write_bytes(base64.b64decode(data["data"]))


async def check_ui(http, call, session, work):
    chrome = subprocess.Popen(
        ["google-chrome", "--headless=new", "--remote-debugging-port=0", "--no-first-run",
                f"--user-data-dir={work}/chrome", "--window-size=1280,820", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        port_file = work / "chrome/DevToolsActivePort"

        async def ready():
            return port_file.exists() and port_file.read_text().splitlines()[0]

        port = await wait_for(ready)
        async with http.get(f"http://127.0.0.1:{port}/json/list") as response:
            target = next(t for t in await response.json(content_type=None) if t["type"] == "page")
        async with http.ws_connect(target["webSocketDebuggerUrl"], max_msg_size=0) as socket:
            page = Browser(socket)
            for domain in ("Runtime", "Log", "Page"):
                await page.send(f"{domain}.enable")
            await page.send("Page.navigate", url=f"http://127.0.0.1:{session['port']}/#token={session['token']}")
            loaded = await wait_for(lambda: page.eval("!!document.querySelector('.sidebar')"))
            report("interface chargée", bool(loaded))
            report("jeton retiré de l'URL", await page.eval("location.hash === ''"))

            for index, (label, title) in enumerate(PAGES.items()):
                await page.click(label, ".sidebar")
                await asyncio.sleep(0.4)
                shown = await page.eval("document.querySelector('main h1')?.textContent")
                fits = await page.eval("(() => { const m = document.querySelector('main'); return m.scrollWidth <= m.clientWidth; })()")
                report(f"page {label}", shown == title and fits, "" if shown == title and fits else f"titre={shown} largeur={fits}")
                await page.shot(f"{index:02d}-{title.lower().replace(' ', '-')}")

            await page.click("Tableau de bord", ".sidebar")
            await asyncio.sleep(0.3)
            report("bouton Démarrer", await page.click("Démarrer"))

            async def state_is(expected):
                return (await call("GET", "/api/state"))["services"][0]["state"] == expected

            report("service actif depuis l'interface", bool(await wait_for(lambda: state_is("active"))))
            shown = await wait_for(lambda: page.eval("!!document.querySelector('main .status.active')"), 5)
            report("statut actif affiché en direct", bool(shown))
            await page.shot("20-service-actif")
            await page.click("Arrêter")
            report("arrêt depuis l'interface", bool(await wait_for(lambda: state_is("stopped"))))
            report("aucune erreur JavaScript", not page.errors, " | ".join(page.errors))
    finally:
        chrome.terminate()
        chrome.wait(10)


async def check_blender(call):
    service = await call("POST", "/api/integrations/blender")
    await call("POST", f"/api/services/{service['id']}/start")

    async def settled():
        current = next(s for s in (await call("GET", "/api/state"))["services"] if s["id"] == service["id"])
        return current if current["state"] in ("active", "disconnected", "error") else None

    current = await wait_for(settled, 150) or {}
    tools = len((current.get("info") or {}).get("tools", []))
    report("connecteur Blender réel", tools > 0, f"état={current.get('state')} outils={tools} {current.get('error', '')}")
    await call("POST", f"/api/services/{service['id']}/stop")


async def check_window(environment, session):
    window = subprocess.Popen(
        [str(APP / "backend/.venv/bin/python"), "-m", "localmcp.window"],
        cwd=APP / "backend", env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )

    async def connected():
        output = subprocess.run(["ss", "-tnpH"], capture_output=True, text=True).stdout
        return any("WebKit" in line and f":{session['port']}" in line for line in output.splitlines())

    report("fenêtre reliée au gestionnaire", bool(await wait_for(connected, 20)))
    window.terminate()
    output = window.communicate(timeout=15)[0].strip()
    if output:
        print("     sortie de la fenêtre :", output[-600:])


async def check_keyring():
    sys.path.insert(0, str(APP / "backend"))
    from localmcp.secret_store import KeyringStore

    store, name = KeyringStore(), "controle/temporaire"
    await store.set(name, "valeur-de-controle")
    try:
        report("trousseau GNOME", await store.get(name) == "valeur-de-controle")
    finally:
        await store.delete(name)
    report("suppression dans le trousseau", await store.get(name) is None)


async def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="localmcp-check-", ignore_cleanup_errors=True) as folder:
        work = Path(folder)
        environment = {**os.environ, "LOCALMCP_DATA_DIR": str(work / "data"), "LOCALMCP_RUNTIME_DIR": str(work / "run")}
        manager = subprocess.Popen(
            [str(APP / "backend/.venv/bin/python"), "-m", "localmcp.manager"], cwd=APP / "backend", env=environment
        )
        try:
            session_file = work / "run/session.json"

            async def started():
                return session_file.exists() and json.loads(session_file.read_text())

            session = await wait_for(started)
            report("gestionnaire démarré", bool(session))
            async with aiohttp.ClientSession() as http:

                async def call(method, path, body=None):
                    headers = {"Authorization": f"Bearer {session['token']}"}
                    url = f"http://127.0.0.1:{session['port']}{path}"
                    async with http.request(method, url, json=body, headers=headers) as response:
                        answer = await response.json()
                        if response.status >= 400:
                            raise RuntimeError(f"{path} : {answer}")
                        return answer

                state = await call("GET", "/api/state")
                report("trousseau accessible par le gestionnaire", not state["keyring_error"], state["keyring_error"])
                await call("POST", "/api/services", {"name": "Serveur de contrôle", "command": "python3", "args": [str(SERVER)]})
                for check in (check_ui(http, call, session, work), check_blender(call), check_window(environment, session), check_keyring()):
                    try:
                        await check
                    except Exception as error:
                        report("contrôle interrompu", False, f"{type(error).__name__}: {error}")
                report("gestionnaire vivant après la fermeture de la fenêtre", manager.poll() is None)
                await call("GET", "/api/state")
        finally:
            manager.send_signal(signal.SIGTERM)
            code = manager.wait(60)
        report("arrêt propre", code == 0 and not session_file.exists(), f"code={code}")
    print(f"\n{len(failures)} échec(s)")
    sys.exit(bool(failures))


asyncio.run(main())
