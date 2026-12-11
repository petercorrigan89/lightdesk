"""The real level with every look (8 Nov 2026): the brightness bar shows what the lights are actually at, and runs past
the look's own level to 100%, with every look whose levels are fixed per light (Living and Theatre with any palette,
Music over a white), not only Follows the sun and Firelight. Music with a colour palette keeps the master's bar.

Two promises with it, both checked here through the real desk:
  Old habits   his brightness habits from before were masters (the plain slots). They keep meaning masters: read
               back as the master they were, never as a room level, until new habits of the level he sees form.
  No jump      a desk restarted on state saved before this change shows every light exactly as it did.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import json
from unittest import mock

from lightdesk import dimmer
from lightdesk.files import wait_saved
from lightdesk.engine import Engine
from lightdesk.house import band_of
from tests.helpers import OnAClock, assert_same_colour, real_desk


class Case(OnAClock):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(Engine, "_flicker", lambda *a, **k: 0.0)
        p.start()
        self.addCleanup(p.stop)
        self.band = band_of(self.hour)[0]
        self.t = [5000.0]
        self.desk.house.clock = lambda: self.t[0]
        self.desk.house.hearing.situation = "quiet"

    def note(self, ctx, value, times=3):
        for _ in range(times):
            self.t[0] += 600
            self.desk.house.habits.note("brightness", ctx, self.band, value, self.t[0])

    def hand_back(self):
        d = self.desk
        d.house.release(d)
        if d.house.master_goal is not None:
            d.set_master(round(d.house.master_goal), by="house")   # (the end of the house's glide)
            d.house.master_goal = d.house.master_now = None


class OldHabits(Case):
    def test_an_old_master_is_still_a_master(self):
        for look in ("white-candle", "turrell", "white-fire"):
            with self.subTest(look=look):
                d = self.desk
                d.house.habits.records.clear()
                self.start("living", look, master=100)
                self.note("living", 80)                    # from before: 80 meant the master at 80
                self.hand_back()
                self.assertEqual(d.full_master, 80)        # the master it always meant, not a room level of 80
                self.assertIn(f"{dimmer.shown(80)}%", d.snapshot()["house"]["choices"]["brightness"]["why"])
                now = [h for h in d.snapshot()["house"]["habits"] if h["now"]]
                self.assertEqual([h["value"] for h in now], [dimmer.shown(80)])   # shown as the habit in use, on the fader

    def test_a_new_habit_of_the_level_he_sees_takes_over(self):
        d = self.desk
        self.start("living", "white-candle", master=100)
        self.note("living", 80)
        target = max(2, d.room_level()["top"] // 2)
        for _ in range(3):
            self.t[0] += 600
            d.set_room_level(target)
        self.assertEqual(d.house.habits.usual("brightness", "living-level", self.band), target)
        d.set_master(100, by="test")
        self.hand_back()
        self.assertLessEqual(abs(d.room_level()["level"] - target), 1)   # the room he saw
        self.assertNotEqual(d.master, 80)
        self.assertEqual(d.house.habits.usual("brightness", "living", self.band), 80)   # the old one kept, unused

    def test_musics_colours_learn_masters_as_ever(self):
        d = self.desk
        self.start("music", "turrell", master=100)
        for _ in range(3):
            self.t[0] += 600
            d.set_master(70)
        self.assertEqual(d.house.habits.usual("brightness", "music", self.band), 70)


class NoJumpAfterTheDeploy(Case):
    """State saved by the desk before this change (no lift, trims as shares) loads with the room as it was."""

    def test_the_room_looks_the_same(self):
        for mode, look in (("living", "white-candle"), ("living", "turrell"), ("theatre", "whites"),
                           ("music", "turrell"), ("living", "white-fire"), ("living", "white-sun")):
            with self.subTest(mode=mode, look=look):
                d = self.desk
                self.start(mode, look, master=60)
                d.lights["island"].trim = 0.5               # dimmed by hand the old way: half its place in the look
                self.frames(1.0)
                before = {i: d.boss.output(d.lights[i]) for i in d._all_ids()}
                d._save_state_now()
                self.assertTrue(wait_saved(5))       # (the save has reached the file)
                saved = json.loads(d.state_path.read_text(encoding="utf-8"))
                saved.pop("lift")                           # (as the desk before this change wrote it)
                d.state_path.write_text(json.dumps(saved), encoding="utf-8")
                again = real_desk(self.addCleanup, self.dir.name)
                again._hour = lambda: self.hour
                resume = again._load_state()
                again.set_mode(resume, by=None, ids=again._resume_lights)
                again.run.engine.hour_fn = lambda: self.hour
                again.run.start -= 100                     # (past the glide in)
                after = {i: again.boss.output(again.lights[i]) for i in again._all_ids()}
                for i in before:
                    self.assertEqual((after[i].on, after[i].brightness, after[i].kelvin),
                                     (before[i].on, before[i].brightness, before[i].kelvin), i)
                    assert_same_colour(self, after[i].rgb, before[i].rgb, i)
                    if before[i].exact is not None:
                        self.assertAlmostEqual(after[i].exact, before[i].exact, delta=0.01, msg=i)
                self.assertEqual((again.master, again.lift), (60, 1.0))
                self.desk.lights["island"].trim = 1.0
