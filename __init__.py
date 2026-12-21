"""Shinjuku private AI as a Hermes model provider.

Registers the provider ``shinjuku``. Hermes sends each chat request, with your key as ``Authorization: Bearer <key>``,
to Shinjuku's server (BASE_URL). You get the key and add USDC at https://shinjukustaition.com/ai-key; each answer is
paid in USDC from that key's balance. The plugin installs, downloads and starts nothing, and reads or writes no file:
Hermes asks for SHINJUKU_API_KEY and keeps it. The model list is read from {BASE_URL}/models and kept in memory only.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from providers import register_provider
from providers.base import ProviderProfile

logger = logging.getLogger(__name__)

# Set by the lead before release.
BASE_URL = "https://pay.shinjukustaition.com/api/x402/ai/key/v1"
KEY_PAGE = "https://shinjukustaition.com/ai-key"
KEY_NAME = "SHINJUKU_API_KEY"
NAMES = ("shinjuku", "shinjuku-ai")
BALANCE_TIMEOUT_S = 8.0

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
        return "" if vision else _aux_model()

    def missing_credentials_hint(self) -> str | None:
        return NO_KEY

    def request_rejection_hint(self, *, status_code: int | None, base_url: str) -> tuple[str, ...]:
        # Hermes asks every provider about every endpoint: answer only for ours.
        if not _ours(base_url):
            return ()
        if status_code == 401:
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
        """The /usage block: the key's balance from GET {BASE_URL}/balance. Only on an explicit /usage read."""
        if not api_key or not isinstance(api_key, str):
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
