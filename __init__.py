"""Shinjuku private AI as a Hermes model provider.

Registers the provider ``shinjuku``. It sends chat requests to the private AI address of the user's own Shinjuku wallet on
this computer (http://127.0.0.1:11402). The README names the states it refuses and the ones it cannot stop. The wallet pays each
request in USDC. The wallet's model list stays in memory only. Nothing starts a program or writes a setting at load or at
install: only a click on the plugin's page in the Hermes app (setup_page.py) and the step in ``hermes model`` do. Both install
the wallet with an installer whose SHA-256 is fixed in installer.json, start it, ask before Hermes may use it, and save your
key, your model with its provider, address and chat mode, the chat title setting and the outside tools you turn off.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from pathlib import Path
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
WALLET_PAGE = "https://shinjukustaition.com/wallet"
INSTALLER_URL = re.compile(r"https://shinjukustaition\.com/wallet/[0-9a-f]{8}/install-[0-9]+\.[0-9]+\.[0-9]+\.(sh|ps1)")
MAX_INSTALLER_BYTES = 2 * 1024 * 1024
# The only environment names the wallet and its installer get: none of Hermes's keys. The installer alone also gets the proxy
# settings, because its download can need them (_installer_env).
CHILD_ENV = frozenset("""
    PATH HOME USER LOGNAME SHELL ZDOTDIR TMPDIR LANG LANGUAGE TZ TERM COLORTERM XDG_RUNTIME_DIR XDG_DATA_HOME XDG_CONFIG_HOME
    DBUS_SESSION_BUS_ADDRESS SHIELDED_WALLET_HOME
    PATHEXT SYSTEMROOT SYSTEMDRIVE WINDIR COMSPEC USERNAME USERPROFILE HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA PROGRAMDATA
    PROGRAMFILES TEMP TMP WT_SESSION PROCESSOR_ARCHITECTURE PROCESSOR_ARCHITEW6432
""".split())
# What the wallet's "infer allow" ends with. An older wallet does not know the command and ends with 2; it pays nothing.
ALLOWED, OLD_WALLET, USER_SAID_NO, ALLOWED_NO_MONEY, NO_TERMINAL = 0, 2, 10, 11, 12
AGAIN = "To try again, run hermes model and choose Shinjuku private AI."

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


# Paid once per request of a message. The wallet answers a request again for free, for 10 minutes, by its
# Idempotency-Key, or, with no key, by a key it makes from the body (wallet inference/serve.mjs). These are two payment
# identities: a request that loses its explicit key does not find the first payment and can pay again. The rule
# (2026-12-06, after a live run and a review):
# - The chat. Hermes 0.23.6 passes the chat's session_id to build_api_kwargs_extras (agent/transports/chat_completions.py
#   _build_kwargs_from_profile, from chat_completion_helpers.py: session_id=agent.session_id). A new chat (/new) and a
#   sub-agent have their own. The plugin puts an HMAC of it, under a secret of this process, into the header CHAT_HEADER;
#   the transport removes it, so it never leaves this computer. Helper requests (chat titles,
#   agent/auxiliary_client.py) pass no session_id: they get no chat id and no key (the wallet's own body key).
# - The turn. Hermes marks the first payload of each user message (agent/turn_context.py:1314 sets the flag;
#   agent/turn_api_request.py:45-60 hands it to request_headers() once). A /retry is a new message too
#   (hermes_cli/cli_loops_mixin.py _cmd_retry, gateway_chat_commands.py _retry). A marked request starts a new random
#   turn key for its chat.
# - The key of every request of a chat is an HMAC of the chat's turn key and the request's body digest: the same request
#   of the same turn has the same key (Hermes's own tries: the retry loop, a client rebuild, the recovery waits, the
#   empty-answer and tool-JSON resends), a request with another body (a tool follow-up, a continuation) has its own,
#   and the same body in a later turn has a new one.
# - Marked copies. Hermes copies the first request's settings, the mark included, for the stream reconnects inside one
#   call (a timeout, a connection or read error also after the 2xx headers, an empty stream, a refused stream_options, a
#   drop in a tool call: agent/chat_completion_helpers.py _retry_after_drop) and for the non-streaming probe after a
#   stream 5xx (probe_kwargs). A marked request of a chat whose same body's answer did not come whole keeps that key and
#   that turn. Whole means a 2xx answer read to its end event (a "data: [DONE]" line), or a non-streamed body that
#   parses as JSON, or the wallet's 409 "answer not kept"; another error status, an exception while reading and the
#   caller's own close (Ctrl+C) are not whole. So the same message again in the same chat after a stopped or failed
#   answer is the same request: it shows the paid answer, or is paid then if it was not paid yet, or gets the wallet's
#   "answer not kept" words, after which the next send is a new request.
# - An unmarked request of a chat with no live turn key (its 10 minutes passed in a long tool run, or it was evicted)
#   starts a new turn key at that moment, so its own retries are still one payment.
# - Entries live WALLET_KEEPS_S from their last use (a send, or the end of its answer); when full, the least recently
#   used goes first. A restart of Hermes starts new keys.
# Keys come from the system's random source and HMACs; no content is on the wire. All of it is in memory only.
KEY_HEADER = "Idempotency-Key"
NEW_TURN_HEADER = "X-Shinjuku-New-Turn"  # the mark (request_headers); removed before the request leaves
CHAT_HEADER = "X-Shinjuku-Chat"  # the chat id (build_api_kwargs_extras); removed before the request leaves
CHAT_PATH = "/chat/completions"
WALLET_KEEPS_S = 600.0  # the wallet answers a key again for free for 10 minutes
KEYS_KEEP = 4096  # requests remembered at most
CHATS_KEEP = 1024  # chats remembered at most
_SECRET = secrets.token_bytes(32)  # this process's secret for the chat id and the keys
_turns: OrderedDict[str, list] = OrderedDict()  # chat id -> [turn key (bytes), last use]
_sent: OrderedDict[tuple, list] = OrderedDict()  # (chat id, digest) -> [key, turn key, whole, last use]


def _chat_id(session_id: Any) -> str | None:
    """The chat id of a Hermes session: an HMAC under this process's secret, so the session id itself is not kept."""
    if not session_id:
        return None
    return hmac.new(_SECRET, str(session_id).encode(), hashlib.sha256).hexdigest()[:32]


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


