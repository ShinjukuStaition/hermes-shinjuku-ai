"""Shinjuku private AI as a Hermes model provider.

Registers the provider ``shinjuku``. Hermes sends each chat request, with your key as ``Authorization: Bearer <key>``,
to Shinjuku's server (BASE_URL). You get the key and add USDC at https://shinjukustaition.com/ai-key; each answer is
paid in USDC from that key's balance. The plugin installs and starts no program and downloads no code. Hermes asks for
SHINJUKU_API_KEY at install and keeps it; in a terminal `hermes model` a pasted key and the chosen model are saved by
Hermes's own functions (save_env_value, persist_model_selection). The model list is read from {BASE_URL}/models (with
the key in `hermes model`, without it for the side-task model), the prices from Shinjuku's public price list; the plugin
keeps both in memory only.

A key of a Shinjuku wallet on this computer (version 1.x of this plugin used one) keeps working as before: version 1.x
saved the wallet's private AI address on this computer (WALLET_URL) as Hermes's model.base_url, Hermes keeps sending
there, and the wallet pays. Hermes sends to 127.0.0.1 without a proxy.
"""
from __future__ import annotations

import logging
import re
import threading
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
# The key page's recovery code (CODE1-, then 5 groups of 6 and a check group). It makes the key and the top-up notes, so
# it belongs on no server. In SHINJUKU_API_KEY this plugin stops each chat request and its own reads (case, spaces and
# hyphens do not count, as on the key page). Hermes 1.0.8's own model-metadata reads ({base_url}/models with the key,
# python-httpx: agent/model_metadata.py, usage_pricing.py, prompt_caching.py) have no provider hook and still go to the
# saved address, Shinjuku's server; a test of 2026-12-23 counted 3 of them per chat start. The words say only what is true.
CODE_FORM = re.compile(r"^CODE[0-9][A-Z0-9]{20,}$")
# Hermes 1.1.0 shows at most 500 characters of a provider's words (agent/error_classifier.py), so these stay under it.
CODE_WORDS = ("Your Shinjuku key setting holds your recovery code, not your key, so no question is sent."
              " Hermes's model-list read sent the code to Shinjuku's server, which refuses it and keeps no copy.",
              f"Make a new code: this one was sent out. At {KEY_PAGE}, tap \"I have a code\", open this code and tap"
              " \"Move to a new key\": your balance moves to the new code's key.",
              "Then type hermes model, choose Shinjuku private AI and paste that key (it starts with sk-shinjuku-).")
# A closed local port: where Hermes would look up a request address for a key in code form, nothing listens.
NOWHERE_URL = "http://127.0.0.1:9/shinjuku-code-is-not-a-key"
# The wallet's private AI address on this computer, as version 1.0.2 of this plugin used it.
WALLET_URL = "http://127.0.0.1:11402/chat/v1"
WALLET_DOWN = ("Your Shinjuku wallet is not answering.",
               "To start its private AI address, type shinjuku in a terminal and press i;",
               "if it asks to start the private AI address, answer y.",
               "Hermes tries again by itself; Ctrl+C stops these tries.")


NO_KEY = f"Add your Shinjuku key: get one and add USDC at {KEY_PAGE}, then paste it when Hermes asks for {KEY_NAME}."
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


def _code_form(key: Any) -> bool:
    return isinstance(key, str) and bool(CODE_FORM.match(re.sub(r"[\s\-_.]", "", key).upper()))


class ShinjukuCodeNotKey(RuntimeError):
    """SHINJUKU_API_KEY holds the recovery code: the chat request stops before it is sent."""


def _configured_key() -> str | None:
    """SHINJUKU_API_KEY of the active profile, read only through Hermes's secret scope (catalog rule 11), as the
    catalog's Venice entry reads its key. A key saved by Hermes's save_env_value is in the scope at once."""
    try:
        from agent.secret_scope import UnscopedSecretError, get_secret
    except ImportError:  # requires_hermes >=1.0.8 has the secret scope
        return None
    try:
        value = get_secret(KEY_NAME)
    except UnscopedSecretError:  # several agents share the process and none is active: no key
        return None
    return value.strip() if isinstance(value, str) and value.strip() else None


