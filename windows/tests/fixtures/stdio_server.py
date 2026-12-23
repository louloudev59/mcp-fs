"""Serveur MCP STDIO minimal, sans dépendance, utilisé par les tests."""

import json
import os
import subprocess
import sys

TOOLS = [
    {
        "name": "echo",
        "description": "Renvoie le texte reçu",
        "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}},
    },
    {
        "name": "read_env",
        "description": "Renvoie la variable TEST_SECRET",
        "inputSchema": {"type": "object"},
    },
]


def answer(method, params):
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "serveur-de-test", "version": "1.2.3"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        gate = os.environ.get("TEST_TOOLS_FILE")
        return {"tools": TOOLS if not gate or os.path.exists(gate) else []}
    if method == "tools/call":
        if params["name"] == "echo":
            text = params["arguments"]["text"]
        else:
            text = os.environ.get("TEST_SECRET", "absente")
        return {"content": [{"type": "text", "text": text}]}
    return None


def main():
    if os.environ.get("TEST_SPAWN_CHILD"):
        # Descendant détaché, qui survivrait à un arrêt limité au processus principal.
        subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(300)"],
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message or "method" not in message:
            continue
        result = answer(message["method"], message.get("params") or {})
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        if result is None:
            reply["error"] = {"code": -32601, "message": "Méthode inconnue"}
        else:
            reply["result"] = result
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
