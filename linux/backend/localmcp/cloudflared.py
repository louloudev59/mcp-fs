"""Installation de cloudflared depuis la version officielle, empreinte vérifiée."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import aiohttp

RELEASE_URL = "https://api.github.com/repos/cloudflare/cloudflared/releases/latest"
DOWNLOAD_PREFIX = "https://github.com/cloudflare/cloudflared/releases/download/"
ASSET = "cloudflared-linux-amd64"


class InstallError(RuntimeError):
    pass


def published_checksum(notes: str, asset: str = ASSET) -> str | None:
    match = re.search(rf"^\s*{re.escape(asset)}:\s*([0-9a-f]{{64}})\s*$", notes, re.I | re.M)
    return match[1].lower() if match else None


async def install_cloudflared(http: aiohttp.ClientSession, directory: Path) -> str:
    """Télécharge cloudflared dans `directory` et renvoie la version installée."""
    temporary = directory / "cloudflared.part"
    try:
        async with http.get(RELEASE_URL, timeout=aiohttp.ClientTimeout(total=30)) as response:
            response.raise_for_status()
            release = await response.json()
        url = next(
            (a["browser_download_url"] for a in release.get("assets", []) if a["name"] == ASSET), ""
        )
        expected = published_checksum(release.get("body") or "")
        if not url.startswith(DOWNLOAD_PREFIX) or not expected:
            raise InstallError("La version officielle ou son empreinte est introuvable.")

        digest = hashlib.sha256()
        async with http.get(url, timeout=aiohttp.ClientTimeout(total=600)) as response:
            response.raise_for_status()
            with temporary.open("wb") as output:
                async for chunk in response.content.iter_chunked(256 * 1024):
                    digest.update(chunk)
                    output.write(chunk)
        if digest.hexdigest() != expected:
            raise InstallError("L'empreinte du fichier ne correspond pas : il a été supprimé.")
        temporary.chmod(0o700)
        os.replace(temporary, directory / "cloudflared")
        return str(release.get("tag_name", ""))
    except (aiohttp.ClientError, TimeoutError, OSError) as error:
        raise InstallError(f"Téléchargement de cloudflared impossible : {error}") from error
    finally:
        temporary.unlink(missing_ok=True)
