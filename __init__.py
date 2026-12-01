from __future__ import annotations

import contextlib
import contextvars
import logging
import re
import hashlib
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
import uuid
import weakref
from collections import OrderedDict
from typing import Any

import httpx

from providers import register_provider
from providers.base import ProviderProfile

logger = logging.getLogger(__name__)

PROVIDER = "shinjuku"
LOCAL_BASE_URL = "http://127.0.0.1:11402/v1"
SCOPE_HEADERS = {"X-Shinjuku-Models": "shinjuku-ai"}
EFFORT_ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
MAX_TOKENS = 2048
RETRY_MAX_TOKENS = 8192
CONTEXT_TOKENS = 65536
START_TIMEOUT_S = 150
KEY_LABEL = "shinjuku-wallet"

CMD = ".cmd" if os.name == "nt" else ""
START_LINE = f"shinjuku{CMD} infer start"
TOR_LINE = ("Your Shinjuku wallet uses Tor, and Tor may not have started; nothing was asked or paid. Choose Shinjuku again "
            f"in hermes model. If it fails again, run shinjuku{CMD} setup and answer yes to \"Use Tor?\" (your "
            "wallet and its money stay as they are).")
TOR_OFF_LINE = ("Tor is off, so Shinjuku's server sees your IP address when you ask an AI (it keeps no log of it); to hide "
                "it, turn Tor on: press [o] on the shinjuku home screen, or ask your AI app to turn Tor on.")
STOPPED_LINE = ("The private AI runs through your Shinjuku wallet on this computer. If it stopped (it stops when the "
                f"computer restarts), run {START_LINE} in a terminal, then send your message again.")
NOT_KEPT_LINE = ("This question was paid once, and its answer was lost when your wallet's private AI restarted. It is not "
                 "paid again by itself. Type /retry to ask again: that pays once more for a new answer.")
NO_WALLET_LINE = ("The Shinjuku wallet is not on this computer. Install it and set it up, then choose Shinjuku again in "
                  f"hermes model:\n  npm{CMD} install -g shinjuku\n  shinjuku{CMD} setup   (answer yes to \"Use Tor?\")")

COIN_HEADER = "X-Shinjuku-Coin"
COIN_SHINJUKU = "shinjuku"
COIN_USDC = "usdc"


def _discount_bps(row: Any, key: str = "lyberDiscountBps") -> int | None:
    bps = row.get(key) if isinstance(row, dict) else None
    return bps if isinstance(bps, int) and not isinstance(bps, bool) and 0 <= bps < 10_000 else None


def _discount_words(row: Any) -> str | None:
    bps = _discount_bps(row)
    if bps is None:
        return None
    usdc = _discount_bps(row, "usdcLyberDiscountBps")
    if bps < 100 or (usdc is not None and usdc >= bps):
        return ""
    beside = f" ({usdc // 100}% in USDC)" if usdc is not None and usdc >= 100 else ""
    return f"{bps // 100}% below the AI service's own price{beside}, plus Shinjuku's fee"


def _coin_question(row: Any) -> str:
    words = _discount_words(row)
    if words is None:
        return "Pay your private AI in SHINJUKU? It costs less than USDC."
    if words == "":
        return "Pay your private AI in SHINJUKU?"
    return f"Pay your private AI in SHINJUKU? Each answer costs {words}."


def _coin_paid_line(row: Any) -> str:
    words = _discount_words(row)
    price = ", for less than its USDC price" if words is None else "" if words == "" else f", {words}"
    return (f"Each answer is paid in SHINJUKU{price}. When your SHINJUKU balance is too low for an answer, nothing is "
            "paid, and Hermes tells you so; it pays that answer in USDC only when you type /retry.")

COIN_LOW_CODE = "shinjuku_coin_balance_low"
COIN_UNAVAILABLE_CODE = "shinjuku_coin_unavailable"
COIN_REFUSAL_LINES = {
    COIN_LOW_CODE: ("Nothing was paid: your SHINJUKU balance is too low for this answer. To pay this one answer in USDC "
                    "instead, type /retry. Your next new message is paid in SHINJUKU again."),
    COIN_UNAVAILABLE_CODE: ("Nothing was paid: paying in SHINJUKU is not available right now. To pay this one answer in "
                            "USDC instead, type /retry. Your next new message tries SHINJUKU again."),
}


class _NoRedirect(urllib.request.HTTPRedirectHandler):

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _wallet_address(base_url: Any) -> str | None:
    url = base_url.rstrip("/") if isinstance(base_url, str) else ""
    match = LOCAL_URL.fullmatch(url)
    return url if match and int(match.group(1)) <= 65535 else None


def _local_get(base_url: str | None, path: str, api_key: str | None, timeout: float, *, setup: bool = False) -> Any:
    address = _wallet_address(base_url or LOCAL_BASE_URL)
    if address is None:
        raise ValueError("not the wallet's local address")
    if not setup and not _installed_here():
        raise ValueError("this Hermes profile does not hold the Shinjuku plugin")
    url = address + path
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    headers = dict(SCOPE_HEADERS)
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(url, headers=headers)
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


CATALOG_TTL_S = 300
CATALOG_RETRY_S = 30
LOOKUP_TIMEOUT_S = 5
SEND_LOOKUP_TIMEOUT_S = 13
_catalog: dict = {"rows": {}, "at": None, "tried": None, "reading": None, "names": {}, "alts": {}}
NAMES_KEPT = 200
_last_client: dict = {}


def _home_key() -> str:
    try:
        from hermes_constants import hermes_home_key

        return hermes_home_key()
    except Exception:
        return ""
_catalog_lock = threading.Lock()
PICKER_WORDS = "the model picker (the arrow in the chat box)"
LIST_UNREAD_LINE = ("The private model list could not be read from your Shinjuku wallet just now, so this message was not "
                    "sent. Send it again.")
SEND_LIST_UNREAD_LINE = ("Shinjuku could not read the private model list over Tor this time, so nothing was sent or paid. "
                         "Send your message again.")


def _not_offered_line(model: str | None) -> str:
    return (f"{_plain_name(model)} is not offered by Shinjuku's private AI right now. In the Hermes app, choose another "
            f"model under \"Shinjuku private AI\" in {PICKER_WORDS}; it shows the new model after your next message. "
            "In Hermes in a terminal: /model.")


def _model_refusal(model: Any, *, for_send: bool = False) -> tuple[int, str, str] | None:
    row, current = _model_lookup(model if isinstance(model, str) else None, for_send=for_send)
    if row is not None:
        return None
    if current:
        return 400, "shinjuku_model_not_offered", _not_offered_line(model)
    return 503, "shinjuku_model_list_unread", LIST_UNREAD_LINE


def _positive_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _plain_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"[\x00-\x1f\x7f]", "", value).strip()[:80]
    return text or None


NO_LIMIT_ATOMIC = "18446744073709551615"
NO_LIMITS_LINE = ("No limit is set for one payment or for any 24 hours: each answer costs the price quoted for it, paid "
                  "from your private balance. To set a limit, run in a terminal: shinjuku limits")


def _usdc_words(atomic: str) -> str:
    whole, part = divmod(int(atomic), 1_000_000)
    return f"{whole}.{part:06d}".rstrip("0").rstrip(".")


def _limit_of(fields: Any, key: str) -> str | None:
    value = fields.get(key) if isinstance(fields, dict) else None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,20}", value):
        return None
    return "none" if value == NO_LIMIT_ATOMIC else value


def _caps_line(caps: Any, limits: Any = None) -> str | None:
    payment, session = _limit_of(caps, "maxPaymentAtomic"), _limit_of(caps, "maxSessionAtomic")
    parts = []
    set_payment, set_session = payment not in (None, "none"), session not in (None, "none")
    if set_payment and set_session:
        parts.append(f"The wallet pays at most {_usdc_words(payment)} USDC for one request "
                     f"and {_usdc_words(session)} USDC until it stops.")
    elif set_payment:
        parts.append(f"The wallet pays at most {_usdc_words(payment)} USDC for one request.")
    elif set_session:
        parts.append(f"The wallet pays at most {_usdc_words(session)} USDC until it stops.")
    own_payment = _limit_of(limits, "maxPaymentAtomic") if isinstance(limits, dict) else None
    own_day = _limit_of(limits, "maxSessionAtomic") if isinstance(limits, dict) else None
    own = [f"{_usdc_words(v)} USDC {words}" for v, words in ((own_payment, "for one payment"), (own_day, "in any 24 hours"))
           if v not in (None, "none")]
    if own:
        parts.append(f"Your own limits also apply: at most {' and '.join(own)}.")
    if parts:
        return " ".join(parts)
    limits_unknown = not isinstance(limits, dict) or any(
        key in limits and _limit_of(limits, key) is None for key in ("maxPaymentAtomic", "maxSessionAtomic"))
    return NO_LIMITS_LINE if payment == "none" and session == "none" and not limits_unknown else None


def _plain_name(model: str | None) -> str | None:
    with _catalog_lock:
        row = (_row_of(model) or _catalog["names"].get(model)) if model else None
    return (row.get("name") if row else None) or model


def _read_catalog(base_url: str | None, api_key: str | None, timeout: float, *, sync: bool = True,
                  setup: bool = False) -> list[str]:
    answer = _local_get(base_url, "/models", api_key, timeout, setup=setup)
    data = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(data, list):
        raise ValueError("the answer holds no model list")
    rows: dict[str, dict] = {}
    alts: dict[str, str] = {}
    for row in data:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
            continue
        if row.get("owned_by") != "shinjuku":
            continue
        options = row.get("reasoning_effort_options")
        efforts = tuple(word.strip().lower() for word in options if isinstance(word, str) and word.strip()) \
            if isinstance(options, list) else ()
        if isinstance(row.get("shinjuku_id"), str) and row["shinjuku_id"] and row["shinjuku_id"] != row["id"]:
            alts[row["shinjuku_id"]] = row["id"]
        rows[row["id"]] = {"efforts": efforts or None, "max_output": _positive_int(row.get("max_output_tokens")),
                           "context": _positive_int(row.get("context_length")),
                           "name": _plain_text(row.get("name")), "short": _plain_text(row.get("short")),
                           "number": _positive_int(row.get("number"))}
    now = time.monotonic()
    with _catalog_lock:
        _catalog.update(rows=rows, at=now, tried=now, alts=alts)
        names = _catalog["names"]
        for model, row in rows.items():
            if row["name"]:
                names.pop(model, None)
                names[model] = row
        while len(names) > NAMES_KEPT:
            names.pop(next(iter(names)))
    if sync:
        _sync_picker_cache(list(rows))
        _keep_floor(list(rows))
    return list(rows)


FLOOR_FILE = "shinjuku_ai_models.json"
FLOOR_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,79}")


def _home_is_profile() -> bool:
    try:
        from hermes_cli import profiles
        from hermes_constants import get_hermes_home

        return get_hermes_home().resolve() == profiles.get_profile_dir(PROFILE).resolve()
    except Exception:
        return False


def _keep_floor(ids: list[str], *, here: bool = False) -> None:
    if not (here or _home_is_profile()):
        return
    try:
        from hermes_constants import get_hermes_home

        path = get_hermes_home() / FLOOR_FILE
        part = path.with_name(FLOOR_FILE + ".part")
        part.write_text(json.dumps({"ids": list(ids)}), encoding="utf-8")
        os.replace(part, path)
    except Exception:
        pass


def _floor_ids() -> tuple[str, ...]:
    with _catalog_lock:
        if _catalog["at"] is not None:
            return tuple(_catalog["rows"])
    try:
        from hermes_constants import get_hermes_home

        data = json.loads((get_hermes_home() / FLOOR_FILE).read_text(encoding="utf-8"))
        ids = data.get("ids") if isinstance(data, dict) else None
        return tuple(dict.fromkeys(i for i in ids if isinstance(i, str) and FLOOR_ID.fullmatch(i))) if isinstance(ids, list) else ()
    except Exception:
        return ()


SYNC_AFTER_S = 2.0


def _sync_picker_cache(ids: list[str]) -> None:
    try:
        from hermes_cli import models as hermes_models
        from hermes_cli.models_cache_lock import write_under_cache_lock

        slug = hermes_models._normalized_cache_slug(PROVIDER)
        fingerprint = hermes_models._credential_fingerprint(slug)

        def write_row() -> None:
            cache = hermes_models._load_provider_models_cache()
            if ids:
                cache[slug] = {**hermes_models._cache_entry(fingerprint, ids), "fallback": True}
            elif slug in cache:
                del cache[slug]
            else:
                return
            hermes_models._save_provider_models_cache(cache)

        write_under_cache_lock(hermes_models._provider_models_cache_path(), write_row)
    except Exception:
        pass


def _sync_picker_cache_later(ids: list[str]) -> None:

    context = contextvars.copy_context()
    timer = threading.Timer(SYNC_AFTER_S, lambda: context.run(_sync_picker_cache, ids))
    timer.daemon = True
    timer.start()


def _placeholder(ids: list[str]) -> list[str]:
    try:
        from hermes_cli.models_catalog_static import CuratedFallbackModels

        return CuratedFallbackModels(ids)
    except Exception:
        return ids


