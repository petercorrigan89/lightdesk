"""The web server: an update reaches the phones without one stuck phone holding up the rest, or any work when no page
is open; a bad habits file can't break the page. No lights, no network."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import server
from lightdesk.house import Habits


class FakeSocket:
    def __init__(self, origin=None, host="192.168.1.121:8000"):
        self.headers = {"host": host, **({"origin": origin} if origin else {})}
        self.accepted = self.closed = False
        self.sent = []

    async def accept(self):
        self.accepted = True

    async def close(self, code=1000):
        self.closed = code

    async def send_text(self, msg):
        self.sent.append(msg)


class Stuck(FakeSocket):
    async def send_text(self, msg):
        await asyncio.sleep(3600)


class StuckClosing(Stuck):
    async def close(self, code=1000):
        await asyncio.sleep(3600)


class Updates(unittest.TestCase):
    def setUp(self):
        server.clients.clear()
        self.addCleanup(server.clients.clear)
        self.desk = mock.Mock(palettes_version=1)
        self.desk.snapshot.return_value = {"type": "state"}
        for name, value in (("desk", self.desk), ("_broadcast_pending", False), ("SEND_TIMEOUT", 0.05),
                            ("CLOSE_TIMEOUT", 0.05)):
            p = mock.patch.object(server, name, value)
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def run_broadcast():
        async def go():
            server.schedule_broadcast()
            await asyncio.gather(*list(server._background))
        asyncio.run(go())

    def test_no_page_open_no_work(self):
        self.run_broadcast()
        self.desk.snapshot.assert_not_called()

    def test_a_stuck_phone_holds_up_only_itself_and_is_let_go(self):
        stuck, fine = Stuck(), FakeSocket()
        server.clients.update({stuck, fine})
        self.run_broadcast()
        self.assertEqual(len(fine.sent), 1)
        self.assertEqual(server.clients, {fine})
        self.assertEqual(stuck.closed, 1011)            # closed, so the phone sees it and reconnects
        self.assertFalse(fine.closed)

    def test_a_close_that_sticks_too_holds_up_nothing(self):
        stuck, fine = StuckClosing(), FakeSocket()
        server.clients.update({stuck, fine})
        self.run_broadcast()                            # (ends: it would hang here)
        self.assertEqual(len(fine.sent), 1)
        self.assertEqual(server.clients, {fine})

    def test_a_failed_snapshot_is_logged_and_tried_again(self):
        fine = FakeSocket()
        server.clients.add(fine)
        self.desk.snapshot.side_effect = [RuntimeError("bad"), {"type": "state"}]
        with self.assertLogs("lightdesk", "ERROR"):
            self.run_broadcast()
        self.assertEqual(fine.sent, [])
        self.run_broadcast()
        self.assertEqual(len(fine.sent), 1)


class HabitsFile(unittest.TestCase):
    def test_a_bad_brightness_in_the_file_cant_break_the_phones_page(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "habits.json"
            good = {"what": "brightness", "ctx": "living", "band": "evening", "t": 1.0, "value": 40}
            path.write_text('{"choices": [' + ", ".join(['{"what": "brightness", "ctx": "living", "band": "evening",'
                                                         ' "t": 1.0, "value": "abc"}'] * 3 + [str(good).replace("'", '"')] * 3)
                            + "]}", encoding="utf-8")
            h = Habits(path)
        self.assertEqual(h.usual("brightness", "living", "evening"), 40)


if __name__ == "__main__":
    unittest.main()
