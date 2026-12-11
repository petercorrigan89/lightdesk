"""Tension and drops, round 2 (17 Nov 2026): the room rides a sub-bass wobble (never black), hi-hats play as accents
round the room, a light in the music keeps a deep glow, a dark room nobody is playing wakes up after about a phrase,
and the drop lifts the whole room. No lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_tension_and_drops_round2
"""
import math
import re
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

from lightdesk import audio as A
from lightdesk import cues as C
from lightdesk import engine as E
from lightdesk.song import SongReader as Song
from tests.helpers import pin_chance, real_desk
from tests.test_beat_you_can_see import feat

WEB = Path(__file__).absolute().parent.parent / "tools" / "virtual_room" / "web"


def swing(cycles_per_beat, period=0.5, seconds=6.0, depth=6.0):
    """A low band swinging `cycles_per_beat` times a beat, in dB, one value per audio block."""
    n = int(seconds / A.BLOCK_SECONDS)
    t = np.arange(n) * A.BLOCK_SECONDS
    return -30.0 + depth * np.sin(2 * math.pi * cycles_per_beat / period * t)


class Hearing(unittest.TestCase):
    def test_a_wobble_swings_quicker_than_the_beat(self):
        """A wobble (2-4 swings a beat) is heard; a bass pumping once a beat is not a wobble."""
        def on(cpb):
            w = A.WobbleSense()
            for db in swing(cpb):
                w.update((db, db), 0.9, 0.9, 0.5)
            return w.on, w.rate
        quick, rate = on(2.0)
        self.assertGreater(quick, 0.3)
        self.assertAlmostEqual(rate, 2.0, delta=0.4)
        self.assertLess(on(1.0)[0], 0.05)

    def test_a_kick_is_not_a_wobble(self):
        """The same swing with little held bass behind it (the kick's punch) doesn't count."""
        w = A.WobbleSense()
        for db in swing(2.0):
            w.update((db, db), 0.1, 0.9, 0.5)
        self.assertLess(w.on, 0.05)

    def test_hats_are_heard_as_they_happen(self):
        rng = np.random.default_rng(1)
        h = A.HatSense()
        heard = []
        for i in range(400):
            t = i * A.BLOCK_SECONDS
            mag = 0.01 * rng.random(64)
            if i % 12 == 0 and i > 20:
                mag = mag + 1.0
            h.update(mag, t)
            if h.t == t:
                heard.append(i)
        self.assertTrue(heard)
        self.assertTrue(all(i % 12 == 0 for i in heard), heard)
        self.assertGreater(len(heard), 20)


class TheSong(unittest.TestCase):
    def test_kick_clock_starts_when_heard(self):
        self.assertIsNone(Song().kick_seen)       # not 0: the clock is monotonic, so 0 read as days without a kick


