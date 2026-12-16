"""Everything behind the plugin's page in the Hermes app: one script that installs the Shinjuku wallet, sets it up, asks
before Hermes may use it, chooses the model and shows the address for money.

The wallet asks its own questions: this file starts ``shinjuku mcp`` and speaks its protocol (MCP, JSON lines), and the
page draws each question as a form. Nothing here answers a question for the person. Nothing starts at load or at install:
only a click on the page starts the script (dashboard/plugin_api.py), and no Hermes tool, command or skill reaches it.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import os
import queue
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import (ADDRESS_TRIES, ALLOWED, ALLOWED_NO_MONEY, DEEPSEEK_IN_HERMES, DEFAULT_BASE_URL, NAMES, OLD_WALLET, PROXY_WORDS,
               USER_SAID_NO, WALLET_PAGE, _address_is_down, _app_name, _child_env, _fetch_installer, _find_wallet, _installer, _installer_command,
               _installer_env, _key_is_refused, _price_words, _proxy_in_the_way, _row, _secret, _set_paid_titles, _titles_are_paid,
               _tools_still_on, _turn_off_outside_tools, shinjuku)

logger = logging.getLogger(__name__)

SLOW_S = 60.0  # the page says that the wallet gives no answer when its reads stay slow for this long

STEPS = ("Install the wallet", "Set up your wallet", "Allow Hermes", "Choose a model", "Add money")
INSTALL, SETUP, ALLOW, MODEL, MONEY = range(len(STEPS))
INSTALL_SECONDS, CALL_SECONDS, ALLOW_SECONDS = 1800, 900, 300
START_USDC = "0.30"
QUESTION_SECONDS, MONEY_SECONDS, OPEN_SECONDS = 1800, 7200, 120
MONEY_WORDS = "This page goes on by itself when your USDC is in your wallet's private balance. That takes a few minutes after you send it."
CHAT_WORDS = " For another folder, cancel and tell me which one."  # the wallet's words for a chat; here the list is all there is
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ALLOW_QUESTION = ("Allow Hermes to use your private AI?\nHermes then pays for each answer from your wallet, with no question before it. "
                  "The wallet's private AI starts now, and again each time you sign in to this computer.")


class Stop(Exception):
    """The script ends here; its text is what the person reads."""


def _start(command: list[str], env: dict[str, str], **pipes: Any) -> subprocess.Popen:
    """A program with no window, in a group of its own, so that _end reaches what it started too."""
    return subprocess.Popen(command, env=env, creationflags=NO_WINDOW, start_new_session=sys.platform != "win32", **pipes)


def _end(process: subprocess.Popen) -> None:
    """Ends a program and everything under it. On Windows the wallet's command is a .cmd file with the wallet below it."""
    try:
        if sys.platform == "win32":
            taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
            subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"], check=False, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, creationflags=NO_WINDOW)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("shinjuku-ai: the program was not ended: %s", type(exc).__name__)


def _finish(command: list[str], env: dict[str, str], seconds: float, errors: int) -> tuple[int | None, str]:
    """Runs a program to its end: its exit code (None when it did not start or took too long) and its output."""
    try:
        process = _start(command, env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors)
    except OSError as exc:
        logger.warning("shinjuku-ai: the program did not start: %s", type(exc).__name__)
        return None, ""
    try:
        output, _ = process.communicate(timeout=seconds)
        return process.returncode, output.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        _end(process)
        logger.warning("shinjuku-ai: the program took too long and was ended")
        return None, ""


