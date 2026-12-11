"""Movement back (step 1c, step 3): the director's looks (blocks at most one phrase in four, never two in-place looks
in a row, pump and squeeze never leading) and the bar drawing them (blocks that glide)."""
import unittest
from types import SimpleNamespace as NS

import numpy as np

from lightdesk.blocks import AIMS, COUNTS, LAYOUTS, ORDERS, STEP_RATE, Look, block_mask, moving, wobble_treatment
from lightdesk.director import KINDS, Director
from lightdesk.pixels import Kit

N = 108
FPS = 20
CTX = {"kit": 1.0, "beat": 0.5, "beat_pos": 0.0, "accent": 0.99, "wobble": 0.0, "wobble_on": 0.0, "wobble_hz": 0.0}


def looks(lead_of, n=400, section="groove", seed=1):
    """n phrase looks from a director, the lead for each from lead_of(i)."""
    d = Director(seed=seed)
    song = NS(section=section)
    out = []
    for i in range(n):
        d.lead = lead_of(i)
        d._new_look(song, 100 + 8 * i)
        out.append((d.lead, d.look))
    return out


def centre(lit):
    """The middle of the first lit run (of a mirrored pair, the left one), in LEDs."""
    on = np.nonzero(lit > 0.5 * lit.max())[0]
    run = on[:np.argmax(np.diff(on) > 1) + 1] if len(on) > 1 and np.any(np.diff(on) > 1) else on
    return float(np.mean(run))


class DirectorLooks(unittest.TestCase):
    def test_blocks_lead_about_one_phrase_in_four_at_most(self):
        got = looks(lambda i: "kick")
        blocks = [i for i, (_, lk) in enumerate(got) if lk.family == "blocks"]
        self.assertGreater(len(blocks), 0.1 * len(got), "blocks do come up")
        self.assertLessEqual(len(blocks), 0.25 * len(got))
        self.assertTrue(all(b - a >= 4 for a, b in zip(blocks, blocks[1:])), "never closer than one in four")

    def test_no_blocks_outside_a_groove_or_for_the_pad(self):
        self.assertFalse(any(lk.family == "blocks" for _, lk in looks(lambda i: "fill", section="build")))
        self.assertFalse(any(lk.family == "blocks" for _, lk in looks(lambda i: "wobble")))

    def test_never_two_in_place_looks_in_a_row(self):
        leads = KINDS + ("wobble",)
        got = looks(lambda i: leads[(i * 7) % 5], n=600)
        tags = [moving(lk, lead) for lead, lk in got]
        self.assertTrue(any(not t for t in tags), "in-place looks do come up")
        self.assertFalse(any(not a and not b for a, b in zip(tags, tags[1:])))

    def test_the_wave_never_runs_the_same_way_or_as_many_twice(self):
        got = [lk for _, lk in looks(lambda i: "wobble", n=200)]
        self.assertEqual({lk.aim for lk in got}, set(AIMS))
        self.assertEqual({lk.count for lk in got}, set(COUNTS))
        self.assertFalse(any(a.aim == b.aim or a.count == b.count for a, b in zip(got, got[1:])))

    def test_pump_and_squeeze_never_lead(self):
        for lead, lk in looks(lambda i: "wobble" if i % 2 else "kick", n=300):
            if lead == "wobble":
                self.assertNotIn(lk.wobble, ("pump", "squeeze"))
        for w in ("pump", "squeeze"):
            self.assertEqual(wobble_treatment(Look(wobble=w), "wobble"), "carve")
            self.assertEqual(wobble_treatment(Look(wobble=w), "kick"), w)

    def test_looks_are_seeded(self):
        a = [lk for _, lk in looks(lambda i: "kick", n=50, seed=3)]
        d = Director(seed=9)                                 # a different seed, same track: the same looks
        d.update(0.0, NS(), NS(song_no=5, bar_no=None, drops=0, section="groove", tension=0.0), 1.0)
        e = Director(seed=4)
        e.update(0.0, NS(), NS(song_no=5, bar_no=None, drops=0, section="groove", tension=0.0), 1.0)
        self.assertEqual(d.look_rng.random(), e.look_rng.random())
        self.assertEqual(a, [lk for _, lk in looks(lambda i: "kick", n=50, seed=3)])


class BlocksMove(unittest.TestCase):
    def test_every_block_look_glides_and_never_parks(self):
        for layout in LAYOUTS:
            for order in ORDERS:
                for step in STEP_RATE:
                    lk = Look("blocks", True, layout, order, 1, step, picked=True)
                    cs = [centre(block_mask(N, lk, i / FPS / 0.5)) for i in range(4 * FPS)]   # 8 beats at 120 bpm
                    jumps = [abs(b - a) for a, b in zip(cs, cs[1:])]
                    moves = [j for j in jumps if j <= 8]         # glides (no more than 8 LEDs a frame) ...
                    cuts = len(jumps) - len(moves)                # ... but for a run off one end and back on
                    self.assertLessEqual(cuts, 0.1 * len(jumps), (layout, order, step))
                    self.assertGreater(sum(moves), N / 2, (layout, order, step))
                    beats = [cs[k:k + FPS // 2] for k in range(0, len(cs), FPS // 2)]
                    self.assertTrue(all(max(b) - min(b) > 3 for b in beats), "it moves every beat")

    def test_the_kit_draws_a_moving_block_flashed_by_the_lead(self):
        k = Kit(N, seed=2)
        lk = Look("blocks", True, "sixths", "chase", 1, "beat", picked=True)
        cs, peak = [], []
        for i in range(2 * FPS):
            now = i / FPS
            k.cue(lk, now / 0.5, "kick")
            if i == 10:
                k.heard("kick", 10.0, 1.0, now, 0, gain=1.0)
            _, lit = k.play(now, np.zeros(N), np.zeros(N), dict(CTX))
            if i > FPS // 2:                                  # once the look has glided in
                cs.append(centre(lit))
            peak.append(lit.max())
        self.assertGreater(max(cs) - min(cs), 30)
        self.assertGreater(peak[11], 1.5 * peak[30], "the kick flashes the block")


if __name__ == "__main__":
    unittest.main()
