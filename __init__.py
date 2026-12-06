"""Shinjuku private AI as a Hermes model provider.

Registers the provider ``shinjuku``. It sends chat requests to the private AI address of the user's own Shinjuku wallet on
this computer (http://127.0.0.1:11402). The README names the states it refuses and the ones it cannot stop. The wallet pays each
request in USDC. The plugin starts no program and keeps the wallet's model list in memory only. It writes settings only
in ``hermes model``: your key, your model with its provider, address and chat mode and, after a yes, the outside tools it
turns off.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import textwrap
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from typing import Any

import httpx

from providers import register_provider
from providers.base import ProviderProfile

logger = logging.getLogger(__name__)

# The chat-app form of the wallet's address: there a refusal that paid nothing comes back as a chat message.
DEFAULT_BASE_URL = "http://127.0.0.1:11402/chat/v1"
# The wallet's address. The README names the states in which the plugin refuses another one.
LOOPBACK_URL = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})(?:/chat)?/v1")
# With this header the wallet lists its private models only, and refuses every other model before payment.
HEADERS = {"X-Shinjuku-Models": "shinjuku-ai"}
# One answer limit for every request. Hermes asks a cut tool call again with a longer limit, up to 65,536 tokens, and each
# longer try would be a new payment. With one limit those tries are the same request, and the wallet pays it once.
MAX_TOKENS = 4096
# The wallet takes a request of at most 1 MB, and the price follows its size, so Hermes compresses long chats before that.
CONTEXT_TOKENS = 65536
EFFORT_ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
CATALOG_TTL_S = 60
CATALOG_RETRY_S = 10
LOOKUP_TIMEOUT_S = 2.0
# The wallet answers the same request again for 10 minutes with no new payment. What the model list says about a model is
# kept longer than that after its last use, so a second try of a request is the same request.
KEEP_S = 1800

START_STEP = "type shinjuku in a terminal and press i; if it asks to start the private AI address, answer y"

NAMES = ("shinjuku", "shinjuku-ai")
PROXY_NAMES = ("http_proxy", "https_proxy", "all_proxy")
ADDRESS_WORDS = ("Nothing was sent and nothing was paid: the address in Hermes's settings (model.base_url) is not your wallet on "
                 f"this computer. Remove it there, or set it to {DEFAULT_BASE_URL}, then start Hermes again.")
PROXY_WORDS = ("Nothing was sent and nothing was paid: a proxy setting (HTTP_PROXY, HTTPS_PROXY or ALL_PROXY) would carry your "
               "wallet's key and your words out of this computer. Set NO_PROXY=127.0.0.1 (and no_proxy, if you use it), then "
               "start Hermes again.")

_lock = threading.Lock()
_rows: dict[str, dict] = {}
_read_at: float | None = None
_tried_at: float | None = None
_key_refused = False
# True when nothing listened at the wallet's address at the last failed read (it is not running).
_address_down = False
_kept: dict[str, tuple[dict | None, float]] = {}


def _wallet_url(url: Any) -> str | None:
    """*url* without its last slash when it is a wallet address on this computer, else None."""
    text = str(url or "").strip().rstrip("/")
    match = LOOPBACK_URL.fullmatch(text.lower())
    return text if match and int(match.group(1)) <= 65535 else None


def _secret(name: str) -> str | None:
    """A setting of the active Hermes profile, read the way Hermes reads it."""
    try:
        from agent.secret_scope import get_secret

        return get_secret(name) or None
    except Exception as exc:  # noqa: BLE001 - outside a profile there is no value; a lookup must not end a request
        logger.debug("shinjuku-ai: %s was not read: %s", name, type(exc).__name__)
        return None


# Paid once per message. The wallet answers a request it saw in the last 10 minutes with the answer it already gave,
# for free (wallet inference/serve.mjs): by the request's Idempotency-Key, or, with no key, by a key it makes from the
# body (without stream and stream_options). With no key of ours, a new chat's first question that repeats an earlier
# one within 10 minutes met the earlier key: the earlier answer came back, or, after a restart of the wallet's address,
# a refusal as a resend (a live run, 2026-12-06 01:42Z). The rule (2026-12-06):
# - Hermes 0.23.6 marks the FIRST payload of each user turn: agent/turn_context.py:1314 sets the turn flag for every
#   user message (a /retry too: hermes_cli/cli_loops_mixin.py _cmd_retry and gateway_chat_commands.py _retry send the
#   last message again as a new message), and agent/turn_api_request.py:45-60 hands it to request_headers() with
#   user_initiated=True once, on the first build of that turn's first call. Each try of Hermes's retry loop builds the
#   request again (agent/conversation_loop.py _run_api_retry_loop -> build_api_request), so its later tries, its
#   tool-loop follow-ups and its own resends of an unusable answer carry no mark.
# - A marked request gets a new random key: a new paid answer for each message the user sends.
# - A request with no mark whose body matches a marked one of the last 10 minutes gets that key again: Hermes's own
#   tries (an error, a dropped connection, a cut answer asked again with the same limit, an empty or unusable answer)
#   reach the wallet as the same request, and it finishes or replays its one payment.
# - Any other request goes with no key (a tool-loop follow-up, a chat title): the wallet's own key, the safe side.
# - One exception for a marked request: after a streamed request fails with a 5xx and no text, Hermes sends one
#   non-streaming "unmask probe" built from a copy of that request's settings, the mark included
#   (agent/chat_completion_helpers.py, probe_kwargs, one per 60 s). That probe keeps the key of the same body when that
#   key's last send ended with a 5xx or no answer less than PROBE_S ago, so a payment made before the failure is not
#   made twice (a live run, 2026-12-06 02:29Z: the probe had a second key).
# The key comes from the system's random source, never from the body, because the wallet writes it in its log. The
# digest of a body (its address, key and body) and its key are kept in memory only.
KEY_HEADER = "Idempotency-Key"
NEW_TURN_HEADER = "X-Shinjuku-New-Turn"  # the mark (request_headers); removed before the request leaves
CHAT_PATH = "/chat/completions"
WALLET_KEEPS_S = 600.0  # the wallet answers a key again for free for 10 minutes
KEYS_KEEP = 4096  # marked bodies remembered at most
PROBE_S = 60.0  # Hermes's probe window (_STREAM_5XX_PROBE_WINDOW_S)
# request digest -> [its key, when it was made, when its last send failed (a 5xx or no answer) or None]
_turn_keys: OrderedDict[str, list] = OrderedDict()


def _request_digest(request: Any) -> str | None:
    """A digest of where a chat request goes (the wallet's address and key) and its body without stream and
    stream_options (a resend after an error may drop them). Kept in memory only, never sent."""
    try:
        body = json.loads(request.read())
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict):
        return None
    body.pop("stream", None)
    body.pop("stream_options", None)
    where = [str(request.url.copy_with(query=None)), request.headers.get("authorization", "")]
    return hashlib.sha256(json.dumps([where, body], sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _turn_key(digest: str | None, marked: bool) -> str | None:
    """The key for a request: a new one for a marked request, the kept one for an unmarked request with the same body
    in the last 10 minutes, else None. A marked request whose body cannot be read still gets a new key."""
    now = time.monotonic()
    with _lock:
        while _turn_keys and now - next(iter(_turn_keys.values()))[1] > WALLET_KEEPS_S:
            _turn_keys.popitem(last=False)
        if marked:
            kept = _turn_keys.get(digest) if digest is not None else None
            if kept is not None and kept[2] is not None and now - kept[2] < PROBE_S:
                return kept[0]  # Hermes's unmask probe of a send that just failed
            key = secrets.token_hex(16)  # 32 hex characters: matches the wallet's ^[A-Za-z0-9_-]{1,64}$
            if digest is not None:
                _turn_keys.pop(digest, None)
                _turn_keys[digest] = [key, now, None]
                while len(_turn_keys) > KEYS_KEEP:
                    _turn_keys.popitem(last=False)
            return key
        return _turn_keys[digest][0] if digest is not None and digest in _turn_keys else None


def _send_ended(digest: str | None, key: str, failed: bool) -> None:
    """Notes how the last send with *key* ended: failed (a 5xx or no answer) or answered."""
    with _lock:
        kept = _turn_keys.get(digest) if digest is not None else None
        if kept is not None and kept[0] == key:
            kept[2] = time.monotonic() if failed else None


class _TurnKeyTransport(httpx.BaseTransport):
    """httpx's own transport, with the rule above for chat requests to the wallet's address."""

    def __init__(self) -> None:
        self._inner = httpx.HTTPTransport()

    def handle_request(self, request: Any) -> Any:
        marked = request.headers.pop(NEW_TURN_HEADER, None) is not None
        url = request.url.copy_with(query=None)
        path = url.raw_path.decode("ascii", "replace")
        if (request.method == "POST" and path.endswith(CHAT_PATH)
                and _wallet_url(str(url)[: -len(CHAT_PATH)]) is not None):
            # Only this plugin sets the key: an outside key would decide the wallet's answer by itself.
            request.headers.pop(KEY_HEADER, None)
            digest = _request_digest(request)
            key = _turn_key(digest, marked)
            if key is not None:
                request.headers[KEY_HEADER] = key
                try:
                    response = self._inner.handle_request(request)
                except Exception:
                    _send_ended(digest, key, failed=True)
                    raise
                _send_ended(digest, key, failed=response.status_code >= 500)
                return response
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


def _client(**client_kwargs: Any) -> Any:
    """The standard OpenAI client, with _TurnKeyTransport and this plugin's headers. No proxy: the wallet's address is
    on this computer. Hermes's helper requests (chat titles) build their client here with only the key and the address
    (agent/auxiliary_client.py _api_key_profile_supplied_client, Hermes 0.23.6), so HEADERS are added here."""
    import openai

    allowed = {"api_key", "base_url", "default_headers", "default_query", "timeout", "max_retries"}
    kwargs = {name: value for name, value in client_kwargs.items()
              if name in allowed and (value is not None or name == "timeout")}
    kwargs["default_headers"] = {**dict(kwargs.get("default_headers") or {}), **HEADERS}
    # Hermes's own client sets no SDK retries (its own loop sends again), so a missing value stays 0 here too.
    if not isinstance(kwargs.get("max_retries"), int):
        kwargs["max_retries"] = 0
    kwargs["http_client"] = httpx.Client(trust_env=False, transport=_TurnKeyTransport())
    return openai.OpenAI(**kwargs)


def _proxy_in_the_way() -> bool:
    """True unless every way Hermes and Python read the proxy settings leaves 127.0.0.1 out.

    Hermes's chat and its other reads use different rules, so the strictest one counts: any spelling of a name, an empty
    no_proxy too, and the list split at commas only.
    """
    found = {name: value for name, value in os.environ.items() if name.lower() in PROXY_NAMES + ("no_proxy",)}
    system = urllib.request.getproxies()
    if not any(value for name, value in found.items() if name.lower() in PROXY_NAMES) \
            and not any(system.get(kind) for kind in ("http", "https", "all")):
        return False
    lists = [value for name, value in found.items() if name.lower() == "no_proxy"]
    if system.get("no") is not None:
        lists.append(system["no"])
    # Hermes's chat reads these two spellings only, so one of them must be there.
    return not ("NO_PROXY" in found or "no_proxy" in found) or not all(value.strip() == "*" or "127.0.0.1" in [one.strip() for one in value.split(",")] for value in lists)


def _configured_url() -> Any:
    """model.base_url of this profile when its main provider is this one, else None."""
    try:
        from hermes_cli.config import load_config_readonly

        model = load_config_readonly().get("model")
        return model.get("base_url") if isinstance(model, dict) and str(model.get("provider") or "").strip().lower() in NAMES else None
    except Exception as exc:  # noqa: BLE001 - create_client checks the real address again
        logger.debug("shinjuku-ai: the settings were not read: %s", type(exc).__name__)
        return None


def _user_limit() -> int | None:
    """model.max_tokens of this profile, when the user set one."""
    try:
        from hermes_cli.config import load_config_readonly

        model = load_config_readonly().get("model")
        return _positive_int(model.get("max_tokens")) if isinstance(model, dict) else None
    except Exception as exc:  # noqa: BLE001 - then the plugin's own limit is used
        logger.debug("shinjuku-ai: the settings were not read: %s", type(exc).__name__)
        return None


def _unsafe(url: Any) -> str | None:
    """Words for the user when this address, or a proxy, would take the key off this computer; else None."""
    if url and _wallet_url(url) is None:
        return ADDRESS_WORDS
    return PROXY_WORDS if _proxy_in_the_way() else None


def _refuse_if_unsafe(url: Any) -> None:
    words = _unsafe(url)
    if words:
        from hermes_cli.auth_constants import AuthError

        raise AuthError(words, provider="shinjuku", code="key_would_leave_this_computer")


def _positive_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _read_models(base_url: str, api_key: str | None, timeout: float) -> list[str] | None:
    """The wallet's model list, kept in memory. None when it cannot be read; the kept list then stays."""
    global _rows, _read_at, _tried_at, _key_refused, _address_down
    request = urllib.request.Request(f"{base_url}/models", headers={"Accept": "application/json", **HEADERS})
    if api_key:
        request.add_header("Authorization", f"Bearer {api_key}")
    try:
        from hermes_cli.urllib_security import open_credentialed_url

        # No proxy: a request to this computer must not go through one with the key.
        with open_credentialed_url(
            request, timeout=timeout,
            opener_factory=lambda redirects: urllib.request.build_opener(urllib.request.ProxyHandler({}), redirects),
        ) as response:
            listed = json.loads(response.read(4 * 1024 * 1024)).get("data")
        rows: dict[str, dict] = {}
        for row in listed:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row.get("owned_by") != "shinjuku":
                continue
            words = row.get("reasoning_effort_options")
            rows[row["id"]] = {
                "efforts": tuple(w.strip().lower() for w in words if isinstance(w, str) and w.strip())
                if isinstance(words, list) else (),
                "max_output": _positive_int(row.get("max_output_tokens")),
                "context": _positive_int(row.get("context_length")),
                "name": row["name"].strip() if isinstance(row.get("name"), str) else "",
            }
    except Exception as exc:  # noqa: BLE001 - no list now: the kept one stays
        logger.debug("shinjuku-ai: the model list was not read: %s", type(exc).__name__)
        with _lock:
            _tried_at = time.monotonic()
            _key_refused = isinstance(exc, urllib.error.HTTPError) and exc.code == 401
            # Only a refused connection shows that the address does not run. An error answer or a timeout does not show
            # it either way (for example while Shinjuku's server restarts), so those get the retry words.
            reason = exc.reason if isinstance(exc, urllib.error.URLError) and not isinstance(exc, urllib.error.HTTPError) else exc
            _address_down = isinstance(reason, ConnectionRefusedError)
        return None
    with _lock:
        _rows, _read_at, _tried_at, _key_refused, _address_down = rows, time.monotonic(), time.monotonic(), False, False
    return list(rows)


def _row(model: str | None) -> dict | None:
    """What is known of *model* now. No network here."""
    name, now = model or "", time.monotonic()
    with _lock:
        kept = _kept.get(name)
        return kept[0] if kept and now - kept[1] < KEEP_S else _rows.get(name)


def _request_row(model: str | None, base_url: Any) -> dict | None:
    """What a request to *model* is built from: the list is read before the first one, and the same row is then used."""
    name, now = model or "", time.monotonic()
    with _lock:
        kept = _kept.get(name)
        if kept and now - kept[1] < KEEP_S:
            _kept[name] = (kept[0], now)
            return kept[0]
        fresh = _read_at is not None and now - _read_at < CATALOG_TTL_S
        just_tried = _tried_at is not None and now - _tried_at < CATALOG_RETRY_S
    if not fresh and not just_tried and not _proxy_in_the_way():
        _read_models(_wallet_url(base_url) or DEFAULT_BASE_URL, _secret("SHINJUKU_API_KEY"), LOOKUP_TIMEOUT_S)
    with _lock:
        kept = _kept.get(name)
        row = kept[0] if kept and now - kept[1] < KEEP_S else _rows.get(name)
        _kept[name] = (row, now)
        return row


def _effort(options: tuple[str, ...], wanted: str, disabled: bool) -> str | None:
    """The effort word to send: the wanted one when the model lists it, else the nearest weaker one it lists."""
    if disabled or wanted == "none":
        return "none" if "none" in options else None
    if not wanted or wanted in options:
        return wanted or None
    if wanted not in EFFORT_ORDER:
        return None
    known = [w for w in options if w != "none" and w in EFFORT_ORDER]
    weaker = [w for w in known if EFFORT_ORDER.index(w) < EFFORT_ORDER.index(wanted)]
    return max(weaker, key=EFFORT_ORDER.index) if weaker else min(known, key=EFFORT_ORDER.index, default=None)


class ShinjukuProfile(ProviderProfile):
    """The wallet's private AI address."""

    def get_hostname(self) -> str:
        # Hermes maps a provider by its host, and 127.0.0.1 would take over every other local server.
        return ""

    def runtime_base_url(self, *, api_key: str, default: str, env_url: str) -> str | None:
        _refuse_if_unsafe(_configured_url())
        return DEFAULT_BASE_URL

    def create_client(self, **client_kwargs: Any) -> Any:
        """The last check before a request, then the standard client with the key rule (_TurnKeyTransport)."""
        _refuse_if_unsafe(client_kwargs.get("base_url"))
        return _client(**client_kwargs)

    def fetch_models(self, *, api_key: str | None = None, base_url: str | None = None, timeout: float = 8.0) -> list[str] | None:
        if base_url and _wallet_url(base_url) is None:
            return None
        return _read_models(_wallet_url(base_url) or DEFAULT_BASE_URL, api_key or _secret("SHINJUKU_API_KEY"), timeout) or None

    def get_max_tokens(self, model: str | None) -> int | None:
        # The chat request's one limit: 4096 (or the model's own, when lower) and the user's model.max_tokens, when lower.
        row = _row(model)
        most = min(MAX_TOKENS, row["max_output"]) if row and row["max_output"] else MAX_TOKENS
        return min(most, _user_limit() or most)

    def get_model_context_length(self, model: str) -> int | None:
        row = _row(model)
        return min(CONTEXT_TOKENS, row["context"]) if row and row["context"] else CONTEXT_TOKENS

    def max_tokens_param(self, *, base_url: str, model: str = "") -> str | None:
        return "max_tokens"

    def supported_reasoning_efforts(self, model: str | None, *args: Any, **kwargs: Any) -> Any:
        row = _row(model)
        return (row["efforts"] or None) if row else None

    def build_api_kwargs_extras(self, *, reasoning_config: dict | None = None, model: str | None = None,
                                **context: Any) -> tuple[dict, dict]:
        config = reasoning_config if isinstance(reasoning_config, dict) else {}
        row = _request_row(model, context.get("base_url"))
        word = None
        if row and row["efforts"]:
            word = _effort(row["efforts"], str(config.get("effort") or "").strip().lower(), config.get("enabled") is False)
        extras = {"reasoning_effort": word} if word else {}
        # The chat request (agent/transports/chat_completions.py, Hermes 0.23.6) passes session_id: there one limit
        # holds, so a cut tool call that Hermes asks again with a longer limit is the same request, paid once. A helper
        # request (agent/auxiliary_client.py, chat titles) passes no session_id and keeps Hermes's own limit: a
        # max_tokens here would replace the 512 of a title (developer check, 2026-12-05).
        if "session_id" in context:
            extras["max_tokens"] = self.get_max_tokens(model) or MAX_TOKENS
        return {}, extras

    def request_headers(self, *, base_url: str, model: str = "", user_initiated: bool = False) -> dict[str, str]:
        # The mark of a user's message (the key rule above); Hermes keeps one answer per argument set (providers/base.py
        # request_headers), so the mark is fixed and the transport turns it into the request's key. Only for the
        # wallet's own address.
        return {NEW_TURN_HEADER: "1"} if user_initiated and _wallet_url(base_url) is not None else {}

    def missing_credentials_hint(self) -> str | None:
        return f"To get the key of your wallet's private AI address, {START_STEP}; then run hermes auth add shinjuku."

    def request_rejection_hint(self, *, status_code: int | None, base_url: str) -> tuple[str, ...]:
        # Hermes asks every provider about every endpoint: answer only for the wallet's own address, and only when
        # nothing answered there. The wallet's own refusals carry their own words.
        if status_code is not None or _wallet_url(base_url) != DEFAULT_BASE_URL:
            return ()
        # Hermes prints these lines on every failed try (agent/turn_overflow.py, force=True) and tries again by
        # itself for minutes: a live run on 2026-12-05 printed one long line 23 times, cut inside words by the
        # window. So the words come at the first failure and then at most once in DOWN_HINT_EVERY_S, each line
        # short enough for an 80-column window.
        global _down_hint_at
        now = time.monotonic()
        with _lock:
            if _down_hint_at is not None and now - _down_hint_at < DOWN_HINT_EVERY_S:
                return ()
            _down_hint_at = now
        return DOWN_HINT


KEY_TRIES = 3
# What Hermes shows while nothing answers at the wallet's address, one short line each (see request_rejection_hint).
DOWN_HINT = ("Your Shinjuku wallet is not answering.",
             "To start its private AI address, type shinjuku in a terminal and press i;",
             "if it asks to start the private AI address, answer y.",
             "Hermes tries again by itself; Ctrl+C stops these tries.",
             "To see what was paid, type shinjuku payments in a terminal.")
DOWN_HINT_EVERY_S = 120.0
_down_hint_at: float | None = None
# Hermes tool groups that send words, links or files to other companies.
OUTSIDE_TOOLSETS = ("web", "browser", "x_search", "vision", "video", "image_gen", "video_gen", "tts", "connections")
# What the user reads for each group (Hermes's own labels in hermes_cli/tools_config.py and main_provider_setup.py;
# "video analysis" and "connected apps" are this plugin's words).
# What a first question in a new Hermes chat costs with the free chat title, from the README's step 5 table
# (5 December 2026): DeepSeek's was measured, the others are worked out from Shinjuku's rates that day. The menu shows
# it after each model's name. The wallet's own quote is not used here: it prices a short question without Hermes's
# tools and instructions, so it is several times lower than a question in Hermes.
PRICE_NOTES = {"deepseek-v4-1-flash-private": "measured 0.006 USDC a question",
               "ling-3-1-flash-private": "estimated 0.015 USDC a question",
               "hy4-private": "estimated 0.025 USDC a question",
               "ergo-private": "estimated 0.054 USDC a question",
               "kimi-k31-pro-private": "estimated 0.086 USDC a question"}
OUTSIDE_WORDS = {"web": "web search and page reads", "browser": "browser automation", "x_search": "X (Twitter) search",
                 "vision": "image analysis", "video": "video analysis", "image_gen": "image generation",
                 "video_gen": "video generation", "tts": "text-to-speech", "connections": "connected apps"}



def _say(text: str = "") -> None:
    """Prints a plugin line wrapped at word ends to the window width (fallback 80 columns, never over 100).

    Hermes prints a plugin's text as it is, so one long line broke inside words in a 120-column window ("vid|eo",
    "netwo|rk": a live run on 2026-12-05)."""
    print(_wrapped(text))


def _wrapped(text: str, columns: int | None = None) -> str:
    """The text with each of its lines broken at word ends to fit the window (fallback 80 columns, never over 100)."""
    if columns is None:
        columns = shutil.get_terminal_size((80, 24)).columns
    width = max(20, min(columns - 1, 100))
    nl = chr(10)
    return nl.join(textwrap.fill(line, width=width, break_long_words=False, break_on_hyphens=False) if line.strip() else line
                   for line in str(text).split(nl))

def _ask_about_outside_tools() -> None:
    """One question, default no. Only a yes writes config.yaml, once, and says what it wrote."""
    from hermes_cli.config import load_config, read_raw_config, save_config
    from hermes_cli.setup import prompt_yes_no

    agent = read_raw_config().get("agent")
    kept = agent.get("disabled_toolsets") if isinstance(agent, dict) else None
    if kept is not None and not isinstance(kept, list):
        _say("agent.disabled_toolsets in config.yaml is not a list, so it was left as it is.")
        return
    off = [str(name) for name in kept or []]
    new = [name for name in OUTSIDE_TOOLSETS if name not in off]
    if not new:
        return
    _say("\nThese tools can send your words or links to other companies, outside the private AI: " + ", ".join(OUTSIDE_WORDS.get(name, name) for name in new)
          + ". The terminal and the Python tool stay on, and what they send over the network is not private.")
    # Hermes's menu hides what was printed before it, so the question's own text names what a yes turns off; Hermes
    # splits the text at its line ends (curses_radiolist, Hermes 0.23.6), and _wrapped puts them at word ends.
    said = ("A yes turns off: " + ", ".join(OUTSIDE_WORDS.get(name, name) for name in new)
            + ". They send your words or links to other companies. The terminal and the Python tool stay on, and what"
            " they send over the network is not private.")
    if not prompt_yes_no("Turn off Hermes's web search and other outside tools in this profile?", default=False,
                         description=_wrapped(said)):
        _say("No tools were turned off.")
        return
    config = load_config()
    config.setdefault("agent", {})["disabled_toolsets"] = off + new
    save_config(config)
    _say(f"Written to config.yaml, agent.disabled_toolsets: {', '.join(new)}. To undo it, take these names out there.")


def _on(value: Any) -> bool:
    """How Hermes reads a yes/no setting that is on unless set (utils.is_truthy_value with default True, Hermes 0.23.6).
    A copy, because catalog rule 9 allows no import of Hermes's private modules."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _ask_about_title_payment() -> None:
    """The chat title question, asked at each run of hermes model while Hermes's titles go to this model.

    Hermes's auxiliary.title_generation (provider "auto") asks the main model for a title, so each new chat makes one
    more paid request (agent/title_generator.py, Hermes 0.23.6). model_upgrade_enabled: false keeps Hermes's own title
    from the first words and makes no model call. Both settings are on when config.yaml does not name them (Hermes's
    config_defaults.py). While titles are paid, the question offers the free title (default yes); while they are free,
    it offers to keep them free (default yes), so a no is the undo. Only an answer that changes the setting writes it."""
    from hermes_cli.config import load_config, read_raw_config, save_config
    from hermes_cli.setup import prompt_yes_no

    again = "To change this, run hermes model again."
    aux = read_raw_config().get("auxiliary")
    title = aux.get("title_generation") if isinstance(aux, dict) else None
    if (aux is not None and not isinstance(aux, dict)) or (title is not None and not isinstance(title, dict)):
        _say("Your Hermes settings file has chat title settings that this step cannot read, so they were left as they are.")
        return
    title = title or {}
    if not _on(title.get("enabled", True)):
        return
    # A title route that the user set (another provider, model or address) is not this model: no question then.
    if str(title.get("provider") or "auto").strip().lower() not in ("auto", "main") or any(
            str(title.get(key) or "").strip() for key in ("model", "base_url")):
        return
    if _on(title.get("model_upgrade_enabled", True)):
        if not prompt_yes_no("Use a free chat title made from your first words, instead of a paid one?", default=True,
                             description="Otherwise Hermes pays the model at least once for a short title for each new chat."):
            _say(f"Chat titles stay paid: each new chat pays the model at least once for its title. {again}")
            return
        paid, said = False, f"Saved: Hermes now names each chat from your first words, with no payment. {again}"
    else:
        if prompt_yes_no("Keep the free chat titles made from your first words?", default=True,
                         description="If you answer no, Hermes pays the model at least once for a short title for each new chat."):
            _say(f"Chat titles stay free. {again}")
            return
        paid, said = True, f"Saved: Hermes now pays the model at least once for a short title for each new chat. {again}"
    config = load_config()
    config.setdefault("auxiliary", {}).setdefault("title_generation", {})["model_upgrade_enabled"] = paid
    save_config(config)
    _say(said)


def _model_setup(config: Any, current_model: str, args: Any) -> None:
    """The plugin's own ``hermes model`` step: the key, the model, then the two optional questions."""
    from agent.credential_pool import load_pool
    from hermes_cli.auth_model_picker import prompt_model_selection
    from hermes_cli.config import save_env_value_secure
    from hermes_cli.model_setup import note_setup_failure, persist_model_selection
    from hermes_cli.setup import prompt

    if _proxy_in_the_way():
        note_setup_failure("auth")
        _say(PROXY_WORDS)
        return
    entry = load_pool("shinjuku").select()
    key = _secret("SHINJUKU_API_KEY") or (getattr(entry, "runtime_api_key", "") if entry else "")
    typed, models = False, None
    for _ in range(KEY_TRIES):
        if not key:
            _say(f"To see the key of your wallet's private AI address, {START_STEP}.")
            key = prompt("SHINJUKU_API_KEY", password=True)
            if not key:
                note_setup_failure("auth")
                _say("No key was given, so nothing was changed.")
                return
            typed = True
        models = shinjuku.fetch_models(api_key=key)
        if models or not _key_refused:
            break
        _say("Your Shinjuku wallet did not accept this key.")
        key = ""
    if not key:
        note_setup_failure("auth")
        _say("Nothing was changed.")
        return
    if not models:
        note_setup_failure("no_models")
        if _address_down:
            _say(f"Your Shinjuku wallet gave no model list, so nothing was changed. To start its private AI address, {START_STEP}; "
                  "then run hermes model again.")
        else:
            _say("Your Shinjuku wallet gave no model list just now, so nothing was changed. Wait a minute, then run hermes "
                  "model again. If it fails again, type shinjuku in a terminal and press i: if it asks to start the private AI "
                  "address, answer y; if it asks to stop it, press Enter to keep it running.")
        return
    # Hermes shows each note after the model's id: the wallet's plain name of the model ("DeepSeek (V4.1 Flash)").
    notes = {m: row["name"] for m in models if (row := _row(m)) and row.get("name") and row["name"] != m}
    for m, price in PRICE_NOTES.items():
        if m in models:
            notes[m] = f"{notes.get(m) or m}, {price}"
    # The title is one row of Hermes's menu, cut at the window's edge, so it stays under 80 characters. Choosing saves
    # the model and Hermes then signs out the login of another active provider (persist_model_selection, Hermes 0.23.6).
    model = prompt_model_selection(models, current_model=current_model, notes=notes or None,
                                   title="Select default model (this signs out another provider's login):")
    if not model:
        _say("Nothing was changed.")
        return
    if typed:
        save_env_value_secure("SHINJUKU_API_KEY", key)
    # The wallet speaks chat completions only: a mode that another provider left here would break the chat.
    persist_model_selection(model, "shinjuku", base_url=DEFAULT_BASE_URL, api_mode="chat_completions")
    _say(f"Default model set to: {model} (via Shinjuku private AI)")
    _ask_about_outside_tools()
    _ask_about_title_payment()


shinjuku = ShinjukuProfile(
    name=NAMES[0],
    aliases=NAMES[1:],
    display_name="Shinjuku private AI",
    base_url=DEFAULT_BASE_URL,
    description="Private models, paid in USDC by your own Shinjuku wallet on this computer",
    signup_url="https://github.com/ShinjukuStaition/hermes-shinjuku-ai#get-your-key",
    # In an unsafe state Hermes gets a name that is never set, so it finds no key to send.
    env_vars=("SHINJUKU_API_KEY_NOT_USED" if _unsafe(_configured_url()) else "SHINJUKU_API_KEY",),
    default_headers=dict(HEADERS),
    auth_type="api_key",
    model_setup_flow=_model_setup,
    strict_client=True,  # an error of create_client ends the request: Hermes must not go on without its check
    # Helper requests (chat titles, summaries) send the limit that Hermes asks for; with none, the wallet uses the
    # model's own default (agent/auxiliary_client.py _forwards_max_tokens, Hermes 0.23.6).
    forwards_max_tokens=True,
)

register_provider(shinjuku)