class Wallet:
    """``shinjuku mcp`` as a child program. The wallet's own questions go to ``ask(message, schema)``."""

    def __init__(self, command: str, ask: Any, withdraw: Any) -> None:
        self._ask, self._withdraw = ask, withdraw
        self._ids, self._lock, self._waiting = 0, threading.Lock(), {}
        self._process = _start([command, "mcp"], _child_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        threading.Thread(target=self._read, name="shinjuku-wallet", daemon=True).start()
        try:
            self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {"elicitation": {}},
                                        "clientInfo": {"name": "shinjuku-ai-page", "version": "1"}}, OPEN_SECONDS)
        except BaseException:
            self.close()
            raise
        self._send({"method": "notifications/initialized"})

    def _send(self, message: dict) -> None:
        line = json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n"
        try:
            with self._lock:
                self._process.stdin.write(line)
                self._process.stdin.flush()
        except (OSError, ValueError):
            pass  # the program ended: _read tells every waiting request

    def _read(self) -> None:
        for line in self._process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if "method" not in message:
                waiting = self._waiting.pop(message.get("id"), None)
                if waiting:
                    waiting.put(message)
            elif message["method"] == "elicitation/create":
                asked = message.get("params") or {}
                self._ask(str(asked.get("message") or ""), asked.get("requestedSchema") or {}, message.get("id"),
                          lambda result, number=message.get("id"): self._send({"id": number, "result": result}))
            elif message["method"] == "notifications/cancelled":
                self._withdraw((message.get("params") or {}).get("requestId"))
            elif "id" in message:
                self._send({"id": message["id"], "result": {}} if message["method"] == "ping" else
                           {"id": message["id"], "error": {"code": -32601, "message": "Method not found"}})
        for waiting in list(self._waiting.values()):
            waiting.put(None)

    def request(self, method: str, params: dict, seconds: float) -> dict:
        with self._lock:
            self._ids += 1
            number = self._ids
        answer: queue.Queue = queue.Queue(1)
        self._waiting[number] = answer
        self._send({"id": number, "method": method, "params": params})
        until = time.monotonic() + seconds
        while True:
            try:
                message = answer.get(timeout=1)
                break
            except queue.Empty:
                if time.monotonic() > until or self._process.poll() is not None:
                    message = None
                    break
        self._waiting.pop(number, None)
        if not message or "result" not in message:
            raise Stop("The Shinjuku wallet stopped or gave no answer. Try again.")
        return message["result"]

    def tools(self) -> set[str]:
        return {tool.get("name") for tool in self.request("tools/list", {}, 60).get("tools", [])}

    def call(self, tool: str, arguments: dict | None = None) -> dict:
        """The wallet's answer, with the QR picture as ``picture`` when it has one."""
        result = self.request("tools/call", {"name": tool, "arguments": arguments or {}}, CALL_SECONDS)
        answer: dict = {}
        for part in result.get("content") or []:
            if part.get("type") == "text" and not answer:
                try:
                    answer = json.loads(part.get("text") or "")
                except ValueError:
                    answer = {"ok": False, "say": str(part.get("text") or "")[:400]}
            elif part.get("type") == "image" and part.get("mimeType") == "image/png":
                answer["picture"] = f"data:image/png;base64,{part.get('data')}"
        return answer if isinstance(answer, dict) else {}

    def close(self) -> None:
        try:
            self._process.stdin.close()
            self._process.wait(15)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            _end(self._process)


