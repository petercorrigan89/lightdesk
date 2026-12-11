"""The dimmer curve (Peter, 9 Nov 2026: "Lowest 10% seems to do more than the first 90%. Difference between 100 and 50
doesn't seem like much, but from 10 to 2 is huge").

Every level the phone shows or sends is a fader position on a perceptual curve (CIE L*, lightdesk/dimmer.py): 50
looks half as bright as 100 and each step looks the same size. Inside the desk levels stay light, so the looks, the
drivers and everything saved (the master in state.json, his brightness habits) give exactly the light they did.

Run: .venv/Scripts/python.exe -m unittest tests.test_dimmer_curve
"""
import asyncio
import json
import unittest
from unittest import mock

from lightdesk import dimmer, server
from lightdesk.files import wait_saved
from tests.helpers import DeskCase


def lightness(percent):
    """CIE L* of a percent of light (above 0.89%, where every fader step lands)."""
    return 116 * (percent / 100) ** (1 / 3) - 16


class TheCurve(unittest.TestCase):
    def test_ends_and_middle(self):
        self.assertEqual(dimmer.light(0), 0)
        self.assertAlmostEqual(dimmer.light(1), 1.0)               # the dimmest whole step every light can make
        self.assertAlmostEqual(dimmer.light(100), 100.0)
        self.assertAlmostEqual(lightness(dimmer.light(50.5)), (lightness(1) + 100) / 2, places=6)   # halfway along
        self.assertAlmostEqual(lightness(dimmer.light(50)), 50, delta=5)    # 50 looks about half as bright as 100
        self.assertTrue(18 < dimmer.light(50) < 26)                 # (about a fifth of the light: what half looks like)

    def test_every_step_looks_the_same_size(self):
        steps = [lightness(dimmer.light(p + 1)) - lightness(dimmer.light(p)) for p in range(1, 100)]
        self.assertLess(max(steps) - min(steps), 1e-9)

    def test_the_bottom_spreads_out(self):
        # Before, fader 10 to 2 was 10% to 2% of the light; now that stretch is 2.5% to 1.1%, and 100 to 50 does more.
        self.assertLess(dimmer.light(10) - dimmer.light(2), 2)
        self.assertGreater(100 - dimmer.light(50), 70)

    def test_it_runs_both_ways(self):
        for p in [0, 0.5, 1, 2, 7.5, 33, 50, 99, 100]:
            self.assertAlmostEqual(dimmer.position(dimmer.light(p)), p, places=9)
        for light in [0.2, 1, 3, 20, 64, 100]:
            self.assertAlmostEqual(dimmer.light(dimmer.position(light)), light, places=9)
        self.assertEqual([dimmer.shown(x) for x in (0, 0.1, 1, 100)], [0, 1, 1, 100])   # lit is at least 1
        prev = -1
        for i in range(0, 1001):
            p = dimmer.light(i / 10)
            self.assertGreaterEqual(p, prev)                        # never back on itself
            prev = p


