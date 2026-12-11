"""Only the Pi's desk service drives the house (live.py). 1 Dec 2026: a stray `python -m lightdesk --help` on Peter's PC
started a whole desk, which drove all 10 lights against the Pi's for over an hour.
Nothing here starts a desk or a server; nothing leaves this computer (192.0.2.x is TEST-NET, refused before sending)."""
import asyncio
import contextlib
import io
import socket
import unittest
from unittest import mock

from lightdesk import __main__ as start
from lightdesk import live, tv
from lightdesk.desk import Desk
from lightdesk.drivers import WispDriver
from tests import real_socket

FAR = ("192.0.2.1", 9)


def must_not_run(*args, **kwargs):
    raise AssertionError("the desk started")


class Reset(unittest.TestCase):
    def setUp(self):
        saved = live._house, live._held, live._armed
        self.addCleanup(lambda: setattr(live, "_house", saved[0]) or setattr(live, "_held", saved[1])
                        or setattr(live, "_armed", saved[2]))


class CommandLine(Reset):
    def run_main(self, argv, environ=None):
        with mock.patch.object(start, "setup_logging") as logs, mock.patch.object(start, "faulthandler"), \
                mock.patch.object(start, "lan_address", lambda: "here"), \
                mock.patch.object(start.uvicorn, "run") as run, mock.patch.dict("os.environ", environ or {}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            if environ is None:
                start.os.environ.pop("NOTIFY_SOCKET", None)
            start.main(argv)
        return logs, run

    def test_help_and_unknown_arguments_end_before_anything_starts(self):
        for argv, code in ((["--help"], 0), (["-h"], 0), (["--bogus"], 2), (["service"], 2)):
            with self.subTest(argv=argv), mock.patch.object(start, "setup_logging", must_not_run), \
                    mock.patch.object(start.uvicorn, "run", must_not_run), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ended:
                    start.main(argv)
                self.assertEqual(ended.exception.code, code)

    def test_a_dry_run_ends_before_anything_starts(self):
        # --dry-run only prints the registry (test_registry.DryRun): no log, no house decision, no server
        with mock.patch.object(start, "setup_logging", must_not_run), \
                mock.patch.object(start.live, "choose", must_not_run), \
                mock.patch.object(start.uvicorn, "run", must_not_run), \
                mock.patch.object(start, "dry_run", return_value=0) as dry:
            with self.assertRaises(SystemExit) as ended:
                start.main(["--dry-run"])
        self.assertEqual(ended.exception.code, 0)
        dry.assert_called_once()

    def test_a_desk_started_by_hand_is_muted(self):
        live.choose(True)
        with self.assertLogs("lightdesk", "WARNING") as said:
            _, run = self.run_main([])
        run.assert_called_once()
        self.assertFalse(live._house)
        self.assertIn("Muted", said.output[0])

    def test_the_service_without_systemd_is_muted(self):
        # The deploy's trial (tests/pi_release_trial.sh) runs --service by hand.
        with self.assertLogs("lightdesk", "WARNING"):
            self.run_main(["--service"])
        self.assertFalse(live._house)

    def test_the_pi_service_drives_the_house(self):
        self.run_main(["--service"], {"NOTIFY_SOCKET": "/run/systemd/notify"})
        self.assertTrue(live._house)

    def test_the_override(self):
        self.run_main(["--drive-real-lights"])
        self.assertTrue(live._house)


class Decision(unittest.TestCase):
    def test_who_may_reach_the_house(self):
        systemd, none = {"NOTIFY_SOCKET": "/run/systemd/notify"}, {}
        for service, override, environ, house in ((False, False, none, False), (True, False, none, False),
                                                  (False, False, systemd, False), (True, False, systemd, True),
                                                  (False, True, none, True), (True, True, systemd, True)):
            with self.subTest(service=service, override=override, environ=environ):
                self.assertEqual(live.may_reach_house(service, override, environ), house)


class Interlock(Reset):
    def test_a_muted_desk_reaches_only_this_computer(self):
        live.choose(False)
        with live.interlock():
            self.assertTrue(live.muted())
            with real_socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                with self.assertRaises(live.Muted):
                    s.sendto(b"x", FAR)
                with self.assertRaises(live.Muted):
                    s.connect(FAR)
            with real_socket(socket.AF_INET, socket.SOCK_STREAM) as s, self.assertRaises(live.Muted):
                s.connect(FAR)
            with real_socket(socket.AF_INET, socket.SOCK_DGRAM) as s, \
                    real_socket(socket.AF_INET, socket.SOCK_DGRAM) as here:
                here.bind(("127.0.0.1", 0))
                s.sendto(b"x", here.getsockname())
                s.connect(("localhost", here.getsockname()[1]))
            live.check("/run/systemd/notify")            # a Unix socket: systemd's notify is this computer
            live.check(("::1", 9, 0, 0))
            self.assertIsInstance(live.Muted("x"), OSError)
        self.assertFalse(live.muted())
        live.check(FAR)                                     # stopped: no longer refused

    def test_the_pi_service_is_not_held(self):
        live.choose(True)
        with live.interlock():
            self.assertFalse(live.muted())
            live.check(FAR)

    def desk(self, seen, fail=False):
        """A Desk with its own start and stop work stubbed out: only the holding is real."""
        d = Desk.__new__(Desk)

        async def started():
            seen.append(("start", live.muted()))
            if fail:
                raise RuntimeError("no lights file")

        async def stopped():
            seen.append(("stop", live.muted()))

        d._start, d._stop = started, stopped
        return d

    def test_every_desk_is_held_from_start_to_stop(self):
        # However it was started: a server, uvicorn by hand, a tool's script. Two at once stay held till the last stops.
        live.choose(False)
        seen = []
        one, two = self.desk(seen), self.desk(seen)

        async def run():
            await one.start()
            await two.start()
            await one.start()                           # (started again: still one hold)
            await one.stop()
            seen.append(("one stopped", live.muted()))
            await two.stop()
            await two.stop()                            # (stopped again: nothing more to let go)
        asyncio.run(run())
        self.assertEqual(seen, [("start", True), ("start", True), ("start", True), ("stop", True),
                                ("one stopped", True), ("stop", True), ("stop", False)])
        self.assertFalse(live.muted())

    def test_a_desk_that_fails_to_start_lets_go(self):
        live.choose(False)
        with self.assertRaises(RuntimeError):
            asyncio.run(self.desk([], fail=True).start())
        self.assertFalse(live.muted())

    def test_the_pi_service_desk_is_not_held(self):
        live.choose(True)
        seen = []
        asyncio.run(self.desk(seen).start())
        self.assertEqual(seen, [("start", False)])

    def test_a_muted_desk_sends_no_health_email(self):
        live.choose(False)
        d = Desk.__new__(Desk)
        with mock.patch.dict("os.environ"), live.interlock(), self.assertLogs("lightdesk", "INFO") as said, \
                mock.patch.object(Desk, "ALERT_SCRIPT", mock.Mock(exists=lambda: True)), \
                mock.patch.object(Desk, "ALERTS_CLONE", mock.MagicMock()), \
                mock.patch("asyncio.create_subprocess_exec", must_not_run):
            Desk.ALERTS_CLONE.__truediv__.return_value.is_dir.return_value = True
            start.os.environ.pop("LIGHTDESK_NO_ALERTS", None)
            self.assertTrue(asyncio.run(d._send_alert("A light is gone", "body", False)))
        self.assertIn("only logged", said.output[-1])


class PastTheHook(Reset):
    """The two ways out the audit hook can't see check for themselves."""

    def test_the_tv_is_not_asked(self):
        live.choose(False)
        with mock.patch.object(tv.asyncio, "open_connection", must_not_run), live.interlock(), \
                self.assertRaises(live.Muted):
            asyncio.run(tv.ask(FAR[0]))

    def test_the_wisps_port_is_not_opened(self):
        live.choose(False)
        port = mock.Mock()
        w = WispDriver({"port": "COM9"})
        with mock.patch("serial.serial_for_url", lambda name, **kw: port), live.interlock():
            self.assertIsNone(w._open())
        port.open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
