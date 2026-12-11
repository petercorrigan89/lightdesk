"""The room's real brightness (Peter, 25 Oct 2026: "The app said 100%. It seems bright in here, but I don't know what
the lights are actually set to").

With Follows the sun the master sits at 100 and each light's level comes from the sun's curve. The snapshot's
roomLevel says what the lights are actually at (the average of the lights that are on, and each light), and a drag
of the brightness bar moves the master so the room lands where his finger is: grabbing it at the real level changes
nothing, every light keeps its place on the curve, and above the curve's own level every light rises together, each
stopping at 100% (Peter, 8 Nov 2026: test_lift_above_the_look). Any other look: no roomLevel, the bar is the master
as before.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import json
import unittest

from lightdesk import dimmer
from lightdesk.output_stage import Hall
from tests.helpers import DeskCase


class RoomLevel(DeskCase):
    def sun(self, mode="living", hour=10.0):
        d = self.desk
        d.tune_mode(mode, palette="white-sun")
        d.set_mode(mode)
        d.set_master(100, by="test")
        d.run.engine.hour_fn = lambda: hour
        return d

    def bases(self):
        """Each light's level in the look before the master, where it settles: a following room (the hallway) at its
        share, never below its floor (Engine.followed), as the engine shows it."""
        eng = self.desk.run.engine
        return {i: eng.followed(i, eng.home_base(i)[0]) for i in self.desk.run_lights}

    def test_shows_what_the_lights_are_at(self):
        d = self.sun()
        rl = d.room_level()
        hd = d.hall_dimmer                              # the hall bulbs run a little below the room (hall.py)
        on = [Hall.cut(v, hd["full"], hd["low"]) if i in d.hall_ids and hd["on"] else v
              for i, v in self.bases().items() if v > 0 and i in d._all_ids()]
        self.assertTrue(on)
        self.assertEqual(rl["level"], round(sum(on) / len(on)))
        self.assertLess(rl["level"], 100)               # the master's 100 isn't what the room is at
        self.assertEqual(rl["top"], rl["level"])        # at the master's 100 the room is at the curve's own level
        self.assertEqual(rl["by"], "sun")
        self.assertEqual(rl["label"], "Set by the sun")
        lights = {l["id"]: l for l in rl["lights"]}
        self.assertEqual(set(lights), set(d._all_ids()))
        for i, v in self.bases().items():
            if i in lights and i not in d.hall_ids:
                self.assertEqual(lights[i]["level"], max(1, round(v)) if v > 0 else 0, i)
        self.assertTrue(all(l["name"] for l in rl["lights"]))
        json.dumps(d.snapshot())

    def test_lights_differ_on_the_curve(self):
        levels = {round(v) for v in self.bases().values() if v > 0} if self.sun() else set()
        self.assertGreater(len(levels), 1)              # ceilings, lamps and the bar each at their own level

    def test_grabbing_it_at_the_real_level_changes_nothing(self):
        d = self.sun()
        shown = d.snapshot()["roomLevel"]["level"]          # the phone's fader, where he grabs it
        d.set_room_level(dimmer.light(shown))
        self.assertEqual(d.master, 100)
        self.assertEqual(d.snapshot()["roomLevel"]["level"], shown)

    def test_a_drag_lands_where_his_finger_is_and_keeps_the_curve(self):
        d = self.sun()
        before = {l["id"]: l["level"] for l in d.room_level()["lights"]}
        target = d.room_level()["level"] - 20
        d.set_room_level(target)
        rl = d.room_level()
        self.assertLessEqual(abs(rl["level"] - target), 1)
        self.assertLess(d.master, 100)
        self.assertEqual(rl["top"], d.room_level()["top"])
        self.assertEqual(rl["by"], "you")
        self.assertEqual(rl["label"], "Set by you, on the sun's curve")
        self.assertIn("brightness", d.house.held)       # his, held as any brightness of his
        self.assertEqual(d.house.choices["brightness"]["by"], "you")
        after = {l["id"]: l["level"] for l in rl["lights"]}
        bright = max((i for i in before if i not in d.hall_ids), key=before.get)
        dim = min((i for i in before if before[i] > 0 and i not in d.hall_ids), key=before.get)
        self.assertGreaterEqual(after[bright], after[dim])     # the curve's shape is kept
        self.assertAlmostEqual(after[bright] / before[bright], d.master / 100, delta=0.05)

    def test_above_the_curve_the_master_stays_full(self):
        d = self.sun()
        d.set_room_level(40)
        d.set_room_level(100)                           # (every light at 100%: test_lift_above_the_look has the rest)
        self.assertEqual(d.master, 100)
        rl = d.room_level()
        self.assertGreater(rl["level"], rl["top"])
        self.assertEqual(rl["level"], rl["most"])

    def test_zero_is_off_and_junk_is_ignored(self):
        d = self.sun()
        for junk in (None, "x", float("nan"), [3], True):
            d.set_room_level(junk)
            self.assertEqual(d.master, 100)
        d.set_room_level(0)
        self.assertEqual(d.master, 0)
        self.assertTrue(d.house.off)
        self.assertEqual(d.room_level()["level"], 0)

    def test_theatre_says_the_scene(self):
        d = self.sun("theatre")
        rl = d.room_level()
        self.assertEqual(rl["label"], "Set by the scene")
        self.assertGreater(rl["level"], 0)

    def test_musics_colours_show_the_master(self):
        """Music with a colour palette: the music sets every level, so the bar is the master (every other look shows
        the real level: test_music_over_look_desk.test_every_look_with_fixed_levels_shows_them)."""
        d = self.desk
        d.tune_mode("music", palette="turrell")
        d.set_mode("music")
        self.assertIsNone(d.room_level())
        d.set_room_level(55)                               # the bar is the master, as before
        self.assertEqual(d.master, 55)
        d.tune_mode("music", palette="white-candle")       # Music over a white: the real level
        self.assertIsNotNone(d.room_level())


class Habits(DeskCase):
    """His brightness habits are the number he saw and set. With Follows the sun that's the lights' real level, and
    a learned one is put back as the master that gives the room that level then (not as a master of that number on
    top of the curve). From there the master holds and the room moves with the sun until the next hand-back."""
    sun = RoomLevel.sun

    def at(self, hour):
        self.desk.run.engine.hour_fn = lambda: hour
        self.desk.house.hour_fn = lambda: hour

    def learn(self, level, times=3):
        d, t = self.desk, [5000.0]
        d.house.clock = lambda: t[0]
        d.house.hearing.situation = "quiet"
        for _ in range(times):
            t[0] += 600                                    # separate choices, not one drag
            d.set_room_level(level)

    def hand_back(self):
        d = self.desk
        d.house.release(d)
        if d.house.master_goal is not None:
            d.set_master(round(d.house.master_goal), by="house")   # (the end of the house's glide)
            d.house.master_goal = d.house.master_now = None

    def level(self):
        return self.desk.room_level()["level"]

    def test_noted_as_the_level_he_saw(self):
        d = self.sun()
        self.at(10.0)
        self.learn(40, times=1)
        self.assertLess(d.master, 100)
        self.assertNotEqual(d.master, 40)                  # the master isn't what he saw ...
        self.assertEqual(d.house.habits.records[-1]["value"], self.level())   # ... the room's level is
        self.assertLessEqual(abs(d.house.habits.records[-1]["value"] - 40), 1)
        self.assertLessEqual(abs(d.snapshot()["house"]["choices"]["brightness"]["value"] - dimmer.shown(self.level())), 1)

    def test_put_back_as_the_same_room_level(self):
        d = self.sun()
        self.at(10.0)
        self.learn(40)
        self.assertEqual(d.house.habits.usual("brightness", "living-sun", "morning"), 40)
        self.assertIn("With Follows the sun", d.snapshot()["house"]["habits"][0]["text"])
        d.set_master(100, by="test")                       # the room back at the sun's own level
        self.hand_back()
        self.assertLessEqual(abs(self.level() - 40), 1)    # the room he saw, not 40% master on the curve
        self.assertGreater(d.master, 40)
        self.assertIn(f"{dimmer.shown(40)}%", d.snapshot()["house"]["choices"]["brightness"]["why"])

    def test_later_in_the_morning_the_same_level_with_another_master(self):
        d = self.sun()
        self.at(7.5)                                       # early: the morning fire, the curve low
        top_early = d.room_level()["top"]
        self.at(11.5)
        top_late = d.room_level()["top"]
        self.assertNotEqual(top_early, top_late)
        self.learn(30)
        masters = {}
        for hour in (7.5, 11.5):
            self.at(hour)
            d.set_master(100, by="test")
            self.hand_back()
            masters[hour] = d.master
            self.assertLessEqual(abs(self.level() - 30), 1, hour)   # the learned level, even above the look's own top
        self.assertNotEqual(masters[7.5], masters[11.5])

    def test_the_master_holds_after_and_the_room_moves_with_the_sun(self):
        d = self.sun()
        self.at(6.5)                                       # (early: from mid-morning to noon it hardly moves in winter)
        self.learn(40)
        d.set_master(100, by="test")
        self.hand_back()
        master, before = d.master, self.level()
        self.at(11.9)                                      # the sun higher: nothing re-decided while on
        self.assertEqual(d.master, master)
        self.assertNotEqual(self.level(), before)

    def test_above_the_curve_a_lift(self):
        d = self.sun()
        self.at(10.0)
        top = d.room_level()["top"]
        self.assertGreater(d.master_for_level(top + 20), 100)   # the master's 100 and a lift above it
        self.assertLessEqual(abs(d.master_for_level(top) - 100), 2)   # (top is rounded)
        self.assertEqual(d.master_for_level(0), 0)

    def test_musics_colours_keep_the_master(self):
        d = self.desk
        d.tune_mode("music", palette="turrell")
        d.set_mode("music")
        self.learn(55, times=1)
        self.assertEqual(d.master, 55)
        self.assertEqual(d.house.habits.records[-1]["value"], 55)
        self.assertEqual(d.house.habits.records[-1]["ctx"], "music")
        self.assertEqual(d.master_for_level(55, "music"), 55)

    def test_switching_to_the_sun_from_another_mode(self):
        d = self.sun()
        self.at(10.0)
        top = d.room_level()["top"]
        d.set_mode("music")
        self.at(10.0)
        m = d.master_for_level(40, "living")               # worked out for Living before it's running
        d.set_mode("living")
        self.at(10.0)
        d.set_master(m, by="test")
        self.assertLessEqual(abs(self.level() - 40), 1)
        self.assertEqual(d.room_level()["top"], top)

    def test_masters_from_before_stay_masters(self):
        """Habits noted before the app showed the real level are masters (80 with the sun meant 80% of the curve).
        They're in the plain slot, so they never come back as a room level: the sun's own brightness does."""
        d = self.sun()
        self.at(10.0)
        for n in range(3):
            d.house.habits.note("brightness", "living", "morning", 80, 1000 + 600 * n)
        d.set_master(100, by="test")
        d.house.hearing.situation = "quiet"
        self.hand_back()
        self.assertEqual(d.master, 100)                    # Follows the sun's own level, not 80 read as a level
        d.tune_mode("living", palette="white-candle", by="house")   # ... and as the master they were, with another look
        self.hand_back()
        self.assertEqual(d.master, 80)

    def test_the_sun_and_other_looks_keep_apart(self):
        d = self.sun()
        self.at(10.0)
        self.learn(40)
        d.tune_mode("living", palette="white-candle")
        t = [90000.0]
        d.house.clock = lambda: t[0]
        for _ in range(3):
            t[0] += 600
            d.set_master(80)
        self.assertEqual(d.house.habits.usual("brightness", "living-sun", "morning"), 40)
        self.assertEqual(d.house.habits.usual("brightness", "living-level", "morning"), d.shown_level())
        self.assertIsNone(d.house.habits.usual("brightness", "living", "morning"))   # (not filed as a master)

    def test_his_even_at_the_top(self):
        d = self.sun()
        self.at(10.0)
        d.house.hearing.situation = "quiet"
        d.set_room_level(30)
        d.set_room_level(100)                              # dragged back up to the sun's level: still his
        self.assertEqual(d.master, 100)
        self.assertEqual(d.room_level()["label"], "Set by you, on the sun's curve")
        self.hand_back()
        self.assertEqual(d.room_level()["label"], "Set by the sun")

    def test_nothing_lit_in_the_look_is_the_master_bar(self):
        d = self.sun()
        self.at(10.0)
        d.set(sorted(d.run_lights), on=False)
        self.assertIsNone(d.room_level())       # nothing to measure: the master's bar, as before
        self.assertEqual(d.shown_level(), d.master)

    def test_bases_worked_out_once_per_drag_and_snapshot(self):
        d = self.sun()
        self.at(10.0)
        calls = []
        real = d._room_bases
        d._room_bases = lambda *a, **k: calls.append(1) or real(*a, **k)
        d.set_room_level(35)
        self.assertEqual(len(calls), 1)
        calls.clear()
        d.snapshot()
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