def _forget_old(now: float) -> None:
    """Drops entries not used for WALLET_KEEPS_S; called with _lock held. Both maps are kept in order of last use."""
    while _turns and now - next(iter(_turns.values()))[1] > WALLET_KEEPS_S:
        _turns.popitem(last=False)
    while _sent and now - next(iter(_sent.values()))[3] > WALLET_KEEPS_S:
        _sent.popitem(last=False)


def _request_key(chat: str | None, digest: str | None, marked: bool) -> str | None:
    """The key of a chat request (the rule above), or None for a request with no chat id and no mark."""
    now = time.monotonic()
    with _lock:
        _forget_old(now)
        if chat is None or digest is None:
            # No chat id: a helper request goes keyless. A marked request without one (not seen in Hermes 0.23.6)
            # still gets a key of its own.
            return secrets.token_hex(16) if marked else None
        kept = _sent.get((chat, digest))
        if marked and kept is not None and not kept[2]:
            turn = kept[1]  # a copy of a request whose answer did not come whole: its key and its turn
        elif marked or chat not in _turns:
            turn = secrets.token_bytes(32)  # a new message, or a chat whose turn key is gone
        else:
            turn = _turns[chat][0]
        _turns.pop(chat, None)
        _turns[chat] = [turn, now]
        while len(_turns) > CHATS_KEEP:
            _turns.popitem(last=False)
        key = hmac.new(turn, digest.encode(), hashlib.sha256).hexdigest()[:32]  # matches ^[A-Za-z0-9_-]{1,64}$
        whole = bool(kept is not None and kept[0] == key and kept[2])
        _sent.pop((chat, digest), None)
        _sent[(chat, digest)] = [key, turn, whole, now]
        while len(_sent) > KEYS_KEEP:
            _sent.popitem(last=False)
        return key


def _answer_ended(chat: str, digest: str, key: str, whole: bool) -> None:
    """Notes that the answer of the request sent with *key* ended, whole or not. Its WALLET_KEEPS_S start again here
    too, so a long answer does not outlive its own entry."""
    now = time.monotonic()
    with _lock:
        kept = _sent.get((chat, digest))
        if kept is None or kept[0] != key:
            return
        kept[2] = kept[2] or whole
        kept[3] = now
        _sent.move_to_end((chat, digest))
        if chat in _turns and _turns[chat][0] == kept[1]:
            _turns[chat][1] = now
            _turns.move_to_end(chat)


SSE_END = b"\ndata: [DONE]"  # the end event: "data: [DONE]" at the start of a line
JSON_MAX = 8 * 1024 * 1024  # a non-streamed answer longer than this is not checked, so it counts as not whole
# The wallet's 409 for a key whose paid answer it no longer holds (p03_resource_payment_answer_not_kept; its body has
# code null, so its words tell it: wallet pay/memoryOnly.mjs answerNotKeptWords, and the chat-app form in
# inference/serve.mjs, which the chat address sends as a 200 chat answer instead).
NOT_KEPT_WORDS = ("the answer cannot be shown again", "no longer holds its answer")


class _WholeWatch(httpx.SyncByteStream):
    """Passes a 2xx answer through unchanged and notes how it ended: whole when a streamed answer reached its end event
    (SSE_END; the same characters inside the model's text sit inside a JSON string, after "data: {", never at the start
    of a line), or when a non-streamed body parses as JSON. An exception while reading and the caller's own close
    (Ctrl+C) leave it not whole."""

    def __init__(self, stream: Any, chat: str, digest: str, key: str, sse: bool) -> None:
        self._stream, self._chat, self._digest, self._key, self._sse = stream, chat, digest, key, sse
        self._tail = b"\n"  # the very start counts as the start of a line
        self._body: bytearray | None = None if sse else bytearray()
        self._tail_kept: bytearray | None = bytearray() if sse else None  # the end of a streamed answer (_remember_cost)
        self._ended = False

    def _end(self, whole: bool) -> None:
        if not self._ended:
            self._ended = True
            _answer_ended(self._chat, self._digest, self._key, whole)

    def __iter__(self):
        whole = False
        try:
            for chunk in self._stream:
                if self._sse:
                    seen = self._tail + chunk
                    whole = whole or SSE_END in seen.replace(b"\r\n", b"\n")
                    self._tail = seen[-(len(SSE_END) + 1):]
                    if self._tail_kept is not None:
                        self._tail_kept += chunk
                        del self._tail_kept[:-COST_TAIL_MAX]
                        if whole:
                            # The cost too is read at the end event, before its chunk goes out (the OpenAI client stops
                            # reading there; see the key rule's line below). Read once.
                            kept, self._tail_kept = self._tail_kept, None
                            _remember_cost(bytes(kept), True)
                    if whole:
                        # The end event: the key rule hears it here, before its chunk goes out. The OpenAI client that
                        # Hermes pins (openai 2.54.0) stops reading at "data: [DONE]" and closes the response, so the
                        # code after this loop never runs for a streamed answer; without this line every streamed answer
                        # was noted not whole, and a /retry within 10 minutes got the stored answer again (live case,
                        # 2026-12-07). _end runs once.
                        self._end(True)
                elif self._body is not None:
                    self._body += chunk
                    if len(self._body) > JSON_MAX:
                        self._body = None
                yield chunk
        except BaseException:
            self._end(False)
            raise
        if not self._sse and self._body is not None:
            try:
                json.loads(bytes(self._body))
                whole = True
            except ValueError:
                whole = False
        self._end(whole)
        kept = self._tail_kept if self._sse else self._body
        self._tail_kept = None
        if whole and kept is not None:
            _remember_cost(bytes(kept), self._sse)

    def close(self) -> None:
        self._end(False)  # nothing if the answer already ended
        self._stream.close()