def _classify(error: Any, *, status_code: int | None = None, error_code: Any = None, message: Any = None,
              body: Any = None, model: Any = None) -> dict | None:
    """Hermes's error class for our server's refusals; None leaves the rest (5xx, timeouts) to Hermes's own rules."""
    # The plugin's own stop for a recovery code is a key refusal too: no retries (each one reads the model list again).
    if status_code == 401 or isinstance(error, ShinjukuCodeNotKey):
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


def _headers(**extra: str) -> dict[str, str]:
    """Hermes's own User-Agent (its documented plugin helper, read when the request is built) plus *extra*."""
    headers = dict(extra)
    try:
        from hermes_cli.version_info import hermes_user_agent

        headers["User-Agent"] = hermes_user_agent("Hermes-Agent")
    except Exception:  # noqa: BLE001 - an older Hermes: httpx's own
        pass
    return headers


# Hermes's side tasks (titles, summaries) need a model of this provider; the list changes, so it is read live and kept
# in memory for AUX_KEEP_S (no file). A model whose id names "flash" is the cheap tier; else the first one listed.
AUX_KEEP_S = 600.0
AUX_TIMEOUT_S = 5.0
AUX_RETRY_S = 60.0  # after a failed read: no new read for this long (the hook is called often and must stay cheap)
_aux_lock = threading.Lock()
_aux_cache: dict[str, Any] = {"model": "", "at": 0.0, "failed_at": None}


def _aux_model() -> str:
    now = time.monotonic()
    with _aux_lock:
        if _aux_cache["model"] and now - _aux_cache["at"] < AUX_KEEP_S:
            return _aux_cache["model"]
        if _aux_cache["failed_at"] is not None and now - _aux_cache["failed_at"] < AUX_RETRY_S:
            return _aux_cache["model"]
    try:
        import httpx

        response = httpx.get(f"{BASE_URL}/models", headers=_headers(), timeout=AUX_TIMEOUT_S, follow_redirects=False)
        ids = [str(row.get("id")) for row in response.json().get("data", []) if isinstance(row, dict) and row.get("id")]
    except Exception:  # never raises (the hook's contract): Hermes falls back to its own default
        with _aux_lock:
            _aux_cache["failed_at"] = now
        return _aux_cache["model"]
    choice = next((model for model in ids if "flash" in model), ids[0] if ids else "")
    with _aux_lock:
        _aux_cache.update(model=choice, at=now, failed_at=None)
    return choice


