"""Telling the phones when the room goes on or off (lightdesk/push.py, FCM): one message per change, nothing when
nothing changed, a burst sending once, a dead phone dropped, no key meaning push is quietly off. Google is never
contacted: the sign-in and HTTPS are stand-ins.

Each test waits for what it is waiting for (the burst settled, the retry sent), not for a fixed time: a fixed 50 ms
lost the race on a busy machine (Windows wakes timers in ~16 ms steps), the loop closing with a send still to come,
which also left the next burst ignored as already pending."""
import asyncio
import json
import tempfile
import time
import unittest
from concurrent.futures import Executor, Future
from pathlib import Path
from unittest import mock

from lightdesk import push as push_mod
from lightdesk.files import wait_saved
from lightdesk import server
from lightdesk.push import Push
from tests.helpers import close_sockets, desk_files

TOKEN_A = "phone-a-" + "x" * 40
TOKEN_B = "phone-b-" + "y" * 40


class Now(Executor):
    """Runs each send straight away, so a test sees it as soon as the loop has settled."""
    def submit(self, fn, *args, **kwargs):
        f = Future()
        f.set_result(fn(*args, **kwargs))
        return f


async def until(done, within=10.0):
    """Let the loop run until done() (the push's own timers and sends included), or fail after `within` seconds."""
    give_up = time.monotonic() + within
    while not done():
        if time.monotonic() > give_up:
            raise AssertionError("timed out waiting for the push to settle")
        await asyncio.sleep(0.002)


def settled(p):
    """Nothing waiting to be told: the burst's timer has fired and (with Now) its sends are done."""
    return lambda: not p._pending


class Answer:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body or {}

    def json(self):
        return self._body


class PushTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(wait_saved, 10.0)   # (saves land before the folder is cleared)
        self.dir = Path(tmp.name)
        self.key = self.dir / "secrets" / "fcm-service-account.json"
        self.key.parent.mkdir()
        self.key.write_text(json.dumps({"type": "service_account", "project_id": "lightdesk-test",
                                        "private_key": "not a real key"}))
        self.on = False
        self.creds = mock.Mock(valid=True, token="access-token")
        self.http = mock.Mock()
        self.http.post.return_value = Answer()

    def make(self, key=None, **kw):
        return Push(self.dir / "push_tokens.json", key or self.key, lambda: self.on, settle=0.01,
                    credentials=self.creds, session=self.http, executor=Now(), **kw)

    def run_changes(self, p, *steps, done=None):
        """Each step: the room's state, then a burst of changes; the loop runs until each burst has settled (and,
        at the end, until done(), when given)."""
        async def go():
            for on, n in steps:
                self.on = on
                for _ in range(n):
                    p.changed()
                await until(settled(p))
            if done is not None:
                await until(done)
        asyncio.run(go())

    def sent(self):
        return [(c.kwargs["json"]["message"]["token"], c.kwargs["json"]["message"]["data"]["on"])
                for c in self.http.post.call_args_list]

    def test_a_change_sends_once_to_every_phone(self):
        p = self.make()
        p.register(TOKEN_A)
        p.register(TOKEN_B)
        self.run_changes(p, (True, 1))
        self.assertEqual(sorted(self.sent()), [(TOKEN_A, "true"), (TOKEN_B, "true")])
        c = self.http.post.call_args
        self.assertEqual(c.args[0], "https://fcm.googleapis.com/v1/projects/lightdesk-test/messages:send")
        self.assertEqual(c.kwargs["headers"]["Authorization"], "Bearer access-token")
        msg = c.kwargs["json"]["message"]
        self.assertEqual(msg["android"]["priority"], "high")
        self.assertEqual(msg["android"]["collapse_key"], "power")      # an offline phone gets only the latest
        self.assertNotIn("notification", msg)                  # quiet: data only
        self.assertEqual(msg["data"]["type"], "power")
        self.assertTrue(all(isinstance(v, str) for v in msg["data"].values()))   # FCM data values are strings
        self.assertLessEqual(c.kwargs["timeout"], 10)

    def test_no_change_sends_nothing(self):
        p = self.make()
        p.register(TOKEN_A)
        self.run_changes(p, (False, 1))                        # the first one tells the phone where things are
        self.http.post.reset_mock()
        self.run_changes(p, (False, 5), (False, 3))            # changes on the desk, the room still off
        self.http.post.assert_not_called()
        self.run_changes(p, (True, 1), (True, 4))
        self.assertEqual(self.sent(), [(TOKEN_A, "true")])

    def test_a_burst_sends_once_after_it_settles(self):
        p = self.make()
        p.register(TOKEN_A)

        async def go():
            self.on = False
            p.changed()
            self.on = True                                     # on, off, on within the settle time
            p.changed()
            self.on = False
            p.changed()
            self.on = True
            await until(settled(p))
        asyncio.run(go())
        self.assertEqual(self.sent(), [(TOKEN_A, "true")])

    def test_a_dead_phone_is_dropped(self):
        p = self.make()
        p.register(TOKEN_A)
        p.register(TOKEN_B)
        gone = Answer(404, {"error": {"status": "NOT_FOUND", "details": [{"errorCode": "UNREGISTERED"}]}})
        self.http.post.side_effect = lambda url, json, **kw: gone if json["message"]["token"] == TOKEN_A else Answer()
        self.run_changes(p, (True, 1))
        self.assertEqual(list(p.tokens), [TOKEN_B])
        self.assertTrue(wait_saved(5))       # (the save has reached the file)
        self.assertEqual(list(json.loads((self.dir / "push_tokens.json").read_text())), [TOKEN_B])   # saved
        self.http.post.reset_mock()
        self.run_changes(p, (False, 1))
        self.assertEqual(self.sent(), [(TOKEN_B, "false")])

    def test_a_failure_keeps_the_phone_and_tries_again(self):
        p = self.make()
        p.register(TOKEN_A)
        self.http.post.side_effect = [ConnectionError("no network"), Answer()]
        with mock.patch.object(push_mod, "RETRY", 0.01), self.assertLogs("lightdesk", "WARNING") as logs:
            self.run_changes(p, (True, 1), done=lambda: self.http.post.call_count == 2 and not p._pending)
        self.assertEqual(self.sent(), [(TOKEN_A, "true"), (TOKEN_A, "true")])   # tried again by itself
        self.assertEqual(list(p.tokens), [TOKEN_A])
        self.assertEqual(len(logs.output), 1)

    def test_no_key_means_push_is_off_without_errors(self):
        with self.assertNoLogs("lightdesk", "WARNING"):
            p = self.make(key=self.dir / "missing.json")
        self.assertFalse(p.enabled)
        self.assertTrue(p.register(TOKEN_A))                   # kept for when the key arrives
        self.run_changes(p, (True, 1), (False, 1))
        self.http.post.assert_not_called()

    def test_a_broken_key_is_off_and_not_logged(self):
        self.key.write_text("{ secret-looking-text")
        with self.assertLogs("lightdesk", "WARNING") as logs:
            p = self.make()
        self.assertFalse(p.enabled)
        self.assertNotIn("secret-looking-text", "\n".join(logs.output))

    def test_tokens_are_checked_and_remembered(self):
        p = self.make()
        for bad in (None, 5, "", "short", "has a space" * 5, "x" * 5000):
            self.assertFalse(p.register(bad))
        self.assertTrue(p.register(TOKEN_A))
        again = self.make()
        self.assertEqual(list(again.tokens), [TOKEN_A])
        for i in range(push_mod.MAX_TOKENS + 5):
            p.register(f"token-{i:03d}-" + "z" * 30)
        self.assertEqual(len(p.tokens), push_mod.MAX_TOKENS)
        self.assertNotIn(TOKEN_A, p.tokens)                    # the oldest went first

    def test_register_endpoint(self):
        p = self.make()
        with mock.patch.object(server, "push", p):
            self.assertTrue(asyncio.run(server.push_register({"token": TOKEN_A}))["ok"])
            self.assertFalse(asyncio.run(server.push_register({"token": 12}))["ok"])
            self.assertFalse(asyncio.run(server.push_register([]))["ok"])
        self.assertEqual(list(p.tokens), [TOKEN_A])

    def test_real_sign_in_with_a_key_file(self):
        """The real google-auth path: a key file (a throwaway key), the access token fetched once and reused."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        self.key.write_text(json.dumps({"type": "service_account", "project_id": "lightdesk-test", "private_key": pem,
                                        "private_key_id": "1", "client_email": "desk@lightdesk-test.iam.gserviceaccount.com",
                                        "token_uri": "https://oauth2.googleapis.com/token"}))
        self.creds = None
        grant = mock.Mock(status_code=200, headers={}, content=json.dumps(
            {"access_token": "fresh-token", "expires_in": 3600}).encode())
        self.http.request.return_value = grant
        p = self.make()
        self.assertTrue(p.enabled)
        p.register(TOKEN_A)
        self.run_changes(p, (True, 1), (False, 1))
        self.assertEqual(self.http.request.call_count, 1)       # signed in once
        self.assertLessEqual(self.http.request.call_args.kwargs["timeout"], 10)
        self.assertEqual({c.kwargs["headers"]["Authorization"] for c in self.http.post.call_args_list}, {"Bearer fresh-token"})

    def test_every_way_the_room_changes_tells_the_phones(self):
        """Wired to a real desk: the widget's switch, All off, the brightness to 0 and back."""
        from lightdesk import desk as desk_mod
        desk_files(self.dir)
        for target in ("start", "stop"):
            patch = mock.patch.object(desk_mod.listener, target)
            patch.start()
            self.addCleanup(patch.stop)
        d = desk_mod.Desk(self.dir / "lights.json")
        self.addCleanup(close_sockets, d)
        p = Push(self.dir / "push_tokens.json", self.key, lambda: server.power_on(d), settle=0.01,
                 credentials=self.creds, session=self.http, executor=Now())
        p.register(TOKEN_A)
        d.listeners.append(p.changed)

        async def go(step):
            step()
            await until(settled(p))
        for step in (lambda: server.set_power(d, True), lambda: server.set_power(d, False),
                     lambda: server.set_power(d, None), lambda: d.set_master(0, by="test"),
                     lambda: d.set_master(60, by="test"), lambda: d.set_master(80, by="test")):
            asyncio.run(go(step))
        self.assertEqual([on for _, on in self.sent()], ["true", "false", "true", "false", "true"])


if __name__ == "__main__":
    unittest.main()