# What each answer of the wallet paid, for Hermes's own cost lines (ShinjukuProfile.get_usage_cost: /usage "Last turn:
# Cost", /insights, the Desktop session total) and the /usage block (ShinjukuProfile.fetch_account_usage). Only what the
# wallet's own answers say: each whole answer's `shinjuku` block (paid_atomic, replayed, ai_credit) and its `usage`.
# No request is made for it, no field is sent, and nothing leaves this process: Hermes keeps the cost in its own state.db
# on this computer (Hermes v0.23.6: no analytics library; its monitoring emits no usage, agent/monitoring/events.py:1-6;
# its OpenTelemetry export has no default destination, agent/monitoring/otlp_exporter.py:1-8; its local API server
# listens on 127.0.0.1 and only when the user turns it on, gateway/platforms/api_server.py:170, 181). A /usage reply goes
# through a messaging platform when the user runs Hermes through one, as every reply does.
# What is read: a non-streamed answer is the body _WholeWatch already keeps (at most JSON_MAX); a streamed answer keeps
# its last COST_TAIL_MAX bytes while it streams (the `shinjuku` block and the usage come on its last events). Both are
# read once when the answer ended whole, then dropped; only the amount and the two token counts stay, at most COST_KEEP
# of them for COST_TTL_S. An answer without the block costs that one read and keeps nothing.
#
# The tie of an amount to its answer (get_usage_cost has no request id): Hermes reads an answer on a worker thread and
# prices it on the agent's thread (agent/chat_completion_helpers.py:1250-1263, agent/turn_usage.py:305), so a thread does
# not tie them. Each amount is kept under its answer's prompt and completion token counts; Hermes's usage of that answer
# (agent/usage_pricing.py normalize_usage: raw_usage is the answer's own usage) names the same two counts. Two answers
# with the same two counts and different amounts (subagents side by side) give no cost for either: no cost is shown
# rather than a wrong one. A replayed answer (nothing new paid), an answer that the wallet did not pay in USDC (its
# paid_atomic is a USDC price, not what was paid) and a refusal give no cost. A usage Hermes builds itself (the cache warmer, /insights: no
# raw_usage, or a sum of several calls) never takes an amount.
COST_TAIL_MAX = 64 * 1024  # bytes of a streamed answer's end kept while it streams
COST_KEEP = 64  # amounts kept at most (an amount Hermes never asks for leaves after COST_TTL_S)
COST_TTL_S = 600.0
_cost_lock = threading.Lock()
_costs: OrderedDict = OrderedDict()  # (prompt tokens, completion tokens) -> [(amount atomic USDC or None, monotonic time)]
_paid = {"atomic": 0, "answers": 0, "credit_atomic": None, "check_owed": False}


def _usdc_words(atomic: int) -> str:
    """'0.000294 USDC': an exact atomic USDC amount (6 decimals) with no trailing zeros (not _usdc, which rounds up)."""
    whole, part = divmod(int(atomic), 1_000_000)
    return f"{whole}.{part:06d}".rstrip("0").rstrip(".") + " USDC"


def _atomic(value: Any) -> int | None:
    """A whole atomic amount written as digits, else None."""
    return int(value) if isinstance(value, str) and value.isdigit() and len(value) <= 30 else None


def _remember_cost(raw: bytes, sse: bool) -> None:
    """One whole answer of the wallet: its cost under its token counts (_costs) and the totals of the /usage block
    (_paid). Raises nothing."""
    try:
        block, usage = None, None
        if sse:
            for line in raw.split(b"\n"):
                line = line.rstrip(b"\r")
                if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                    continue
                try:
                    event = json.loads(line[5:].strip())
                except ValueError:
                    continue  # the first line of a cut tail
                if isinstance(event, dict) and isinstance(event.get("shinjuku"), dict):
                    block = event["shinjuku"]
                if isinstance(event, dict) and isinstance(event.get("usage"), dict):
                    usage = event["usage"]
        else:
            answer = json.loads(raw)
            if isinstance(answer, dict):
                block, usage = answer.get("shinjuku"), answer.get("usage")
        if not isinstance(block, dict) or block.get("refused") is True:
            return
        paid = _atomic(block.get("paid_atomic"))
        new = paid is not None and block.get("replayed") is not True
        amount = paid if new else None
        credit = block.get("ai_credit") if isinstance(block.get("ai_credit"), dict) else None
        now = time.monotonic()
        with _cost_lock:
            if amount is not None:
                _paid["atomic"] += paid
                _paid["answers"] += 1
            if credit is not None and _atomic(credit.get("balance_atomic")) is not None:
                _paid["credit_atomic"] = _atomic(credit.get("balance_atomic"))
                _paid["check_owed"] = credit.get("check_owed") is True
            prompt = usage.get("prompt_tokens") if isinstance(usage, dict) else None
            completion = usage.get("completion_tokens") if isinstance(usage, dict) else None
            if not (isinstance(prompt, int) and isinstance(completion, int)) or isinstance(prompt, bool) or isinstance(completion, bool):
                return
            _costs.setdefault((prompt, completion), []).append((amount, now))
            _costs.move_to_end((prompt, completion))
            _cost_trim(now)
    except Exception:  # noqa: BLE001 - not a chat answer of the wallet: no cost kept
        return


