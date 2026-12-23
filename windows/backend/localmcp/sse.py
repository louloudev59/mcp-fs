"""Lecture d'un flux Server-Sent Events, sans limite de longueur de ligne."""

from __future__ import annotations

from collections.abc import AsyncIterator

import aiohttp

MAX_EVENT = 32 * 1024 * 1024


async def sse_data(content: aiohttp.StreamReader) -> AsyncIterator[str]:
    """Produit le champ `data` de chaque événement. Les commentaires sont ignorés."""
    buffer = bytearray()
    data: list[str] = []
    async for chunk in content.iter_any():
        buffer += chunk
        if len(buffer) > MAX_EVENT:
            raise ValueError("Événement SSE trop volumineux.")
        *lines, rest = bytes(buffer).split(b"\n") if b"\n" in chunk else [bytes(buffer)]
        buffer = bytearray(rest)
        for raw in lines:
            line = raw.decode("utf-8", "replace").rstrip("\r")
            if line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
            elif not line and data:
                yield "\n".join(data)
                data = []
