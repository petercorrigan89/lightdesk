"""Opening the wisp's port never resets the board: on the Pi (Linux) the desk leaves DTR/RTS as the kernel set them,
on Windows it opens with both low. The ESP32-C6 board (Espressif USB) is asked first. No serial port is opened."""
import unittest
from types import SimpleNamespace
from unittest import mock

from lightdesk.drivers import WispDriver


class FakeSerial:
    def __init__(self, port):
        self.port = port
        self.events = []

    def __setattr__(self, name, value):
        if name in ("dtr", "rts"):
            self.events.append((name, value))
        object.__setattr__(self, name, value)

    def open(self):
        self.events.append(("open",))

    def write(self, data):
        self.events.append(("write", data))

    def close(self):
        self.events.append(("close",))


def open_on(platform, ports=("/dev/ttyUSB0",)):
    made = []

    def serial_for_url(name, **kw):
        assert kw.get("do_not_open")
        made.append(FakeSerial(name))
        return made[-1]

    w = WispDriver({"port": ports[0]})
    with mock.patch("serial.serial_for_url", serial_for_url), \
            mock.patch("lightdesk.drivers.sys.platform", platform), \
            mock.patch.object(WispDriver, "_answer", staticmethod(lambda ser: b"[eth] up\n")):
        ser = w._open()
    return ser


class WispPortOpen(unittest.TestCase):
    def test_on_linux_the_lines_are_left_alone(self):
        # Lowering DTR after Linux has raised both pulls a classic board's EN low (and resets the C6 over USB).
        ser = open_on("linux")
        self.assertEqual(ser.events[0], ("open",))
        self.assertFalse(any(e[0] in ("dtr", "rts") for e in ser.events))

    def test_on_windows_both_lines_are_low_before_opening(self):
        ser = open_on("win32")
        opened = ser.events.index(("open",))
        self.assertEqual(set(ser.events[:opened]), {("dtr", False), ("rts", False)})
        self.assertFalse(any(e[0] in ("dtr", "rts") for e in ser.events[opened:]))

    def test_the_wisp_is_told_to_follow_straylight(self):
        ser = open_on("linux")
        self.assertIn(("write", b"src:osc\n"), ser.events)

    def test_the_c6_board_is_asked_first(self):
        ports = [SimpleNamespace(device="/dev/ttyUSB0", vid=0x10C4),     # classic board (CP210x)
                 SimpleNamespace(device="/dev/ttyACM0", vid=0x303A),     # the C6 board (Espressif USB)
                 SimpleNamespace(device="/dev/ttyAMA0", vid=None)]
        w = WispDriver({})
        with mock.patch("serial.tools.list_ports.comports", lambda: ports):
            self.assertEqual(w._candidates(), ["/dev/ttyACM0", "/dev/ttyUSB0"])


class AskAgain(unittest.TestCase):
    """26 Nov: after a restart the wisp missed its one answer and its port was left alone for a flat 5 minutes, so the
    6 lamps were dark until 00:40. A board that doesn't answer is asked again in seconds, then less and less often."""

    def setUp(self):
        self.now = 1000.0
        self.ports = [SimpleNamespace(device="/dev/ttyACM0", vid=0x1A86),     # the classic board (CH34x): never a wisp
                      SimpleNamespace(device="/dev/ttyACM1", vid=0x303A)]     # the wisp, which misses its first ask
        self.answers = {"/dev/ttyACM0": [b"unknown command\n"] * 99, "/dev/ttyACM1": [b"", b"[eth] up\n"]}
        self.w = WispDriver({})
        for p in (mock.patch("serial.tools.list_ports.comports", lambda: self.ports),
                  mock.patch("serial.serial_for_url", lambda name, **kw: FakeSerial(name)),
                  mock.patch("lightdesk.drivers.sys.platform", "linux"),
                  mock.patch("lightdesk.drivers.time.monotonic", lambda: self.now),
                  mock.patch.object(WispDriver, "_answer", staticmethod(lambda ser: self.answers[ser.port].pop(0)))):
            p.start()
            self.addCleanup(p.stop)

    def test_the_wisp_is_found_seconds_after_a_missed_answer(self):
        with self.assertLogs("lightdesk", "INFO") as said:
            self.assertIsNone(self.w._open())
        self.assertIn("/dev/ttyACM1 (heard b'')", said.output[0])
        self.now += WispDriver.ASK_FIRST
        ser = self.w._open()
        self.assertEqual(ser.port, "/dev/ttyACM1")
        self.assertNotIn("/dev/ttyACM1", self.w._not_wisp)

    def test_a_board_that_keeps_saying_no_is_asked_less_often(self):
        self.ports = self.ports[:1]
        asked = []
        with self.assertLogs("lightdesk", "DEBUG"):
            for _ in range(int(900 / WispDriver.RECONNECT)):
                if self.w._candidates():
                    asked.append(self.now)
                    self.w._open()
                self.now += WispDriver.RECONNECT
        gaps = [b - a for a, b in zip(asked, asked[1:])]
        self.assertEqual(gaps[:3], [5.0, 10.0, 20.0])
        self.assertEqual(max(gaps), WispDriver.ASK_AGAIN)
        self.assertEqual(gaps, sorted(gaps))

    def test_the_reconnect_tick_and_the_first_ask_again_are_separate(self):
        """Audit, 26 Nov: one RETRY set both the reconnect sleep and a missed board's first wait."""
        self.ports = self.ports[:1]
        asked = []
        with mock.patch.object(WispDriver, "RECONNECT", 1.0), self.assertLogs("lightdesk", "DEBUG"):
            for _ in range(30):
                if self.w._candidates():
                    asked.append(self.now)
                    self.w._open()
                self.now += WispDriver.RECONNECT
        self.assertEqual(asked[1] - asked[0], WispDriver.ASK_FIRST)

    def test_a_port_that_comes_back_is_asked_at_once(self):
        with self.assertLogs("lightdesk", "INFO"):
            self.w._open()
        self.assertEqual(self.w._candidates(), [])
        gone, self.ports = self.ports, []
        self.w._candidates()
        self.ports = gone
        self.assertEqual(self.w._candidates(), ["/dev/ttyACM1", "/dev/ttyACM0"])


if __name__ == "__main__":
    unittest.main()
