"""The home-screen widget's power switch (GET and POST /api/power): the same as the app's power button (All off
switches every light off, All on asks the desk), and what it says is lit is what the button shows (no lights are
contacted, nothing is listened to)."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import desk as desk_mod
from lightdesk import server
from tests.helpers import close_sockets, desk_files



class PowerApi(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        desk_files(Path(tmp.name))
        for target in ("start", "stop"):
            p = mock.patch.object(desk_mod.listener, target)
            p.start()
            self.addCleanup(p.stop)
        self.d = desk_mod.Desk(Path(tmp.name) / "lights.json")
        self.addCleanup(close_sockets, self.d)
        p = mock.patch.object(server, "desk", self.d)
        p.start()
        self.addCleanup(p.stop)

    def get(self):
        return asyncio.run(server.power_get())["on"]

    def post(self, body):
        return asyncio.run(server.power_post(body))["on"]

    def test_off_switches_every_light_off_like_all_off(self):
        self.post({"on": True})
        self.assertTrue(self.get())
        with mock.patch.object(self.d, "set", wraps=self.d.set) as s:
            self.assertFalse(self.post({"on": False}))
        s.assert_called_once_with(list(self.d.lights), on=False)    # the app's All off: every light, on False
        self.assertFalse(any(l.state.on for l in self.d.lights.values()))
        self.assertFalse(self.get())

    def test_on_asks_the_desk_like_all_on(self):
        self.post({"on": False})
        with mock.patch.object(self.d, "all_on", wraps=self.d.all_on) as a:
            self.assertTrue(self.post({"on": True}))
        a.assert_called_once_with()                                  # the house decides, as with the app's All on
        self.assertTrue(self.get())

    def test_no_choice_turns_the_room_the_other_way(self):
        self.post({"on": False})
        self.assertTrue(self.post({}))
        self.assertFalse(self.post({"on": None}))
        self.assertTrue(self.post({"on": "yes"}))                   # not true or false: the other way too

    def test_brightness_at_zero_counts_as_off(self):
        self.post({"on": True})
        self.d.set_master(0, by="test")
        self.assertFalse(self.get())                                 # as the app's button: dark is off
        self.assertTrue(self.post({"on": True}))
        self.assertGreater(self.d.master, 0)

    def http(self, method, body=b""):
        """One request through the whole web app (ahead of the page files), as the widget sends it."""
        sent, got = [], [{"type": "http.request", "body": body, "more_body": False}]

        async def receive():
            return got.pop(0) if got else {"type": "http.disconnect"}

        async def send(m):
            sent.append(m)
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
                 "path": "/api/power", "raw_path": b"/api/power", "query_string": b"", "root_path": "",
                 "headers": [(b"content-type", b"application/json")] if body else [], "server": ("test", 80)}
        asyncio.run(server.app(scope, receive, send))
        status = next(m["status"] for m in sent if m["type"] == "http.response.start")
        return status, json.loads(b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body"))

    def test_through_the_web_app(self):
        self.assertEqual(self.http("POST", b'{"on": false}'), (200, {"on": False}))
        self.assertEqual(self.http("GET"), (200, {"on": False}))
        self.assertEqual(self.http("POST", b'{"on": true}'), (200, {"on": True}))
        self.assertEqual(self.http("POST"), (200, {"on": False}))          # no body: the other way


if __name__ == "__main__":
    unittest.main()
