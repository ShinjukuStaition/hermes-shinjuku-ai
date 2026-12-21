"""Shinjuku private AI as a Hermes model provider.

Registers the provider ``shinjuku``. Hermes sends each chat request, with your key as ``Authorization: Bearer <key>``,
to Shinjuku's server (BASE_URL). You get the key and add USDC at https://shinjukustaition.com/ai-key; each answer is
paid in USDC from that key's balance. The plugin installs, downloads and starts nothing, and reads or writes no file:
Hermes asks for SHINJUKU_API_KEY and keeps it. The model list is read from {BASE_URL}/models and kept in memory only.

A key of a Shinjuku wallet on this computer (version 1.x of this plugin used one) keeps working as before: Hermes then
sends to the wallet's private AI address on this computer (WALLET_URL), never through a proxy, and the wallet pays.
"""
from __future__ import annotations

import logging
import os
import threading
import urllib.request
import time
from typing import Any

from providers import register_provider
from providers.base import ProviderProfile

logger = logging.getLogger(__name__)

BASE_URL = "https://pay.shinjukustaition.com/api/x402/ai/key/v1"
KEY_PAGE = "https://shinjukustaition.com/ai-key"
KEY_NAME = "SHINJUKU_API_KEY"
NAMES = ("shinjuku", "shinjuku-ai")
BALANCE_TIMEOUT_S = 8.0
# A key from the key page; any other key is a key of a Shinjuku wallet on this computer (48 hex, the wallet's own form).
ACCOUNT_KEY_PREFIX = "sk-shinjuku-"
# The wallet's private AI address on this computer, as version 1.0.2 of this plugin used it.
WALLET_URL = "http://127.0.0.1:11402/chat/v1"
PROXY_NAMES = ("http_proxy", "https_proxy", "all_proxy")
PROXY_WORDS = ("Nothing was sent and nothing was paid: a proxy setting (HTTP_PROXY, HTTPS_PROXY or ALL_PROXY) would carry your "
               "wallet's key and your words out of this computer. Set NO_PROXY=127.0.0.1 (and no_proxy, if you use it), then "
               "start Hermes again.")
WALLET_DOWN = ("Your Shinjuku wallet is not answering.",
               "To start its private AI address, type shinjuku in a terminal and press i;",
               "if it asks to start the private AI address, answer y.",
               "Hermes tries again by itself; Ctrl+C stops these tries.")

NO_KEY = f"Add your Shinjuku key: get one and add USDC at {KEY_PAGE}, then paste it when Hermes asks for {KEY_NAME}."
BAD_KEY = (f"Shinjuku did not accept your key. Get a key at {KEY_PAGE} and paste it when Hermes asks for {KEY_NAME}.",)
LOW_BALANCE = (f"Your Shinjuku balance is too low for this question; nothing was charged. Add USDC at {KEY_PAGE}.",)
BUSY = ("The Shinjuku AI server is busy. Try again in a few seconds.",)
DOWN = ("The Shinjuku AI server did not answer. Try again in a minute. Your balance pays only for work the AI service did.",)

# Hermes prints the hint lines on every failed try and may try again by itself, so each text is shown at most once in
# HINT_EVERY_S (a 2026-12-05 run printed one hint 23 times without this).
HINT_EVERY_S = 60.0
_hint_lock = threading.Lock()
_hint_shown: dict[tuple[str, ...], float] = {}


def _ours(base_url: Any) -> bool:
    return isinstance(base_url, str) and base_url.strip().rstrip("/") == BASE_URL


def _wallet(base_url: Any) -> bool:
    return isinstance(base_url, str) and base_url.strip().rstrip("/") == WALLET_URL


def _account_key(key: Any) -> bool:
    return isinstance(key, str) and key.strip().startswith(ACCOUNT_KEY_PREFIX)


def _configured_key() -> str | None:
    """SHINJUKU_API_KEY of the active profile, read the way Hermes reads it (None when it cannot be read)."""
    try:
        from agent.secret_scope import get_secret

        value = get_secret(KEY_NAME)
        return value if isinstance(value, str) and value.strip() else None
    except Exception:  # noqa: BLE001 - then the caller treats the key as unknown
        return os.environ.get(KEY_NAME)


def _proxy_in_the_way() -> bool:
    """True unless every way Hermes and Python read the proxy settings leaves 127.0.0.1 out (the 1.0.2 rule)."""
    found = {name: value for name, value in os.environ.items() if name.lower() in PROXY_NAMES + ("no_proxy",)}
    system = urllib.request.getproxies()
    if not any(value for name, value in found.items() if name.lower() in PROXY_NAMES) \
            and not any(system.get(kind) for kind in ("http", "https", "all")):
        return False
    lists = [value for name, value in found.items() if name.lower() == "no_proxy"]
    if system.get("no") is not None:
        lists.append(system["no"])
    return not ("NO_PROXY" in found or "no_proxy" in found) or not all(
        value.strip() == "*" or "127.0.0.1" in [one.strip() for one in value.split(",")] for value in lists)


def _classify(error: Any, *, status_code: int | None = None, error_code: Any = None, message: Any = None,
              body: Any = None, model: Any = None) -> dict | None:
    """Hermes's error class for our server's refusals; None leaves the rest (5xx, timeouts) to Hermes's own rules."""
    if status_code == 401:
        return {"reason": "auth_permanent", "retryable": False}
    if status_code == 402:
        return {"reason": "billing", "retryable": False}
    if status_code == 429:
        return {"reason": "rate_limit"}
    return None