class ThePhone(DeskCase):
    """The phone's messages go through the curve on the way in, and the snapshot comes out on it."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(server, "desk", self.desk)
        p.start()
        self.addCleanup(p.stop)

    def send(self, **msg):
        asyncio.run(server.handle(None, msg))

    def test_the_master(self):
        d = self.desk
        d.tune_mode("music", palette="turrell")
        d.set_mode("music")                                         # the bar is the master here
        self.send(type="master", value=50.5)
        self.assertAlmostEqual(lightness(d.master), (lightness(1) + 100) / 2, delta=0.1)   # halfway in lightness
        self.assertEqual(d.snapshot()["master"], 50)                                       # the phone's whole step
        self.send(type="master", value=0)
        self.assertEqual((d.master, d.snapshot()["master"]), (0, 0))

    def test_the_bottom_of_the_master_has_its_own_steps(self):
        d = self.desk
        masters = []
        for p in range(1, 11):
            self.send(type="master", value=p)
            self.assertEqual(d.snapshot()["master"], p)
            masters.append(d.master)
        self.assertEqual(len(set(masters)), 10)                     # ten different levels, not 1% four times over

    def test_the_room_lands_where_his_finger_is(self):
        d = self.desk
        d.tune_mode("living", palette="white-sun")
        d.set_mode("living")
        d.set_master(100, by="test")
        d.run.engine.hour_fn = lambda: 10.0
        for p in (60, 30, 8, 2):
            self.send(type="room_level", value=p)
            rl = d.snapshot()["roomLevel"]
            self.assertLessEqual(abs(rl["level"] - p), 1, p)
            self.assertAlmostEqual(d.room_level(exact=True)["level"], dimmer.light(p), delta=0.05 * dimmer.light(p))
            self.assertEqual(d.house.habits.records[-1]["value"], round(d.shown_level(), 1))   # learned as light

    def test_each_light(self):
        d = self.desk
        lid = next(iter(d.lights))
        self.send(type="set", ids=[lid], brightness=50)
        self.assertEqual(d.lights[lid].state.brightness, round(dimmer.light(50)))
        shown = {x["id"]: x for x in d.snapshot()["lights"]}[lid]["brightness"]
        self.assertLessEqual(abs(shown - 50), 1)

    def test_follows_the_sun_and_theatre_settings(self):
        d = self.desk
        halfway = (lightness(1) + 100) / 2                    # fader 50.5: halfway in lightness from the bottom step to full
        self.send(type="day_set", evening=0.505, warmth=0.3)
        self.assertAlmostEqual(lightness(d.day["evening"] * 100), halfway, delta=0.1)   # kept as light
        self.assertEqual(d.day["warmth"], 0.3)                                           # (not a level)
        day = d.snapshot()["mode"]["day"]
        self.assertAlmostEqual(day["evening"], 0.505, delta=0.005)
        self.assertEqual(day["warmth"], 0.3)
        self.send(type="theatre_levels", bright=0.505, music=0.5)
        self.assertAlmostEqual(lightness(d.theatre_levels["bright"] * 100), halfway, delta=0.1)
        self.assertEqual(d.theatre_levels["music"], 0.5)                                 # (how far music moves it)
        self.assertAlmostEqual(d.snapshot()["mode"]["theatreLevels"]["bright"], 0.505, delta=0.005)

    def test_junk_still_changes_nothing(self):
        d = self.desk
        before = d.master
        for junk in (None, "x", float("nan"), [3], True):
            self.send(type="room_level", value=junk)
        self.assertEqual(d.master, before)


class SavedLevels(DeskCase):
    """Everything saved was light, and stays light: it gives the same room, on a new number."""

    def test_an_old_master_gives_the_same_light(self):
        self.assertTrue(wait_saved(5))       # (the desk's own saves land first)
        state = json.loads(self.desk.state_path.read_text()) if self.desk.state_path.exists() else {}
        state["master"] = 50
        self.desk.state_path.write_text(json.dumps(state))
        self.desk._load_state()
        self.assertEqual(self.desk.master, 50)                      # the light it was ...
        self.assertEqual(self.desk.snapshot()["master"], dimmer.shown(50))   # ... at the fader that gives it (74)

    def test_habits_land_where_he_set_them_and_count_on_the_fader(self):
        h = self.desk.house.habits
        for n, v in enumerate((2.0, 2.4, 2.2)):
            h.note("brightness", "music", "evening", v, 1000 + 600 * n)
        self.assertEqual(h.usual("brightness", "music", "evening"), 2.2)   # the light he had, exactly
        h.records.clear()
        for n, v in enumerate((2.0, 8.0, 2.0, 8.0)):                # fader 2 and 30: different choices now
            h.note("brightness", "music", "night", v, 1000 + 600 * n)
        self.assertIsNone(h.usual("brightness", "music", "night"))
        h.records.clear()
        for n, v in enumerate((85.0, 95.0, 90.0)):                  # fader 93 to 98: the same choice
            h.note("brightness", "music", "day", v, 1000 + 600 * n)
        self.assertEqual(h.usual("brightness", "music", "day"), 90.0)


if __name__ == "__main__":
    unittest.main()