class OnTheDesk(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pin_chance(self.addCleanup)
        self.desk = real_desk(self.addCleanup, folder.name)
        self.desk.set_mode("music")
        self.e = self.desk.run.engine

    def run_for(self, frames, f=None, start=100.0, each=None):
        e = self.e
        for i in range(frames):
            now = start + i * 0.02
            e.update(now, f or feat())
            for lid in e.positions:
                lvl = e.output(lid, now, 0.0)[1]
                if each:
                    each(lid, now, lvl)
        return start + frames * 0.02

    def room(self):
        return [lid for lid in self.e.positions if lid not in self.e.echo]

    def test_hats_go_round_the_room(self):
        """Each hat lands on the next light round the ring, never two within half a beat."""
        e = self.e
        now = self.run_for(200)
        cues = e.director.cues
        e.director.support = "hat"                # the director hands the quick lights the hats (step 1, 18 Nov)
        e.director._pick = lambda *a, **k: False
        hit = []
        for i in range(60):
            t = now + 0.05 + i * 0.125               # hats on every quarter beat (0.5 s beat)
            e.update(t, replace(feat(), hat_t=t, hat=0.9))
            hit.append((t, max(cues.hat_spark, key=lambda k: cues.hat_spark[k][0])))
        starts = sorted({cues.hat_spark[k][0] for k in cues.hat_spark})
        lit = [lid for _, lid in hit]
        changes = [b for a, b in zip(lit, lit[1:]) if a != b]
        quick = e.cue_geometry().ring             # step 1: the sconces and island carry the accents, not the bar,
        self.assertGreaterEqual(len(quick), 2)    # the dome or the lamps
        self.assertTrue(set(quick) <= set(self.room()))
        self.assertEqual(set(lit), set(quick))
        self.assertGreaterEqual(len(set(changes)), min(len(quick), 6))   # it travels round, not one light
        self.assertTrue(all(g >= C.HAT_GAP * 0.5 - 1e-6 for g in np.diff(starts)), starts)

    def test_a_hat_lifts_its_light_briefly(self):
        e = self.e
        now = self.run_for(400)
        lid = e.cue_geometry().ring[0]
        e.director.cues.hat_spark = {lid: (now, 1.0)}
        self.assertGreater(e.director.cues.hat(lid, now + 0.03), 0.7)
        self.assertLess(e.director.cues.hat(lid, now + 0.5), 0.05)

    def test_lights_in_the_music_keep_a_glow(self):
        """However the looks stack up, a light in the music never goes near black on its own."""
        low = {}

        def keep(lid, now, lvl):
            if now > 130 and self.e.director.cues.black > 0.9 and lid not in self.e.echo:
                low[lid] = min(low.get(lid, 100.0), lvl)
        self.run_for(3000, each=keep)
        self.assertTrue(low)
        self.assertGreater(min(low.values()), 5.0, low)

    def test_dark_and_still_wakes_after_a_phrase(self):
        e = self.e
        self.run_for(200)
        beat = e.song.beat_period()
        f = feat()
        cues = e.director.cues
        cues.black, cues.hat_last, cues.sparks, cues.wake, cues.dark_beats = 0.0, -99.0, {}, 0.0, 0.0
        t = 0.0
        while t < (C.DARK_STILL_BEATS - 1) * beat:
            cues.wake_step(500 + t, 0.02, f, e.song)
            t += 0.02
        self.assertLess(cues.wake, 0.05)           # dark for less than a phrase: left dark
        while t < (C.DARK_STILL_BEATS + 8) * beat:
            cues.wake_step(500 + t, 0.02, f, e.song)
            t += 0.02
        self.assertGreater(cues.wake, 0.8)         # dark and still for longer: the glow comes back
        cues.hat_last = 500 + t                    # something plays the dark
        cues.wake_step(500 + t, 0.02, f, e.song)
        self.assertEqual(cues.dark_beats, 0.0)

    def test_the_drop_lifts_the_whole_room(self):
        e = self.e
        now = self.run_for(400)
        beat = e.song.beat_period()
        e.director.commit_t, e.director.beat = now, beat     # the show committed to a drop (the white hit)
        cues = e.director.cues
        self.assertEqual(cues.drop_lift(now + 0.1 * beat, beat), 1.0)
        self.assertLess(cues.drop_lift(now + 3 * beat, beat), 0.3)
        self.assertEqual(cues.drop_lift(now + 5 * beat, beat), 0.0)
        e.update(now + 0.1 * beat, feat())
        lv = [e.output(lid, now + 0.1 * beat, 0.0)[1] for lid in self.room()]
        # every light at least DROP_LIFT's share of Music's top, which is the master anchored to the room's light
        # (Engine._room): the top itself, not the master alone, which was the top before the anchor (4 Dec)
        top = e.level * e._room() * e._headroom() * E.DROP_LIFT[0]
        self.assertGreaterEqual(min(lv), top - 1.0, lv)

    def wobble_low(self, rate):
        """The lowest level each light reaches with the wobble at the bottom of its swing, against without."""
        e = self.e
        out = {}
        for on in (0.0, 1.0):
            f = replace(feat(phrase=0.9), wobble=0.0, wobble_on=on, wobble_rate=rate)
            low = {}

            def keep(lid, now, lvl, low=low):
                if now > 140 and lid not in e.echo:
                    low[lid] = lvl
            self.run_for(400, f=f, start=130.0 + 40 * on, each=keep)
            e.song.section = "groove"
            out[on] = low
        return out

    def test_a_slow_wobble_dips_deep_but_never_black(self):
        e = self.e
        self.run_for(1500)
        e.dials = lambda: {**type(e).dials(e), "pulse": 1.0}
        e.song.section = "groove"
        f = replace(feat(phrase=0.9), wobble=0.0, wobble_on=1.0, wobble_rate=1.0)    # 2 Hz: slow enough to go deep
        e.update(200.0, f)
        e.song.section = "groove"
        lid = self.room()[0]
        e.slew.pop(lid, None)
        dipped = e.output(lid, 200.0, 0.0)[1]
        e.f = replace(f, wobble_on=0.0)
        e.slew.pop(lid, None)
        full = e.output(lid, 200.0, 0.0)[1]
        self.assertGreater(dipped, 0.0)
        self.assertLess(dipped, full)
        self.assertGreaterEqual(dipped, full * (1 - E.WOB_DEPTH[1]) - 1e-6)

    def test_a_quick_wobble_swings_under_the_flash_guard(self):
        e = self.e
        self.run_for(1500)
        e.dials = lambda: {**type(e).dials(e), "pulse": 1.0}
        f = replace(feat(phrase=0.9), wobble=0.0, wobble_on=1.0, wobble_rate=2.0)    # 4 Hz
        e.update(200.0, f)
        e.song.section = "groove"
        lid = self.room()[0]
        e.slew.pop(lid, None)
        dipped = e.output(lid, 200.0, 0.0)[1]
        e.f = replace(f, wobble_on=0.0)
        e.slew.pop(lid, None)
        full = e.output(lid, 200.0, 0.0)[1]
        self.assertLessEqual(full - dipped, E.WOB_QUICK_DIP + 1e-6)


class VirtualRoom(unittest.TestCase):
    def test_words_overlay_off_by_default(self):
        """The "Levels and colours in words" overlay starts off (captures keep their words)."""
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertRegex(app, r"\bwords:\s*false")
        html = (WEB / "index.html").read_text(encoding="utf-8")
        tag = re.search(r"<input[^>]*id=\"words\"[^>]*>", html).group(0)
        self.assertNotIn("checked", tag)


if __name__ == "__main__":
    unittest.main()
