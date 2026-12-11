"""systemd's watchdog (lightdesk/systemd.py, scripts/pi/lightdesk.service): the desk says READY=1 once its output tick
has gone round, then WATCHDOG=1 only while that tick keeps going round without an error, and STOPPING=1 on the way
out. Off the Pi's service (no NOTIFY_SOCKET) nothing is sent at all.

No sockets opened: datagrams go to a fake socket.

Run: .venv/Scripts/python.exe -m unittest tests.test_watchdog
"""
import asyncio
import contextlib
import os
import socket
import unittest
from unittest import mock

from lightdesk import systemd
from lightdesk.outputs import Outputs
from lightdesk.systemd import Watchdog, notify, watchdog_interval


class FakeSocket:
    """Records what a notify did with it."""
    made: list = []

    def __init__(self, family, kind):
        self.family, self.kind, self.to, self.sent = family, kind, None, []
        FakeSocket.made.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def connect(self, path):
        self.to = path

    def sendall(self, data):
        self.sent.append(data)


class Notify(unittest.TestCase):
    def setUp(self):
        FakeSocket.made = []
        if getattr(socket, "AF_UNIX", None) is None:        # (Windows' Python may lack it: notify's own guard)
            p = mock.patch.object(socket, "AF_UNIX", 1, create=True)
            p.start()
            self.addCleanup(p.stop)

    def test_nothing_without_the_socket(self):
        for env in ({}, {"NOTIFY_SOCKET": ""}, {"NOTIFY_SOCKET": "relative/path"}):
            with self.subTest(env=env):
                self.assertFalse(notify("READY=1", env, make_socket=FakeSocket))
        self.assertEqual(FakeSocket.made, [])

    def test_one_datagram_to_the_named_socket(self):
        self.assertTrue(notify("READY=1\nSTATUS=x", {"NOTIFY_SOCKET": "/run/systemd/notify"}, make_socket=FakeSocket))
        (s,) = FakeSocket.made
        self.assertEqual((s.family, s.kind, s.to, s.sent),
                         (socket.AF_UNIX, socket.SOCK_DGRAM, "/run/systemd/notify", [b"READY=1\nSTATUS=x"]))

    def test_an_abstract_socket(self):
        notify("WATCHDOG=1", {"NOTIFY_SOCKET": "@abc"}, make_socket=FakeSocket)
        self.assertEqual(FakeSocket.made[0].to, "\0abc")

    def test_a_failed_send_never_raises(self):
        def broken(*a):
            raise OSError("no such socket")
        self.assertFalse(notify("WATCHDOG=1", {"NOTIFY_SOCKET": "/x"}, make_socket=broken))

    def test_the_interval_is_a_quarter_of_watchdogsec(self):
        me = str(os.getpid())
        self.assertEqual(watchdog_interval({"WATCHDOG_USEC": "30000000"}), 7.5)
        self.assertEqual(watchdog_interval({"WATCHDOG_USEC": "30000000", "WATCHDOG_PID": me}), 7.5)
        for env in ({}, {"WATCHDOG_USEC": "x"}, {"WATCHDOG_USEC": "0"},
                    {"WATCHDOG_USEC": "30000000", "WATCHDOG_PID": "1"}):
            with self.subTest(env=env):
                self.assertIsNone(watchdog_interval(env))

    def test_the_unit_file_asks_for_it(self):
        from pathlib import Path
        unit = (Path(__file__).resolve().parent.parent / "scripts" / "pi" / "lightdesk.service").read_text()
        for line in ("Type=notify", "NotifyAccess=main", "WatchdogSec=30", "RestartSec=2", "Restart=always"):
            self.assertIn("\n" + line + "\n", unit)


class Beats(unittest.TestCase):
    ENV = {"NOTIFY_SOCKET": "/run/systemd/notify", "WATCHDOG_USEC": "30000000"}

    def make(self, env=ENV):
        self.now, self.sent = 0.0, []
        return Watchdog(env, send=lambda msg, env: self.sent.append(msg), clock=lambda: self.now)

    def test_ready_once_then_a_ping_at_most_every_interval(self):
        w = self.make()
        for t in (0.0, 1.0, 7.0, 7.5, 8.0, 14.9, 15.0):
            self.now = t
            w.beat()
        self.assertEqual(self.sent, ["READY=1\nSTATUS=Sending to the lights", "WATCHDOG=1", "WATCHDOG=1"])

    def test_nothing_off_the_service(self):
        w = self.make({})
        w.beat()
        w.stopping()
        self.assertEqual(self.sent, [])

    def test_stopping(self):
        w = self.make()
        w.stopping()
        self.assertEqual(self.sent, ["STOPPING=1\nSTATUS=Stopping"])

    def test_the_real_send_is_notify(self):
        self.assertIs(Watchdog({}).send, systemd.notify)


class OnlyOnProgress(unittest.TestCase):
    """Outputs.run beats only after a tick that went round: a tick that fails every time, or a loop that never gets
    back to it, goes quiet, so systemd restarts the desk."""

    def run_ticks(self, results):
        beats = []
        w = mock.Mock(spec=Watchdog)
        w.beat.side_effect = lambda: beats.append(len(calls))
        calls = []

        def tick(now):
            calls.append(now)
            r = results[len(calls) - 1]
            if r is not None:
                raise r

        async def sleep(seconds):
            if len(calls) >= len(results):
                raise asyncio.CancelledError

        o = Outputs(mock.Mock(), clock=lambda: 0.0, sleep=sleep, watchdog=w)
        o.tick = tick
        with self.assertLogs("lightdesk", "ERROR") if any(results) else contextlib.nullcontext():
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(o.run())
        return beats

    def test_a_beat_after_each_tick_that_went_round(self):
        self.assertEqual(self.run_ticks([None, None, None]), [1, 2, 3])

    def test_no_beat_for_a_tick_that_failed(self):
        self.assertEqual(self.run_ticks([None, RuntimeError("x"), RuntimeError("y"), None]), [1, 4])

    def test_a_tick_that_always_fails_never_beats(self):
        self.assertEqual(self.run_ticks([RuntimeError("x")] * 5), [])


if __name__ == "__main__":
    unittest.main()