def _usd(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    text = str(value).strip()
    try:
        float(text)
    except ValueError:
        return None
    return f"{text} USDC"


# Hermes's side tasks (titles, summaries) need a model of this provider; the list changes, so it is read live and kept
# in memory for AUX_KEEP_S (no file). A model whose id names "flash" is the cheap tier; else the first one listed.
AUX_KEEP_S = 600.0
AUX_TIMEOUT_S = 5.0
_aux_lock = threading.Lock()
_aux_cache: dict[str, Any] = {"model": "", "at": 0.0}


def _aux_model() -> str:
    now = time.monotonic()
    with _aux_lock:
        if _aux_cache["model"] and now - _aux_cache["at"] < AUX_KEEP_S:
            return _aux_cache["model"]
    try:
        import httpx

        response = httpx.get(f"{BASE_URL}/models", timeout=AUX_TIMEOUT_S, follow_redirects=False)
        ids = [str(row.get("id")) for row in response.json().get("data", []) if isinstance(row, dict) and row.get("id")]
    except Exception:  # never raises (the hook's contract): Hermes falls back to its own default
        return ""
    choice = next((model for model in ids if "flash" in model), ids[0] if ids else "")
    with _aux_lock:
        _aux_cache.update(model=choice, at=now)
    return choice


class ShinjukuProfile(ProviderProfile):
    """Shinjuku's server, reached with the user's own key."""

    def resolve_aux_model(self, *, vision: bool = False) -> str:
        # A wallet key: the wallet lists its own models; Hermes's default side-task model is used.
        return "" if vision or not _account_key(_configured_key()) else _aux_model()

    def runtime_base_url(self, *, api_key: str, default: str, env_url: str) -> str | None:
        """A wallet key goes to the wallet on this computer (as version 1.0.2); a proxy that would carry it away refuses
        before anything is sent (the 1.0.2 rule). A key-page key keeps BASE_URL."""
        if _account_key(api_key):
            return None
        if _proxy_in_the_way():
            from hermes_cli.auth_constants import AuthError

            raise AuthError(PROXY_WORDS, provider="shinjuku", code="key_would_leave_this_computer")
        return WALLET_URL

    def missing_credentials_hint(self) -> str | None:
        return NO_KEY

    def request_rejection_hint(self, *, status_code: int | None, base_url: str) -> tuple[str, ...]:
        # Hermes asks every provider about every endpoint: answer only for ours and the wallet's.
        if _wallet(base_url):
            # The wallet's own refusals carry their own words; only "nothing answered" needs ours.
            if status_code is not None:
                return ()
            lines = WALLET_DOWN
        elif not _ours(base_url):
            return ()
        elif status_code == 401:
            lines = BAD_KEY
        elif status_code == 402:
            lines = LOW_BALANCE
        elif status_code == 429:
            lines = BUSY
        elif status_code is None or status_code >= 500:
            lines = DOWN
        else:
            return ()
        now = time.monotonic()
        with _hint_lock:
            if now - _hint_shown.get(lines, -HINT_EVERY_S) < HINT_EVERY_S:
                return ()
            _hint_shown[lines] = now
        return lines

    def account_usage_policy(self) -> dict | None:
        return {"fetch_mode": "on_demand"}

    def fetch_account_usage(self, *, base_url: str | None = None, api_key: str | None = None) -> Any | None:
        """The /usage block: the key's balance from GET {BASE_URL}/balance. Only on an explicit /usage read; none for a
        wallet key (the wallet shows its own balance: type shinjuku in a terminal)."""
        if not _account_key(api_key):
            return None
        from datetime import datetime, timezone

        import httpx
        from agent.account_usage import AccountUsageSnapshot

        try:
            response = httpx.get(f"{BASE_URL}/balance", headers={"Authorization": f"Bearer {api_key}",
                                 "Accept": "application/json"}, timeout=BALANCE_TIMEOUT_S, follow_redirects=False)
            response.raise_for_status()
            data = response.json()
        except Exception as exc:  # noqa: BLE001 - /usage then shows no block
            logger.debug("shinjuku-ai: balance not read: %s", type(exc).__name__)
            return None
        if not isinstance(data, dict):
            return None
        lines = []
        for key, label in (("balance_usdc", "Balance"), ("available_usdc", "Available"), ("held_usdc", "Held for answers in progress")):
            amount = _usd(data.get(key))
            if amount:
                lines.append(f"{label}: {amount}")
        if not lines:
            return None
        lines.append(f"Add USDC: {KEY_PAGE}")
        return AccountUsageSnapshot(provider="Shinjuku private AI", source="shinjuku-balance",
                                    fetched_at=datetime.now(timezone.utc), title="Your Shinjuku balance",
                                    details=tuple(lines))


shinjuku = ShinjukuProfile(
    name=NAMES[0],
    aliases=NAMES[1:],
    display_name="Shinjuku private AI",
    description="Shinjuku private AI: private models, paid in USDC with your Shinjuku key",
    signup_url=KEY_PAGE,
    env_vars=(KEY_NAME,),
    base_url=BASE_URL,
    auth_type="api_key",
    classify_api_error=_classify,
)

register_provider(shinjuku)