class ShinjukuProfile(ProviderProfile):
    """Shinjuku's server, reached with the user's own key."""

    def resolve_aux_model(self, *, vision: bool = False) -> str:
        # A wallet key: the wallet lists its own models; Hermes's default side-task model is used.
        return "" if vision or not _account_key(_configured_key()) else _aux_model()

    def runtime_base_url(self, *, api_key: str, default: str, env_url: str) -> str | None:
        # Hermes asks this where it resolves the key's address itself (hermes_cli/auth.py, Hermes 1.0.8): a wallet key
        # belongs to the wallet on this computer. The chat follows Hermes's saved model.base_url (see the module text).
        if _code_form(api_key):
            return NOWHERE_URL
        return None if _account_key(api_key) else WALLET_URL

    def prepare_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # Hermes calls this before every chat request of this provider (agent/transports/chat_completions.py, 1.0.8):
        # a recovery code in SHINJUKU_API_KEY stops the chat request here, before it is sent.
        if _code_form(_configured_key()):
            raise ShinjukuCodeNotKey(" ".join(CODE_WORDS))
        return messages

    def missing_credentials_hint(self) -> str | None:
        return NO_KEY

    def request_rejection_hint(self, *, status_code: int | None, base_url: str) -> tuple[str, ...]:
        # Hermes asks every provider about every endpoint: answer only for ours and the wallet's.
        if _wallet(base_url):
            # The wallet's own refusals carry their own words; only "nothing answered" needs ours (as in 1.0.2).
            if status_code is not None:
                return ()
            lines = WALLET_DOWN
        elif not _ours(base_url):
            return ()
        # A 401 never reaches this hook (Hermes 1.0.8 ends an auth refusal in agent/turn_recovery.py first); the server's
        # own 401 words name the key page.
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

    def fetch_models(self, *, api_key: str | None = None, base_url: str | None = None, timeout: float = 8.0) -> list[str] | None:
        # The server lists its model ids in alphabetical order (cyberseek-... first); DeepSeek goes first, the model the price
        # examples name (the README says which id is which model).
        if _code_form(api_key) or (api_key is None and _code_form(_configured_key())):
            return None
        models = super().fetch_models(api_key=api_key, base_url=base_url, timeout=timeout)
        if not models:
            return models
        return sorted(models, key=lambda model_id: 0 if str(model_id).lower().startswith("deepseek") else 1)

    def account_usage_policy(self) -> dict | None:
        return {"fetch_mode": "on_demand"}

    def fetch_account_usage(self, *, base_url: str | None = None, api_key: str | None = None) -> Any | None:
        """The /usage block: the key's balance from GET {BASE_URL}/balance. Only on an explicit /usage read; none for a
        wallet key (the wallet shows its own balance: type shinjuku in a terminal)."""
        # Between turns Hermes 1.0.8 passes no key: the gateway reads provider and base_url from the session record
        # (gateway/slash_commands_status.py), and `hermes usage` passes none (hermes_cli/subcommands/usage.py). Then the
        # key is this profile's own SHINJUKU_API_KEY (Hermes reads this hook inside the profile's scope).
        api_key = api_key or _configured_key()
        if _code_form(api_key):
            from datetime import datetime, timezone

            from agent.account_usage import AccountUsageSnapshot
            return AccountUsageSnapshot(provider=self.name, source="shinjuku-balance", fetched_at=datetime.now(timezone.utc),
                                        title="Your Shinjuku balance", details=CODE_WORDS)
        if not _account_key(api_key):
            return None
        from datetime import datetime, timezone

        import httpx
        from agent.account_usage import AccountUsageSnapshot

        try:
            response = httpx.get(f"{BASE_URL}/balance", headers=_headers(Authorization=f"Bearer {api_key}", Accept="application/json"),
                                 timeout=BALANCE_TIMEOUT_S, follow_redirects=False)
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
            # The held line only while an answer holds money (as the key page shows it).
            if amount and not (key == "held_usdc" and float(str(data.get(key)).strip()) == 0):
                lines.append(f"{label}: {amount}")
        if not lines:
            return None
        lines.append(f"Add USDC: {KEY_PAGE}")
        # provider: the slug, which Hermes uses to find this profile's account_usage_policy when it shows the block.
        return AccountUsageSnapshot(provider=self.name, source="shinjuku-balance",
                                    fetched_at=datetime.now(timezone.utc), title="Your Shinjuku balance",
                                    details=tuple(lines))


PRICES_URL = "https://pay.shinjukustaition.com/api/x402/ai/v1/models"
# A plain question in Hermes sends about 12,000 tokens (its tool list) and gets a short answer: measured 0.002562 and
# 0.0033 USDC with DeepSeek V4.1 Flash on Hermes 1.0.8 (2026-12-21). The note's price is that size at the model's own rates.
PLAIN_QUESTION_IN_TOKENS = 12_000
PLAIN_QUESTION_OUT_TOKENS = 300
_FAMILIES = (("claude", "Claude"), ("kimi", "Kimi"), ("deepseek", "DeepSeek"), ("qwen", "Qwen"), ("gpt", "GPT"), ("gemini", "Gemini"),
             ("gemma", "Gemma"), ("grok", "Grok"), ("llama", "Llama"), ("mistral", "Mistral"), ("glm", "GLM"), ("minimax", "MiniMax"))
_FILLER = {"abliterated", "uncensored", "e2ee", "instruct", "chat"}


