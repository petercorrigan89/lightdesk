"""Tension and drops (17 Nov 2026): a build climbs (faster hits, fewer colours, a held breath), a drop lands on beat 1
together, the modes read apart by shape, and a night of songs doesn't repeat itself. No lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_tension_and_drops
"""
import tempfile
import unittest

import numpy as np

from lightdesk.motion import HIT_CAP, SHAPE
from lightdesk.moves import Moves
from lightdesk.palettes import PaletteFlow
from tests.helpers import pin_chance, real_desk
from tests.test_beat_you_can_see import feat, room_motion


def hits_in_a_bar(m, lid="bar", period=0.5):
    """How many separate hits one bar shows (rising edges of the envelope over its middle)."""
    xs = [m._env(m.mode, lid, i / 200, period, 1.0) for i in range(4 * 200)]
    peaks = sum(1 for a, b, c in zip(xs, xs[1:], xs[2:]) if b > a and b >= c and b > 0.3)
    return peaks


class Build(unittest.TestCase):
    def test_the_pulse_rate_climbs(self):
        m = room_motion()
        m.set_mode("together", "Build", 0.0)
        counts = []
        for rate in (0.5, 1.0, 2.0):
            m.rate = rate
            counts.append(hits_in_a_bar(m))
        self.assertEqual(counts, [2, 4, 8], counts)          # every 2 beats, every beat, half beats

    def test_a_hit_is_capped(self):
        m = room_motion()
        m.set_mode("solo", "Peak", 0.0)
        m.prev_mode = "solo"
        m.strength = 1.0
        top = max(m.level("bar", i * 0.04, 0.5, 1.0, 1.0, i * 0.02) for i in range(4000))
        self.assertLessEqual(top, HIT_CAP + 1e-6)

    def test_modes_differ_by_shape(self):
        """A chase's hit is a short blip, a call's a long swell: the modes share a palette, so shape and timing set
        them apart."""
        def width(mode):
            m = room_motion()
            m.set_mode(mode, "Peak", 0.0)
            xs = np.array([m._env(mode, lid, i / 400, 0.5, 1.0) for lid in m.carriers for i in range(16 * 400)])
            return (xs > 0.25).mean() / max(1e-6, (xs > 0.0).mean())
        self.assertLess(SHAPE["chase"][1], SHAPE["together"][1])
        self.assertGreater(SHAPE["call"][0], SHAPE["together"][0])
        self.assertGreater(width("call"), 1.3 * width("chase"))


class Night(unittest.TestCase):
    def test_moves_steer_away_from_the_last_songs(self):
        m = Moves(None, lambda options, kind: options)     # (the director's memory of moves)
        m.song_modes = {"chase", "mirror"}
        m.new_song(2)
        self.assertEqual(m.night, [{"chase", "mirror"}])
        self.assertEqual(m.song_modes, set())

    def test_palettes_same_song_same_pick_new_song_new_opener(self):
        pool = [(f"p{i}", [(200, 20 * i, 40), (40, 200, 20 * i), (20 * i, 40, 200)]) for i in range(8)]
        cur = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
        a = PaletteFlow(pool, hour_fn=lambda: 15.0)
        b = PaletteFlow(pool, hour_fn=lambda: 15.0)
        self.assertEqual(a.choose(cur, 0.0, 0.5, seed=42)[0], b.choose(cur, 0.0, 0.5, seed=42)[0])
        first = a.song_first
        a.new_song()
        a.recent = []                                        # (only the night's memory left)
        self.assertIn(first, a.openers)
        self.assertNotEqual(a.choose(cur, 0.0, 0.5, seed=42)[0], first)


