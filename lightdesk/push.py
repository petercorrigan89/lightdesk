"""Telling the phones the moment the room goes on or off (Firebase Cloud Messaging), so the home-screen widget
is right without asking the desk every so often (Peter, 29 Oct: "send a message whenever the button is pressed
to keep them in sync").

Each phone with the app sends the desk its FCM address (a token) through POST /api/push/register; the desk keeps
them in push_tokens.json. Whenever what /api/power says changes, for any reason (the app, the web page, the widget,
the house, a restart), one quiet data message goes to every phone: {"type": "power", "on": "true", "at": ms}. A
burst of changes sends once, after it settles. Sending happens on a worker thread with short timeouts, so the
desk's loop never waits for Google; a failure is logged once (until it works again) and never stops anything.

The desk signs in to FCM with a service-account key kept outside git (secrets/fcm-service-account.json, or the
path in LIGHTDESK_FCM_KEY). Without it, push is simply off.
"""
import asyncio
import json
import logging
import os
import threading
import time
from concurrent.futures import Executor, ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from .files import load_json, save_json

log = logging.getLogger("lightdesk")

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
SETTLE = 1.0            # seconds a burst of changes is given to settle before the phones are told
RETRY = 30              # seconds before trying again after the phones couldn't be told
TIMEOUT = 8             # seconds for any one request to Google
MAX_TOKENS = 20         # phones remembered at most (the oldest registration goes first)


def default_key_path(root: Path) -> Path:
    return Path(os.environ.get("LIGHTDESK_FCM_KEY") or root / "secrets" / "fcm-service-account.json")


class Push:
    def __init__(self, tokens_path: Path, key_path: Path, state: Callable[[], bool], settle: float = SETTLE,
                 credentials=None, session=None, executor: Executor | None = None):
        """state: whether the room is lit now (read on the desk's loop). credentials and session stand in for the
        Google sign-in and HTTPS in tests; normally they come from the key file."""
        self.tokens_path = tokens_path
        self.key_path = key_path
        self.state = state
        self.settle = settle
        self._lock = threading.Lock()
        self.tokens: dict[str, float] = {}      # token -> when it last registered
        saved = load_json(tokens_path, "the phones' push addresses")
        if saved:
            self.tokens = {t: float(at) for t, at in saved.items() if isinstance(t, str) and isinstance(at, (int, float))}
        self.project_id = None
        self._credentials = credentials
        self._session = session
        self.enabled = self._read_key()
        self._executor = executor
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pending = False
        self._sent: bool | None = None          # what the phones were last told (None: nothing yet)
        self._failing = False

    def _read_key(self) -> bool:
        if not self.key_path.exists():
            log.info("Push to phones is off: no key at %s", self.key_path)
            return False
        try:
            info = json.loads(self.key_path.read_text(encoding="utf-8"))
            self.project_id = info["project_id"]
            if self._credentials is None:
                from google.oauth2 import service_account
                self._credentials = service_account.Credentials.from_service_account_info(info, scopes=[SCOPE])
        except Exception as e:  # noqa: BLE001 — never the key's contents in the log, only what went wrong
            log.warning("Push to phones is off: the key at %s couldn't be used (%s)", self.key_path, type(e).__name__)
            return False
        log.info("Push to phones is on (%s, %d phone(s))", self.project_id, len(self.tokens))
        return True

    # --- phones ------------------------------------------------------------------------------

    def register(self, token) -> bool:
        """A phone's FCM token (from the app on start and whenever FCM changes it). False if it isn't one."""
        if not isinstance(token, str) or not 20 <= len(token) <= 4096 or any(c.isspace() for c in token):
            return False
        with self._lock:
            known = token in self.tokens
            self.tokens[token] = time.time()
            if len(self.tokens) > MAX_TOKENS:
                for old in sorted(self.tokens, key=self.tokens.get)[:len(self.tokens) - MAX_TOKENS]:
                    del self.tokens[old]
            self._save()
        if not known:
            log.info("A phone registered for push (%d now)", len(self.tokens))
        return True

    def _drop(self, token: str) -> None:
        with self._lock:
            if self.tokens.pop(token, None) is not None:
                self._save()
                log.info("A phone's push address is no longer valid; dropped it (%d left)", len(self.tokens))

    def _save(self) -> None:
        save_json(self.tokens_path, self.tokens)

    # --- telling them ------------------------------------------------------------------------

    def changed(self) -> None:
        """After any change on the desk (on its loop): tell the phones once things settle, if on/off moved."""
        if not self.enabled or self._pending:
            return
        self._pending = True
        self._loop = asyncio.get_running_loop()
        self._loop.call_later(self.settle, self._settled)

    def _retry(self) -> None:
        """(On the loop.) A send failed: try again in a while, even if nothing else changes by then."""
        self._sent = None
        if not self._pending:
            self._pending = True
            self._loop.call_later(RETRY, self._settled)

    def _settled(self) -> None:
        self._pending = False
        on = bool(self.state())
        if on == self._sent:
            return
        self._sent = on
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="push")   # one at a time, in order
        try:
            self._executor.submit(self._send_all, on, int(time.time() * 1000))
        except RuntimeError:        # the desk is shutting down
            pass

    def _send_all(self, on: bool, at: int) -> None:
        try:
            with self._lock:
                tokens = list(self.tokens)
            if not tokens:
                return
            headers = {"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"}
            url = f"https://fcm.googleapis.com/v1/projects/{self.project_id}/messages:send"
            data = {"type": "power", "on": "true" if on else "false", "at": str(at)}
            bad = 0
            for t in tokens:
                # A phone that was offline gets only the latest (collapse key), for up to a day.
                body = {"message": {"token": t, "data": data,
                                    "android": {"priority": "high", "collapse_key": "power", "ttl": "86400s"}}}
                r = self._http().post(url, json=body, headers=headers, timeout=TIMEOUT)
                if r.status_code == 200:
                    continue
                if _unregistered(r):
                    self._drop(t)
                else:
                    bad += 1
                    self._failed(f"FCM answered {r.status_code}")
            if bad:
                self._again()
            else:
                self._worked()
        except Exception as e:  # noqa: BLE001 — no network, Google down: tried again shortly
            self._failed(type(e).__name__)
            self._again()

    def _again(self) -> None:
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._retry)

    def _failed(self, why: str) -> None:
        if not self._failing:
            self._failing = True
            log.warning("Couldn't tell the phones the room changed (%s); will keep trying", why)

    def _worked(self) -> None:
        if self._failing:
            self._failing = False
            log.info("Telling the phones works again")

    def _http(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
        return self._session

    def _token(self) -> str:
        c = self._credentials
        if not c.valid:
            from google.auth.transport.requests import Request

            class Quick(Request):           # google-auth's own default waits two minutes
                def __call__(self, *a, timeout=TIMEOUT, **kw):
                    return super().__call__(*a, timeout=timeout, **kw)
            c.refresh(Quick(self._http()))
        return c.token

    def close(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)


def _unregistered(r) -> bool:
    """Has FCM said this token will never work again (the app was removed, or it was never a real token)?"""
    if r.status_code == 404:
        return True
    try:
        err = r.json().get("error", {})
    except Exception:  # noqa: BLE001
        return False
    codes = {d.get("errorCode") for d in err.get("details", []) if isinstance(d, dict)}
    if "UNREGISTERED" in codes:
        return True
    return r.status_code == 400 and "registration token" in str(err.get("message", "")).lower()