def _cost_trim(now: float) -> None:
    """Drops amounts older than COST_TTL_S, then the oldest keys past COST_KEEP amounts (the caller holds _cost_lock)."""
    for key in list(_costs):
        kept = [entry for entry in _costs[key] if now - entry[1] <= COST_TTL_S]
        if kept:
            _costs[key] = kept
        else:
            del _costs[key]
    while sum(len(entries) for entries in _costs.values()) > COST_KEEP:
        _costs.popitem(last=False)


def _paid_cost(usage: Any) -> Any | None:
    """Hermes's CostResult (status "actual") for the answer whose usage this is, or None: no amount kept under its two
    token counts, two different amounts under them, an answer with no new payment, or a usage that is not one
    answer's own."""
    raw = getattr(usage, "raw_usage", None)
    if not isinstance(raw, dict) or getattr(usage, "request_count", 1) != 1:
        return None
    prompt, completion = raw.get("prompt_tokens"), raw.get("completion_tokens")
    if not (isinstance(prompt, int) and isinstance(completion, int)) or isinstance(prompt, bool) or isinstance(completion, bool):
        return None
    key = (prompt, completion)
    with _cost_lock:
        _cost_trim(time.monotonic())
        entries = _costs.get(key)
        if not entries:
            return None
        amounts = {amount for amount, _ in entries}
        if len(amounts) != 1:
            del _costs[key]  # answers side by side with the same counts: none of them gets a cost
            return None
        entries.pop(0)
        if not entries:
            del _costs[key]
    amount = next(iter(amounts))
    if amount is None:
        return None
    from decimal import Decimal
    from agent.usage_pricing import CostResult
    usd = Decimal(amount) / Decimal(1_000_000)
    # The label: the exact amount in the wallet's unit (Hermes's own labels start with "~", a rounded estimate).
    return CostResult(amount_usd=usd, status="actual", source="provider_cost_api", label=_usdc_words(amount),
                      notes=(f"paid {_usdc_words(amount)} by the Shinjuku wallet",))


def _usage_snapshot() -> Any:
    """The /usage block: what this Hermes program paid since it started (its answers through the wallet), the AI credit
    left after its last answer, and where each answer's cost is. Memory only: Hermes also calls the hook in the
    background (agent/account_usage_cache.py:188, 226)."""
    from datetime import datetime, timezone
    from agent.account_usage import AccountUsageSnapshot
    with _cost_lock:
        paid = dict(_paid)
    lines = []
    if paid["answers"]:
        count = paid["answers"]
        lines.append(f"Paid since Hermes started: {_usdc_words(paid['atomic'])} for {count} answer{'s' if count != 1 else ''}")
    if paid["credit_atomic"] is not None:
        owed = " (not checked yet)" if paid["check_owed"] else ""
        lines.append(f"AI credit left after your last answer: {_usdc_words(paid['credit_atomic'])}{owed}")
    lines.append("Each answer's cost: type `shinjuku payments` in a terminal")
    return AccountUsageSnapshot(provider="Shinjuku private AI", source="shinjuku-wallet-answers",
                                fetched_at=datetime.now(timezone.utc), title="Your private AI payments", details=tuple(lines))


class _TurnKeyTransport(httpx.HTTPTransport):
    """httpx's own transport, with the rule above for chat requests to the wallet's address. It must be that transport, not
    a wrapper around one: on a stop Hermes cuts the request's connection, which it finds in the transport's own pool
    (agent/agent_runtime_helpers.py _iter_pool_sockets). With a wrapper it found none, read the stopped answer to its end
    out of sight, and the answer counted as whole: the next /retry paid again for an answer that nobody saw."""

    def handle_request(self, request: Any) -> Any:
        marked = request.headers.pop(NEW_TURN_HEADER, None) is not None
        chat = request.headers.pop(CHAT_HEADER, None) or None
        url = request.url.copy_with(query=None)
        path = url.raw_path.decode("ascii", "replace")
        if not (request.method == "POST" and path.endswith(CHAT_PATH)
                and _wallet_url(str(url)[: -len(CHAT_PATH)]) is not None):
            return super().handle_request(request)
        # Only this plugin sets the key: an outside key would decide the wallet's answer by itself. The answer comes
        # uncompressed, so _WholeWatch reads what Hermes reads.
        request.headers.pop(KEY_HEADER, None)
        request.headers["Accept-Encoding"] = "identity"
        digest = _request_digest(request)
        key = _request_key(chat, digest, marked)
        if key is not None:
            request.headers[KEY_HEADER] = key
        watch = key is not None and chat is not None and digest is not None
        try:
            response = super().handle_request(request)
        except BaseException:
            if watch:
                _answer_ended(chat, digest, key, False)
            raise
        if not watch:
            return response
        if 200 <= response.status_code < 300:
            sse = "text/event-stream" in str(response.headers.get("content-type") or "").lower()
            response.stream = _WholeWatch(response.stream, chat, digest, key, sse)
            return response
        # An error answer is short: read it here, so a 409 can be told by its words; Hermes reads the same bytes.
        try:
            data = b"".join(response.stream)
        except BaseException:
            _answer_ended(chat, digest, key, False)
            raise
        finally:
            response.stream.close()
        not_kept = response.status_code == 409 and any(w in data.decode("utf-8", "replace") for w in NOT_KEPT_WORDS)
        # The wallet's "answer not kept" is its last word on this key and asks for the message again: that send is a new
        # request with a new key. Another error leaves the entry open for Hermes's own tries.
        _answer_ended(chat, digest, key, not_kept)
        response.stream = httpx.ByteStream(data)
        return response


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
                "price": _price_atomic(row.get("pricing")),
                "zdr": row["zdr"].strip().lower() if isinstance(row.get("zdr"), str) else "",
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
    # DeepSeek first: the first model is the one the setup suggests, and the setup names the cost of DeepSeek. The rest keeps the
    # wallet's order.
    return sorted(rows, key=lambda model: not model.startswith("deepseek-"))


