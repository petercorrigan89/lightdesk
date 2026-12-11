"""Follows the sun sets the brightness itself, and Firelight as a look of its own (Peter, 24 Oct 2026).

- With Follows the sun the house puts no master of its own on top (house.SUN_LEVEL): waking rises into the sun's
  curve, a hand-back glides back to it, his own brightness holds until a hand-back and is learned, never changing
  the curve. The house's own switches (what's on changed) keep the brightness where it is. Other looks keep the brightness as it was. Restarts and test tools change nothing and teach nothing.
- Firelight: the evening's fire at any hour, held steady as it is at solar midnight (fire.FIRELIGHT_BURN tunes it),
  burning down with the evening only with its switch on (off by default). Choosing it changes only the look.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from lightdesk import fire, sun
from lightdesk.files import wait_saved
from lightdesk.audio import Features
from lightdesk.house import GLIDE_BARS, SUN_LEVEL, WAKE_LEVEL, House
from lightdesk.scenes import DAY_DEFAULTS, describe_living, living_targets, sets_brightness, theatre_targets
from tests.helpers import DeskCase, FakeDesk, MUSIC, PLACE, QUIET

DAY = date(2026, 10, 24)
MOUNTS = {"w": "wall", "c": "ceiling", "f": "floor", "t": "table"}


class SunDesk(FakeDesk):
    def __init__(self, palette="white-sun"):
        super().__init__()
        self.palette = palette
        for m in ("living", "theatre"):
            self.mode_settings[m]["palette"] = palette

    def tune_mode(self, mode, by="you", **kw):
        if "palette" in kw:
            self.palette = kw["palette"]
            for m in ("living", "theatre"):
                self.mode_settings[m]["palette"] = kw["palette"]
        else:
            super().tune_mode(mode, by=by, **kw)

    def palette_exists(self, pid):
        return str(pid).startswith("white")


class HouseBrightness(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.addCleanup(wait_saved, 10.0)   # (saves land before the folder is cleared)
        self.hour, self.now = 20.0, 20 * 3600.0
        self.house = House(Path(self.dir.name) / "habits.json", lambda: self.hour, clock=lambda: self.now)
        self.desk = SunDesk()
        self.t = 0.0
        self.play(QUIET, 20)                   # the house has heard it's quiet (the first, quiet one: no change)

    def play(self, kind, seconds, step=0.1):
        f = Features(song=0, **kind)
        for _ in range(int(seconds / step)):
            self.t += step
            self.house.tick(self.t, f, self.desk)

    def settle(self):
        self.play(QUIET, 4 * GLIDE_BARS * 0.5 + 2)

    def test_only_follows_the_sun_sets_its_own_brightness(self):
        self.assertTrue(sets_brightness("white-sun"))
        for pid in ("white-fire", "white-candle", "whites", "velvet-bloom", None):
            self.assertFalse(sets_brightness(pid), pid)

    def test_restart_changes_nothing(self):
        self.assertEqual(self.desk.master, 80)             # what the room had (the house's old 80%): kept as it is
        self.assertFalse([c for c in self.desk.calls if c[0] == "master"])
        saved = self.house.to_dict()
        again = House(Path(self.dir.name) / "habits.json", lambda: self.hour, clock=lambda: self.now)
        again.load(saved)
        for _ in range(200):
            self.t += 0.1
            again.tick(self.t, Features(song=0, **QUIET), self.desk)
        self.assertEqual(self.desk.master, 80)
        self.assertEqual(again.habits.records, [])

    def test_a_hand_back_glides_to_the_sun(self):
        self.house.release(self.desk)                      # "Let the house decide again"
        self.assertEqual(self.desk.master, 80)             # no jump ...
        self.play(QUIET, 1.0)
        self.assertTrue(80 < self.desk.master < SUN_LEVEL, self.desk.master)   # ... it glides ...
        self.settle()
        self.assertEqual(self.desk.master, SUN_LEVEL)      # ... to the sun's own curve, nothing on top
        self.assertIn("Follows the sun", self.house.describe(self.desk)["choices"]["brightness"]["why"])
        steps = [c[1] for c in self.desk.calls if c[0] == "master"]
        self.assertTrue(all(b - a <= 3 for a, b in zip(steps, steps[1:])), steps)   # small steps only

    def test_a_situation_change_keeps_the_brightness(self):
        """The house's own switches keep the level, into Music and back to Living on Follows the sun (Peter, 9 Nov
        2026: "I think just leaves brightness and I can change them"); only a hand-back brings the sun's curve."""
        self.play(MUSIC, 30)                               # music: Music, the brightness kept
        self.assertEqual(self.desk.mode, "music")
        self.assertEqual(self.desk.master, 80)
        self.play(QUIET, 150)                              # 64 bars of quiet: Living with Follows the sun, over 8 bars
        self.assertEqual(self.desk.mode, "living")
        self.assertEqual(self.desk.master, 80)             # no climb back to the sun's curve
        self.assertFalse([c for c in self.desk.calls if c[0] == "master"])

    def test_other_looks_keep_the_brightness(self):
        self.desk.tune_mode("living", palette="white-candle")
        self.house.release(self.desk)
        self.settle()
        self.assertEqual(self.desk.master, 80)
        self.desk.tune_mode("living", palette="white-fire")   # Firelight: at his master, as it was
        self.house.release(self.desk)
        self.settle()
        self.assertEqual(self.desk.master, 80)

    def test_his_brightness_holds_is_learned_and_never_edits_the_curve(self):
        day_before = dict(DAY_DEFAULTS)
        for _ in range(3):
            self.now += 3600
            self.desk.set_master(55)
            self.house.chose("brightness", 55, "living", look="sun")
            self.settle()
            self.assertEqual(self.desk.master, 55)         # his until a hand-back
        self.assertEqual(self.house.habits.usual("brightness", "living-sun", "evening"), 55)
        self.assertIsNone(self.house.habits.usual("brightness", "living", "evening"))   # (apart from masters)
        self.house.release(self.desk)
        self.settle()
        self.assertEqual(self.desk.master, 55)             # the habit (the fake desk: the level he saw is the master;
                                                           # the real desk turns it into one, test_room_level.Habits)
        self.assertEqual(DAY_DEFAULTS, day_before)

    def test_a_test_tool_is_neither_held_nor_learned(self):
        from lightdesk import desk as desk_mod
        d = desk_mod.Desk.__new__(desk_mod.Desk)           # just set_master's own rules, on a bare desk
        d.house, d.lights, d.master, d._lit_master = self.house, {}, 80, 80
        d._changed = lambda lights: None
        d.set_master(30, by="test")
        self.assertNotIn("brightness", self.house.held)
        self.assertEqual(self.house.habits.records, [])

    def test_waking_rises_into_the_sun(self):
        self.house.switched_off()
        self.hour, self.now = 7.0, 86400 + 7 * 3600
        self.house.all_on(self.desk)
        self.assertEqual(self.desk.palette, "white-sun")
        self.assertEqual(self.desk.master, 15)             # from low ...
        self.play(QUIET, 40)
        self.assertEqual(self.desk.master, SUN_LEVEL)      # ... into the curve: dim with the morning fire
        self.assertIn("Follows the sun", self.house.describe(self.desk)["choices"]["brightness"]["why"])

    def test_waking_to_another_white_keeps_the_old_level(self):
        for n in range(3):                                 # he usually wakes to Candle
            self.house.habits.note("palette", "wake", "morning", "white-candle", 1000 + 100 * n)
        self.house.switched_off()
        self.hour, self.now = 7.0, 86400 + 7 * 3600
        self.house.all_on(self.desk)
        self.assertEqual(self.desk.palette, "white-candle")
        self.play(QUIET, 40)
        self.assertEqual(self.desk.master, WAKE_LEVEL)