class OnTheDesk(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pin_chance(self.addCleanup)
        self.desk = real_desk(self.addCleanup, folder.name)
        self.desk.set_mode("music")
        self.e = self.desk.run.engine

    def test_demo_stop_hands_the_room_back(self):
        e = self.e
        for i in range(300):
            e.update(100.0 + i * 0.02, feat())
        e.director.cue("chase", "Peak")
        e.director.cue(None, "", False, 0)
        self.assertIsNone(e.director.moves.cue)
        self.assertIsNone(e.director.moves.hold)

    def test_a_build_heard_mid_bar_moves_on_the_bar_line(self):
        """A section change that isn't a drop changes the movement as the next bar starts, not mid-bar."""
        e = self.e
        i = 0
        while i < 300 or (e.song.beat_position(100.0 + i * 0.02) - e.f.downbeat_slot) % 4 > 1.5 or                 (e.song.beat_position(100.0 + i * 0.02) - e.f.downbeat_slot) % 4 < 1.0:
            e.update(100.0 + i * 0.02, feat())
            i += 1
        before = e.motion.mode
        e.song._set("build", 100.0 + i * 0.02, immediate=True)
        changed = None
        for j in range(i, i + 300):
            now = 100.0 + j * 0.02
            e.update(now, feat())
            if e.motion.mode != before or e.director.moves.mode_section == "build":
                changed = (e.song.beat_position(now) - e.f.downbeat_slot) % 4
                break
        self.assertIsNotNone(changed)
        self.assertLess(min(changed, 4 - changed), 0.2, changed)

    def test_headroom_uses_the_real_top(self):
        """A light the master turns up has less room above it: its hit is clipped sooner."""
        e = self.e
        for i in range(300):
            e.update(100.0 + i * 0.02, feat())
        light = next(iter(self.desk.lights.values()))
        light.trim = 2.0
        self.desk.begin_frame(106.0, house=False)   # the frame's start gives the engine every light's top
        self.assertAlmostEqual(e.out_scale[light.id], 2.0 * self.desk.gain())   # the desk tells the engine its scale
        e.motion.set_mode("together", "Peak", 0.0)
        e.motion.prev_mode, e.motion.strength = "together", 1.0
        d = e.dials()
        tight = max(e._beat(light.id, 106.0 + i * 0.02, 0.0, d, 40.0) for i in range(400))
        e.out_scale[light.id] = 0.5
        loose = max(e._beat(light.id, 106.0 + i * 0.02, 0.0, d, 40.0) for i in range(400))
        self.assertLessEqual(tight, 100.0 / (2.0 * self.desk.gain()) / 40.0 + 1e-6)
        self.assertGreaterEqual(loose, tight)

    def test_a_new_show_knows_every_lights_top_before_any_is_drawn(self):
        """Music's room scale is capped by the dimmest light's real top: a new show's first frame must know every
        light's, not just the ones drawn before it (a deploy's first frame in the evening came out a step dim)."""
        tops = self.desk.light_tops()
        self.assertEqual(set(tops), set(self.desk.lights))
        self.assertEqual(self.e.out_scale, tops)          # at the start, before any frame or draw
        light = next(iter(self.desk.lights.values()))
        light.trim = 1.5
        self.desk.begin_frame(106.0, house=False)
        self.assertEqual(self.e.out_scale, self.desk.light_tops())   # each frame, before any light is drawn
        self.assertAlmostEqual(self.e.out_scale[light.id], 1.5 * self.desk.gain())

    def test_a_new_shows_tops_are_its_own_modes(self):
        """The master's lift counts in Living (the bar is the room's real level) but not in Music with colours: a
        new show's first tops are worked out in its own mode, not the one it replaces (a frame lifted 2x otherwise)."""
        self.desk.set_mode("living")
        self.desk.set_master(200, by="test")
        lifted = self.desk.gain()
        self.desk.set_mode("music")
        self.assertNotAlmostEqual(self.desk.gain(), lifted)      # (the test means something: the lift has gone)
        self.assertEqual(self.desk.run.engine.out_scale, self.desk.light_tops())


if __name__ == "__main__":
    unittest.main()
