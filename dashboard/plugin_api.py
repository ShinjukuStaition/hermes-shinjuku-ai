"""Routes of the plugin's page in the Hermes app, mounted by Hermes at /api/plugins/shinjuku-ai/.

PROOF ONLY (2026-12-16): one job that downloads the wallet file, checks its SHA-256 and deletes it. It installs nothing.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import tempfile
import threading
import urllib.request

from fastapi import APIRouter

logger = logging.getLogger(__name__)
router = APIRouter()

# The stable wallet file of 2026-12-16 (version 0.3.362).
WALLET = {
    "version": "0.3.362",
    "url": "https://shinjukustaition.com/wallet/b498351e/shinjuku-wallet.mjs",
    "sha256": "b498351e596ad1cc17d11e55802d5e5646a1292a127362464c818d947be9d035",
}
# Cloudflare refuses the default name of Python's client with 403.
REQUEST = urllib.request.Request(WALLET["url"], headers={"User-Agent": "shinjuku-ai"})
MAX_BYTES = 64 * 1024 * 1024
_lock = threading.Lock()
_job: dict = {"state": "idle", "done": 0, "total": 0, "error": ""}


def _download() -> None:
    digest, done = hashlib.sha256(), 0
    try:
        with urllib.request.urlopen(REQUEST, timeout=60) as response, tempfile.TemporaryFile() as kept:
            _job["total"] = int(response.headers.get("Content-Length") or 0)
            while chunk := response.read(256 * 1024):
                done += len(chunk)
                if done > MAX_BYTES:
                    raise ValueError("the file is too large")
                digest.update(chunk)
                kept.write(chunk)
                _job["done"] = done
        if not hmac.compare_digest(digest.hexdigest(), WALLET["sha256"]):
            raise ValueError("the file is not the one this plugin knows (its SHA-256 differs)")
        _job["state"] = "checked"
    except (OSError, ValueError) as exc:
        logger.warning("shinjuku-ai: the wallet download failed: %s", type(exc).__name__)
        _job.update(state="failed", error=str(exc) if isinstance(exc, ValueError) else "The download failed.")


@router.get("/status")
def status() -> dict:
    return {"version": WALLET["version"], **_job}


@router.post("/download")
def download() -> dict:
    with _lock:
        if _job["state"] != "running":
            _job.update(state="running", done=0, total=0, error="")
            threading.Thread(target=_download, name="shinjuku-ai-download", daemon=True).start()
    return status()