class Firelight(unittest.TestCase):
    def setUp(self):
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        self.addCleanup(fire.set_burn_down, False)
        p = mock.patch.object(fire, "state", lambda h, when=None, real=fire.state: real(h, when or DAY))
        p.start()
        self.addCleanup(p.stop)
        rise, set_ = sun.sun_times(DAY)
        self.midnight = ((set_ + rise + 24) / 2) % 24

    def test_steady_as_the_middle_of_the_night(self):
        burn = fire._midnight_burn(DAY, PLACE["lat"], PLACE["lon"])
        self.assertAlmostEqual(burn, fire.burn_at(self.midnight, DAY, PLACE["lat"], PLACE["lon"]))
        night = living_targets(MOUNTS, self.midnight, look="white-sun")
        for hour in (3.0, 9.0, 12.0, 15.5, 19.0, 22.0):
            daylight, lit, b, _ = fire.look_state(hour, "fire", DAY)
            self.assertEqual((daylight, lit), (0.0, 1.0), hour)
            self.assertAlmostEqual(b, burn, places=6)
            got = living_targets(MOUNTS, hour, look="white-fire")
            for lid in MOUNTS:
                self.assertAlmostEqual(got[lid].exact, night[lid].exact, places=4, msg=(hour, lid))
                self.assertEqual(got[lid].kelvin, night[lid].kelvin, (hour, lid))

    def test_one_setting_tunes_it(self):
        with mock.patch.object(fire, "FIRELIGHT_BURN", 0.5):
            self.assertEqual(fire.look_state(12.0, "fire", DAY)[2], 0.5)
            fresh = living_targets(MOUNTS, 12.0, look="white-fire")["w"].exact
        darker = living_targets(MOUNTS, 12.0, look="white-fire")["w"].exact
        self.assertLessEqual(darker, fresh)

    def test_burn_down_switch(self):
        self.assertFalse(fire.burn_down())                 # off by default
        fire.set_burn_down(True)
        lv = [fire.look_state(h, "fire", DAY)[2] for h in (14.0, 20.0, 23.5)]
        self.assertEqual(lv[0], 0.0)                       # a fresh fire by day ...
        self.assertTrue(lv[0] < lv[1] < lv[2], lv)         # ... burning down through the evening
        self.assertIn("embers", describe_living(23.9, look="white-fire"))

    def test_theatre_and_the_bias_light(self):
        t = theatre_targets(MOUNTS, "casual", "f", look="white-fire", hour=13.0)
        n = theatre_targets(MOUNTS, "casual", "f", look="white-sun", hour=self.midnight)
        self.assertAlmostEqual(t["f"].exact, n["f"].exact, places=4)
        self.assertLess(t["f"].kelvin, 2200)               # the hearth, firelit at midday too

    def test_follows_the_sun_unchanged(self):
        self.assertGreater(living_targets(MOUNTS, 13.0, look="white-sun")["w"].kelvin, 4000)
        self.assertTrue(describe_living(12.5, look="white-sun").startswith("Follows the sun"))
        self.assertTrue(describe_living(12.5, look="white-fire").startswith("Firelight"))