def _plain_name(model_id: str) -> str:
    """The model's plain name from its id, by the same rule as the Shinjuku wallet's list ("DeepSeek V4.1 Flash")."""
    words = [w for w in re.split(r"[-_:/]+", model_id.lower().removeprefix("e2ee-")) if w]
    if not words:
        return model_id
    first = words[0]
    short = next((name for start, name in _FAMILIES if first.startswith(start)), None)
    if short is None:
        short = first.upper() if len(first) <= 5 and re.search(r"[0-9]", first) else first.capitalize()
    rest = [w.upper() if re.fullmatch(r"a?[0-9]+(?:\.[0-9]+)?b", w) else w.capitalize()
            for w in words[1:] if w not in _FILLER and not re.fullmatch(r"[0-9]{4,}", w)]
    detail = " ".join(([first.capitalize()] if first != short.lower() else []) + rest)
    # The maker said once: "Qwen4 35B A3B", not "Qwen Qwen4 35B A3B".
    if detail.lower().startswith(short.lower()):
        return detail
    return f"{short} {detail}".strip()


def _model_notes(models: list[str]) -> dict[str, str]:
    """{id: "DeepSeek V4.1 Flash · about 0.0032 USDC a plain question"}; the price part only when the price list loads.
    The price is the model's rates for a plain question plus Shinjuku's fee per answer (fee_atomic of the same list, 0 today),
    as one number: no fee words."""
    import httpx

    rates: dict[str, tuple[int, int]] = {}
    fee_micro = None
    try:
        listing = httpx.get(PRICES_URL, headers=_headers(), timeout=BALANCE_TIMEOUT_S, follow_redirects=False).json()
        fee_micro = int(str(listing.get("fee_atomic")))  # atomic USDC = millionths of a USDC
        if fee_micro < 0:
            raise ValueError("fee_atomic below 0")
        for row in listing.get("data") or []:
            rates[str(row["id"])] = (int(row["input_micro_usdc_per_million_tokens"]), int(row["output_micro_usdc_per_million_tokens"]))
    except Exception:  # noqa: BLE001 - names only: no price without its fee
        rates = {}
    notes = {}
    for model_id in models:
        note = _plain_name(str(model_id))
        if model_id in rates:
            micro = (PLAIN_QUESTION_IN_TOKENS * rates[model_id][0] + PLAIN_QUESTION_OUT_TOKENS * rates[model_id][1]) / 1_000_000
            micro += fee_micro or 0
            note += f" · about {micro / 1_000_000:.2g} USDC a plain question"
        notes[model_id] = note
    return notes


def _ask(prompt: str, *, secret: bool = False) -> str | None:
    """One stripped answer (secret: no echo); None on Ctrl-C or end of input."""
    import getpass

    try:
        return (getpass.getpass(prompt) if secret else input(prompt)).strip()
    except (KeyboardInterrupt, EOFError):
        print()
        return None


def _key_step() -> str | None:
    """The key for this step: the saved one (Enter keeps it, R replaces it) or a pasted one, saved in the profile's .env."""
    from hermes_cli.config import save_env_value

    saved = _configured_key()
    code_saved = bool(saved) and _code_form(saved)
    if code_saved:
        print("  Your saved Shinjuku key is your recovery code, not your key. On the key page, tap \"I have a code\", open your"
              " code, tap \"Connect Hermes\", then \"Copy the key\" (it starts with sk-shinjuku-); paste it below.")
        saved = None
    if saved:
        answer = _ask(f"  Your Shinjuku key is saved (ends {saved.strip()[-4:]}). Enter keeps it; R pastes a new one: ")
        if answer is None:
            return None
        if answer.lower() not in ("r", "replace"):
            return saved.strip()
    elif not code_saved:
        print(f"  No Shinjuku key yet: get one at {KEY_PAGE}.")
    while True:
        pasted = _ask("  Paste your Shinjuku key (it starts with sk-shinjuku-; the text stays hidden): ", secret=True)
        if not pasted:
            return None
        if _code_form(pasted):
            print("  That is your recovery code, not your key: it was not saved. On the key page, tap \"I have a code\","
                  " open your code, tap \"Connect Hermes\", then \"Copy the key\" (it starts with sk-shinjuku-), and paste it here.")
            continue
        if _account_key(pasted):
            save_env_value(KEY_NAME, pasted)
            # Rule 11: the key goes on from Hermes's secret scope, not from the paste; Hermes can refuse the save.
            saved = _configured_key()
            if saved != pasted:
                print(f"  Hermes did not save the key, so nothing was changed. Add it as {KEY_NAME} in Hermes's settings.")
                return None
            print("  Key saved.")
            return saved
        print("  That is not a Shinjuku key: it starts with sk-shinjuku-. Copy it again from the key page, or press Enter to stop.")


