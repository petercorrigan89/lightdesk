"""The light bar's check: a slow answer now and then isn't the bar gone (it would set off a search of every address)."""
import asyncio
import io
import json
import unittest
from unittest import mock

from lightdesk.drivers import WledStrip


WLED_INFO = {"brand": "WLED", "ver": "0.15.0", "leds": {"count": 3}}


def answers(pattern, info=WLED_INFO):
    """urlopen standing in for the bar: True answers, False times out, in turn; the last one repeats."""
    left = list(pattern)

    def urlopen(url, timeout=None):
        ok = left.pop(0) if len(left) > 1 else left[0]
        if not ok:
            raise TimeoutError()
        url = getattr(url, "full_url", url)                 # (the desk asks with a Request for some paths)
        if url.endswith("/json/cfg"):
            return io.BytesIO(json.dumps({"hw": {"led": {"maxpwr": 0}}}).encode())
        return io.BytesIO(json.dumps(info).encode())
    return urlopen


class Done(Exception):
    """Raised by the stand-in wait to end the check loop after the checks a test asked for."""


class BarCheck(unittest.TestCase):
    def run_checks(self, pattern, count, info=WLED_INFO, mac=None):
        """Exactly `count` checks, counted by the wait after each one rather than timed (real short waits lose the
        race on a busy machine): the wait returns at once, and after the last check the loop is stopped there."""
        cfg = {"id": "bar", "name": "Light bar", "ip": "192.0.2.1", "pixels": 3}
        if mac:
            cfg["mac"] = mac
        d = WledStrip(cfg, mock.Mock())
        lost, back = [], []
        d.on_lost = lambda: lost.append(1)
        d.on_reconnect = lambda: back.append(1)
        checks = []

        async def after_a_check(seconds):
            self.assertEqual(seconds, d.CHECK_SECONDS)
            checks.append(1)
            if len(checks) == count:
                raise Done

        async def go():
            with mock.patch("urllib.request.urlopen", answers(pattern, info)),                     mock.patch.object(asyncio, "sleep", after_a_check), self.assertRaises(Done):
                await d._check_alive()
        asyncio.run(go())
        self.assertEqual(len(checks), count)
        return d, lost, back

    def test_a_few_slow_answers_are_not_lost(self):
        d, lost, back = self.run_checks([False, False, True, False, True], 6)
        self.assertEqual(lost, [])
        self.assertEqual(back, [])
        self.assertTrue(d.online)

    def test_three_missed_in_a_row_is_lost_once(self):
        d, lost, _ = self.run_checks([False], 8)
        self.assertEqual(len(lost), 1)
        self.assertFalse(d.online)

    def test_back_after_lost_says_so(self):
        d, lost, back = self.run_checks([False, False, False, False, True], 8)
        self.assertEqual(len(lost), 1)
        self.assertEqual(len(back), 1)
        self.assertTrue(d.online)

    def test_a_makers_wled_build_counts(self):
        """Athom's WLED bulbs name themselves in "brand"; they're still WLED and must not be marked gone."""
        athom = {"brand": "www.athom.tech", "product": "Athom_12W_Bulb", "ver": "0.15.0", "leds": {"count": 1}}
        d, lost, _ = self.run_checks([True], 6, athom)
        self.assertEqual(lost, [])
        self.assertTrue(d.online)

    def test_something_else_at_the_address_is_not_wled(self):
        d, lost, _ = self.run_checks([True], 6, {"name": "some other device"})
        self.assertEqual(len(lost), 1)
        self.assertFalse(d.online)

    def test_another_light_at_its_address_is_moved_at_once(self):
        """The router handed the bar's address to another WLED light (6 Dec, the two islands): that's proof it moved,
        so it's lost on the first check, not after MISSES_LOST, and the desk told once."""
        other = dict(WLED_INFO, mac="aabbccddee02")
        d, lost, _ = self.run_checks([True], 1, other, mac="02:a0:b1:c2:d3:e4")
        self.assertEqual((len(lost), d.online, d.moved), (1, False, True))
        d, lost, _ = self.run_checks([True], 6, other, mac="02:a0:b1:c2:d3:e4")
        self.assertEqual(len(lost), 1)

    def test_its_own_mac_answering_is_back_and_no_longer_moved(self):
        d, lost, back = self.run_checks([True], 3, dict(WLED_INFO, mac="02A0B1C2D3E4"), mac="02:a0:b1:c2:d3:e4")
        self.assertEqual((lost, d.online, d.moved), ([], True, False))

    def test_the_start_read_never_takes_another_lights_state(self):
        """The start's read (/json/si) checks the MAC the same way (one check, WledDriver._is_me): another light at
        the address reads as nothing, and the driver is marked moved for the desk to act on."""
        d = WledStrip({"id": "bar", "name": "Light bar", "ip": "192.0.2.1", "pixels": 3, "mac": "02a0b1c2d3e4"},
                      mock.Mock())
        si = {"state": {"on": True, "bri": 128}, "info": dict(WLED_INFO, mac="aabbccddee02")}
        with mock.patch.object(d, "_si", return_value=si):
            self.assertIsNone(asyncio.run(d.read()))
        self.assertTrue(d.moved)

    def test_a_late_start_read_never_marks_an_answering_light_moved(self):
        """Regression (review of PR 29, 7 Dec): a start read that comes back late, after the sweep found the light at
        its new address and a check heard it there, is stale news. It reads as nothing but leaves `moved` alone, so
        a later real move is still lost at once by its check (`_checked` acts only when not already moved)."""
        d = WledStrip({"id": "bar", "name": "Light bar", "ip": "192.0.2.1", "pixels": 3, "mac": "02a0b1c2d3e4"},
                      mock.Mock())
        d.online = True                                  # a check heard it: answering
        si = {"state": {"on": True, "bri": 128}, "info": dict(WLED_INFO, mac="aabbccddee02")}
        with mock.patch.object(d, "_si", return_value=si):
            self.assertIsNone(asyncio.run(d.read()))
        self.assertFalse(d.moved)
        d._checked(None, 1, 0.0, 0.0, moved=True)       # then it really moves: lost at once, not after 3 misses
        self.assertEqual((d.online, d.moved), (False, True))


if __name__ == "__main__":
    unittest.main()