class OnTheDesk(DeskCase):
    def test_listed_next_to_follows_the_sun(self):
        snap = self.desk.snapshot()
        for m in ("living", "theatre"):
            ids = [w["id"] for w in snap["mode"]["whites"][m]]
            self.assertEqual(ids[ids.index("white-sun") + 1], "white-fire")
        w = next(w for w in snap["mode"]["whites"]["living"] if w["id"] == "white-fire")
        self.assertEqual(w["name"], "Firelight")
        self.assertFalse(snap["mode"]["firelightBurn"])

    def test_choosing_it_changes_only_the_look(self):
        d = self.desk
        d.set_mode("living")
        off = next(iter(d.run_lights))
        d.set([off], on=False)
        master = d.master
        d.tune_mode("living", palette="white-fire")
        self.assertEqual(d.run.engine.white_look, "white-fire")
        self.assertFalse(d.lights[off].state.on)          # a light he switched off stays off
        self.assertEqual(d.master, master)
        self.assertIsNotNone(d.run.engine._fire())

    def test_burn_down_switch_is_kept(self):
        self.addCleanup(fire.set_burn_down, False)
        self.desk.set_firelight_burn(True)
        self.assertTrue(self.desk._state_dict()["firelight_burn"])
        fire.set_burn_down(False)
        self.desk._save_state_now()
        self.desk._load_state()
        self.assertFalse(fire.burn_down())                 # (saved after it was set back off)
        self.desk.set_firelight_burn(True)
        self.desk._save_state_now()
        fire.set_burn_down(False)
        self.desk._load_state()
        self.assertTrue(fire.burn_down())


if __name__ == "__main__":
    unittest.main()
