"""The hall dimmer (output_stage.Hall): the hall bulbs run below the room, smoothly, and the settings are kept.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import json
import tempfile
import unittest
from pathlib import Path

from lightdesk.output_stage import Hall
from lightdesk.drivers import Output
from tests.helpers import real_desk


class HallLevel(unittest.TestCase):
    def test_default_cuts(self):
        self.assertAlmostEqual(Hall.cut(100, 20, 10), 80.0)
        self.assertAlmostEqual(Hall.cut(20, 20, 10), 18.0)       # low-level cut at 20% and below
        self.assertAlmostEqual(Hall.cut(12, 20, 10), 10.8)

    def test_stops_cutting_at_the_minimum(self):
        self.assertAlmostEqual(Hall.cut(1, 20, 10), 1.0)
        self.assertLess(Hall.cut(10, 20, 10), 10.0)

    def test_always_below_the_room_and_smooth(self):
        prev = 0.0
        for i in range(1, 1001):
            room = i / 10
            h = Hall.cut(room, 20, 10)
            self.assertLessEqual(h, room)
            self.assertGreaterEqual(h, prev)                 # brighter room, never a dimmer hall
            self.assertLess(h - prev, 0.1 * 1.0 + 1e-9)       # no jumps: a 0.1% step moves it at most 0.1%
            prev = h

    def test_off_and_clean(self):
        out = Output(True, 50, kelvin=2700)
        self.assertIs(Hall.dim(out, {"on": False, "full": 20, "low": 10}), out)
        self.assertEqual(Hall.clean({"full": 99, "low": -5}), {"on": True, "full": 50.0, "low": 0.0})
        self.assertEqual(Hall.clean({"full": "x", "on": 0}), {"on": False, "full": 20.0, "low": 10.0})

    def test_exact_is_used(self):
        out = Hall.dim(Output(True, 15, rgb=(255, 0, 0), exact=15.4), {"on": True, "full": 20, "low": 10})
        self.assertAlmostEqual(out.exact, Hall.cut(15.4, 20, 10))
        self.assertEqual(out.rgb, (255, 0, 0))


class DeskHall(unittest.TestCase):
    def make(self, tmp):
        """The real desk on the project's settings in tmp, its sockets closed and its saves landed when the test ends."""
        return real_desk(self.addCleanup, tmp)

    def test_only_the_hall_is_cut_and_settings_round_trip(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        tmp = Path(folder.name)
        d = self.make(tmp)
        self.assertEqual(d.hall_ids, {"hall1", "hall2"})
        d.set(["hall1", "ceiling1"], on=True, brightness=100)
        self.assertEqual(d.boss.output(d.lights["ceiling1"]).brightness, 100)
        self.assertAlmostEqual(d.boss.output(d.lights["hall1"]).exact, 80.0)
        d.set_hall_dimmer(full=30, low=5)
        self.assertAlmostEqual(d.boss.output(d.lights["hall1"]).exact, 70.0)
        d.set_hall_dimmer(on=False)
        self.assertEqual(d.boss.output(d.lights["hall1"]).brightness, 100)
        saved = json.loads(json.dumps(d._state_dict()))
        (tmp / "state.json").write_text(json.dumps(saved), encoding="utf-8")
        d2 = self.make(tmp)
        d2._load_state()
        self.assertEqual(d2.hall_dimmer, {"on": False, "full": 30.0, "low": 5.0})
        self.assertEqual(d2.snapshot(include_palettes=False)["hallDimmer"]["full"], 30.0)


if __name__ == "__main__":
    unittest.main()