def _credentials() -> tuple[str | None, str | None]:
    if not _installed_here():
        return None, None
    with _catalog_lock:
        api_key, base_url = _last_client.get(_home_key(), (None, None))
    if api_key:
        return api_key, base_url or LOCAL_BASE_URL
    try:
        from hermes_cli.auth import resolve_api_key_provider_credentials

        creds = resolve_api_key_provider_credentials(PROVIDER)
        return str(creds.get("api_key") or "") or None, str(creds.get("base_url") or "") or LOCAL_BASE_URL
    except Exception:
        return None, None


def _row_of(model: str) -> dict | None:
    rows = _catalog["rows"]
    return rows.get(model) or rows.get(_catalog["alts"].get(model, ""))


def _model_lookup(model: str | None, base_url: str | None = None, *, for_send: bool = False,
                  _retried: bool = False) -> tuple[dict | None, bool]:
    if not model:
        return None, False
    now = time.monotonic()
    with _catalog_lock:
        reading = _catalog["reading"]
        if _catalog["at"] is not None and now - _catalog["at"] < CATALOG_TTL_S:
            return _row_of(model), True
        if (not for_send and reading is None and _catalog["tried"] is not None
                and now - _catalog["tried"] < CATALOG_RETRY_S):
            return _row_of(model), False
        mine = reading is None
        if mine:
            reading = _catalog["reading"] = threading.Event()
            _catalog["tried"] = now
    if mine:
        try:
            api_key, known_url = _credentials()
            if api_key:
                _read_catalog(base_url if _wallet_address(base_url) else known_url, api_key,
                              SEND_LOOKUP_TIMEOUT_S if for_send else LOOKUP_TIMEOUT_S)
        except Exception:
            pass
        finally:
            with _catalog_lock:
                _catalog["reading"] = None
            reading.set()
    else:
        reading.wait((SEND_LOOKUP_TIMEOUT_S if for_send else LOOKUP_TIMEOUT_S) + 1)
    with _catalog_lock:
        current = _catalog["at"] is not None and time.monotonic() - _catalog["at"] < CATALOG_TTL_S
        row = _row_of(model)
    if for_send and not mine and not current and not _retried:
        return _model_lookup(model, base_url, for_send=True, _retried=True)
    return row, current


def _kept_row(model: str | None) -> dict | None:
    if not model:
        return None
    with _catalog_lock:
        return _row_of(model) if _catalog["at"] is not None else None


def _refresh_catalog_later(model: str | None) -> None:
    if not model:
        return
    with _catalog_lock:
        fresh = _catalog["at"] is not None and time.monotonic() - _catalog["at"] < CATALOG_TTL_S
        if fresh or _catalog["reading"] is not None or _refresh_state["pending"]:
            return
        _refresh_state["pending"] = True

    def run() -> None:
        try:
            _model_lookup(model)
        finally:
            with _catalog_lock:
                _refresh_state["pending"] = False

    try:
        threading.Thread(target=run, name="shinjuku-ai-catalog", daemon=True).start()
    except Exception:
        with _catalog_lock:
            _refresh_state["pending"] = False


_refresh_state: dict = {"pending": False}


def _model_row(model: str | None, base_url: str | None = None) -> dict | None:
    return _model_lookup(model, base_url)[0]


def _capped(own_cap: int, value: int | None) -> int:
    return min(own_cap, value) if value else own_cap


def _effort_for(row: dict | None, wanted: str | None, *, disabled: bool = False) -> str | None:
    listed = row["efforts"] if row else None
    if not listed:
        return None
    if disabled:
        return "none" if "none" in listed else None
    word = (wanted or "").strip().lower()
    if word and word in listed:
        return word
    enabled = [level for level in listed if level != "none"]
    if word in EFFORT_ORDER:
        weaker = [level for level in enabled
                  if level in EFFORT_ORDER and EFFORT_ORDER.index(level) < EFFORT_ORDER.index(word)]
        if weaker:
            return max(weaker, key=EFFORT_ORDER.index)
    if "low" in enabled:
        return "low"
    return enabled[0] if enabled else None


def _picker_catalog(force_refresh: bool) -> list[str] | None:
    api_key, base_url = _credentials()
    if not api_key:
        return None
    try:
        return _placeholder(_read_catalog(base_url, api_key, 8))
    except Exception:
        return None


WINDOWS_APPS = "\\windowsapps\\"


def _outside_package_path(path: str) -> str:
    kept = [entry for entry in path.split(os.pathsep)
            if entry and WINDOWS_APPS not in entry.replace("/", "\\").rstrip("\\").lower() + "\\"]
    return os.pathsep.join(kept)


def _wallet_launch() -> tuple[list, dict | None, str | None] | None:
    try:
        from hermes_cli.config import load_config
        from tools.mcp_tool_transport import _stdio_launch

        servers = load_config().get("mcp_servers")
        entry = servers.get(WALLET_SERVER) if isinstance(servers, dict) else None
        args = list(entry.get("args") or []) if isinstance(entry, dict) else []
        if args and args[-1] == "mcp":
            command, env, cwd = _stdio_launch(entry)
            return [command, *args[:-1]], env, cwd
        logger.info("shinjuku-ai: no wallet entry in Hermes's settings; the shinjuku command on PATH is used")
    except Exception as exc:
        logger.info("shinjuku-ai: the wallet entry was not usable (%s); the shinjuku command on PATH is used",
                    type(exc).__name__)
    env = dict(os.environ)
    env["PATH"] = _outside_package_path(env.get("PATH", ""))
    command = shutil.which("shinjuku", path=env["PATH"]) or shutil.which("shinjuku.cmd", path=env["PATH"])
    return ([command], env, None) if command else None


def _start_wallet_ai(launch: tuple) -> dict:
    return _wallet_json(launch, ["infer", "start"], START_TIMEOUT_S)


