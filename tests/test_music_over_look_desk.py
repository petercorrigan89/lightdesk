"""Music over a look through the real desk, as Peter sees it (audit of 8 Nov 2026, F1, F2, F4 and F8). The engine side
is in test_music_over_look; these go through the desk, the snapshot the phone reads and what each light is sent:

  F1  With Firelight (any mode) and with Follows the sun in Music, the brightness shows the room's real level, not
      the master, and a drag sets the level he sees. Firelight stays at his brightness: the master is still his.
  F2  His brightness in Music over a fire look is learned in the slot the house reads it back from.
  F4  In Music, a change between a colour palette and a white, or between two whites, glides (every bulb, the light
      bar and the lamps) instead of jumping in one frame.
  F8  Music over Firelight sends the bar the same hearth as Living with no music.

The real desk in a temporary folder on a stepped clock, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import tempfile
from unittest import mock

import numpy as np

from lightdesk import dimmer
from lightdesk.colour import rgb_many
from lightdesk.engine import Engine
from lightdesk.house import band_of
from tests.helpers import FRAME, OnAClock, real_desk

MODES = ("living", "theatre", "music")
FIRE_LOOKS = ("white-sun", "white-fire")


class RoomLevel(OnAClock):
    """F1. The brightness the phone shows is what the lights are at, light by light, and a drag lands where his finger
    is. (The flame's quick licks are left out, so a light's level can be read off one frame.)"""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(Engine, "_flicker", lambda *a, **k: 0.0)
        p.start()
        self.addCleanup(p.stop)

    def levels(self) -> dict:
        """Each light's level as sent (before the hall dimmer's cut: the snapshot cuts it the same way)."""
        d = self.desk
        out = {}
        for i in d._all_ids():
            o = d.boss.output(d.lights[i])
            out[i] = (o.exact if o.exact is not None else o.brightness) if o.on else 0.0
        return out

    def check_matches(self, why):
        """Every light's level in the snapshot is the level it's sent, and the room's is their average."""
        d = self.desk
        rl = d.room_level()
        self.assertIsNotNone(rl, why)
        sent = self.levels()
        # (In Music the bulbs of a fixture also swell round it with Music's motion, and only ever dimmer: an engine
        # question reported with this change, not the room's level. Every other light must match.)
        swirl = set(d.run.engine.fixture_of) if d.mode == "music" else set()
        for light in rl["lights"]:
            if light["id"] not in swirl:
                self.assertLessEqual(abs(light["level"] - sent[light["id"]]), 1, (why, light, sent[light["id"]]))
        lit = [light["level"] for light in rl["lights"] if light["level"] > 0]
        self.assertLessEqual(abs(rl["level"] - sum(lit) / len(lit)), 1, why)
        if not swirl:
            on = [v for v in sent.values() if v > 0]
            self.assertLessEqual(abs(rl["level"] - sum(on) / len(on)), 1, why)
        return rl

    def test_every_mode_with_either_fire_look(self):
        for mode in MODES:
            for look in FIRE_LOOKS:
                with self.subTest(mode=mode, look=look):
                    self.start(mode, look, master=70)
                    d = self.desk
                    rl = self.check_matches((mode, look))
                    self.assertEqual(d.master, 70)                  # the master as it was ...
                    self.assertLess(rl["level"], 40)                # ... is not what the firelit room is at
                    self.assertLessEqual(abs(d.shown_level() - rl["level"]), 0.5)   # shown to 0.1, room_level whole
                    self.assertLessEqual(abs(d.snapshot()["house"]["choices"]["brightness"]["value"] - dimmer.shown(rl["level"])), 1)
                    target = max(2, rl["top"] // 2)
                    d.set_room_level(target)                        # his finger halfway along the bar
                    self.frames(3.0)
                    rl = self.check_matches((mode, look, "dragged"))
                    self.assertLessEqual(abs(rl["level"] - target), 1, (mode, look))

    def test_music_on_the_sun_says_the_sun_not_100(self):
        """The 25 Oct complaint ("The app said 100%... I don't know what the lights are actually set to"), which had
        come back in Music: the house leaves the master at 100 under Follows the sun."""
        self.start("music", "white-sun", master=100)
        rl = self.desk.room_level()
        self.assertLess(rl["level"], 100)
        self.assertEqual(rl["top"], rl["level"])
        self.assertEqual(rl["label"], "Set by the sun")          # Music runs Living's look: the sun's curve, not a scene

    def test_music_shows_livings_level(self):
        """Music runs Living's look as it is (Engine.home_base): the same room level, worked out from Living's
        levels (it used to fall through to Theatre's)."""
        for look in FIRE_LOOKS:
            with self.subTest(look=look):
                self.start("living", look, master=80)
                living = self.desk.room_level()
                self.start("music", look, master=80)
                music = self.desk.room_level()
                hall = self.desk.hall_ids | set(self.desk.run.engine.echo)
                same = {x["id"]: x["level"] for x in living["lights"] if x["id"] not in hall}
                self.assertEqual({x["id"]: x["level"] for x in music["lights"] if x["id"] not in hall}, same)

    def test_firelight_is_at_his_brightness(self):
        """Firelight keeps the master he set (it isn't Follows the sun's 100): the bar shows the room at that master,
        and a drag moves his master."""
        d = self.desk
        self.start("living", "turrell", master=60)
        d.tune_mode("living", palette="white-fire")
        self.frames(3.0)
        self.assertEqual(d.master, 60)                             # his master still means what he set
        rl = self.check_matches("firelight at 60")
        full = d._room_average(d._at_master(d._room()[0], 100))
        self.assertLessEqual(abs(rl["level"] - full * 0.6), 1)     # the fire at 60% of its own levels
        self.assertEqual(rl["top"], round(full))
        d.house.hearing.situation = "quiet"
        d.set_room_level(rl["level"] - 2)
        self.assertLess(d.master, 60)
        self.assertEqual(d.room_level()["label"], "Set by you, on the firelight")

    def test_the_hallway_counts_as_it_shows(self):
        """A following room (the hallway) runs at its share of the room, never below the floor: the room's level
        counts it as it shows, not at the room's level (it read about a fifth high in Living on Follows the sun)."""
        d = self.desk
        self.start("living", "white-sun", master=100)
        eng = d.run.engine
        self.assertTrue(eng.echo)
        rl = self.check_matches("hallway")
        lights = {x["id"]: x["level"] for x in rl["lights"]}
        sent = self.levels()
        for i in eng.echo:
            self.assertLessEqual(abs(lights[i] - sent[i]), 1, i)

    def test_every_look_with_fixed_levels_shows_them(self):
        """Not only the fire looks (manager's A, 8 Nov 2026): Living and Theatre with any palette and Music over any
        white show the lights' real level; Music with colours keeps the master's bar (the music sets its levels)."""
        for mode in MODES:
            for pid in ("turrell", "white-candle", "whites"):
                with self.subTest(mode=mode, palette=pid):
                    self.start(mode, pid, master=55)
                    if mode == "music" and pid == "turrell":
                        self.assertIsNone(self.desk.room_level())
                        self.assertEqual(self.desk.shown_level(), 55)
                    else:
                        self.check_matches((mode, pid))
                        self.assertEqual(self.desk.master, 55)


class Habits(OnAClock):
    """F2. His brightness in Music over a fire look is the level he saw, learned in the slot the house reads back
    (it was filed as a master under plain "music" and looked up under "music-sun", so it never came back)."""

    def learn(self, level, times=3):
        d, t = self.desk, [5000.0]
        d.house.clock = lambda: t[0]
        d.house.hearing.situation = "music"
        for _ in range(times):
            t[0] += 600                                    # separate choices, not one drag
            d.set_room_level(level)

    def hand_back(self):
        d = self.desk
        d.house.release(d)
        if d.house.master_goal is not None:
            d.set_master(round(d.house.master_goal), by="house")   # (the end of the house's glide)
            d.house.master_goal = d.house.master_now = None
        self.frames(1.0)

    def test_learned_and_put_back_as_the_room_he_saw(self):
        d, band = self.desk, band_of(self.hour)[0]
        for look, slot, name in (("white-sun", "music-sun", "Follows the sun"), ("white-fire", "music-fire", "Firelight")):
            with self.subTest(look=look):
                self.start("music", look, master=100)
                top = d.room_level()["top"]
                want = max(2, top // 2)
                self.learn(want)
                self.assertEqual(d.house.habits.usual("brightness", slot, band), want)
                self.assertIsNone(d.house.habits.usual("brightness", "music", band))   # not filed as a master
                text = [h["text"] for h in d.snapshot()["house"]["habits"] if h["now"]]
                self.assertTrue(any(f"With {name}, you usually have Music at about {dimmer.shown(want)}%" in x for x in text), text)
                d.set_master(100, by="test")                   # the room back at the look's own level
                self.hand_back()
                self.assertEqual(d.mode, "music")
                self.assertLessEqual(abs(d.room_level()["level"] - want), 1)   # the room he saw
                self.assertIn(f"{dimmer.shown(want)}%", d.snapshot()["house"]["choices"]["brightness"]["why"])
                d.house.habits.records.clear()

    def test_firelight_keeps_apart_from_the_sun_and_from_masters(self):
        d, band = self.desk, band_of(self.hour)[0]
        self.start("living", "white-fire", master=100)
        self.learn(4)
        self.assertEqual(d.house.habits.usual("brightness", "living-fire", band), 4)
        self.assertIsNone(d.house.habits.usual("brightness", "living-sun", band))
        self.assertIsNone(d.house.habits.usual("brightness", "living", band))


class Glides(OnAClock):
    """F4. In Music, a change to or from a white, or between whites, glides as Living's does: no bulb, no part of the
    bar and none of the lamps jumps in one frame. Without the desk's glide the same changes jump (checked here too,
    so the measure can see a jump)."""

    STEP = 10          # the most any light may change in one frame (of 255, in its colour at its level)

    def setUp(self):
        super().setUp()
        p = mock.patch.object(Engine, "_flicker", lambda *a, **k: 0.0)   # (a flame's licks are steps of their own)
        p.start()
        self.addCleanup(p.stop)

    def worst_step(self, before, after, mode="music", glide=True):
        """The biggest one-frame change of any light in All, across a change from one palette to another."""
        self.start(mode, before)
        prev, worst = self.sent(), {}
        for k in range(90):                            # three seconds: the change, the glide and after
            self.clock += FRAME
            if k == 5:
                if glide:
                    self.desk.tune_mode(mode, palette=after)
                else:                                  # the engine told straight away, as the desk used to in Music
                    d = self.desk
                    d.palette = after
                    d._sync_palette()
                    d.run.engine.configure(**d._config(mode), now=self.clock)
            now = self.sent()
            for i in now:
                worst[i] = max(worst.get(i, 0.0), float(np.abs(now[i] - prev[i]).max()))
            prev = now
        return worst

    CHANGES = (("turrell", "white-fire"), ("white-fire", "turrell"), ("white-sun", "white-fire"),
               ("white-fire", "white-candle"), ("white-candle", "turrell"))

    def test_music_glides_to_and_from_whites(self):
        for before, after in self.CHANGES:
            with self.subTest(before=before, after=after):
                worst = self.worst_step(before, after)
                self.assertLessEqual(max(worst.values()), self.STEP, (before, after, worst))
                self.assertEqual(self.desk.run.engine.white_look if self.desk.run.engine.whites else None,
                                 after if after.startswith("white") else None)

    def test_without_the_glide_they_jump(self):
        for before, after in self.CHANGES:
            with self.subTest(before=before, after=after):
                worst = self.worst_step(before, after, glide=False)
                self.assertGreater(max(worst.values()), 1.5 * self.STEP, (before, after, worst))

    def test_the_bar_and_lamps_glide_too(self):
        for before, after in (("turrell", "white-fire"), ("white-fire", "turrell"), ("white-fire", "white-candle")):
            with self.subTest(before=before, after=after):
                jump = self.worst_step(before, after, glide=False)
                worst = self.worst_step(before, after)
                for i in ("bar", "lamps"):
                    self.assertLessEqual(worst[i], self.STEP, (i, worst[i], jump[i]))
                self.assertGreater(max(jump["bar"], jump["lamps"]), 1.5 * self.STEP)

    def test_living_glides_the_lamps_to_a_white(self):
        """The lamps' crossfade to a white (Living as well as Music) used to draw the colours held under the white until
        the glide ended, then jump."""
        worst = self.worst_step("white-fire", "white-candle", mode="living")
        self.assertLessEqual(worst["lamps"], self.STEP)

    def test_colour_to_colour_stays_the_engines(self):
        d = self.desk
        self.start("music", "turrell")
        start = d.run.start
        reds = d.save_palette("Reds", ["Primary Red (L106)", "Primary Red (L106)"])
        d.tune_mode("music", palette=reds)
        self.assertEqual(d.run.start, start)                       # no desk glide: the engine's own colour glide
        d.tune_mode("music", excitement=0.9)
        self.assertEqual(d.run.start, start)                       # nor for a setting that isn't the look
        d.tune_mode("music", palette="white-fire")
        self.assertNotEqual(d.run.start, start)                    # to a white: the desk's glide
        start = d.run.start
        d.tune_mode("music", excitement=0.2)
        self.assertEqual(d.run.start, start)                       # the same white: nothing to glide


class Hearth(OnAClock):
    """F8. Music over Firelight with no music sends the light bar exactly the hearth Living sends, frame by frame, the
    fire's flicker and all (the bar used to be checked only through its single level)."""

    def test_the_same_hearth_frame(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        desks = {"living": self.desk, "music": real_desk(self.addCleanup, other.name)}
        for mode, d in desks.items():
            d._hour = lambda: self.hour
            d.tune_mode(mode, palette="white-fire")
            d.set_mode(mode)
            d.run.engine.hour_fn = lambda: self.hour
            d.set_master(80, by="test")
            self.assertEqual(d.run.engine._over_look(), mode == "music")
        seen = []
        for k in range(300):                           # ten seconds, after the glide in
            self.clock += FRAME
            frames = {}
            for mode, d in desks.items():
                bar = d.lights["bar"]
                bar.frame = d.boss.frame(bar, self.clock)[1]                  # (desk colour, as the sender keeps it)
                frames[mode] = rgb_many(bar.frame)
            if k >= 60:
                np.testing.assert_allclose(frames["music"], frames["living"], atol=1e-9)
                seen.append(frames["living"])
        seen = np.array(seen)
        self.assertGreater(seen.std(axis=1).max(), 0.1)            # a fire along the bar, not one flat colour ...
        self.assertGreater(seen.std(axis=0).max(), 0.1)            # ... that moves
        r, g, b = seen.reshape(-1, 3).mean(axis=0)
        self.assertGreater(r, 3 * g)                               # fire colours: red-orange, no blue
        self.assertLess(b, 0.5)
