"""No cap at the look's own level (Peter, 8 Nov 2026, on Living with Follows the sun at night: the room read 8% and its
bar stopped there; "That is another customisable thing that should never be restricted... I want the island light to
be better so I can do some writing").

  The room   the brightness bar runs to 100% real level. Up to the look's own level (the mark on the bar) it moves the
             master as before; above it the master stays at 100 and a lift takes every light up together, each
             stopping at 100%, so the look's shape (ceilings below the sconces), its colours and its fire hold until a
             light is full.
  One light  a light's bar in the look is the level it really shows, and runs to 100% too (its trim above 1). It
             stays in the look: the same fire, following its curve.

The real desk in a temporary folder on a stepped clock, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
from unittest import mock

from lightdesk import dimmer, sun
from lightdesk.engine import Engine
from lightdesk.house import band_of
from tests.helpers import OnAClock, assert_same_colour, assert_same_output, real_desk


class Case(OnAClock):
    """Living on Follows the sun late at night, in the embers, as Peter had it (the flame's quick licks left out, so a
    light's level and colour can be read off one frame)."""

    def setUp(self):
        super().setUp()
        self.hour = sun.sun_times()[1] + 5.5
        p = mock.patch.object(Engine, "_flicker", lambda *a, **k: 0.0)
        p.start()
        self.addCleanup(p.stop)
        self.start("living", "white-sun", master=100)
        self.desk.house.hearing.situation = "quiet"

    def outputs(self):
        d = self.desk
        return {i: d.boss.output(d.lights[i]) for i in d._all_ids()}

    def levels(self):
        return {i: (o.exact if o.exact is not None else o.brightness) if o.on else 0.0 for i, o in self.outputs().items()}

    def room(self):
        return self.desk.room_level()

    def look(self):
        """Each light's level in the look (before the master), as the engine has it, and which are bulbs not in the
        hallway (their level isn't cut by the hall dimmer)."""
        d = self.desk
        levels, in_look = d._look_levels()
        return {i: levels[i] for i in in_look if levels[i] > 0 and i not in d.hall_ids}


class TheRoom(Case):
    def test_peters_night_the_bar_goes_past_the_looks_level(self):
        d = self.desk
        top = self.room()["top"]
        self.assertLess(top, 20)                                   # the embers: the look's own level is low
        d.set_room_level(50)
        self.frames(1.0)
        rl = self.room()
        self.assertLessEqual(abs(rl["level"] - 50), 1)             # where his finger is ...
        self.assertEqual(rl["top"], top)                           # ... the mark stays at the look's own level
        self.assertEqual(d.master, 100)
        self.assertGreater(d.lift, 1)
        sent = self.levels()
        lights = {x["id"]: x["level"] for x in rl["lights"]}
        for i, v in sent.items():
            self.assertLessEqual(abs(lights[i] - v), 1, i)        # the snapshot says what each light is sent
        on = [v for v in sent.values() if v > 0]
        self.assertLessEqual(abs(sum(on) / len(on) - 50), 1.5)
        self.assertLessEqual(abs(d.snapshot()["house"]["choices"]["brightness"]["value"] - dimmer.shown(rl["level"])), 1)   # what the house notes

    def test_the_looks_shape_and_colours_hold(self):
        d = self.desk
        look = self.look()
        before = self.outputs()
        d.set_room_level(30)
        self.frames(1.0)
        after = self.outputs()
        below = [i for i in look if after[i].exact < 99.5]
        self.assertGreater(len(below), 2)
        k = {i: after[i].exact / look[i] for i in below}
        self.assertLess(max(k.values()) - min(k.values()), 0.05 * max(k.values()))   # every light the same times
        for a in below:
            for b in below:
                if look[a] < look[b]:
                    self.assertLessEqual(after[a].exact, after[b].exact, (a, b))     # the ceilings stay lower
        for i in below:
            self.assertEqual(after[i].rgb, before[i].rgb, i)       # the same fire colours
            self.assertEqual(after[i].kelvin, before[i].kelvin, i)

    def test_all_the_way_to_every_light_full(self):
        d = self.desk
        d.set_room_level(100)
        self.frames(1.0)
        rl = self.room()
        self.assertEqual(rl["level"], rl["most"])
        self.assertGreaterEqual(rl["most"], 95)                    # (just under 100 only by the hall dimmer's cut)
        for i, v in self.levels().items():
            if i not in d.hall_ids and v > 0:
                self.assertGreaterEqual(v, 99.5, i)

    def test_and_back_down_through_the_mark(self):
        d = self.desk
        top = self.room()["top"]
        d.set_room_level(60)
        d.set_room_level(max(1, top // 2))
        self.assertLess(d.master, 100)                             # below the mark: the master again, no lift
        self.assertEqual(d.lift, 1.0)
        self.assertLessEqual(abs(self.room()["level"] - max(1, top // 2)), 1)

    def test_the_music_still_moves_it(self):
        """Music over the look, lifted: the levels still rise and fall with the music, round the lifted level."""
        self.start("music", "white-sun", master=100)
        d = self.desk
        d.set_room_level(40)
        self.frames(1.0)
        self.assertLessEqual(abs(self.room()["level"] - 40), 1)
        self.assertGreater(d.gain(), 1)

    def test_musics_colours_show_the_master_and_the_lift_waits(self):
        self.start("music", "white-sun", master=100)
        d = self.desk
        d.set_room_level(50)
        lift = d.lift
        d.tune_mode("music", palette="turrell")
        self.assertIsNone(self.room())                             # the bar is the master again ...
        self.assertEqual(d.gain(), 1.0)                            # ... and its 100 is the most it shows
        d.tune_mode("music", palette="white-sun")
        self.assertEqual(d.lift, lift)                             # back on the sun: his lift again
        self.assertLessEqual(abs(self.room()["level"] - 50), 1)

    def test_candle_too(self):
        """Any look with its levels fixed per light (manager's A): Candle, low at night, lifts the same way."""
        self.start("living", "white-candle", master=100)
        d = self.desk
        top = self.room()["top"]
        self.assertLess(top, 60)
        d.set_room_level(top + 30)
        self.frames(1.0)
        self.assertLessEqual(abs(self.room()["level"] - (top + 30)), 1)
        self.assertGreater(d.lift, 1)
        self.assertEqual(self.room()["label"], "Set by you, on the day's curve")

    def test_the_master_bar_clears_it(self):
        d = self.desk
        d.set_room_level(50)
        d.set_master(70)
        self.assertEqual((d.master, d.lift), (70, 1.0))

    def test_a_restart_keeps_it(self):
        d = self.desk
        d.set_room_level(50)
        lift = d.lift
        d._save_state_now()
        again = real_desk(self.addCleanup, self.dir.name)
        again._hour = lambda: self.hour
        resume = again._load_state()
        again.set_mode(resume, by=None, ids=again._resume_lights)
        again.run.engine.hour_fn = lambda: self.hour
        self.assertEqual((again.master, again.lift), (100, lift))
        self.assertLessEqual(abs(again.room_level()["level"] - 50), 1)

    def test_learned_above_the_mark_and_put_back(self):
        d, band = self.desk, band_of(self.hour)[0]
        t = [5000.0]
        d.house.clock = lambda: t[0]
        for _ in range(3):
            t[0] += 600
            d.set_room_level(45)
        self.assertEqual(d.house.habits.usual("brightness", "living-sun", band), 45)
        d.set_master(100, by="test")
        d.house.release(d)
        self.assertGreater(d.house.master_goal, 100)               # the house glides on into the lift
        d.set_master(round(d.house.master_goal), by="house")
        self.assertLessEqual(abs(self.room()["level"] - 45), 1)


class OneLight(Case):
    """Peter's island light, up for writing while the rest of the room stays in the embers."""

    def test_the_island_up_and_the_rest_unchanged(self):
        d = self.desk
        before = self.outputs()
        d.set(["island"], brightness=80)
        self.frames(1.0)
        after = self.outputs()
        self.assertLessEqual(abs(after["island"].exact - 80), 1)
        self.assertGreater(d.lights["island"].trim, 1)
        self.assertIn("island", d.run_lights)                      # still in the look ...
        assert_same_colour(self, after["island"].rgb, before["island"].rgb)   # ... in the same fire
        self.assertEqual(after["island"].kelvin, before["island"].kelvin)
        for i in before:
            if i != "island":
                assert_same_output(self, after[i], before[i], i)   # every other light as it was
        lights = {x["id"]: x for x in d.snapshot()["lights"]}
        self.assertEqual(lights["island"]["brightness"], dimmer.shown(80))   # the app shows the level it really shows
        self.assertEqual(lights["ceiling1"]["brightness"], dimmer.shown(before["ceiling1"].exact))
        rl = {x["id"]: x["level"] for x in self.room()["lights"]}
        self.assertEqual(rl["island"], 80)                         # and the room's level counts it

    def test_all_the_way_to_full(self):
        d = self.desk
        d.set(["island"], brightness=100)
        self.frames(1.0)
        self.assertGreaterEqual(self.outputs()["island"].exact, 99.5)

    def test_it_follows_the_room(self):
        """His trim is the island's times the look: the room's bar moves it with every other light."""
        d = self.desk
        d.set(["island"], brightness=60)
        d.set_room_level(max(1, self.room()["top"] // 2))          # the room down to half the look
        self.frames(1.0)
        self.assertLess(d.master, 70)
        self.assertLessEqual(abs(self.outputs()["island"].exact - 60 * d.master / 100), 1)   # down with the rest

    def test_a_restart_keeps_it_and_reset_all_clears_it(self):
        d = self.desk
        d.set(["island"], brightness=80)
        trim = d.lights["island"].trim
        d._save_state_now()
        again = real_desk(self.addCleanup, self.dir.name)
        again._load_state()
        self.assertEqual(again.lights["island"].trim, trim)
        d.reset_all()
        self.frames(3.0)
        self.assertEqual(d.lights["island"].trim, 1.0)
        self.assertLess(self.outputs()["island"].exact, 20)        # back in the embers with the rest

    def test_several_lights_keep_their_places(self):
        """The island pair together: on average where his finger is, each in its place in the look."""
        d = self.desk
        look = self.look()
        pair = [i for i in ("island", "island2") if i in look]
        self.assertEqual(len(pair), 2)
        d.set(pair, brightness=50)
        self.frames(1.0)
        out = self.outputs()
        self.assertLessEqual(abs(sum(out[i].exact for i in pair) / 2 - 50), 1)
        self.assertEqual(d.lights[pair[0]].trim, d.lights[pair[1]].trim)