def _key_is_refused() -> bool:
    """True when the wallet answered the last read of its list with "this key may not use it"."""
    with _lock:
        return _key_refused


def _address_is_down() -> bool:
    """True when nothing listened at the wallet's address at the last read of its list. A slow answer is not "down"."""
    with _lock:
        return _address_down


def _price_atomic(pricing: Any) -> int | None:
    """The wallet's quote for a short question, in USDC millionths (the address's pricing.quoted_price_atomic)."""
    value = pricing.get("quoted_price_atomic") if isinstance(pricing, dict) else None
    return int(value) if isinstance(value, str) and value.isdigit() and len(value) <= 18 else None


def _usdc(atomic: int) -> str:
    """USDC millionths rounded UP to two significant digits ("0.001649" -> "0.0017"), so it is never below the
    wallet's number."""
    if atomic <= 0:
        return "0"
    step = 10 ** max(len(str(atomic)) - 2, 0)
    rounded = -(-atomic // step) * step
    whole, part = divmod(rounded, 1_000_000)
    return f"{whole}.{part:06d}".rstrip("0").rstrip(".")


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
        # The chat id for the key rule (CHAT_HEADER); the transport removes it before the request leaves. Hermes adds its
        # own per-request headers to these (agent/turn_api_request.py _set_extra_header), and its marked copies keep them.
        chat = _chat_id(context.get("session_id"))
        if "session_id" in context:
            _here.chat = chat
        if chat is not None and _wallet_url(context.get("base_url")) is not None:
            extras["extra_headers"] = {CHAT_HEADER: chat}
        return {}, extras

    def request_headers(self, *, base_url: str, model: str = "", user_initiated: bool = False) -> dict[str, str]:
        # The mark of a user's message (the key rule above); Hermes keeps one answer per argument set (providers/base.py
        # request_headers), so the mark is fixed and the transport turns it into the request's key. Only for the
        # wallet's own address.
        return {NEW_TURN_HEADER: "1"} if user_initiated and _wallet_url(base_url) is not None else {}

    def get_usage_cost(self, model: str, usage: Any) -> Any | None:
        """What this answer paid (status "actual"), from the wallet's own answer (_paid_cost), or None: Hermes then shows
        no cost for it, never an estimate."""
        return _paid_cost(usage)

    def fetch_account_usage(self, *, base_url: str | None = None, api_key: str | None = None) -> Any | None:
        """The `/usage` block (_usage_snapshot): memory only, no request."""
        return _usage_snapshot()

    def missing_credentials_hint(self) -> str | None:
        return "Type hermes model in a terminal and choose Shinjuku private AI: it connects Hermes to your Shinjuku wallet. No key to type."

    def request_rejection_hint(self, *, status_code: int | None, base_url: str) -> tuple[str, ...]:
        # Hermes asks every provider about every endpoint: answer only for the wallet's own address, and only when
        # nothing answered there. The wallet's own refusals carry their own words.
        if status_code is not None or _wallet_url(base_url) != DEFAULT_BASE_URL:
            return ()
        # Hermes prints these lines on every failed try (agent/turn_overflow.py, force=True) and tries again by
        # itself for minutes: a live run on 2026-12-05 printed one long line 23 times, cut inside words by the
        # window. So the words come at the first failure and then at most once in DOWN_HINT_EVERY_S, each line
        # short enough for an 80-column window. Every Hermes window is in one process (Hermes 1.0.2), so this is kept
        # per chat, not per process: one clock for all gave the words to the first window only (2026-12-12). Hermes
        # passes no chat here; it is the one whose request this thread made last. With none, the thread stands for it.
        now, chat = time.monotonic(), getattr(_here, "chat", None) or threading.get_ident()
        with _lock:
            while _down_hints and now - next(iter(_down_hints.values())) >= DOWN_HINT_EVERY_S:
                _down_hints.popitem(last=False)
            if chat in _down_hints:
                return ()
            _down_hints[chat] = now
        return DOWN_HINT


ADDRESS_TRIES = 10
# What Hermes shows while nothing answers at the wallet's address, one short line each (see request_rejection_hint).
# The plugin sees only that nothing answers: it cannot tell a stop by the user (shinjuku infer stop) from an address
# that did not start, so the words name both. Hermes's own tries stay: a made-up refusal would stop them, but Hermes
# reads a 404 or a 402 as a reason to move to another model or provider (agent/error_classifier.py, Hermes 1.0.0),
# which is outside this private path.
DOWN_HINT = ("Your wallet's private AI address is not running:",
             "it was stopped, or it has not started yet.",
             "To start it, type shinjuku in a terminal and press i;",
             "if it asks to start the private AI address, answer y.",
             "Until then Hermes tries again by itself; Ctrl+C stops these tries.",
             "To see what was paid, type shinjuku payments in a terminal.")
DOWN_HINT_EVERY_S = 120.0
_here = threading.local()  # .chat: the chat id of this thread's last chat request (build_api_kwargs_extras)
_down_hints: OrderedDict[Any, float] = OrderedDict()  # chat -> when it got DOWN_HINT; none older than DOWN_HINT_EVERY_S stays
# Hermes tool groups that send words, links or files to other companies.
OUTSIDE_TOOLSETS = ("web", "browser", "x_search", "vision", "video", "image_gen", "video_gen", "tts", "connections")
# What the user reads for each group (Hermes's own labels in hermes_cli/tools_config.py and main_provider_setup.py;
# "video analysis" and "connected apps" are this plugin's words).
# Each menu row shows the wallet's own price for a short question paid on its own (the address's pricing) and its ZDR
# state, and the title above the list says what that price is. PRICE_AFTER, printed after the pick, says what a Hermes question
# costs: Hermes's menu has no line under the list (Hermes 0.23.6).
# DEEPSEEK_IN_HERMES: our own payments of 5 to 16 December 2026 for one short question in a new chat, 0.002504 to 0.007317 USDC.
DEEPSEEK_IN_HERMES = "Our short first questions to DeepSeek (V4.1 Flash) in Hermes cost 0.003 to 0.007 USDC each in December 2026."
PRICE_AFTER = ("The prices in the list are your wallet's prices for a short question outside Hermes. Hermes sends its tools and "
               f"instructions with each question, so an answer in Hermes usually costs more. {DEEPSEEK_IN_HERMES} Your wallet checks "
               "the price before each question. Paid from your AI credit (beta), an answer costs only what it used. shinjuku "
               "payments shows what each answer cost.")
# Lyber's ZDR (zero data retention) state in the wallet's own words (models.mjs zdrWords). The wallet says nothing for
# "unknown"; the menu says "ZDR unknown", so the user sees it before the pick.
ZDR_WORDS = {"zdr": "ZDR per Lyber", "coming_soon": "ZDR coming soon", "not_zdr": "no ZDR stated"}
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

def _tools_still_on() -> list[str] | None:
    """The outside tools that Hermes's settings do not turn off now; None when that setting is not a list."""
    from hermes_cli.config import read_raw_config

    agent = read_raw_config().get("agent")
    off = agent.get("disabled_toolsets") if isinstance(agent, dict) else None
    if (agent is not None and not isinstance(agent, dict)) or (off is not None and not isinstance(off, list)):
        return None
    return [name for name in OUTSIDE_TOOLSETS if name not in (off or [])]


def _turn_off_outside_tools(names: list[str]) -> list[str]:
    """Adds *names* to the tools that are off and returns the ones it added. It reads the list here, at the write: the person
    can have changed it in another window while a question was open, and this must never turn a tool on again."""
    from hermes_cli.config import load_config, save_config

    new = [name for name in _tools_still_on() or [] if name in names]
    if new:
        config = load_config()
        agent = config.setdefault("agent", {})
        agent["disabled_toolsets"] = [*(agent.get("disabled_toolsets") or []), *new]
        save_config(config)
    return new


def _titles_are_paid() -> bool | None:
    """True when Hermes asks this model for chat titles, False when its titles are free. None when there is nothing to choose:
    no titles, a title route that the person set to another model, or settings that this plugin cannot read."""
    from hermes_cli.config import read_raw_config

    aux = read_raw_config().get("auxiliary")
    title = aux.get("title_generation") if isinstance(aux, dict) else None
    if (aux is not None and not isinstance(aux, dict)) or (title is not None and not isinstance(title, dict)):
        return None
    title = title or {}
    if not _on(title.get("enabled", True)) or str(title.get("provider") or "auto").strip().lower() not in ("auto", "main") \
            or any(str(title.get(key) or "").strip() for key in ("model", "base_url")):
        return None
    return _on(title.get("model_upgrade_enabled", True))


def _set_paid_titles(paid: bool, before: bool | None) -> bool:
    """Writes the person's choice. *before* is the setting that the question showed: when it changed while the question was
    open, the newer setting stays. True when the setting is now *paid*."""
    from hermes_cli.config import load_config, save_config

    now = _titles_are_paid()
    if now is None or now != before or now == paid:
        return now == paid
    config = load_config()
    config.setdefault("auxiliary", {}).setdefault("title_generation", {})["model_upgrade_enabled"] = paid
    save_config(config)
    return True


def _ask_about_outside_tools() -> None:
    """One question, default no. Only a yes writes config.yaml, once, and says what it wrote."""
    from hermes_cli.setup import prompt_yes_no

    new = _tools_still_on()
    if new is None:
        _say("agent.disabled_toolsets in config.yaml is not a list, so it was left as it is.")
        return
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
    new = _turn_off_outside_tools(new)
    _say(f"Written to config.yaml, agent.disabled_toolsets: {', '.join(new)}. To undo it, take these names out there." if new
         else "Nothing was written: these tools are off already, or their setting changed while this question was open.")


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
    from hermes_cli.setup import prompt_yes_no

    again = "To change this, run hermes model again."
    before = _titles_are_paid()
    if before is None:
        return
    if before:
        paid = not prompt_yes_no("Use a free chat title made from your first words, instead of a paid one?", default=True,
                                 description="Otherwise Hermes pays the model at least once for a short title for each new chat.")
        said = (f"Chat titles stay paid: each new chat pays the model at least once for its title. {again}" if paid
                else f"Saved: Hermes now names each chat from your first words, with no payment. {again}")
    else:
        paid = not prompt_yes_no("Keep the free chat titles made from your first words?", default=True,
                                 description="If you answer no, Hermes pays the model at least once for a short title for each new chat.")
        said = (f"Saved: Hermes now pays the model at least once for a short title for each new chat. {again}" if paid
                else f"Chat titles stay free. {again}")
    # _set_paid_titles reads the setting again, also when the answer changes nothing, so these words are true at the end.
    _say(said if _set_paid_titles(paid, before) else f"The chat title setting changed while this question was open, so it was left as it is. {again}")


def _child_env(**more: str) -> dict[str, str]:
    kept = {name: value for name, value in os.environ.items() if name.upper() in CHILD_ENV or name.upper().startswith("LC_")}
    return {**kept, **more}


def _installer_env() -> dict[str, str]:
    proxies = {name: value for name, value in os.environ.items() if value and name.lower() in (*PROXY_NAMES, "no_proxy")}
    return _child_env(SHINJUKU_NO_SETUP="1", **proxies)


def _find_wallet(just_installed: bool = False) -> str | None:
    """The full path of the wallet's command: on the PATH, else where the wallet's installer puts it (a Hermes that was open
    during the install does not have the new PATH). After an install that place comes first, because an older wallet can be on
    the PATH. Never from the current folder."""
    windows = sys.platform == "win32"
    name = "shinjuku.cmd" if windows else "shinjuku"
    folders = [Path(part) for part in os.environ.get("PATH", "").split(os.pathsep) if part]
    local = os.environ.get("LOCALAPPDATA", "") if windows else ""
    own = Path(local) / "Shinjuku" / "bin" if windows else Path.home() / ".local" / "bin"
    folders.insert(0 if just_installed else len(folders), own)
    for folder in folders:
        command = folder / name
        try:
            if folder.is_absolute() and command.is_file() and (windows or os.access(command, os.X_OK)):
                return str(command)
        except OSError:
            continue
    return None


def _installer() -> tuple[str, str, str] | None:
    """(version, address, SHA-256) of the installer for this system from installer.json; None when there is none."""
    if sys.platform == "darwin":
        return None
    kind = "ps1" if sys.platform == "win32" else "sh"
    try:
        listed = json.loads((Path(__file__).parent / "installer.json").read_text(encoding="utf-8"))
        version, url, digest = str(listed["version"]), str(listed[kind]["url"]), str(listed[kind]["sha256"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not INSTALLER_URL.fullmatch(url) or not url.endswith(f"/install-{version}.{kind}") or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return None
    return version, url, digest


def _install_wallet(update: bool) -> bool:
    """Installs or updates the wallet after a yes. True when the installer ended well."""
    from hermes_cli.setup import prompt_yes_no

    found = _installer()
    if sys.platform == "darwin":
        _say(f"The Shinjuku wallet does not run on macOS yet. Nothing was changed. Its page: {WALLET_PAGE}")
        return False
    if found is None:
        _say(f"This needs {'a newer' if update else 'the'} Shinjuku wallet on this computer. Install it from {WALLET_PAGE}, then run "
             "hermes model again. Nothing was changed.")
        return False
    version, url, digest = found
    place = "%LOCALAPPDATA%\\Shinjuku" if sys.platform == "win32" else "~/.local/share/shinjuku, with the command in ~/.local/bin"
    words = (f"{'Your Shinjuku wallet is too old for this.' if update else 'This needs the Shinjuku wallet on this computer.'} "
             "The wallet holds your USDC and pays for each answer. It is a separate program by Shinjuku, and its code is not public.\n"
             "With your yes, Hermes:\n"
             f"  - downloads the wallet's installer, version {version}, from shinjukustaition.com, checks its SHA-256 and runs it;\n"
             f"  - the installer puts the wallet and its own Node.js in {place};\n"
             "  - then the wallet asks you its own questions in this window, and it asks before Hermes may use it.\n"
             "To remove it later, type shinjuku uninstall. Removing this plugin does not remove the wallet or your money.")
    _say(words)
    if not prompt_yes_no("Update the Shinjuku wallet now?" if update else "Install the Shinjuku wallet now?", False, _wrapped(words)):
        _say(f"Nothing was changed. {AGAIN}")
        return False
    body, problem = _fetch_installer(url, digest)
    if body is None:
        _say(f"{problem} Nothing was changed. {AGAIN}")
        return False
    with tempfile.TemporaryDirectory(prefix="shinjuku-install-") as folder:
        code = _run(_installer_command(folder, url, body), _installer_env())
    if code != 0:
        _say(f"The wallet's installer did not finish (its text is above). {AGAIN}")
    return code == 0


def _fetch_installer(url: str, digest: str) -> tuple[bytes | None, str]:
    """The installer's bytes when its SHA-256 is the one in installer.json, else None and why."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "hermes-shinjuku-ai"}), timeout=60) as response:
            body = response.read(MAX_INSTALLER_BYTES + 1)
    except (OSError, ValueError) as exc:
        logger.debug("shinjuku-ai: the installer was not downloaded: %s", type(exc).__name__)
        return None, "The wallet's installer did not download. Check your internet connection."
    if len(body) > MAX_INSTALLER_BYTES or not hmac.compare_digest(hashlib.sha256(body).hexdigest(), digest):
        return None, (f"The wallet's installer is not the one this plugin knows (its SHA-256 differs), so it was not run. "
                      f"You can install the wallet from {WALLET_PAGE}.")
    return body, ""


def _installer_command(folder: str, url: str, body: bytes) -> list[str]:
    script = Path(folder) / url.rsplit("/", 1)[1]
    script.write_bytes(body)
    if sys.platform != "win32":
        return ["/bin/sh", str(script)]
    shell = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return [str(shell), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]


def _run(command: list[str], env: dict[str, str] | None = None) -> int | None:
    """Runs a program in the user's own terminal, so that it can ask the user. Its exit code; None when it did not run."""
    try:
        return subprocess.run(command, env=env or _child_env(), check=False).returncode
    except (OSError, KeyboardInterrupt) as exc:
        logger.debug("shinjuku-ai: the program did not run: %s", type(exc).__name__)
        return None


def _app_name() -> str:
    """The name under which the wallet keeps its yes: one for each Hermes profile, because each profile has its own key."""
    from hermes_constants import get_default_hermes_root, get_hermes_home

    home = get_hermes_home().resolve()
    if home == get_default_hermes_root().resolve():
        return "hermes"
    return f"hermes-{home.name}" if home.parent.name == "profiles" else "hermes-custom"


def _allowed_by_wallet(key: str) -> int | None:
    """Asks the wallet to let this Hermes use its private AI; installs the wallet first when the user says yes.

    The wallet gets only the SHA-256 of the key and asks the user itself. ALLOWED or ALLOWED_NO_MONEY after a yes, else None."""
    if os.environ.get("HERMES_NONINTERACTIVE") or not (sys.stdin.isatty() and sys.stdout.isatty()):
        _say("This step asks you questions, so it needs a terminal. Nothing was changed. Type hermes model in a terminal.")
        return None
    digest = hashlib.sha256(key.encode("ascii", "replace")).hexdigest()
    installed = False
    while True:
        wallet = _find_wallet(installed)
        code = _run([wallet, "infer", "allow", "--app", _app_name(), "--key-sha256", digest]) if wallet else None
        if wallet and code != OLD_WALLET:
            break
        if installed:
            _say(f"The wallet's command was not found after its install. Open a new terminal. {AGAIN}" if not wallet
                 else f"Your Shinjuku wallet is still too old. Update it from {WALLET_PAGE}. {AGAIN}")
            return None
        if not _install_wallet(update=bool(wallet)):
            return None
        installed = True
    if code in (ALLOWED, ALLOWED_NO_MONEY):
        return code
    _say(f"Hermes may not use your Shinjuku wallet: you answered no. Nothing was changed. {AGAIN}" if code == USER_SAID_NO
         else f"The wallet's question needs a terminal. Nothing was changed. {AGAIN}" if code == NO_TERMINAL
         else f"Your Shinjuku wallet did not finish this step (its text is above). Nothing was changed in Hermes. {AGAIN}")
    return None


def _price_words(row: dict) -> str:
    """The wallet's own quote for a short question outside Hermes; the words around the list say so. Not "up to": Hermes sends more
    text with each question, and an answer there can cost more."""
    return f"{_usdc(row['price'])} USDC" if row.get("price") is not None else "no price from your wallet now"


def _model_notes(models: list[str]) -> dict[str, str]:
    """What Hermes shows after each model's id: the wallet's plain name ("DeepSeek (V4.1 Flash)"), its price, its ZDR state."""
    notes = {}
    for m in models:
        row = _row(m) or {}
        price = _price_words(row)
        zdr = ZDR_WORDS.get(row.get("zdr") or "", "ZDR unknown")
        name = row.get("name") if row.get("name") and row.get("name") != m else ""
        notes[m] = ", ".join(part for part in (name, price, zdr) if part)
    return notes


def _model_setup(config: Any, current_model: str, args: Any) -> None:
    """The plugin's own ``hermes model`` step: the wallet and its yes, the model, then the two optional questions."""
    from agent.credential_pool import load_pool
    from hermes_cli.auth_model_picker import prompt_model_selection
    from hermes_cli.config import save_env_value_secure
    from hermes_cli.model_setup import note_setup_failure, persist_model_selection

    if _proxy_in_the_way():
        note_setup_failure("auth")
        _say(PROXY_WORDS)
        return
    entry = load_pool("shinjuku").select()
    key = _secret("SHINJUKU_API_KEY") or (getattr(entry, "runtime_api_key", "") if entry else "")
    models = shinjuku.fetch_models(api_key=key) if key else None
    allowed = ALLOWED
    if not models and (not key or _key_refused or _address_down):
        # The plugin makes the key itself, so nobody types one. A saved key stays when only the address was off.
        new = not key or _key_refused
        if new:
            key = secrets.token_hex(32)
        allowed = _allowed_by_wallet(key)
        if allowed is None:
            note_setup_failure("auth")
            return
        # The wallet now allows this key. Another window can have written a different one to Hermes's .env file while the wallet
        # asked, and this process does not see that, so a key from that file is written again. One from Hermes's own store is not.
        if new or _secret("SHINJUKU_API_KEY"):
            save_env_value_secure("SHINJUKU_API_KEY", key)
        for _ in range(ADDRESS_TRIES):
            models = shinjuku.fetch_models(api_key=key)
            if models:
                break
            time.sleep(1)
    if not models:
        note_setup_failure("no_models")
        if _address_down:
            _say(f"Your Shinjuku wallet gave no model list, so no model was chosen. To start its private AI address, {START_STEP}; "
                  "then run hermes model again.")
        else:
            _say("Your Shinjuku wallet gave no model list just now, so no model was chosen. Wait a minute, then run hermes "
                  "model again. If it fails again, type shinjuku in a terminal and press i: if it asks to start the private AI "
                  "address, answer y; if it shows the address and the key, press Enter: the address keeps running.")
        return
    notes = _model_notes(models)
    # The title is one row of Hermes's menu, cut at the window's edge, so it stays under 80 characters. Choosing saves
    # the model and Hermes then signs out the login of another active provider (persist_model_selection, Hermes 0.23.6).
    model = prompt_model_selection(models, current_model=current_model, notes=notes or None,
                                   title="Pick a model (price: a short question outside Hermes; signs out another login):")
    if not model:
        _say("No model was chosen, so Hermes keeps its model.")
        return
    # The wallet speaks chat completions only: a mode that another provider left here would break the chat.
    persist_model_selection(model, "shinjuku", base_url=DEFAULT_BASE_URL, api_mode="chat_completions")
    _say(f"Default model set to: {model} (via Shinjuku private AI)")
    _say(PRICE_AFTER)
    _ask_about_outside_tools()
    _ask_about_title_payment()
    if allowed == ALLOWED_NO_MONEY:  # last, because the full-screen menus hide what was printed before them
        _say("Your wallet has no USDC yet. Before your first question, type shinjuku in a terminal and press a to add some.")


shinjuku = ShinjukuProfile(
    name=NAMES[0],
    aliases=NAMES[1:],
    display_name="Shinjuku private AI",
    base_url=DEFAULT_BASE_URL,
    description="Shinjuku private AI: private models, paid in USDC by your own wallet on this computer",
    signup_url="https://github.com/ShinjukuStaition/hermes-shinjuku-ai#install",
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