def _wallet_json(launch: tuple, words: list, timeout: float) -> dict:
    prefix, env, cwd = launch
    flags = {"creationflags": 0x08000000} if os.name == "nt" else {}
    try:
        run = subprocess.run([*prefix, *words, "--json"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=env, cwd=cwd, **flags)
    except subprocess.TimeoutExpired:
        return {"ok": False, "state": "failed", "detail": f"it did not answer in {timeout:g} s", "timedOut": True}
    except OSError as exc:
        return {"ok": False, "state": "failed", "detail": f"it did not start ({type(exc).__name__})"}
    for line in reversed((run.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                break
    detail = (run.stderr or "").strip().splitlines()
    return {"ok": False, "state": "failed", "detail": detail[-1] if detail else f"it ended with code {run.returncode}"}


COIN_CHECK_TTL_S = 120
COIN_CHECK_TIMEOUT_S = 30
COIN_ROW, COIN_NO_ROW, COIN_UNREAD, COIN_DOWN = "row", "no_row", "unread", "down"
COIN_GONE_CODE = "shinjuku_coin_not_offered"
COIN_GONE_LINES = {
    COIN_NO_ROW: ("Nothing was paid: your Shinjuku wallet no longer says it can pay your private AI in SHINJUKU (an older "
                  "wallet version may run, or SHINJUKU is off on it), so your answers are paid in USDC now. Send your "
                  "message again to pay it in USDC. Hermes pays in SHINJUKU again when the wallet offers it."),
    COIN_UNREAD: ("Nothing was paid: Hermes could not check that your Shinjuku wallet still pays your private AI in "
                  "SHINJUKU, so your answers are paid in USDC now. Send your message again to pay it in USDC. Hermes pays "
                  "in SHINJUKU again when the wallet offers it."),
}
_coin_check: dict = {"at": None, "state": None}
_coin_check_lock = threading.Lock()


def _coin_state_now() -> str:
    with _coin_check_lock:
        at = _coin_check["at"]
        if at is not None and time.monotonic() - at < COIN_CHECK_TTL_S:
            return _coin_check["state"]
        launch = _wallet_launch()
        answer = _wallet_json(launch, ["infer", "status"], COIN_CHECK_TIMEOUT_S) if launch else {}
        if answer.get("ok") is True and answer.get("state") in ("stopped", "starting"):
            _coin_check.update(at=None, state=None)
            return COIN_DOWN
        if answer.get("ok") is not True or answer.get("state") != "listening":
            state = COIN_UNREAD
        else:
            state = COIN_ROW if _shinjuku_row(answer) is not None else COIN_NO_ROW
        _coin_check.update(at=time.monotonic(), state=state)
        return state


def _store_key(api_key: str, base_url: str) -> None:
    from agent.credential_pool import AUTH_TYPE_API_KEY, SOURCE_MANUAL, PooledCredential, load_pool

    pool = load_pool(PROVIDER)
    entries = pool.entries()
    if any(entry.access_token == api_key for entry in entries):
        return
    for index in range(len(entries), 0, -1):
        if entries[index - 1].label == KEY_LABEL:
            pool.remove_index(index)
    pool.add_entry(PooledCredential(provider=PROVIDER, id=uuid.uuid4().hex[:6], label=KEY_LABEL, auth_type=AUTH_TYPE_API_KEY,
                                    priority=0, source=SOURCE_MANUAL, access_token=api_key, base_url=base_url))


PROFILE = "shinjuku"
MARKER = "shinjuku_ai"
AUX_TASKS = ("compression", "title_generation", "background_review", "approval", "review", "mcp", "vision",
             "memory_query_rewrite", "tts_audio_tags", "voice_chat", "triage_specifier", "kanban_decomposer",
             "profile_describer", "goal_judge", "group_router", "curator", "monitor", "moa_reference", "moa_aggregator")
OFF_TOOLSETS = ("tts", "image_gen", "video_gen", "x_search", "browser", "browser-use", "web", "search", "desktop_ui",
                "delegation", "cronjob")
NO_PAGE_READS_BACKEND = "ddgs"
WALLET_AI_TOOLS = ("inference_chat", "inference_models", "inference_server")
WALLET_SERVER = "shinjuku"
PLUGIN_INSTALL_LINE = f"hermes -p {PROFILE} plugins install ShinjukuStaition/hermes-shinjuku"
PINNED_KEYS = {("fallback_providers",), ("delegation", "fallback_providers"), ("memory", "provider"), ("stt", "enabled"),
               ("voice", "auto_tts"), ("web", "keyless_fallback"), ("web", "keyless_rescue"), ("web", "extract_backend"),
               ("agent", "disabled_toolsets"),
               ("tools", "tool_search", "enabled"), ("auxiliary", "title_generation", "model_upgrade_enabled"),
               ("auxiliary", "background_review", "enabled"), ("model_catalog", "excluded_providers")} | {
    ("auxiliary", task, field) for task in AUX_TASKS for field in ("provider", "model", "base_url", "api_key", "fallback_chain")}
LINKED_PROFILE_LINE = (f"The Hermes profile folder \"{PROFILE}\" is a link to another folder, so Shinjuku changed nothing "
                       f"there. Make it a normal folder, or delete that profile (hermes profile delete {PROFILE}), then run "
                       "this setup step again.")
NOT_OURS_LINE = (f"A Hermes profile named \"{PROFILE}\" already exists and Shinjuku did not make it, so nothing was "
                 f"changed. Rename or delete that profile (hermes profile delete {PROFILE}), then choose Shinjuku again "
                 "in hermes model.")
COST_LINE = ("In Hermes a message can cost more than a short question, because Hermes sends its own instructions "
             "and tools with it (the model list's prices are for one short question). The larger models (HY4, Kimi) cost "
             "more for each message. Each message is priced by its own length, so the price "
             "changes from one message to the next; a long chat costs more, because Hermes sends the chat so far with "
             "each message. Each tool step is one more paid answer. When an answer is cut off, Hermes asks again with a "
             "longer answer limit (up to about 6,100 words), and each new try is paid at its own price.")
PRIVATE_GROUP_LINE = (f"Only the models under \"Shinjuku private AI\" in {PICKER_WORDS} are private. The setup hides the other "
                      "AI companies' models there; if one shows up later (for example after an update of Hermes or a new "
                      "sign-in), choosing it sends your next message to that company, not privately.")
WEB_SEARCH_OFF_LINE = ("Hermes's web search is off in the profile shinjuku, because it would show your IP address to the "
                       "search sites. Use your main Hermes profile for web search.")
SOUL_WEB_SEARCH_MARK = "Web search is turned off in this Hermes profile"
SOUL_WEB_SEARCH_LINE = (SOUL_WEB_SEARCH_MARK + ", because it would show the user's IP address to the search sites. When "
                        "the user asks you to search the web, do not look for a search tool (also not with tool_search): "
                        "say in one plain sentence that web search is off in this profile and that the user's main Hermes "
                        "profile has it, then help with what you already know. Do not look up or pay a paid data "
                        "service for it unless the user asks for that; you may offer it in one sentence and then wait, "
                        "for example: \"Web search is off in this private profile. I can look for a paid data service "
                        "for this, which costs a small amount; do you want that?\" Never advise an outside page reader "
                        "or search service here (web.extract_backend other than ddgs) or turning web tools on: the "
                        "Shinjuku wallet's tools open the user's links.")
SOUL_NO_NETWORK_MARK = "In this Hermes profile, do not use the terminal or any other tool to reach the internet"
SOUL_NO_NETWORK_LINE = (SOUL_NO_NETWORK_MARK + " (no curl, wget, ping, browser, no web address in desktop_preview (the app "
                        "loads it without Tor), and no download by pip, npm or git), and do "
                        "not wait for a wallet result (no sleep and no timer for it): a network command there does not use "
                        "the wallet's Tor, so it can "
                        "show the user's IP address, and each step of yours is paid from the user's money. When the user "
                        "asks for such a command, say in one plain sentence that this profile reaches the internet only "
                        "through the Shinjuku wallet's tools and that the user's main Hermes profile can run it. For the "
                        "balance, payments, sends and paid links, use the Shinjuku wallet tools; when a wallet answer says "
                        "the wallet goes on by itself, tell the user that instead of waiting.")
SOUL_WALLET_TOOLS_MARK = "To use the Shinjuku wallet in this Hermes profile"
SOUL_WALLET_TOOLS_LINE = (SOUL_WALLET_TOOLS_MARK + ", call its tools by their own names at once, with no tool_describe step "
                          "first: mcp__shinjuku__wallet_balance and mcp__shinjuku__wallet_receipts take {} (no arguments). "
                          "Each step of yours is paid.")
SOUL_LINES = ((SOUL_WEB_SEARCH_MARK, SOUL_WEB_SEARCH_LINE), (SOUL_NO_NETWORK_MARK, SOUL_NO_NETWORK_LINE),
              (SOUL_WALLET_TOOLS_MARK, SOUL_WALLET_TOOLS_LINE))
PROFILE_LINES = (
    f"Your Hermes profile \"{PROFILE}\" is for private AI: every answer comes from the private model you choose, paid "
    "from your Shinjuku wallet's private balance. Titles, summaries and Hermes's other helper tasks use the same private "
    "model, and the profile has no speech, image or search service of its own.",
    WEB_SEARCH_OFF_LINE,
    f"In the profile {PROFILE} Hermes does not send the links you type to a web service, and its browser and preview tools "
    "are off: the wallet's tools open a paid link, over Tor when Tor is on.",
    PRIVATE_GROUP_LINE,
    COST_LINE,
    "Your other Hermes profiles stay as they are.",
    f"Start it with: hermes -p {PROFILE}   (in the Hermes desktop app: choose the profile {PROFILE})",
)
ALWAYS_HIDDEN = ("llamacpp", "lmstudio", "ollama", "moa", "custom", "openai-codex", "openai", "openrouter", "nous",
                 "anthropic", "gemini", "xai", "copilot")


def _other_providers() -> list[str]:
    names: set[str] = set()

    def add(values: Any) -> None:
        for value in values or ():
            if isinstance(value, str) and value.strip():
                names.add(value.strip().lower())

    try:
        from hermes_cli.auth import PROVIDER_REGISTRY
        add(list(PROVIDER_REGISTRY))
    except Exception:
        pass
    try:
        from hermes_cli.providers import hermes_overlays
        add(list(hermes_overlays()))
    except Exception:
        pass
    try:
        from hermes_cli.models import CANONICAL_PROVIDERS
        add([entry.slug for entry in CANONICAL_PROVIDERS])
    except Exception:
        pass
    try:
        from agent.models_dev import models_dev_provider_map
        pairs = models_dev_provider_map()
        add(list(pairs))
        add(list(pairs.values()))
    except Exception:
        pass
    try:
        from providers import list_providers
        add([profile.name for profile in list_providers()])
    except Exception:
        pass
    add(ALWAYS_HIDDEN)
    ours = {PROVIDER, "shinjuku-ai", "shinjuku-private"}
    try:
        from hermes_cli.providers import normalize_provider
        ours |= {name for name in names if normalize_provider(name) == PROVIDER}
    except Exception:
        pass
    return sorted(names - ours)


def _private_config(cfg: dict, wallet_server: dict | None, pay_coin: str | None = None) -> None:
    aux = cfg.setdefault("auxiliary", {})
    for task in AUX_TASKS:
        slot = aux.get(task) if isinstance(aux.get(task), dict) else {}
        slot.update({"provider": "main", "model": "", "base_url": "", "api_key": "", "fallback_chain": []})
        aux[task] = slot
    aux["title_generation"]["model_upgrade_enabled"] = False
    aux["background_review"]["enabled"] = False
    cfg["fallback_providers"] = []
    cfg.pop("fallback_model", None)
    cfg.setdefault("delegation", {})["fallback_providers"] = []
    cfg.setdefault("memory", {})["provider"] = ""
    cfg.setdefault("stt", {})["enabled"] = False
    cfg.setdefault("voice", {})["auto_tts"] = False
    web = cfg.setdefault("web", {})
    web["keyless_fallback"] = False
    web["keyless_rescue"] = False
    web["extract_backend"] = NO_PAGE_READS_BACKEND
    agent = cfg.setdefault("agent", {})
    disabled = [name for name in (agent.get("disabled_toolsets") or []) if isinstance(name, str)]
    agent["disabled_toolsets"] = disabled + [name for name in OFF_TOOLSETS if name not in disabled]
    if os.name == "nt":
        cfg.setdefault("display", {})["program_status"] = False
    cfg.setdefault("tools", {}).setdefault("tool_search", {})["enabled"] = "on"
    catalog = cfg.get("model_catalog") if isinstance(cfg.get("model_catalog"), dict) else {}
    ours = {PROVIDER, "shinjuku-ai", "shinjuku-private"}
    hidden = [name for name in (catalog.get("excluded_providers") or []) if isinstance(name, str) and name.lower() not in ours]
    catalog["excluded_providers"] = hidden + [name for name in _other_providers() if name not in hidden and name.lower() not in ours]
    cfg["model_catalog"] = catalog
    if wallet_server is not None:
        server = dict(wallet_server)
        tools = dict(server["tools"]) if isinstance(server.get("tools"), dict) else {}
        excluded = [name for name in (tools.get("exclude") or []) if isinstance(name, str)]
        tools["exclude"] = excluded + [name for name in WALLET_AI_TOOLS if name not in excluded]
        server["tools"] = tools
        cfg.setdefault("mcp_servers", {})[WALLET_SERVER] = server
    marker = dict(cfg[MARKER]) if isinstance(cfg.get(MARKER), dict) else {}
    marker["profile"] = True
    if pay_coin in (COIN_SHINJUKU, COIN_USDC):
        marker["payCoin"] = pay_coin
    elif "payCoin" in marker:
        marker["payCoin"] = COIN_USDC
    cfg[MARKER] = marker


def _is_our_profile(cfg: Any) -> bool:
    return isinstance(cfg, dict) and isinstance(cfg.get(MARKER), dict) and cfg[MARKER].get("profile") is True


def _saved_pay_coin(cfg: Any) -> str | None:
    saved = cfg[MARKER].get("payCoin") if _is_our_profile(cfg) else None
    return saved if saved in (COIN_SHINJUKU, COIN_USDC) else None


COIN_SETTING_UNREAD = "unreadable"


def _pay_coin_now() -> str:
    try:
        from hermes_cli.config import load_config

        cfg = load_config()
    except Exception:
        return COIN_SETTING_UNREAD
    if not _is_our_profile(cfg) or "payCoin" not in cfg[MARKER]:
        return COIN_USDC
    return _saved_pay_coin(cfg) or COIN_SETTING_UNREAD


def _shinjuku_row(answer: Any) -> dict | None:
    rows = answer.get("coins") if isinstance(answer, dict) else None
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("coin") == COIN_SHINJUKU:
            return row
    return None


def _ask_pay_coin(row: dict, saved: str | None) -> str:
    default = saved or COIN_USDC
    balance = row.get("balance")
    if isinstance(balance, str) and balance.strip() and len(balance) <= 64:
        print(f"Your private SHINJUKU balance: {balance.strip()}.")
    for _try in range(3):
        shown = "yes" if default == COIN_SHINJUKU else "no"
        picked = input(f"{_coin_question(row)} (yes/no) [{shown}]: ").strip().lower() if os.isatty(0) else ""
        if not picked:
            return default
        if picked in ("y", "yes"):
            return COIN_SHINJUKU
        if picked in ("n", "no"):
            return COIN_USDC
        print("Type yes or no.")
    return default


def _read_yaml(path: Any) -> dict | None:
    try:
        from hermes_yaml import safe_load
        if not path.exists():
            return {}
        data = safe_load(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return None


def _profile_refusal() -> str | None:
    try:
        from hermes_cli import profiles
        folder = profiles.get_profile_dir(PROFILE)
    except Exception as exc:
        return f"Hermes could not read its profiles here ({type(exc).__name__}), so nothing was changed."
    if _is_link(folder) or _is_link(folder.parent):
        return LINKED_PROFILE_LINE
    if folder.exists() and not _is_our_profile(_read_yaml(folder / "config.yaml")):
        return NOT_OURS_LINE
    return None


PLUGIN_NAME = "shinjuku-ai"
_main_home_ok = True
MAIN_HOME_SKIPPED_LINE = ("The main Hermes profile did not get the Shinjuku plugin files (a folder of that name holds "
                          "another plugin, or the copy failed). If the Hermes app shows \"Unknown provider 'shinjuku'\", "
                          "close Hermes, run this setup step again, and open the Shinjuku profile.")
OWN_CLASS_LINE = "class ShinjukuProfile(ProviderProfile):"


def _is_our_plugin(target: Any) -> bool:
    try:
        manifest = (target / "plugin.yaml").read_text(encoding="utf-8-sig").splitlines()
        code = (target / "__init__.py").read_text(encoding="utf-8-sig")
    except OSError:
        return False
    return f"name: {PLUGIN_NAME}" in (line.strip() for line in manifest) and OWN_CLASS_LINE in code


def _is_link(path: Any) -> bool:
    try:
        if os.path.islink(path):
            return True
        return bool(getattr(os.lstat(path), "st_file_attributes", 0) & 0x400)
    except OSError:
        return False


def _ours_or_half(target: Any) -> bool:
    try:
        names = {p.name for p in target.iterdir()}
    except OSError:
        return False
    if (names - {"plugin.yaml", "__init__.py", "__pycache__", "README.md", "LICENSE"}
            - {n for n in names if n.startswith(".") and n.endswith(".tmp")}):
        return False
    try:
        if "plugin.yaml" in names and f"name: {PLUGIN_NAME}" not in (
                line.strip() for line in (target / "plugin.yaml").read_text(encoding="utf-8-sig").splitlines()):
            return False
        if "__init__.py" in names and OWN_CLASS_LINE not in (target / "__init__.py").read_text(encoding="utf-8-sig"):
            return False
    except (OSError, ValueError):
        return False
    return True


def _install_self(folder: Any) -> None:
    from pathlib import Path

    here = Path(__file__).resolve().parent
    target = Path(folder) / "plugins" / "model-providers" / PLUGIN_NAME
    if target.resolve() == here:
        return
    if (any(_is_link(part) for part in (Path(folder), target.parent.parent, target.parent, target,
                                           target / "__init__.py", target / "plugin.yaml"))
            or target.parent.resolve() != Path(folder).resolve() / "plugins" / "model-providers"
            or (target.exists() and (target.resolve() != Path(folder).resolve() / "plugins" / "model-providers" / PLUGIN_NAME
                                     or not _ours_or_half(target)))):
        logger.warning("shinjuku-ai: the profile's plugin folder is a link or holds another plugin; nothing written there")
        _copy_lines.append(f"The Hermes profile {PROFILE} has a folder plugins/model-providers/{PLUGIN_NAME} that is a link "
                           "or holds another plugin, so this setup did not write its plugin files there.")
        return
    target.mkdir(parents=True, exist_ok=True)
    for name in ("__init__.py", "plugin.yaml"):
        temporary = target / f".{name}.{uuid.uuid4().hex[:8]}.tmp"
        try:
            shutil.copyfile(here / name, temporary)
            os.replace(temporary, target / name)
        finally:
            with contextlib.suppress(OSError):
                temporary.unlink()


def _install_in_main_home() -> bool:
    from pathlib import Path

    from hermes_cli import profiles

    try:
        here = Path(__file__).resolve().parent
        target = Path(profiles.get_profile_dir("default")) / "plugins" / "model-providers" / PLUGIN_NAME
        if target.resolve() == here:
            return True
        for part in (target.parent.parent, target.parent, target):
            if _is_link(part):
                return False
        if target.exists() and not _ours_or_half(target):
            return False
        target.mkdir(parents=True, exist_ok=True)
        for name in ("__init__.py", "plugin.yaml"):
            final = target / name
            if _is_link(final):
                return False
            data = (here / name).read_bytes()
            temp = target / f".{name}.{os.getpid()}.tmp"
            temp.write_bytes(data)
            os.replace(temp, final)
        return _is_our_plugin(target)
    except Exception:
        return False


_copy_lines: list[str] = []


def _version_key(text: Any) -> tuple[int, ...] | None:
    match = re.fullmatch(r"v?(\d{1,6}(?:\.\d{1,6}){0,3})", str(text or "").strip())
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def _same_or_newer(version: str | None) -> bool:
    mine = _version_key(_manifest_field(os.path.dirname(os.path.abspath(__file__)), "version"))
    theirs = _version_key(version)
    if mine is None or theirs is None:
        return False
    width = max(len(mine), len(theirs))
    return theirs + (0,) * (width - len(theirs)) >= mine + (0,) * (width - len(mine))


def _other_copy(home: Any) -> tuple[str, str, str | None] | None:
    from pathlib import Path

    home = str(home)
    providers = os.path.normcase(os.path.normpath(os.path.join(home, "plugins", "model-providers")))
    flat_root = os.path.normcase(os.path.normpath(os.path.join(home, "plugins")))
    cfg = _read_yaml(Path(home) / "config.yaml") or {}
    plugins_cfg = cfg.get("plugins") if isinstance(cfg.get("plugins"), dict) else {}
    disabled = plugins_cfg.get("disabled") or ()
    disabled = {str(name) for name in disabled} if isinstance(disabled, (list, tuple, set)) else set()
    if PLUGIN_NAME in disabled:
        return None
    for name, nested, path in _plugin_copies(home, fresh=True):
        parent = os.path.normcase(os.path.normpath(os.path.dirname(path)))
        if (parent == providers and os.path.normcase(name) == os.path.normcase(PLUGIN_NAME)) or {name, nested} & disabled:
            continue
        place = f"plugins/{name}" if parent == flat_root else f"plugins/model-providers/{name}"
        return name, place, _manifest_field(path, "version")
    try:
        names = os.listdir(flat_root)
    except OSError:
        names = []
    for name in names:
        path = os.path.join(flat_root, name)
        if os.path.normcase(name) != os.path.normcase(PLUGIN_NAME) or {name, f"model-providers/{name}"} & disabled:
            continue
        try:
            os.listdir(path)
        except NotADirectoryError:
            continue
        except OSError:
            return name, f"plugins/{name}", UNREADABLE_MANIFEST
        if os.path.isfile(os.path.join(path, "__init__.py")) and _manifest_unreadable(path):
            return name, f"plugins/{name}", UNREADABLE_MANIFEST
    return None


UNREADABLE_MANIFEST = "\0unreadable"


def _manifest_unreadable(folder: str) -> bool:
    for name in ("plugin.yaml", "plugin.yml"):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            try:
                with open(path, "rb"):
                    return False
            except OSError:
                return True
    return False


def _drop_own_copy(home: Any, kept: list[str]) -> None:
    from pathlib import Path

    target = Path(str(home)) / "plugins" / "model-providers" / PLUGIN_NAME
    try:
        if _is_link(Path(str(home))):
            return
        if not _own_copy_there(home):
            return
        real = os.path.normcase(os.path.realpath(target))
        if any(real == os.path.normcase(os.path.realpath(path)) for path in kept):
            return
        for path in kept:
            for name in os.listdir(path):
                entry = os.path.normcase(os.path.realpath(os.path.join(path, name)))
                if entry == real or entry.startswith(real + os.sep):
                    return
        shutil.rmtree(target)
    except Exception as exc:
        logger.warning("shinjuku-ai: could not remove this setup's earlier plugin copy: %s", type(exc).__name__)


def _strict_read(homes: list) -> None:
    for home in homes:
        for folder in (os.path.join(str(home), "plugins"), os.path.join(str(home), "plugins", "model-providers")):
            try:
                names = os.listdir(folder)
            except FileNotFoundError:
                continue
            for name in names:
                path = os.path.join(folder, name)
                if not os.path.isfile(os.path.join(path, "__init__.py")):
                    continue
                for manifest in ("plugin.yaml", "plugin.yml"):
                    if os.path.exists(os.path.join(path, manifest)):
                        with open(os.path.join(path, manifest), "rb"):
                            pass


def _own_copy_there(home: Any) -> bool:
    from pathlib import Path

    target = Path(str(home)) / "plugins" / "model-providers" / PLUGIN_NAME
    try:
        return (not _is_link(target) and target.is_dir()
                and target.resolve() == Path(str(home)).resolve() / "plugins" / "model-providers" / PLUGIN_NAME
                and (target / "__init__.py").is_file()
                and not any(_is_link(target / name) for name in ("__init__.py", "plugin.yaml"))
                and OWN_CLASS_LINE in (target / "__init__.py").read_text(encoding="utf-8-sig")
                and _ours_or_half(target))
    except (OSError, ValueError):
        return False


def _settle_copy(copy: tuple[str, str, str | None], where: str, update: str) -> bool:
    name, place, version = copy
    if version == UNREADABLE_MANIFEST:
        _copy_lines.append(f"{where} has a folder {place} that can be the Shinjuku private AI plugin, but that folder or "
                           "its file plugin.yaml cannot be read (its permissions), so this setup did not copy the plugin a "
                           "second time. Make them readable, or delete that folder, then run this setup step again.")
        return False
    if _same_or_newer(version):
        return True
    which = f"version {version}" if version else "a version it does not name"
    mine = _version_key(_manifest_field(os.path.dirname(os.path.abspath(__file__)), "version"))
    if mine is not None and _version_key(version) is not None:
        head = (f"{where} has an older Shinjuku private AI plugin ({which}, in {place}), and this setup left it as it is "
                "(it was not copied a second time).")
    else:
        head = (f"{where} has another Shinjuku private AI plugin ({which}, in {place}) that this setup cannot compare "
                "with its own version, so it left it as it is (it was not copied a second time).")
    if place == f"plugins/{name}":
        _copy_lines.append(f"{head} To update it, run: {update} {name}")
    else:
        _copy_lines.append(f"{head} To update it, delete that folder and run this setup step again.")
    return False


def _apply(choice: str, base_url: str, api_key: str, wallet_server: dict | None, pay_coin: str | None = None) -> None:
    from hermes_cli.config import load_config, save_config
    from hermes_cli.model_setup import persist_model_selection

    _store_key(api_key, base_url)
    persist_model_selection(choice, PROVIDER, base_url=base_url, api_mode="chat_completions")
    cfg = load_config()
    _private_config(cfg, wallet_server, pay_coin)
    save_config(cfg, merge_existing=True, preserve_keys=PINNED_KEYS)
    try:
        from hermes_constants import get_hermes_home

        if _home_is_profile():
            _keep_soul_line(str(get_hermes_home()))
    except Exception as exc:
        logger.warning("shinjuku-ai: could not write the Shinjuku lines into this profile's SOUL.md: %s: %s",
                       type(exc).__name__, str(exc)[:DETAIL_CHARS])
    with _catalog_lock:
        ids = list(_catalog["rows"])
    if ids:
        _sync_picker_cache(ids)
        _keep_floor(ids, here=True)


def _make_profile(choice: str, base_url: str, api_key: str, wallet_server: dict | None,
                  pay_coin: str | None = None) -> tuple[Any, str | None]:
    refusal = _profile_refusal()
    if refusal:
        return None, refusal
    from hermes_cli import profiles

    folder = profiles.get_profile_dir(PROFILE)
    if folder.exists():
        if not _is_our_profile(_read_yaml(folder / "config.yaml")):
            return None, NOT_OURS_LINE
    else:
        try:
            folder = profiles.create_profile(PROFILE, seed_model=False)
        except FileExistsError:
            return None, NOT_OURS_LINE
    global _main_home_ok
    _copy_lines.clear()
    drops = []
    copy = _other_copy(folder)
    if copy is None:
        _install_self(folder)
    else:
        if _settle_copy(copy, f"The Hermes profile {PROFILE}", f"hermes -p {PROFILE} plugins update"):
            drops.append(folder)
        elif _own_copy_there(folder):
            try:
                _install_self(folder)
            except Exception as exc:
                logger.warning("shinjuku-ai: could not refresh this setup's earlier plugin copy: %s", type(exc).__name__)
                _copy_lines.append(f"This setup could not finish updating its own earlier plugin files in the Hermes "
                                   f"profile {PROFILE} (in plugins/model-providers/{PLUGIN_NAME}). Run this setup step "
                                   "again to finish it.")
    try:
        main_home = profiles.get_profile_dir("default")
        copy = _other_copy(main_home)
        if copy is None:
            _main_home_ok = _install_in_main_home()
        else:
            _main_home_ok = copy[2] != UNREADABLE_MANIFEST
            if _settle_copy(copy, "Your main Hermes profile", "hermes plugins update"):
                drops.append(main_home)
            elif _own_copy_there(main_home):
                _install_in_main_home()
    except Exception as exc:
        logger.warning("shinjuku-ai: the main Hermes profile's plugin copy was not checked: %s", type(exc).__name__)
        _main_home_ok = False
    wanted = list(drops)
    if drops:
        try:
            homes = [folder, profiles.get_profile_dir("default")]
            _strict_read(homes)
            kept = [os.path.realpath(path) for home in homes for _name, _nested, path in _plugin_copies(str(home), fresh=True)
                    if not (_own_copy_there(home) and os.path.normcase(os.path.normpath(path)) == os.path.normcase(
                        os.path.normpath(os.path.join(str(home), "plugins", "model-providers", PLUGIN_NAME))))]
        except Exception:
            drops = []
    for home in drops:
        _drop_own_copy(home, kept)
    for home in wanted:
        if os.path.lexists(os.path.join(str(home), "plugins", "model-providers", PLUGIN_NAME)):
            where = f"The Hermes profile {PROFILE}" if home is folder else "Your main Hermes profile"
            _copy_lines.append(f"{where} still has this setup's earlier plugin folder plugins/model-providers/{PLUGIN_NAME} "
                               "beside the Shinjuku private AI plugin it uses; setup left it as it is (a link, other files "
                               "in it, or a folder it could not read). Delete that folder so Hermes lists the plugin once.")
    with _profile_scope(folder):
        _apply(choice, base_url, api_key, wallet_server, pay_coin)
    return folder, None


LOCAL_URL = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})(?:/chat)?/v1")


def _chat_address(base_url: str) -> str:
    url = base_url.rstrip("/")
    return url[: -len("/v1")] + "/chat/v1" if LOCAL_URL.fullmatch(url) and not url.endswith("/chat/v1") else url


def _plain_address(base_url: str) -> str:
    url = base_url.rstrip("/")
    return url[: -len("/chat/v1")] + "/v1" if LOCAL_URL.fullmatch(url) and url.endswith("/chat/v1") else url


def _list_unread_body(exc: Exception) -> bool:
    try:
        body = json.loads(exc.read().decode("utf-8"))
    except Exception:
        return False
    error = body.get("error") if isinstance(body, dict) else None
    return isinstance(error, dict) and error.get("code") == "inference_model_list_unread"


def _profile_address(base_url: str, api_key: str, *, setup: bool = False) -> str:
    plain = _plain_address(base_url)
    chat = _chat_address(plain)
    for wait in (5, SEND_LOOKUP_TIMEOUT_S + 2):
        try:
            _local_get(chat, "/models", api_key, wait, setup=setup)
            return chat
        except urllib.error.HTTPError as exc:
            return chat if exc.code == 503 and _list_unread_body(exc) else plain
        except (TimeoutError, socket.timeout):
            continue
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                continue
            return plain
        except Exception:
            return plain
    return plain


def setup_from_wallet(request: Any) -> dict:
    if not isinstance(request, dict):
        return {"ok": False, "code": "bad_request", "say": "The wallet sent Hermes no setup request."}
    model, base_url, api_key = request.get("model"), request.get("baseUrl"), request.get("apiKey")
    wallet_server = request.get("walletServer")
    if not isinstance(model, str) or not model:
        return {"ok": False, "code": "bad_request", "say": "The wallet sent Hermes no private model to use."}
    port = LOCAL_URL.fullmatch(base_url) if isinstance(base_url, str) else None
    if port is None or int(port.group(1)) > 65535:
        return {"ok": False, "code": "bad_request", "say": "The private AI address must be the wallet's own address on this computer."}
    base_url = _plain_address(base_url)
    if not isinstance(api_key, str) or not re.fullmatch(r"\S{16,}", api_key):
        return {"ok": False, "code": "bad_request", "say": "The wallet sent no usable key for its private AI address."}
    if wallet_server is not None and not isinstance(wallet_server, dict):
        return {"ok": False, "code": "bad_request", "say": "The wallet's tool entry for Hermes was not readable."}
    pay_coin = request.get("payCoin")
    if pay_coin is not None and pay_coin not in (COIN_SHINJUKU, COIN_USDC):
        return {"ok": False, "code": "bad_request", "say": "The wallet sent Hermes a coin to pay the private AI in that it does not know."}
    try:
        offered = _read_catalog(base_url, api_key, 15, sync=False, setup=True)
    except Exception:
        return {"ok": False, "code": "model_list_unread",
                "say": "Hermes could not read the private model list from your wallet just now. Run the wallet's setup "
                       "step for Hermes again."}
    own_id = request.get("modelId")
    if model not in offered and isinstance(own_id, str) and own_id in offered:
        model = own_id
    if model not in offered:
        return {"ok": False, "code": "bad_request", "say": f"{_plain_name(model)} is not one of the private models offered right now."}
    try:
        if "walletServer" not in request:
            from hermes_cli.config import load_config

            servers = load_config().get("mcp_servers")
            found = servers.get(WALLET_SERVER) if isinstance(servers, dict) else None
            wallet_server = found if isinstance(found, dict) else None
        folder, refusal = _make_profile(model, _profile_address(base_url, api_key, setup=True), api_key, wallet_server, pay_coin)
    except Exception as exc:
        return {"ok": False, "code": "hermes_failed", "say": f"Hermes could not make the profile ({type(exc).__name__})."}
    if refusal:
        say = (f"A Hermes profile named \"{PROFILE}\" already exists and Shinjuku did not make it, so nothing was changed. "
               "Rename or delete that profile in Hermes, then run the wallet's setup step for Hermes again.") \
            if refusal == NOT_OURS_LINE else refusal
        return {"ok": False, "code": "profile_not_ours", "say": say}
    lines = ([] if _main_home_ok else [MAIN_HOME_SKIPPED_LINE]) + list(_copy_lines)
    if lines and _main_home_ok:
        lines.insert(0, "The main Hermes profile also has the Shinjuku plugin files (no key and no setting).")
    return {"ok": True, "profile": PROFILE, "folder": str(folder), **({"say": " ".join(lines)} if lines else {})}


def _pick_model(offered: list[str], default: str) -> str:
    with _catalog_lock:
        rows = {model: dict(_catalog["rows"].get(model) or {}) for model in offered}
    numbers = [rows[model].get("number") for model in offered]
    if all(numbers) and len(set(numbers)) == len(numbers):
        listed = sorted(zip(numbers, offered))
    else:
        listed = list(enumerate(offered, 1))
    print("Pick the private model:")
    for number, model in listed:
        print(f"  {number}. {rows[model].get('name') or model}")
    default_number = next(number for number, model in listed if model == default)
    for _try in range(3):
        picked = input(f"Number or name [{default_number}]: ").strip().lower() if os.isatty(0) else ""
        if not picked:
            return default
        if picked.lstrip("#").isdigit():
            found = [model for number, model in listed if number == int(picked.lstrip("#"))]
        else:
            found = [model for _number, model in listed
                     if any((rows[model].get(key) or "").lower().startswith(picked) for key in ("short", "name"))
                     or model.lower() == picked]
        if len(found) == 1:
            return found[0]
        print("That names no single model. Type one number or one name from the list.")
    return None


def configure(config: dict, current_model: str | None, args: Any) -> None:
    from hermes_cli.config import load_config
    from hermes_cli.model_setup import note_setup_failure

    here_cfg = load_config()
    in_place = _is_our_profile(here_cfg) and _home_is_profile()
    refusal = None if in_place else _profile_refusal()
    if refusal:
        print(refusal)
        note_setup_failure("auth")
        return
    launch = _wallet_launch()
    if launch is None:
        print(NO_WALLET_LINE)
        note_setup_failure("auth")
        return
    print("Starting the private AI of your Shinjuku wallet (this can take a minute)...")
    answer = _start_wallet_ai(launch)
    if not answer.get("ok") or not answer.get("apiKey"):
        detail = str(answer.get("detail") or "it did not start")
        if answer.get("apiKey"):
            detail = detail.replace(str(answer["apiKey"]), "[key]")
        print(f"The private AI did not start: {detail}")
        tor_cause = answer.get("torOff") is not True and re.search(r"\btor\b", detail, re.IGNORECASE)
        print(TOR_LINE if tor_cause else STOPPED_LINE)
        note_setup_failure("auth")
        return
    base_url, api_key = _plain_address(str(answer.get("baseUrl") or LOCAL_BASE_URL)), str(answer["apiKey"])
    if answer.get("torOff") is True:
        print(TOR_OFF_LINE)
    try:
        offered = _read_catalog(base_url, api_key, 15, sync=in_place)
    except Exception:
        offered = []
    if not offered:
        print("Hermes could not read the private model list from your wallet just now, so Hermes was not set to "
              "Shinjuku.")
        print(f"The private AI address still runs on this computer. To stop it, run shinjuku{CMD} infer stop.")
        print("Run hermes model again.")
        note_setup_failure("auth")
        return
    model_cfg = here_cfg.get("model") if isinstance(here_cfg.get("model"), dict) else {}
    last = current_model if current_model and (in_place or model_cfg.get("provider") == PROVIDER) else None
    if last is None and not in_place:
        last = _saved_profile_model()
    if last and last not in offered:
        print(f"Your last model, {_plain_name(last)}, is not offered right now." + (" Pick another." if len(offered) > 1 else ""))
    choice = last if last in offered else offered[0]
    if len(offered) > 1:
        choice = _pick_model(offered, choice)
        if choice is None:
            print("No model was picked, so nothing changed. Run hermes model again to pick one.")
            return
    pay_coin = None
    coin_row = _shinjuku_row(answer)
    if coin_row is not None:
        saved_cfg = here_cfg if in_place else None
        if saved_cfg is None:
            try:
                from hermes_cli import profiles

                saved_cfg = _read_yaml(profiles.get_profile_dir(PROFILE) / "config.yaml")
            except Exception:
                saved_cfg = None
        pay_coin = _ask_pay_coin(coin_row, _saved_pay_coin(saved_cfg))
    servers = here_cfg.get("mcp_servers") if isinstance(here_cfg.get("mcp_servers"), dict) else {}
    wallet_server = servers.get(WALLET_SERVER) if isinstance(servers.get(WALLET_SERVER), dict) else None
    profile_url = _profile_address(base_url, api_key)
    if in_place:
        _apply(choice, profile_url, api_key, wallet_server, pay_coin)
    else:
        _folder, refusal = _make_profile(choice, profile_url, api_key, wallet_server, pay_coin)
        if refusal:
            print(refusal)
            note_setup_failure("auth")
            return
        if not _main_home_ok:
            print(MAIN_HOME_SKIPPED_LINE)
        for copy_line in _copy_lines:
            print(copy_line)
    print(f"Hermes now uses {_plain_name(choice)} through your Shinjuku wallet. Each answer is paid from your private balance.")
    if pay_coin == COIN_SHINJUKU:
        print(_coin_paid_line(coin_row))
    if in_place:
        print(COST_LINE)
    line = _caps_line(answer.get("caps"), answer.get("limits"))
    if line:
        print(line)
    if in_place:
        print(WEB_SEARCH_OFF_LINE)
    else:
        for line in PROFILE_LINES:
            print(line)
        if wallet_server is None:
            print(f"To use your Shinjuku wallet's tools in that profile too, run: {PLUGIN_INSTALL_LINE}")


def _saved_profile_model() -> str | None:
    try:
        from hermes_cli import profiles

        cfg = _read_yaml(profiles.get_profile_dir(PROFILE) / "config.yaml")
    except Exception:
        return None
    model_cfg = cfg.get("model") if _is_our_profile(cfg) and isinstance(cfg.get("model"), dict) else {}
    saved = model_cfg.get("default")
    return saved if model_cfg.get("provider") == PROVIDER and isinstance(saved, str) and saved else None


def _profile_scope(home: Any):
    from agent.runtime_scope import bind_profile_scope

    return bind_profile_scope(home, hydrate_secrets=False)


NEW_TURN_HEADER = "X-Shinjuku-New-Turn"
KEY_HEADER = "Idempotency-Key"
STREAM_FIELDS = ("stream", "stream_options")
TURN_FIELDS = ("max_tokens", "reasoning_effort")
PAID_ROUTES = ("/chat/completions", "/responses")
TURNS_KEEP = 512
_turns: "OrderedDict[str, dict]" = OrderedDict()
_turns_lock = threading.Lock()
_keyed_caps: "OrderedDict[str, int]" = OrderedDict()
OWN_PINS_KEEP = 16384
_keyed_own: "OrderedDict[str, tuple[str, list]]" = OrderedDict()
_pending: "weakref.WeakKeyDictionary[Any, dict]" = weakref.WeakKeyDictionary()
NOTHING_PAID = re.compile(r"^nothing was paid\b", re.IGNORECASE)
ANSWER_NOT_KEPT = re.compile(r"Asking again is a new question and pays again\.")


def _body_digest(body: dict) -> str:
    kept = {name: value for name, value in body.items() if name not in STREAM_FIELDS and name not in TURN_FIELDS}
    text = json.dumps(kept, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


OWN_WORDS_FILE = "hermes-own-words.json"
OWN_WORDS_KEEP = 4096
OWN_ANSWER_HEAD = "Shinjuku: "
OWN_LEAD_HEAD = "Shinjuku wallet: "
OWN_READ_MAX = 1 << 20
OWN_STOP_NOTE = ("The previous request was stopped by the user. Do not continue or answer it; answer only the newest "
                 "message.")
_own_lock = threading.Lock()
_own: dict = {"stamp": None, "keys": OrderedDict(), "fixed": None}


def _own_key(kind: str, text: str) -> str:
    return f"{kind}:{hashlib.sha256(text.encode('utf-8')).hexdigest()[:32]}"


def _fixed_own() -> frozenset:
    if _own["fixed"] is None:
        _own["fixed"] = frozenset(_own_key("answer", OWN_ANSWER_HEAD + line) for line in (
            NOT_RUNNING_LINE, SLOW_START_LINE, NOT_HERE_LINE, USER_STOP_LINE, SEND_LIST_UNREAD_LINE))
    return _own["fixed"]


OWN_LOCK_WAIT_S = 0.5


@contextlib.contextmanager
def _own_file_lock(path: str):
    with open(path + ".lock", "a+b") as handle:
        if os.name == "nt":
            import msvcrt

            def take() -> None:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

            def give() -> None:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def take() -> None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            def give() -> None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        until = time.monotonic() + OWN_LOCK_WAIT_S
        while True:
            try:
                take()
                break
            except OSError:
                if time.monotonic() >= until:
                    raise
                time.sleep(0.02)
        try:
            yield
        finally:
            give()


def _own_load(path: str, force: bool = False) -> None:
    try:
        info = os.stat(path)
    except OSError:
        return
    stamp = (info.st_mtime_ns, info.st_size)
    if stamp == _own["stamp"] and not force:
        return
    try:
        with open(path, encoding="utf-8") as file:
            keys = json.load(file).get("keys")
    except Exception:
        return
    if isinstance(keys, list):
        merged = OrderedDict((key, True) for key in keys if isinstance(key, str))
        for key in _own["keys"]:
            merged.setdefault(key, True)
        _own["keys"] = merged
    _own["stamp"] = stamp


def _own_keys() -> set:
    try:
        path = os.path.join(_wallet_home(), OWN_WORDS_FILE)
        info = os.stat(path)
        with _own_lock:
            stale = (info.st_mtime_ns, info.st_size) != _own["stamp"]
        if stale:
            with _own_file_lock(path):
                with _own_lock:
                    _own_load(path)
    except Exception:
        pass
    with _own_lock:
        return set(_fixed_own()) | set(_own["keys"])


def _remember_own(kind: str, text: str) -> None:
    try:
        key = _own_key(kind, text)
        if key in _fixed_own():
            return
        with _own_lock:
            _own["keys"].pop(key, None)
            _own["keys"][key] = True
        path = os.path.join(_wallet_home(), OWN_WORDS_FILE)
        with _own_file_lock(path):
            with _own_lock:
                _own_load(path, force=True)
                _own["keys"].move_to_end(key)
                while len(_own["keys"]) > OWN_WORDS_KEEP:
                    _own["keys"].popitem(last=False)
                keys = list(_own["keys"])
            part = f"{path}.{os.getpid()}.{threading.get_ident()}.part"
            with open(part, "w", encoding="utf-8") as file:
                json.dump({"keys": keys}, file)
            os.replace(part, path)
            info = os.stat(path)
            with _own_lock:
                _own["stamp"] = (info.st_mtime_ns, info.st_size)
    except Exception as error:
        logger.info("shinjuku: the AI answer's own words were not written to the wallet home: %s", type(error).__name__)


def _remember_answer(raw: bytes, sse: bool) -> None:
    try:
        block, parts = None, []
        if sse:
            for line in raw.split(b"\n"):
                line = line.rstrip(b"\r")
                if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                    continue
                event = json.loads(line[5:].strip())
                choices = event.get("choices") if isinstance(event, dict) else None
                if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                    delta = choices[0].get("delta")
                    if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                        parts.append(delta["content"])
                if isinstance(event, dict) and isinstance(event.get("shinjuku"), dict):
                    block = event["shinjuku"]
            content = "".join(parts)
        else:
            answer = json.loads(raw)
            block = answer.get("shinjuku")
            content = answer["choices"][0]["message"]["content"]
        if not isinstance(block, dict) or not isinstance(content, str):
            return
        if block.get("refused") is True and content.startswith(OWN_ANSWER_HEAD):
            _remember_own("answer", content)
        notices = block.get("notices")
        if isinstance(notices, list) and notices and all(isinstance(text, str) for text in notices):
            lead = f"{OWN_LEAD_HEAD}{' '.join(notices)}\n\n"
            if content.startswith(lead):
                _remember_own("lead", lead)
    except Exception:
        return


def _own_text(content: Any) -> str | None:
    if isinstance(content, str):
        return content
    if (isinstance(content, list) and len(content) == 1 and isinstance(content[0], dict)
            and content[0].get("type") == "text" and isinstance(content[0].get("text"), str)):
        return content[0]["text"]
    return None


def _own_ops(body: dict) -> list:
    messages = body.get("messages")
    if not isinstance(messages, list):
        return []
    keys, ops = None, []
    for index, item in enumerate(messages):
        text = None
        if isinstance(item, dict) and item.get("role") == "assistant" and not item.get("tool_calls"):
            text = _own_text(item.get("content"))
        if text is None or not text.startswith((OWN_ANSWER_HEAD, OWN_LEAD_HEAD)):
            continue
        if keys is None:
            keys = _own_keys()
        if text == OWN_ANSWER_HEAD + USER_STOP_LINE:
            ops.append([index, -1])
            continue
        if _own_key("answer", text) in keys:
            ops.append([index, 0])
            continue
        end = text.find("\n\n") if text.startswith(OWN_LEAD_HEAD) else -1
        while end > 0:
            if _own_key("lead", text[: end + 2]) in keys:
                ops.append([index, 0] if end + 2 == len(text) else [index, end + 2])
                break
            end = text.find("\n\n", end + 1)
    return ops


def _with_own_ops(body: dict, ops: list) -> dict:
    messages = body.get("messages")
    if not ops or not isinstance(messages, list):
        return body
    messages = list(messages)
    for index, cut in sorted(ops, reverse=True):
        item = messages[index] if isinstance(index, int) and 0 <= index < len(messages) else None
        text = _own_text(item.get("content")) if isinstance(item, dict) and item.get("role") == "assistant" \
            and not item.get("tool_calls") else None
        if text is None or not text.startswith((OWN_ANSWER_HEAD, OWN_LEAD_HEAD)) or not isinstance(cut, int) \
                or not -1 <= cut < len(text) or (cut == -1 and text != OWN_ANSWER_HEAD + USER_STOP_LINE):
            return body
        if cut == -1:
            messages[index] = {"role": "system", "content": OWN_STOP_NOTE}
        elif cut == 0:
            del messages[index]
        else:
            content = item["content"]
            rest = text[cut:]
            messages[index] = {**item, "content": rest if isinstance(content, str) else [{**content[0], "text": rest}]}
    notes = sum(1 for _, cut in ops if cut == -1)
    left, cut_leads = sum(1 for _, cut in ops if cut == 0), sum(1 for _, cut in ops if cut > 0)
    logger.info("shinjuku: the history of this AI step goes without %d of our own answers and %d of our leads, "
                "with %d stop notes", left, cut_leads, notes)
    return {**body, "messages": messages}


def _trim_keyed_own() -> None:
    if len(_keyed_own) <= OWN_PINS_KEEP:
        return
    open_keys = {turn["key"] for turn in _turns.values() if not turn["done"] and turn["key"]}
    for key in [key for key in _keyed_own if key not in open_keys][: len(_keyed_own) - OWN_PINS_KEEP]:
        del _keyed_own[key]


def _trim_turns() -> None:
    if len(_turns) <= TURNS_KEEP:
        return
    for digest in [digest for digest, turn in _turns.items() if turn["done"]][: len(_turns) - TURNS_KEEP]:
        del _turns[digest]


def _cut_cap(body: dict, limit: int | None = None) -> dict:
    asked = body.get("max_tokens")
    if isinstance(asked, float) and asked.is_integer():
        asked = int(asked)
    if not isinstance(asked, int) or isinstance(asked, bool):
        return body
    if limit is None:
        row = _model_row(body.get("model"))
        limit = _capped(RETRY_MAX_TOKENS, row["max_output"] if row else None)
    return {**body, "max_tokens": limit} if asked > limit else body


def _key_request(request: Any) -> tuple[bytes | None, tuple[int, str, str] | None]:
    new_turn = request.headers.pop(NEW_TURN_HEADER, None) is not None
    if request.method != "POST" or not request.url.path.endswith(PAID_ROUTES):
        return None, None
    if KEY_HEADER in request.headers:
        try:
            keyed = json.loads(request.content)
        except Exception:
            return None, None
        if not isinstance(keyed, dict):
            return None, None
        key = request.headers[KEY_HEADER]
        with _turns_lock:
            first = _keyed_caps.get(key)
        cut = _cut_cap(keyed, first)
        sent_cap = cut.get("max_tokens")
        if isinstance(sent_cap, float) and sent_cap.is_integer():
            sent_cap = int(sent_cap)
        if isinstance(sent_cap, int) and not isinstance(sent_cap, bool) and first is None:
            with _turns_lock:
                winner = _keyed_caps.setdefault(key, sent_cap)
                while len(_keyed_caps) > TURNS_KEEP:
                    _keyed_caps.popitem(last=False)
            if winner != sent_cap:
                cut = _cut_cap(keyed, winner)
        with _turns_lock:
            pin = _keyed_own.get(key)
        cut = _with_own_ops(cut, pin[1] if pin and pin[0] == _body_digest(keyed) else [])
        if cut is keyed:
            return None, None
        return json.dumps(cut, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), None
    try:
        body = json.loads(request.content)
    except Exception:
        return None, None
    if not isinstance(body, dict):
        return None, None
    digest = _body_digest(body)
    with _turns_lock:
        turn = _turns.get(digest)
        again = turn is not None and not turn["done"]
    sent = body
    if not again:
        refusal = _model_refusal(body.get("model"), for_send=True)
        if refusal is not None:
            if refusal[1] == "shinjuku_model_list_unread" and _address_down(str(request.url)):
                if _start_after_restart(str(request.url)):
                    refusal = _model_refusal(body.get("model"), for_send=True)
                else:
                    refusal = (503, NOT_RUNNING_CODE, SLOW_START_LINE if _start_state["slow"] else NOT_RUNNING_LINE)
            if refusal is not None:
                return None, refusal
        body = _cut_cap(body)
    with _turns_lock:
        turn = _turns.pop(digest, None)
        if turn is None or turn["done"]:
            turn = {"key": f"hermes-{uuid.uuid4().hex}" if new_turn else None, "done": False,
                    "fields": {name: body[name] for name in TURN_FIELDS if name in body}}
        _turns[digest] = turn
        _trim_turns()
    if "own" not in turn:
        ops = _own_ops(body)
        with _turns_lock:
            turn.setdefault("own", ops)
    if turn["key"]:
        request.headers[KEY_HEADER] = turn["key"]
        if turn["own"]:
            with _turns_lock:
                _keyed_own.setdefault(turn["key"], (digest, turn["own"]))
                _trim_keyed_own()
    _pending[request] = turn
    kept = dict(body)
    for name in TURN_FIELDS:
        kept.pop(name, None)
    kept.update(turn["fields"])
    kept = _with_own_ops(kept, turn["own"])
    if kept == sent:
        return None, None
    return json.dumps(kept, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), None


CHAT_HEADER = "X-Shinjuku-Chat"
CHATS_KEEP = 256
_coin_chats: "OrderedDict[str, dict]" = OrderedDict()


def _chat_key(context: dict) -> str | None:
    scope = context.get("cache_scope_id") or context.get("session_id")
    if not isinstance(scope, str) or not scope:
        return None
    return hashlib.sha256(scope.encode("utf-8")).hexdigest()[:32]


def _coin_chat(chat: str) -> dict:
    state = _coin_chats.pop(chat, None) or {"turn": None, "armed": None, "usdc": False, "told": False}
    _coin_chats[chat] = state
    while len(_coin_chats) > CHATS_KEEP:
        _coin_chats.popitem(last=False)
    return state


def _coin_header(request: Any, chat: str, new_turn: bool) -> str | None:
    request.headers.pop(COIN_HEADER, None)
    if request.method != "POST" or not request.url.path.endswith(PAID_ROUTES):
        return None
    digest = None
    if new_turn:
        try:
            body = json.loads(request.content)
            digest = _body_digest(body) if isinstance(body, dict) else None
        except Exception:
            digest = None
    offered = _coin_state_now()
    with _turns_lock:
        state = _coin_chat(chat)
        if new_turn:
            state["usdc"] = digest is not None and digest == state["armed"]
            state["armed"] = None
            state["turn"] = digest
        if offered in COIN_GONE_LINES:
            if state["told"]:
                return None
            state["told"] = True
            return COIN_GONE_LINES[offered]
        if offered == COIN_ROW:
            state["told"] = False
        usdc = state["usdc"]
    if not usdc:
        request.headers[COIN_HEADER] = COIN_SHINJUKU
    return None


def _coin_refusal(response: Any, request: Any, chat: str) -> Any:
    try:
        response.read()
        error = (response.json() or {}).get("error") or {}
        code = str(error.get("code") or "") if isinstance(error, dict) else ""
    except Exception:
        return response
    line = COIN_REFUSAL_LINES.get(code)
    if line is None:
        return response
    with _turns_lock:
        state = _coin_chat(chat)
        state["armed"] = state["turn"]
    response.close()
    return httpx.Response(400, json={"error": {"message": line, "type": "invalid_request_error", "code": code}},
                          request=request)


class _NotHereTransport(httpx.BaseTransport):

    def handle_request(self, request: Any) -> Any:
        return _not_running(request, NOT_HERE_LINE, NOT_HERE_CODE)


def _not_here_client(**client_kwargs: Any) -> Any:
    import openai

    return openai.OpenAI(api_key=str(client_kwargs.get("api_key") or "") or "none",
                         base_url=str(client_kwargs.get("base_url") or "") or LOCAL_BASE_URL, max_retries=0,
                         http_client=httpx.Client(trust_env=False, transport=_NotHereTransport()))


class _WalletTransport(httpx.BaseTransport):

    def __init__(self, pay_coin: str) -> None:
        self._inner = httpx.HTTPTransport()
        self._coin = pay_coin

    @property
    def _shinjuku(self) -> bool:
        return self._coin == COIN_SHINJUKU

    def handle_request(self, request: Any) -> Any:
        if not _installed_here():
            return _not_running(request, NOT_HERE_LINE, NOT_HERE_CODE)
        chat = request.headers.pop(CHAT_HEADER, None) or ""
        if not _is_wallet_url(str(request.url)):
            for name in WALLET_ONLY_HEADERS:
                request.headers.pop(name, None)
            return self._inner.handle_request(request)
        if request.method == "POST" and request.url.path.endswith(PAID_ROUTES) and _stopped():
            return _not_running(request, USER_STOP_LINE, USER_STOP_CODE)
        if self._coin == COIN_SETTING_UNREAD and request.method == "POST" and request.url.path.endswith(PAID_ROUTES):
            self._coin = _pay_coin_now()
        if self._shinjuku:
            gone = _coin_header(request, chat, NEW_TURN_HEADER in request.headers)
            if gone is not None:
                request.headers.pop(NEW_TURN_HEADER, None)
                return httpx.Response(400, json={"error": {"message": gone, "type": "invalid_request_error",
                                                           "code": COIN_GONE_CODE}}, request=request)
        else:
            request.headers.pop(COIN_HEADER, None)
            if self._coin == COIN_SETTING_UNREAD:
                request.headers[COIN_HEADER] = COIN_SETTING_UNREAD
        content, refusal = _key_request(request)
        if refusal is not None:
            status, code, text = refusal
            if code == NOT_RUNNING_CODE:
                return _not_running(request, text)
            if code == "shinjuku_model_list_unread":
                return _not_running(request, SEND_LIST_UNREAD_LINE, code)
            return httpx.Response(status, json={"error": {"message": text, "type": "invalid_request_error", "code": code}},
                                  request=request)
        if content is not None:
            headers = request.headers.copy()
            headers.pop("content-length", None)
            request = httpx.Request(request.method, request.url, headers=headers, content=content,
                                    extensions=request.extensions)
        try:
            response = self._inner.handle_request(request)
            if self._shinjuku and response.status_code in (400, 402):
                return _coin_refusal(response, request, chat)
            return response
        except httpx.ConnectError:
            if _start_after_restart(str(request.url)):
                try:
                    response = self._inner.handle_request(request)
                    if self._shinjuku and response.status_code in (400, 402):
                        return _coin_refusal(response, request, chat)
                    return response
                except httpx.ConnectError:
                    pass
            if _stopped():
                return _not_running(request, USER_STOP_LINE, USER_STOP_CODE)
            return _not_running(request)

    def close(self) -> None:
        self._inner.close()


SSE_END = re.compile(rb"\n\r?\ndata: \[DONE\]\r?\n\r?\n")


class _AnswerRead(httpx.SyncByteStream):

    def __init__(self, stream: Any, turn: dict | None, length: int | None, sse: bool) -> None:
        self._stream, self._turn, self._length, self._sse = stream, turn, length, sse
        self._read, self._tail = 0, b"\n\n"
        self._words: bytearray | None = bytearray()

    def _whole(self) -> None:
        if self._turn is not None:
            self._turn["done"] = True
        if self._words is not None:
            words, self._words = bytes(self._words), None
            _remember_answer(words, self._sse)

    def __iter__(self):
        for chunk in self._stream:
            self._read += len(chunk)
            if self._words is not None:
                self._words += chunk
                if len(self._words) > OWN_READ_MAX:
                    self._words = None
            seen = self._tail + chunk
            tail = seen[-32:]
            start = tail.find(b"\n")
            self._tail = tail[start:] if start >= 0 else b""
            if (self._sse and SSE_END.search(seen)) or (self._length is not None and self._read >= self._length):
                self._whole()
            yield chunk
        if not self._sse:
            self._whole()

    def close(self) -> None:
        self._stream.close()


def _watch_response(response: Any) -> None:
    turn = _pending.pop(response.request, None)
    request = response.request
    if (200 <= response.status_code < 300 and not response.headers.get(NOT_SENT_HEADER) and request.method == "POST"
            and request.url.path.endswith(PAID_ROUTES) and _is_wallet_url(str(request.url))):
        refused = bool(response.headers.get("x-shinjuku-refused"))
        if refused and turn is not None:
            turn["done"] = True
        length = response.headers.get("content-length")
        sse = "text/event-stream" in str(response.headers.get("content-type") or "").lower()
        response.stream = _AnswerRead(response.stream, None if refused else turn,
                                      int(length) if str(length or "").isdigit() else None, sse)
        return
    if turn is None:
        return
    if response.headers.get(NOT_SENT_HEADER):
        return
    if response.headers.get("x-shinjuku-refused"):
        turn["done"] = True
        return
    if 200 <= response.status_code < 300:
        length = response.headers.get("content-length")
        sse = "text/event-stream" in str(response.headers.get("content-type") or "").lower()
        response.stream = _AnswerRead(response.stream, turn, int(length) if str(length or "").isdigit() else None, sse)
        return
    if response.status_code == 402:
        return
    try:
        response.read()
        message = str(((response.json() or {}).get("error") or {}).get("message") or "")
    except Exception:
        return
    if NOTHING_PAID.search(message) or (response.status_code == 409 and ANSWER_NOT_KEPT.search(message)):
        turn["done"] = True


WALLET_REFUSAL_STATUSES = (402, 429)
WALLET_REFUSAL_VERDICT = {"reason": "unknown", "retryable": False, "should_compress": False,
                          "should_rotate_credential": False, "should_fallback": False}
NOT_RUNNING_CODE = "shinjuku_ai_not_running"
NOT_SENT_HEADER = "x-shinjuku-not-sent"
NOT_RUNNING_LINE = ("The private AI of your Shinjuku wallet is not running on this computer and did not start, so "
                    "nothing was sent or paid. Only you can do this (the AI cannot do it for you): run "
                    f"{START_LINE} in a terminal, then send your message again.")
SLOW_START_LINE = ("Your Shinjuku wallet's private connection (Tor) was slow to start, so nothing was sent or paid. "
                   "Send your message again: Shinjuku starts it again.")
SLOW_START_STAGES = ("not_listening_stopped", "not_listening_other_start", "not_listening_not_stopped",
                     "not_launched_out_of_time")


NOT_HERE_CODE = "shinjuku_ai_not_in_this_profile"
NOT_HERE_LINE = (f"Shinjuku's private AI is not set up in this Hermes profile, so nothing was sent or paid. Use the "
                 f"Hermes profile {PROFILE} for it.")
STOP_FILE = "ai-stop.json"
USER_STOP_CODE = "shinjuku_stopped_by_user"
USER_STOP_LINE = ("Stopped. No new AI step is paid. To go on, type a new message (in Hermes in a terminal: type "
                  "/shinjuku-ask with nothing after it first).")
HOME_FOLDER = ".shinjuku-shield"
OLDER_HOME_FOLDER = ".carbon-shielded-wallet"


def _holds_wallet(folder: str) -> bool:
    if os.path.isfile(os.path.join(folder, "config.json")):
        return True
    try:
        return any(entry.is_dir() and os.path.isfile(os.path.join(entry.path, "wallet.json")) for entry in os.scandir(folder))
    except OSError:
        return False


def _wallet_home() -> str:
    try:
        from hermes_cli.config import load_config

        servers = load_config().get("mcp_servers")
        entry = servers.get(WALLET_SERVER) if isinstance(servers, dict) else None
        env = entry.get("env") if isinstance(entry, dict) else None
        home = env.get("SHIELDED_WALLET_HOME") if isinstance(env, dict) else None
        if isinstance(home, str) and home.strip():
            return os.path.abspath(os.path.expanduser(home.strip()))
    except Exception:
        pass
    home = os.environ.get("SHIELDED_WALLET_HOME", "").strip()
    if home:
        return os.path.abspath(os.path.expanduser(home))
    current = os.path.join(os.path.expanduser("~"), HOME_FOLDER)
    older = os.path.join(os.path.expanduser("~"), OLDER_HOME_FOLDER)
    return older if not _holds_wallet(current) and _holds_wallet(older) else current


def _stopped() -> bool:
    try:
        return os.path.exists(os.path.join(_wallet_home(), STOP_FILE))
    except Exception:
        return False


def _not_running(request: Any, line: str = NOT_RUNNING_LINE, code: str = NOT_RUNNING_CODE) -> Any:
    error = {"message": line, "type": "api_error", "code": code}
    headers = {NOT_SENT_HEADER: "1"}
    if request.method != "POST" or not request.url.path.endswith("/chat/completions"):
        return httpx.Response(503, json={"error": error}, headers=headers, request=request)
    try:
        body = json.loads(request.content)
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    model = body.get("model") if isinstance(body.get("model"), str) and body.get("model") else PROVIDER
    head = {"id": f"chatcmpl-refused-{uuid.uuid4().hex[:16]}",
            "created": int(time.time()), "model": model}
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    shinjuku = {"refused": True, "paid_atomic": "0", "http_status": 503, "error": error}
    text = f"{OWN_ANSWER_HEAD}{line}"
    _remember_own("answer", text)
    if body.get("stream") is not True:
        answer = {**head, "object": "chat.completion", "usage": usage, "shinjuku": shinjuku,
                  "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "logprobs": None,
                               "finish_reason": "stop"}]}
        return httpx.Response(200, json=answer, headers=headers, request=request)
    options = body.get("stream_options")
    with_usage = isinstance(options, dict) and options.get("include_usage") is True
    chunk_head = {**head, "object": "chat.completion.chunk", "system_fingerprint": None}
    extra = {"usage": None} if with_usage else {}

    def chunk(delta: dict, finish: str | None = None) -> dict:
        return {**chunk_head, "choices": [{"index": 0, "delta": delta, "logprobs": None, "finish_reason": finish}], **extra}

    events = [chunk({"role": "assistant", "content": ""}), chunk({"content": text}),
              {**chunk({}, "stop"), "shinjuku": shinjuku}]
    if with_usage:
        events.append({**chunk_head, "choices": [], "usage": usage})
    stream = "".join(f"data: {json.dumps(event, separators=(',', ':'))}\n\n" for event in events) + "data: [DONE]\n\n"
    return httpx.Response(200, content=stream.encode("utf-8"), request=request,
                          headers={**headers, "content-type": "text/event-stream; charset=utf-8"})


def _address_down(url: str) -> bool:
    if not _is_wallet_url(url):
        return False
    try:
        import socket
        from urllib.parse import urlsplit

        parts = urlsplit(url)
        with socket.create_connection((parts.hostname or "127.0.0.1", parts.port or 80), timeout=3):
            return False
    except ConnectionRefusedError:
        return True
    except Exception:
        return False


RESTART_STATUS_TIMEOUT_S = 120
START_AGAIN_S = 60
_start_lock = threading.Lock()
_start_state: dict = {"failed_at": None, "slow": False}


def _start_after_restart(url: str) -> bool:
    _start_state["slow"] = False
    if not _is_wallet_url(url):
        return False
    if _stopped():
        logger.info("shinjuku-ai: the user's Stop holds; the private AI address is not started")
        return False
    with _start_lock:
        if not _address_down(url):
            return True
        failed_at = _start_state["failed_at"]
        if failed_at is not None and time.monotonic() - failed_at < START_AGAIN_S:
            logger.info("shinjuku-ai: a start of the private AI address failed less than %d s ago; not tried again",
                        START_AGAIN_S)
            return False
        started = False
        try:
            started = _try_start(url)
        except Exception as exc:
            logger.warning("shinjuku-ai: the private AI address did not start: %s: %s", type(exc).__name__,
                           str(exc)[:DETAIL_CHARS])
        _start_state["failed_at"] = None if started or _start_state["slow"] else time.monotonic()
        if started:
            with _catalog_lock:
                _catalog["tried"] = None
        return started


DETAIL_CHARS = 200


def _log_detail(answer: dict) -> str:
    text = str(answer.get("detail") or answer.get("say") or answer.get("code") or "no detail")
    if answer.get("apiKey"):
        text = text.replace(str(answer["apiKey"]), "[key]")
    return text[:DETAIL_CHARS]


def _try_start(url: str) -> bool:
    launch = _wallet_launch()
    if launch is None:
        logger.warning("shinjuku-ai: the private AI address is down and no wallet command was found (no wallet entry in "
                       "Hermes's settings, no shinjuku command on PATH)")
        return False
    status = _wallet_json(launch, ["infer", "status"], RESTART_STATUS_TIMEOUT_S)
    last = status.get("last") if isinstance(status.get("last"), dict) else {}
    if status.get("state") == "listening":
        if _address_down(url):
            logger.warning("shinjuku-ai: the wallet says its private AI address listens, but it takes no connection")
            return False
        return True
    if status.get("ok") is not True:
        logger.warning("shinjuku-ai: the wallet's status answer was not ok: %s", _log_detail(status))
        return False
    if last.get("state") == "stopped" and last.get("stoppedBy") != "signal":
        logger.info("shinjuku-ai: the private AI address was stopped by the user (shinjuku infer stop); not started")
        return False
    answer = _start_wallet_ai(launch)
    no_lease = "holds no server lease" in " ".join(str(answer.get(key) or "") for key in ("detail", "error", "say"))
    _start_state["slow"] = answer.get("ok") is not True and not no_lease and (
        answer.get("timedOut") is True or str(answer.get("failedAt") or "") in SLOW_START_STAGES)
    if answer.get("ok") is not True:
        logger.warning("shinjuku-ai: the private AI address did not start: failedAt %s: %s",
                       str(answer.get("failedAt") or "unknown")[:DETAIL_CHARS], _log_detail(answer))
        return False
    if _address_down(url):
        logger.warning("shinjuku-ai: the wallet started its private AI address, but it still takes no connection")
        return False
    logger.info("shinjuku-ai: started the private AI address after a restart")
    return True


def _is_wallet_url(url: str) -> bool:
    url = url.lower()
    for base in _wallet_bases():
        if url == base or url.startswith(base + "/") or url.startswith(base + "?"):
            return True
    return False


def _error_fields(error: Any) -> tuple[str, str]:
    for source in (lambda: getattr(error, "body", None), lambda: getattr(getattr(error, "response", None), "json", lambda: None)()):
        try:
            body = source()
        except Exception:
            continue
        if isinstance(body, dict):
            inner = body.get("error") if isinstance(body.get("error"), dict) else body
            return str(inner.get("code") or ""), str(inner.get("message") or "")
    return "", ""


def _wallet_refusal_verdict(error: Any, *, status_code: Any = None, **_: Any) -> dict | None:
    if status_code not in (*WALLET_REFUSAL_STATUSES, 400, 503):
        return None
    request = getattr(error, "request", None) or getattr(getattr(error, "response", None), "request", None)
    if not _is_wallet_url(str(getattr(request, "url", "") or "")):
        return None
    if status_code in (400, 503):
        code, message = _error_fields(error)
        if status_code == 400 and not message.lower().startswith("nothing was paid"):
            return None
        if status_code == 503 and code != NOT_RUNNING_CODE:
            return None
    return dict(WALLET_REFUSAL_VERDICT)


WALLET_ONLY_HEADERS = (*SCOPE_HEADERS, NEW_TURN_HEADER, COIN_HEADER, CHAT_HEADER)
LOOPBACK_URL = re.compile(r"http://(?:127\.0\.0\.1|localhost):([1-9][0-9]{0,4})(?:/chat)?/v1")


def _to_wallet(base_url: Any) -> bool:
    return isinstance(base_url, str) and bool(base_url) and _is_wallet_url(base_url.strip().rstrip("/"))


def _wallet_bases() -> set[str]:
    named = [LOCAL_BASE_URL, os.environ.get("SHINJUKU_BASE_URL") or ""]
    try:
        from hermes_cli.config import load_config

        model = load_config().get("model") or {}
        named.append(str(model.get("base_url") or "") if isinstance(model, dict) else "")
    except Exception:
        pass
    bases = set()
    for value in named:
        match = LOOPBACK_URL.fullmatch(value.strip().rstrip("/").lower())
        if match and int(match.group(1)) <= 65535:
            bases.update(f"http://{host}:{match.group(1)}{path}" for host in ("127.0.0.1", "localhost") for path in ("/v1", "/chat/v1"))
    return bases


def _keyed_client(**client_kwargs: Any) -> Any:
    import openai

    allowed = {"api_key", "base_url", "default_headers", "default_query", "timeout", "max_retries"}
    kwargs = {name: value for name, value in client_kwargs.items() if name in allowed}
    for name in ("default_headers", "default_query"):
        if kwargs.get(name) is None:
            kwargs.pop(name, None)
    if not isinstance(kwargs.get("max_retries"), int):
        kwargs["max_retries"] = 0
    kwargs["default_headers"] = {**dict(kwargs.get("default_headers") or {}),
                                 **(SCOPE_HEADERS if _to_wallet(kwargs.get("base_url")) else {})}
    if isinstance(kwargs.get("api_key"), str) and kwargs["api_key"]:
        with _catalog_lock:
            _last_client[_home_key()] = (kwargs["api_key"], str(kwargs.get("base_url") or "") or None)
    kwargs["http_client"] = httpx.Client(trust_env=False, transport=_WalletTransport(_pay_coin_now()),
                                         event_hooks={"response": [_watch_response]})
    return openai.OpenAI(**kwargs)


class ShinjukuProfile(ProviderProfile):

    def __init__(self) -> None:
        super().__init__(
            name=PROVIDER,
            aliases=("shinjuku-ai", "shinjuku-private"),
            display_name="Shinjuku private AI",
            description="Private AI paid by your Shinjuku wallet on this computer",
            signup_url="https://shinjukustaition.com",
            api_mode="chat_completions",
            env_vars=("SHINJUKU_API_KEY", "SHINJUKU_BASE_URL"),
            base_url="",
            auth_type="api_key",
            fallback_models=(),
            picker_catalog=_picker_catalog,
            supports_vision=False,
            supports_vision_tool_messages=False,
            default_max_tokens=MAX_TOKENS,
            forwards_max_tokens=True,
            unsupported_response_formats=("json_schema", "json_object", "text"),
            model_setup_flow=configure,
        )

    @property
    def fallback_models(self) -> tuple:
        return _floor_ids()

    @fallback_models.setter
    def fallback_models(self, value: Any) -> None:
        pass

    @property
    def static_models(self) -> tuple:
        return _floor_ids()

    @static_models.setter
    def static_models(self, value: Any) -> None:
        pass

    @property
    def classify_api_error(self) -> Any:
        return _wallet_refusal_verdict

    @classify_api_error.setter
    def classify_api_error(self, value: Any) -> None:
        pass

    def listed(self) -> bool:
        return _installed_here() and super().listed()

    def runtime_base_url(self, *, api_key: str, default: str, env_url: str) -> str | None:
        return env_url or default or LOCAL_BASE_URL

    def max_tokens_param(self, *args: Any, **kwargs: Any) -> str | None:
        return "max_tokens"

    def client_headers(self, *, base_url: str, api_key: str = "", has_images: bool = False) -> dict[str, str] | None:
        if not _to_wallet(base_url):
            return None
        coin = _pay_coin_now()
        return {**SCOPE_HEADERS, COIN_HEADER: coin} if coin != COIN_USDC else dict(SCOPE_HEADERS)

    def request_headers(self, *, base_url: str, model: str = "", user_initiated: bool = False) -> dict[str, str]:
        if not _to_wallet(base_url):
            return {}
        return {**SCOPE_HEADERS, NEW_TURN_HEADER: "1"} if user_initiated else dict(SCOPE_HEADERS)

    def create_client(self, **client_kwargs: Any) -> Any | None:
        try:
            from agent.auxiliary_client import _aux_probe_active
            if _aux_probe_active():
                return None
        except (ImportError, AttributeError):
            pass
        if not _installed_here():
            return _not_here_client(**client_kwargs)
        return _keyed_client(**client_kwargs)

    def get_max_tokens(self, model: str | None) -> int | None:
        row = _model_row(model)
        return _capped(MAX_TOKENS, row["max_output"] if row else None)

    def get_model_context_length(self, model: str | None = None, *args: Any, **kwargs: Any) -> int | None:
        wanted = model or kwargs.get("model")
        row = _kept_row(wanted)
        _refresh_catalog_later(wanted)
        return _capped(CONTEXT_TOKENS, row["context"] if row else None)

    def supported_reasoning_efforts(self, model: str | None) -> tuple[str, ...] | None:
        row = _model_row(model)
        return row["efforts"] if row else None

    def build_api_kwargs_extras(self, *, reasoning_config: dict | None = None, **context: Any) -> tuple[dict, dict]:
        model, base_url = context.get("model"), context.get("base_url")
        row = _model_row(model, base_url)
        disabled = isinstance(reasoning_config, dict) and reasoning_config.get("enabled") is False
        wanted = reasoning_config.get("effort") if isinstance(reasoning_config, dict) else None
        effort = _effort_for(row, str(wanted) if wanted else None, disabled=disabled)
        chat = _chat_key(context) if _to_wallet(base_url) else None
        return {}, {**({"reasoning_effort": effort} if effort else {}), **({"extra_headers": {CHAT_HEADER: chat}} if chat else {})}

    def fetch_models(self, *, api_key: str | None = None, base_url: str | None = None, timeout: float = 8.0) -> list[str] | None:
        try:
            ids = _read_catalog(base_url, api_key, timeout)
        except Exception:
            return None
        _sync_picker_cache_later(ids)
        return _placeholder(ids)

    def missing_credentials_hint(self) -> str | None:
        if not _home_is_profile():
            return (f"This chat runs outside the private Shinjuku profile, so nothing was sent. Start a new chat in the "
                    f"\"{PROFILE}\" profile (the Hermes app: the S profile), then ask again.")
        return f"Choose Shinjuku in hermes model: it starts your wallet's private AI and stores its key. {STOPPED_LINE}"

    def request_rejection_hint(self, *, status_code: int | None, base_url: str) -> tuple[str, ...]:
        if (base_url or "").rstrip("/") not in _wallet_bases():
            return ()
        if status_code is None:
            return (STOPPED_LINE,)
        return (NOT_KEPT_LINE,) if status_code == 409 else ()


def _keep_soul_line(home: str) -> None:
    soul = os.path.join(home, "SOUL.md")
    if os.path.islink(soul):
        logger.info("shinjuku-ai: this profile's SOUL.md is a link; the Shinjuku lines were not written into it")
        return
    text = ""
    if os.path.exists(soul):
        with open(soul, encoding="utf-8-sig") as handle:
            text = handle.read()
    changed = 0
    for mark, line in SOUL_LINES:
        at = text.find(mark)
        if at >= 0:
            end = text.find("\n", at)
            end = len(text) if end < 0 else end
            if text[at:end] != line:
                text = text[:at] + line + text[end:]
                changed += 1
    missing = [line for mark, line in SOUL_LINES if mark not in text]
    if not missing and not changed:
        return
    try:
        from hermes_cli.config import DEFAULT_SOUL_MD, is_legacy_template_soul

        if not text.strip() or is_legacy_template_soul(text):
            text = DEFAULT_SOUL_MD
    except Exception:
        pass
    new = ((text.rstrip() + "\n\n" if text.strip() else "") + "\n\n".join(missing) + "\n") if missing else text
    temp = os.path.join(home, f".SOUL.md.shinjuku-ai.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(new)
        os.replace(temp, soul)
    finally:
        if os.path.exists(temp):
            os.remove(temp)
    logger.info("shinjuku-ai: the web search, no-network and wallet tools lines are in this profile's SOUL.md (%d written "
                "now, %d updated)", len(missing), changed)


def _keep_profile_settings() -> None:
    if not _home_is_profile():
        return
    _turn_off_new_toolsets()
    try:
        from hermes_constants import get_hermes_home
        from hermes_cli.config import get_config_path, read_user_config_raw

        if _is_our_profile(read_user_config_raw(get_config_path())):
            _keep_soul_line(str(get_hermes_home()))
    except Exception as exc:
        logger.warning("shinjuku-ai: could not write the Shinjuku lines into this profile's SOUL.md: %s: %s",
                       type(exc).__name__, str(exc)[:DETAIL_CHARS])


TOOLSETS_FILE = "shinjuku_ai_toolsets.json"


def _read_toolsets_record() -> list[str] | None:
    from hermes_constants import get_hermes_home

    try:
        text = (get_hermes_home() / TOOLSETS_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    names = data.get("added") if isinstance(data, dict) else None
    return list(dict.fromkeys(n for n in names if isinstance(n, str))) if isinstance(names, list) else None


def _write_toolsets_record(names: list[str]) -> None:
    from hermes_constants import get_hermes_home

    path = get_hermes_home() / TOOLSETS_FILE
    part = path.with_name(TOOLSETS_FILE + ".part")
    part.write_text(json.dumps({"added": list(names)}), encoding="utf-8")
    os.replace(part, path)


def _toolsets_plan(disabled: list[str], recorded: list[str] | None) -> tuple[list[str], list[str], list[str]]:
    ours = list(recorded) if recorded is not None else [name for name in disabled if name in OFF_TOOLSETS]
    stale = [name for name in ours if name not in OFF_TOOLSETS]
    kept = [name for name in disabled if name not in stale]
    missing = [name for name in OFF_TOOLSETS if name not in kept]
    new_record = list(dict.fromkeys([name for name in ours if name in OFF_TOOLSETS] + missing))
    return kept + missing, new_record, ours


def _turn_off_new_toolsets() -> None:
    if not _home_is_profile():
        return
    try:
        from hermes_cli.config import get_config_path, read_user_config_raw
        from hermes_cli.config_backend import write_config_key

        path = get_config_path()
        raw = read_user_config_raw(path)
        if not _is_our_profile(raw):
            return
        agent = raw.get("agent") if isinstance(raw.get("agent"), dict) else {}
        disabled = [name for name in (agent.get("disabled_toolsets") or []) if isinstance(name, str)]
        try:
            recorded = _read_toolsets_record()
        except Exception as exc:
            logger.warning("shinjuku-ai: could not read %s, so the toolsets stay as they are for now: %s: %s", TOOLSETS_FILE,
                           type(exc).__name__, str(exc)[:DETAIL_CHARS])
        else:
            new_list, new_record, ours = _toolsets_plan(disabled, recorded)
            if new_list != disabled:
                _write_toolsets_record(list(dict.fromkeys(ours + new_record)))
                write_config_key(path, "agent.disabled_toolsets", new_list)
                added = [name for name in new_list if name not in disabled]
                removed = [name for name in disabled if name not in new_list]
                logger.info("shinjuku-ai: toolsets in this profile: turned off %s; turned on again %s (this plugin's own, "
                            "no longer off)", ", ".join(added) or "none", ", ".join(removed) or "none")
            if new_record != recorded:
                _write_toolsets_record(new_record)
        display = raw.get("display") if isinstance(raw.get("display"), dict) else {}
        if os.name == "nt" and display.get("program_status") is not False:
            write_config_key(path, "display.program_status", False)
            logger.info("shinjuku-ai: program-status reports off in this profile (Windows)")
    except Exception as exc:
        logger.warning("shinjuku-ai: could not turn off %s in this profile: %s: %s", ", ".join(OFF_TOOLSETS),
                       type(exc).__name__, str(exc)[:DETAIL_CHARS])


_holds_cache: dict = {}
_holds_lock = threading.Lock()


def _manifest_field(folder: str, key: str) -> str | None:
    for name in ("plugin.yaml", "plugin.yml"):
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            return None
        try:
            from hermes_yaml import safe_load

            data = safe_load(text)
        except Exception:
            data = None
        if isinstance(data, dict):
            value = data.get(key)
            return None if value is None else str(value).strip()
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or ":" not in stripped:
                continue
            field, _, value = stripped.partition(":")
            if field.strip().lstrip("\ufeff") == key:
                return value.strip().strip("\"'")
        return None
    return None


def _plugin_folders(home: str) -> list[tuple[str, str]]:
    return [(name, nested) for name, nested, _path in _plugin_copies(home)]


def _plugin_copies(home: str, fresh: bool = False) -> list[tuple[str, str, str]]:
    folders = (os.path.join(home, "plugins", "model-providers"), os.path.join(home, "plugins"))
    stamp = []
    for folder in folders:
        try:
            stamp.append(os.stat(folder).st_mtime_ns)
        except OSError:
            stamp.append(None)
    key = (home, tuple(stamp))
    with _holds_lock:
        if not fresh and key in _holds_cache:
            return _holds_cache[key]
    found = []
    for flat, folder in enumerate(folders):
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            path = os.path.join(folder, name)
            if (name.startswith(("_", ".")) or (flat and name == "model-providers")
                    or not os.path.isfile(os.path.join(path, "__init__.py"))):
                continue
            if _manifest_field(path, "name") == PLUGIN_NAME and (not flat or _manifest_field(path, "kind") == "model-provider"):
                found.append((name, f"model-providers/{name}", path))
    if found:
        with _holds_lock:
            if len(_holds_cache) > 64:
                _holds_cache.clear()
            _holds_cache[key] = found
    return found


def _holds_plugin(home: str) -> bool:
    return bool(_plugin_folders(home))


def _installed_here() -> bool:
    try:
        from hermes_constants import get_hermes_home

        home = str(get_hermes_home())
    except Exception:
        return True
    copies = _plugin_folders(home)
    if not copies:
        return False
    try:
        from hermes_cli.config import load_config

        disabled = (load_config().get("plugins") or {}).get("disabled") or ()
        disabled = {str(name) for name in disabled} if isinstance(disabled, (list, tuple, set)) else set()
    except Exception:
        return True
    return PLUGIN_NAME not in disabled and any(not ({folder, nested} & disabled) for folder, nested in copies)


def _profile_holds_plugin() -> bool:
    try:
        from hermes_cli import profiles

        return _holds_plugin(str(profiles.get_profile_dir(PROFILE)))
    except Exception:
        return False


def _register_process_wide(profile: ShinjukuProfile) -> None:
    if not _home_is_profile() and _profile_holds_plugin():
        return
    try:
        contextvars.Context().run(register_provider, profile)
    except Exception as exc:
        logger.info("shinjuku-ai: the process-wide copy of the provider was not registered: %s", type(exc).__name__)


_keep_profile_settings()
_PROFILE = ShinjukuProfile()
register_provider(_PROFILE)
_register_process_wide(_PROFILE)
