"""Tension and drops, round 2 review fixes (18 Nov 2026): a drop's beat 1 holds through a grid found again and gives
way when the listener changes its mind; hats are spaced by the ring's size and tick under the flash guard's step on
lights carrying the beat; a wobble that jumps quicker is capped at once; a new song forgets the last one's drop.
No lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_tension_and_drops_round2b
"""
import tempfile
import unittest
from dataclasses import replace

import numpy as np

from lightdesk import audio as A
from lightdesk import cues as C
from lightdesk import engine as E
from lightdesk.song import SongReader as Song
from tests.helpers import pin_chance, real_desk
from tests.test_beat_you_can_see import feat
from tests.test_tension_and_drops_round2 import swing


class DropBeatOne(unittest.TestCase):
    def dropped(self):
        s = Song()
        s.f = feat(anchor=0.0, ds=0)
        s._drop(10.5)                           # beat 21 on the grid: beat 1 is slot 1 from here
        self.assertEqual(s.slot(), 1)
        return s

    def test_holds_through_a_grid_found_again(self):
        s = self.dropped()
        s.f = feat(anchor=0.2, ds=0)            # the grid moved part of a beat, keeping its count (beats.BeatTracker)
        self.assertEqual(s.slot(), 1)           # still the drop's beat: beat 21 is beat 21
        s.f = feat(anchor=0.2, ds=0, period=0.45)
        self.assertEqual(s.slot(), 1)           # ... and through a new tempo
        self.assertIsNotNone(s.slot_fix)

    def test_gives_way_when_the_listener_changes_its_mind(self):
        s = self.dropped()
        s.f = feat(anchor=0.0, ds=1)            # the listener found beat 1 itself: it isn't pushed off again
        self.assertEqual(s.slot(), 1)
        s.f = feat(anchor=0.0, ds=3)
        self.assertEqual(s.slot(), 3)
        self.assertIsNone(s.slot_fix)

    def test_lets_go_when_the_grid_is_rebuilt(self):
        s = self.dropped()
        s.f = feat(anchor=None, ds=0)           # the listener restarted: a new grid with its own count
        self.assertEqual(s.slot(), 0)
        self.assertIsNone(s.slot_fix)
        s.f = feat(anchor=0.3, ds=0)            # ... and the old drop's beat number never comes back onto it
        self.assertEqual(s.slot(), 0)


class QuickWobble(unittest.TestCase):
    def test_a_jump_to_eighths_is_quick_at_once(self):
        w = A.WobbleSense()
        for db in swing(1.0):
            w.update((db, db), 0.9, 0.9, 0.5)
        blocks = 0
        for db in swing(2.5, seconds=2.0):
            w.update((db, db), 0.9, 0.9, 0.5)
            blocks += 1
            if w.rate_peak / 0.5 > E.WOB_QUICK_HZ:
                break
        self.assertLess(w.rate / 0.5, E.WOB_QUICK_HZ)        # the smoothed rate hasn't seen it yet
        self.assertLess(blocks * A.BLOCK_SECONDS, 1.0)       # the quick-rising one has


class OnTheDesk(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pin_chance(self.addCleanup)
        self.desk = real_desk(self.addCleanup, folder.name)
        self.desk.set_mode("music")
        self.e = self.desk.run.engine

    def run_for(self, frames, f=None, start=100.0):
        e = self.e
        for i in range(frames):
            now = start + i * 0.02
            e.update(now, f or feat())
            for lid in e.positions:
                e.output(lid, now, 0.0)
        return start + frames * 0.02

    def test_hats_spaced_by_the_ring(self):
        """Two lights in the ring: each gets at most one hat every 2 beats, so hats never starve the beat."""
        e = self.e
        now = self.run_for(200)
        geo = e.cue_geometry()
        two = replace(geo, ring=geo.ring[:2])
        e.cue_geometry = lambda: two
        e.director.support = "hat"                # the director hands the quick lights the hats (step 1, 18 Nov)
        e.director._pick = lambda *a, **k: False
        starts = []
        for i in range(80):
            t = now + 0.05 + i * 0.125               # hats on every quarter beat (0.5 s beat)
            e.update(t, replace(feat(), hat_t=t, hat=0.9))
            starts.append(e.director.cues.hat_last)
        gaps = np.diff(sorted(set(starts)))
        self.assertGreater(len(gaps), 5)
        self.assertTrue(all(g >= C.HAT_PER_LIGHT / 2 * 0.5 - 1e-6 for g in gaps), gaps)

    def test_a_hat_on_a_beat_light_stays_under_the_guard_step(self):
        e = self.e
        now = self.run_for(1500)
        e.dials = lambda: {**type(e).dials(e), "pulse": 1.0}
        e.song.section = "groove"
        e.motion.strength = max(e.motion.strength, 0.5)
        lid = next(x for x in e.motion.carriers if x not in e.echo)
        e._beat = lambda *a, **k: 1.0                # (the beat's own hit aside)
        e.director.cues.hat_spark = {}
        e.slew.pop(lid, None)
        base = e.output(lid, now, 0.0)[1]
        e.director.cues.hat_spark = {lid: (now - 0.03, 1.0)}
        e.slew.pop(lid, None)
        ticked = e.output(lid, now, 0.0)[1]
        self.assertGreater(ticked - base, 2.0)                     # it shows
        self.assertLessEqual(ticked - base, E.HAT_BEAT_LIFT + 1e-6)
        self.assertLess(E.HAT_BEAT_LIFT, 9.0)                       # under the flash guard's step

    def test_a_quick_peak_rate_caps_the_dip(self):
        e = self.e
        self.run_for(1500)
        e.dials = lambda: {**type(e).dials(e), "pulse": 1.0}
        f = replace(feat(phrase=0.9), wobble=0.0, wobble_on=1.0, wobble_rate=1.0, wobble_rate_peak=2.0)
        e.update(200.0, f)
        e.song.section = "groove"
        lid = [x for x in e.positions if x not in e.echo][0]
        e.slew.pop(lid, None)
        dipped = e.output(lid, 200.0, 0.0)[1]
        e.f = replace(f, wobble_on=0.0)
        e.slew.pop(lid, None)
        full = e.output(lid, 200.0, 0.0)[1]
        self.assertGreater(full - dipped, 0.0)
        self.assertLessEqual(full - dipped, E.WOB_QUICK_DIP + 1e-6)

    def test_a_new_song_forgets_the_last_drop(self):
        e = self.e
        now = self.run_for(210)                  # (mid-bar: the next frame is in the same bar)
        self.assertIsNotNone(e.song.bar_no)
        e.heard_drop_bar, e.director.cues.breath_hold = e.song.bar_no, e.song.bar_no + 1   # (a drop still in its own bar, not yet let go)
        e.update(now + 0.02, replace(feat(), song=e.song.song_no + 1))
        self.assertIsNone(e.heard_drop_bar)
        self.assertIsNone(e.director.cues.breath_hold)


if __name__ == "__main__":
    unittest.main()
