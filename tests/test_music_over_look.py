"""Music over a white look (Peter, 7 Nov 2026: "I just want it to act exactly like it was, and then just add the
excitement and stuff from the music settings"). With Firelight, Follows the sun or any white chosen, Music keeps
Living's look as it is (colours, levels, the fire) and the music moves it, by Music's own vibe and excitement. No
lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import unittest
from unittest import mock

import numpy as np

from lightdesk import sun
from lightdesk.audio import Features
from lightdesk.engine import Engine
from lightdesk.zones import fixture_zones
from tests.helpers import DeskCase, PLACE
from tests.test_theatre_music import music

IDS = ["w1", "w2", "c", "f", "bar", "lamps", "r1", "r2", "r3", "k1", "k2"]
MOUNTS = {"w1": "wall", "w2": "wall", "c": "ceiling", "f": "floor", "bar": "floor", "lamps": "wall",
          "r1": "ceiling", "r2": "ceiling", "r3": "ceiling", "k1": "ceiling", "k2": "ceiling"}
# The sofa light (a ring of three) and the kitchen pair (a line): fixtures, each one instrument.
FIXTURES = [{"bulbs": ["r1", "r2", "r3"], "shape": "ring"}, {"bulbs": ["k1", "k2"], "shape": "line"}]
STEP = 1 / 15


def quiet(t):
    return Features(active=True, t=t, source="line in", silent=True)


class OverTheLook(unittest.TestCase):
    """The engine: Music with a white look against Living with the same look, frame by frame."""

    def setUp(self):
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        self.hour = sun.sun_times()[1] + 3.0                       # an evening, firelit
        layout = {i: (k / 6, 0.5) for k, i in enumerate(IDS)}
        self.e = {m: Engine({i: k for k, i in enumerate(IDS)}, layout, MOUNTS, None, lambda: self.hour, 0.0, seed=1)
                  for m in ("living", "music")}
        for m, e in self.e.items():
            e.configure(mode=m, whites=True, white_look="white-fire", fine=["bar"], deep=["bar"], slow=["lamps"], fixtures=fixture_zones(FIXTURES, IDS),
                        now=0.0)

    def run(self, result=None):
        with mock.patch.object(Engine, "_flicker", lambda *a, **k: 0.0):    # the flame alike in both, to compare
            return super().run(result)

    def play(self, seconds, feed):
        """Both engines hearing the same thing; each light's level and colour per frame, per mode."""
        out = {m: {i: [] for i in IDS} for m in self.e}
        t = 0.0
        while t < seconds:
            for m, e in self.e.items():
                e.update(t, feed(t))
                for i in IDS:
                    rgb, lv = e.output(i, t)
                    out[m][i].append((rgb, lv))
            t += STEP
        return out

    def test_the_look_is_the_look(self):
        living, music_ = self.e["living"], self.e["music"]
        for i in IDS:
            self.assertEqual(music_.home_base(i), living.home_base(i), i)
            self.assertEqual(music_.white(i), living.white(i), i)
        self.assertIsNotNone(music_._fire())                        # Firelight burns in Music too
        self.assertEqual(music_.lamp_fire("lamps", 0.0), living.lamp_fire("lamps", 0.0))

    def test_without_music_it_is_exactly_living(self):
        out = self.play(20, quiet)
        for i in IDS:
            self.assertEqual(out["music"][i][-50:], out["living"][i][-50:], i)

    def test_music_moves_it_in_its_own_colours_and_no_brighter(self):
        out = self.play(60, music)
        e = self.e["music"]
        self.assertGreater(e.theatre_music, 0.6)                    # the music has taken hold
        for i in ("w1", "w2", "c", "f", "bar", "lamps", "r1", "k1"):
            base = e.home_base(i)[0]
            lv = np.array([x[1] for x in out["music"][i][-300:]])
            calm = np.array([x[1] for x in out["living"][i][-300:]])
            if i not in ("c", "f", "r1", "k1"):   # (ceilings, floor lamps and fixtures lean on held notes: they move least)
                self.assertGreater(lv.std(), 3 * calm.std() + 0.01 * base, i)   # it moves with the beat, well beyond Living
            self.assertGreaterEqual(lv.mean(), 0.97 * calm.mean(), i)        # never dimmer than Living with the music
            self.assertLessEqual(lv.mean(), 1.08 * calm.mean(), i)           # round that level, not a new one ...
            self.assertLessEqual(lv.max(), 1.25 * calm.max(), i)           # ... rising and falling with it
            self.assertGreater(lv.min(), 0.6 * base, i)                    # no blackouts in the look
            for rgb, _ in out["music"][i]:
                self.assertEqual((rgb[0], rgb[2]), (255, 0), i)     # fire colours throughout, as in Living

    def test_call_and_response_over_the_look_stays_in_its_room(self):
        """Bar-long trades over a look: the lit half is divided by an average the dark bar pulls down, so the look's
        soft top (LOOK_KNEE/LOOK_TOP) rounds its rise off; it still trades, round Living's level, no brighter."""
        from lightdesk.moves import Moves
        with mock.patch.object(Moves, "allowed", lambda self, section, sc: ["call-response"]):
            out = self.play(60, music)
        e = self.e["music"]
        self.assertEqual(e.director.move.room, "call-response")
        for i in ("w1", "w2", "c", "f", "bar", "lamps", "r1", "k1"):
            lv = np.array([x[1] for x in out["music"][i][-300:]])
            calm = np.array([x[1] for x in out["living"][i][-300:]])
            self.assertGreaterEqual(lv.mean(), 0.9 * calm.mean(), i)
            self.assertLessEqual(lv.max(), 1.25 * calm.max(), i)

    def test_the_hallway_dims_to_a_path_light_late_as_in_living(self):
        """The hallway follows the room, and late at night in Living it's a path light. Music over a look is Living's
        look, so the same."""
        self.hour = 23.5
        for e in self.e.values():
            e.set_layout({i: (k / 6, 0.5) for k, i in enumerate(IDS + ["hall"])}, {**MOUNTS, "hall": "wall"})
            e.positions["hall"] = len(IDS)
            e.configure(echo={"hall": 0.6}, night_path=["hall"], now=0.0)
        hall = {m: [] for m in self.e}
        t = 0.0
        while t < 30:
            for m, e in self.e.items():
                e.update(t, quiet(t))
                hall[m].append(e.output("hall", t)[1])
            t += STEP
        self.assertEqual(hall["music"][-30:], hall["living"][-30:])
        self.assertLess(self.e["living"].followed("hall", 50.0), 0.6 * 50.0)   # (it is dimmed as a path light)
        self.assertEqual(self.e["music"].followed("hall", 50.0), self.e["living"].followed("hall", 50.0))

    def test_the_vibe_sets_how_much(self):
        calm = self.e["music"]
        calm.configure(vibe="chill", excitement=0.2, now=0.0)
        busy = self.e["living"]
        busy.configure(mode="music", vibe="party", excitement=0.9, now=0.0)
        out = self.play(40, music)
        spread = {m: np.std([x[1] for x in out[m]["w1"][-300:]]) for m in out}
        self.assertGreater(spread["living"], spread["music"])       # (the "living" engine is the party one here)

    def test_no_patterns_or_flow_on_a_look(self):
        e = self.e["music"]
        e.flow = mock.Mock()
        self.play(5, music)
        e.flow.step.assert_not_called()
        self.assertEqual(e.now_playing(), {})


class OnTheDesk(DeskCase):
    """The desk: every palette in every mode, and Music runs a white look rather than swapping it."""

    def test_firelight_in_music(self):
        d = self.desk
        d.tune_mode("living", palette="white-fire")
        d.set_mode("music")
        self.assertEqual(d.mode_settings["music"]["palette"], "white-fire")
        self.assertTrue(d.run.engine.whites)
        self.assertEqual(d.run.engine.white_look, "white-fire")
        self.assertTrue(d.run.engine._over_look())

    def test_a_colour_palette_in_music_is_music_as_ever(self):
        d = self.desk
        d.tune_mode("music", palette="turrell")
        d.set_mode("music")
        self.assertFalse(d.run.engine.whites)
        self.assertFalse(d.run.engine._over_look())

    def test_whites_are_offered_in_music(self):
        names = [w["id"] for w in self.desk.snapshot()["mode"]["whites"]["music"]]
        self.assertIn("white-fire", names)


if __name__ == "__main__":
    unittest.main()