def _model_setup_flow(config: Any, current_model: str, args: Any) -> None:
    """`hermes model` for Shinjuku in a terminal: the key (Enter keeps it), then the model list with each model's plain
    name and price, saved with Shinjuku's address. No Base URL question: the address is fixed. Only names of Hermes's
    published plugin API (hermes_cli/data/plugin_api.json) are used: the model picker, the .env save, the model save."""
    del config, args
    import sys

    # Catalog rule 12: with no person at a terminal (no TTY) the step asks nothing, changes nothing and says so. Hermes
    # runs this step only inside `hermes model` (hermes_cli/main.py), never in a chat, a cron job or the gateway.
    if not (sys.stdin and sys.stdin.isatty()):
        print(f"  Shinjuku's step needs a terminal for your key. Nothing was changed. Add the key as {KEY_NAME} in Hermes's"
              f" settings (Settings > Providers & Keys in the Hermes app), then choose a Shinjuku model. Help: {KEY_PAGE}")
        return None
    try:
        from hermes_cli.auth_model_picker import prompt_model_selection
        from hermes_cli.model_setup import note_setup_failure, persist_model_selection
    except ImportError:
        print(f"  This Hermes version has no model list for plugins. Put your key in {KEY_NAME} with hermes setup; help: {KEY_PAGE}")
        return None
    key = _key_step()
    if not key:
        # A cancel (Ctrl+C or an empty paste) while a key is saved: that key is still saved and nothing changed.
        saved = _configured_key()
        if saved and not _code_form(saved):
            print("  Nothing was changed. Your key stays saved.")
        else:
            print(f"  No key, so no model was set. Get a key at {KEY_PAGE}, then type hermes model again.")
        note_setup_failure("auth")
        return None
    # A wallet key (version 1.x of this plugin) belongs to the wallet on this computer: its list and its address.
    base_url = BASE_URL if _account_key(key) else WALLET_URL
    models = shinjuku.fetch_models(api_key=key, base_url=base_url) or []
    if not models:
        print("  Shinjuku's model list did not load. Nothing else was changed. Type hermes model again in a minute."
              if base_url == BASE_URL else "  The Shinjuku wallet on this computer did not answer. Start it, then type hermes model again.")
        note_setup_failure("no_models")
        return None
    if base_url == BASE_URL:
        notes = _model_notes([str(m) for m in models])
        if any(" USDC " in note for note in notes.values()):
            print(f"  Prices are estimates for a plain question in Hermes (about {PLAIN_QUESTION_IN_TOKENS:,} tokens sent, "
                  f"{PLAIN_QUESTION_OUT_TOKENS} in the answer); a question that uses tools costs more.")
        else:
            print("  Shinjuku's price list did not load, so the list shows names only. Prices: " + KEY_PAGE)
    else:
        # The wallet on this computer lists its own model ids and pays from the wallet: Shinjuku's price list names other
        # ids, so the list shows plain names and no price line.
        notes = {str(m): _plain_name(str(m)) for m in models}
    selected = prompt_model_selection([str(m) for m in models], current_model=current_model, notes=notes)
    if not selected:
        print("No change.")
        return None
    # api_mode: a mode saved for the provider before (anthropic_messages, codex_responses) would stay otherwise.
    persist_model_selection(selected, NAMES[0], base_url=base_url, api_mode="chat_completions")
    print(f"Default model set to: {notes.get(selected, selected).split(' · ')[0]} ({selected}), via Shinjuku private AI")
    return None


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
    model_setup_flow=_model_setup_flow,
)

register_provider(shinjuku)