class Setup:
    """The script of one Hermes profile, and what the page shows of it."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._form: dict | None = None
        self._reply: Any = None
        self._kept: tuple | None = None
        self._declined = False
        self._later = threading.Event()
        self._command = ""  # one wallet for the whole script: the one found or installed at its start
        self._allowed = (0.0, False)
        self._answered = False  # the address gave its list at least once, and no refusal or stop came after it
        self._slow_since: float | None = None
        self._shown: dict = {"state": "idle", "step": INSTALL, "say": "", "detail": "", "money": None}

    # What the page reads and sends

    def view(self) -> dict:
        with self._lock:
            form = {k: v for k, v in self._form.items() if k != "number"} if self._form else None
            shown = {**self._shown, "steps": STEPS, "form": form}
        if shown["state"] in ("idle", "done"):
            model, private = _model_in_use()
            allowed = self._is_allowed()  # first: this read sets the answer of _key_is_refused
            shown.update(allowed=allowed, held=bool(_secret("SHINJUKU_API_KEY")), refused=_key_is_refused(), model=model,
                         private=private, installed=bool(_find_wallet()),
                         installable=_installer() is not None, mac=sys.platform == "darwin", page=WALLET_PAGE)
        return shown

    def start(self, only: str) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._later.clear()
            self._show(state="running", step={"money": MONEY, "model": MODEL}.get(only, INSTALL), say="Starting…", detail="", money=None)
            run = contextvars.copy_context().run  # the Hermes profile of the click
            self._thread = threading.Thread(target=run, args=(self._run, only), name="shinjuku-ai-setup", daemon=True)
            self._thread.start()

    def answer(self, form_id: str, accept: bool, content: dict) -> bool:
        with self._lock:
            form = self._form
            if not form or form["id"] != form_id:
                return False
            fields = form["schema"].get("properties") or {}
            kept = {name: value for name, value in content.items() if name in fields and isinstance(value, (bool, str))}
            result = {"action": "accept", "content": kept} if accept else {"action": "decline"}
            reply, self._reply, self._form = self._reply, None, None
            self._declined = not accept
            if reply is None:  # the wallet closed its question before the person was ready: _call asks it again
                self._kept = (form["message"], form["schema"], result)
        if reply:
            reply(result)
        return True

    def later(self) -> None:
        self._later.set()

    def home(self) -> None:
        """Back to the first screen after the end."""
        with self._lock:
            if not (self._thread and self._thread.is_alive()):
                self._allowed = (0.0, False)
                self._show(state="idle", step=INSTALL, say="", detail="", money=None)

    # The script

    def _show(self, **changes: Any) -> None:
        with self._lock:
            self._shown.update(changes)

    def _is_allowed(self) -> bool:
        """True when the wallet's address answers the key that Hermes holds. The wallet can be slow for a moment, for example
        when it reads its list over Tor again: after a good answer, slow reads of less than SLOW_S change nothing."""
        read_at, allowed = self._allowed
        if time.monotonic() - read_at > (15 if allowed and self._slow_since is None else 2):
            key = _secret("SHINJUKU_API_KEY")
            if key and shinjuku.fetch_models(api_key=key, timeout=5.0):  # Windows needs about 2 s to refuse a connection
                allowed = self._has_answered()
            elif not key or _key_is_refused() or _address_is_down():
                allowed, self._answered, self._slow_since = False, False, None
            else:
                self._slow_since = self._slow_since or time.monotonic()
                allowed = self._answered and time.monotonic() - self._slow_since < SLOW_S
            self._allowed = (time.monotonic(), allowed)
        return allowed

    def _has_answered(self) -> bool:
        self._answered, self._slow_since = True, None
        return True

    def _put_form(self, message: str, schema: dict, number: Any, reply: Any, yes: str = "Continue", no: str = "Not now") -> None:
        message = message.replace(CHAT_WORDS, "")
        if number is not None and list(schema.get("properties") or {}) == ["direct"]:
            # The wallet's question on a network that blocks Tor: a no does not stop setup, its files then come over Tor.
            yes, no = "Yes, from Shinjuku's site", "No, over Tor (slow)"
        with self._lock:
            kept, self._kept = self._kept, None
            if not kept or kept[:2] != (message, schema):
                kept = None
                same = self._form and (self._form["message"], self._form["schema"]) == (message, schema)
                self._form = {"id": self._form["id"] if same else uuid.uuid4().hex, "number": number, "message": message,
                              "schema": schema, "yes": yes, "no": no}
                self._reply = reply
        if kept:
            # The person answered this same question a moment ago. The wallet takes a no in under half a second as "this app
            # did not show the question" and drops a typed address then, so the answer waits a little.
            threading.Timer(1.5, reply, (kept[2],)).start()

    def _close_question(self, number: Any) -> None:
        """The wallet waits no longer. The question stays on the page, and _call asks the wallet for it again."""
        with self._lock:
            if self._form and self._form["number"] == number:
                self._reply = None

    def _drop_closed_question(self) -> None:
        """Setup went on without an answer: a question that the wallet closed leaves the page, and a late answer counts for nothing."""
        with self._lock:
            if self._form and self._form["number"] is not None and self._reply is None:
                self._form = None
            self._kept = None

    def _call(self, wallet: Wallet, tool: str, arguments: dict | None = None) -> dict:
        """A wallet tool that can ask the person. The wallet waits less than a minute in one call, so the call goes again as
        long as its question has no answer."""
        until = time.monotonic() + QUESTION_SECONDS
        while True:
            answer = wallet.call(tool, arguments)
            if not self._unanswered(until):
                return answer

    def _unanswered(self, until: float) -> bool:
        """True when the wallet's call ended before the person answered its question: the same call then asks it again."""
        with self._lock:
            if self._kept is None and not (self._form and self._form["number"] is not None):
                return False
            self._reply = None
            if time.monotonic() > until:
                raise Stop("You did not answer, so setup stopped here. What is done stays done.")
            return True

    def _ask(self, message: str, schema: dict | None = None, **buttons: str) -> dict | None:
        """The plugin's own question, in the same form. The fields after a yes, None after a no."""
        answer: queue.Queue = queue.Queue(1)
        self._put_form(message, schema or {"properties": {}}, None, answer.put, **buttons)
        try:
            result = answer.get(timeout=QUESTION_SECONDS)
        except queue.Empty:
            raise Stop("You did not answer, so nothing was changed at this step.") from None
        return result["content"] if result["action"] == "accept" else None

    def _run(self, only: str) -> None:
        wallet: Wallet | None = None
        money = ""
        try:
            if _proxy_in_the_way():
                raise Stop(PROXY_WORDS)
            if only == "model":
                self._choose_model(_secret("SHINJUKU_API_KEY"))
            else:
                self._command = _find_wallet() or self._install(update=False)
                self._show(step=SETUP if only != "money" else MONEY, say="Opening your Shinjuku wallet…")
                wallet = Wallet(self._command, self._put_form, self._close_question)
                if "shinjuku_setup" in wallet.tools():
                    self._set_up(wallet)
                if only == "money":
                    self._add_money(wallet, empty=False)
                else:
                    key, money = self._allow()
                    if only != "again" or not _model_in_use()[1]:
                        self._choose_model(key)
                    else:  # the model stays; the page says "ready" only when the address answers
                        self._list_of_models(key)
                    if money == "empty":
                        self._add_money(wallet, empty=True)
            state = "done"
            say = ("Your wallet does not know its balance yet. If it is empty, press Add money." if money == "unknown"
                   else "" if only == "model" or (only == "money" and self._later.is_set())
                   else "Press Add money before your first question: it pays for the answer." if self._later.is_set()
                   else "Your USDC is in your wallet.")
        except Stop as stop:
            state, say = "stopped", str(stop)
        except Exception as exc:  # the page must never wait for a script that ended
            logger.warning("shinjuku-ai: the setup page stopped: %s", type(exc).__name__)
            state, say = "stopped", "Setup stopped because of a fault in this plugin. Try again."
        if wallet:
            wallet.close()
        # Last, because the next click starts the script only when this one has ended.
        with self._lock:
            self._form = self._reply = self._kept = self._thread = None
            self._allowed = (0.0, False)
            self._show(state=state, say=say, detail="", money=None)

    def _install(self, update: bool) -> str:
        found = _installer()
        if sys.platform == "darwin":
            raise Stop("The Shinjuku wallet does not run on macOS yet. Nothing was changed.")
        if found is None:
            raise Stop(f"Install the {'newest ' if update else ''}Shinjuku wallet from {WALLET_PAGE}, then try again. Nothing was changed.")
        version, url, digest = found
        self._show(step=INSTALL, say=f"Downloading the wallet's installer, version {version}…")
        body, problem = _fetch_installer(url, digest)
        if body is None:
            raise Stop(f"{problem} Nothing was changed.")
        self._show(say=f"Installing the Shinjuku wallet, version {version}. This can take a few minutes.")
        with tempfile.TemporaryDirectory(prefix="shinjuku-install-", ignore_cleanup_errors=True) as folder:
            code, output = _finish(_installer_command(folder, url, body), _installer_env(), INSTALL_SECONDS, subprocess.STDOUT)
        command = _find_wallet(just_installed=True)
        if code != 0 or not command:
            last = [line.strip() for line in output.splitlines() if line.strip()][-2:]
            raise Stop("The wallet's installer did not finish. " + (re.sub(r"\x1b\[[0-9;]*m", "", " ".join(last))[:400] or "Try again."))
        return command

    def _set_up(self, wallet: Wallet) -> None:
        self._show(step=SETUP, say="Your wallet asks you a few questions.")
        until = time.monotonic() + QUESTION_SECONDS
        answer = wallet.call("shinjuku_setup")
        while True:
            if not answer.get("ok"):
                # The wallet closes its question after some minutes; with the question still on the page, ask for it again.
                if not self._unanswered(until):
                    break
                answer = wallet.call("shinjuku_setup")
                continue
            if answer.get("stage") == "done":
                break
            asks = answer.get("stage") == "confirming"
            if not asks:
                self._drop_closed_question()
            progress = answer.get("progress")
            # While the wallet asks, the page shows the question and not these words: they are for the time after the answer.
            self._show(say=str(not asks and answer.get("say") or "Setting up your wallet. This can take a few minutes."),
                       detail=progress if isinstance(progress, str) else "")
            time.sleep(2)
            answer = wallet.call("wallet_status")
        if not answer.get("ok"):
            raise Stop(str(answer.get("say") or "The wallet was not set up. Try again."))
        self._show(say=str(answer.get("say") or "Your wallet is set up."), detail="")

    def _allow(self) -> tuple[str, str]:
        """The question before Hermes may spend. (key, money) after a yes. The wallet gets only the key's SHA-256."""
        self._show(step=ALLOW, say="", detail="")
        if self._ask(ALLOW_QUESTION, yes="Yes, allow", no="No") is None:
            raise Stop("Hermes may not use your Shinjuku wallet: you answered no. Your wallet stays as it is.")
        updated = False
        while True:
            self._show(step=ALLOW, say="Starting your private AI…")
            key = _secret("SHINJUKU_API_KEY") or secrets.token_hex(32)  # read after the question, which can stay open for long
            code, answer = self._allow_call(key)
            if code == OLD_WALLET:
                if updated:
                    raise Stop(f"Your Shinjuku wallet is still too old. Update it from {WALLET_PAGE}.")
                if self._ask("Your Shinjuku wallet is too old for this. Update it now?\nYour keys and your money stay as they are.",
                             yes="Update the wallet", no="Not now") is None:
                    raise Stop("Nothing was changed.")
                self._command = self._install(update=True)
                updated = True
                continue
            if code not in (ALLOWED, ALLOWED_NO_MONEY) and answer.get("error") == "allow_list_changed":
                if self._ask("The wallet's list of allowed apps changed just now, so nothing was allowed.\n" + ALLOW_QUESTION,
                             yes="Yes, allow", no="No") is None:
                    raise Stop("Hermes may not use your Shinjuku wallet: you answered no. Your wallet stays as it is.")
                continue
            break
        if code not in (ALLOWED, ALLOWED_NO_MONEY):
            raise Stop("Nothing was changed in Hermes: you answered no." if code == USER_SAID_NO
                       else ("Too many Hermes profiles may use your wallet now. To end one, type in a terminal, with that profile's "
                             f"name: shinjuku infer allow --app {_app_name()} --remove")
                       if answer.get("error") == "allow_list_full"
                       else "Your wallet could not start its private AI, so nothing was changed in Hermes. Try again.")
        from hermes_cli.config import save_env_value_secure

        # Always, also for a key that was saved before: another window can have written a different one to Hermes's .env file
        # meanwhile, and this process does not see that. Hermes must hold the key that the wallet allows now.
        save_env_value_secure("SHINJUKU_API_KEY", key)
        # Exit 0 also comes when the wallet does not know its balance; its "money" field tells the two apart.
        return key, "empty" if code == ALLOWED_NO_MONEY else "ready" if answer.get("money") == "ready" else "unknown"

    def _allow_call(self, key: str) -> tuple[int | None, dict]:
        """``infer allow`` with the person's yes from the page: its exit code and its one JSON line."""
        line = [self._command, "infer", "allow", "--app", _app_name(), "--key-sha256", hashlib.sha256(key.encode("ascii", "replace")).hexdigest()]
        code, output = _finish([*line, "--yes", "--json"], _child_env(), ALLOW_SECONDS, subprocess.DEVNULL)
        try:
            answer = json.loads(output.strip().splitlines()[-1])
        except (ValueError, IndexError):
            answer = {}
        return code, answer if isinstance(answer, dict) else {}

    def _list_of_models(self, key: str) -> list[str]:
        """The wallet's models. Its address needs some seconds after a start, so this asks more than once."""
        for _ in range(ADDRESS_TRIES):
            models = shinjuku.fetch_models(api_key=key)
            if models:
                self._has_answered()
                return models
            time.sleep(1)
        raise Stop("Your wallet gave no list of models just now, so Hermes keeps its model. Wait a minute, then try again.")

    def _choose_model(self, key: str) -> None:
        from hermes_cli.config import read_raw_config
        from hermes_cli.model_setup import persist_model_selection

        self._show(step=MODEL, say="Reading your wallet's list of models…", detail="")
        models = self._list_of_models(key)
        config = read_raw_config()
        tools, titles_paid = _tools_still_on(), _titles_are_paid()
        now = (config.get("model") or {}).get("default") if isinstance(config.get("model"), dict) else None
        keep_paid = titles_paid and _model_in_use()[1]  # chosen here before; at the first setup the free title is the default
        self._show(say="")
        chosen = self._ask(
            "Choose the model that answers you in Hermes.\nHermes sends its tools and instructions with each question, so an answer in "
            f"Hermes usually costs more than the price in this list. {DEEPSEEK_IN_HERMES}\nThis choice signs out another provider that is "
            "active in Hermes now.",
            {"properties": {
                "model": {"type": "string", "title": "Model", "enum": models, "default": now if now in models else models[0],
                          "enumNames": [_model_words(model) for model in models]},
                **({"free_titles": {"type": "boolean", "title": "Free chat titles", "default": not keep_paid,
                                    "description": "Hermes names each chat from your first words. Off: Hermes pays the model for a title."}}
                   if titles_paid is not None else {}),
                **({"outside_off": {"type": "boolean", "title": "Turn off Hermes's web search and other outside tools", "default": False,
                                    "description": "They send your words or links to other companies, outside the private AI."}}
                   if tools else {}),
            }, "required": ["model"]}, yes="Use this model", no="Not now")
        if chosen is None or chosen.get("model") not in models:
            raise Stop("No model was chosen, so Hermes keeps its model.")
        persist_model_selection(chosen["model"], "shinjuku", base_url=DEFAULT_BASE_URL, api_mode="chat_completions")
        # These two read the settings again at the write: another window can have changed them while this question was open.
        if titles_paid is not None:
            _set_paid_titles(chosen.get("free_titles") is False, titles_paid)
        if chosen.get("outside_off") is True and tools:
            _turn_off_outside_tools(tools)

    def _add_money(self, wallet: Wallet, empty: bool) -> None:
        """The wallet's one-time address (it asks for a backup first), then its balance until money is there or the person goes on."""
        self._show(step=MONEY, say="Getting an address for your money…", detail="")
        before = _usdc_atoms(wallet.call("wallet_balance"))
        answer = self._call(wallet, "wallet_add_funds")
        until = time.monotonic() + QUESTION_SECONDS
        while (answer.get("ok") and not answer.get("depositAddress") and answer.get("requestId") and time.monotonic() < until
               and not self._later.wait(5)):
            answer = wallet.call("wallet_add_funds", {"request_id": answer["requestId"]})
        if self._later.is_set():
            return
        if answer.get("error") == "backup_needed" and self._declined:
            raise Stop("Your wallet gives an address for money after its backup. Your setup is kept: press Back, then Add money, when you are ready.")
        if not answer.get("depositAddress"):
            raise Stop(str(answer.get("say") or "The wallet gave no address. Try again."))
        self._show(say=(f"Send about {START_USDC} USDC to this address, from any wallet or exchange. Choose the network Solana: on another "
                        "network the money does not arrive. It pays for your answers."),
                   detail=MONEY_WORDS, money={"address": answer["depositAddress"], "picture": answer.get("picture")})
        until = time.monotonic() + MONEY_SECONDS
        while not self._later.wait(10):
            if time.monotonic() > until:
                self._later.set()
                return
            now = _usdc_atoms(wallet.call("wallet_balance"))
            self._show(detail=MONEY_WORDS if now is not None else "Your wallet does not know its balance yet. This page asks again.")
            if now is None:
                continue
            if now > 0 and (empty or (before is not None and now > before)):
                return
            before = now


def _usdc_atoms(balance: dict) -> int | None:
    """The private balance in millionths of a USDC; None when the wallet does not know it now."""
    text = balance.get("balanceAtomic") if balance.get("ok") else None
    return int(text) if isinstance(text, str) and text.isascii() and text.isdigit() else None


def _model_words(model: str) -> str:
    """A model in the page's list: its plain name and the wallet's own price."""
    row = _row(model) or {}
    return f"{row.get('name') or model}: " + (f"{_price_words(row)} for a short question outside Hermes" if row.get("price") is not None else _price_words(row))


def _model_in_use() -> tuple[str, bool]:
    """The model that Hermes's own settings name for a new chat, and whether it goes to the Shinjuku wallet."""
    from hermes_cli.config import read_raw_config

    model = read_raw_config().get("model")
    if not isinstance(model, dict):
        return (model if isinstance(model, str) else ""), False
    name = str(model.get("default") or "")
    return name, bool(name) and str(model.get("provider") or "").strip().lower() in NAMES


_setups: dict[str, Setup] = {}
_setups_lock = threading.Lock()


def current() -> Setup:
    """The script of the Hermes profile that this request belongs to."""
    with _setups_lock:
        return _setups.setdefault(_app_name(), Setup())
