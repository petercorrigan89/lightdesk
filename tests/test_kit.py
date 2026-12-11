"""The bar as an instrument (pixels.Kit): each sound plays its own shape, the wobble never goes black, the drop
runs a white-hot front, and with the kit at 0 nothing changes."""
import unittest

import numpy as np

from lightdesk.blocks import Look
from lightdesk.pixels import Kit

N = 108


def ctx(**k):
    c = {"kit": 1.0, "beat": 0.43, "beat_pos": 0.0, "accent": 0.99, "wobble": 0.0, "wobble_on": 0.0,
         "wobble_hz": 0.0, "build": None, "drop_since": None}
    c.update(k)
    return c


class KitShapes(unittest.TestCase):
    def play(self, kind, after, **k):
        kit = Kit(N, seed=3)
        pos, lit = np.zeros(N), np.full(N, 0.05)
        kit.play(10.0, pos, lit, ctx(**k))
        self.assertTrue(kit.heard(kind, 10.0, 1.0, 10.0, phrase=0))
        return kit, kit.play(10.0 + after, pos, lit, ctx(**k))[1]

    def test_each_sound_has_its_own_shape(self):
        lit = {k: self.play(k, a)[1] for k, a in (("hat", 0.01), ("snare", 0.06), ("kick", 0.06), ("stab", 0.1))}
        width = {k: int((v > 0.3).sum()) for k, v in lit.items()}
        self.assertLessEqual(width["hat"], 3)                          # a spark: a couple of LEDs
        self.assertGreater(width["kick"], 20)                          # a punch: a block from the middle
        self.assertGreater(lit["kick"][N // 2], 0.6)
        self.assertLess(lit["kick"][0], 0.1)
        self.assertGreater(lit["snare"].max(), 0.8)                    # a slash, part way along
        self.assertLess(lit["snare"][-1], 0.1)
        self.assertGreater(lit["stab"][N // 4], lit["stab"][3 * N // 4] + 0.2)   # one half calls

    def test_a_hit_counts_once_and_stale_hits_are_skipped(self):
        kit = Kit(N)
        self.assertFalse(kit.heard("kick", 1.0, 1.0, 5.0, 0))         # from before it listened
        self.assertTrue(kit.heard("kick", 5.0, 1.0, 5.0, 0))
        self.assertFalse(kit.heard("kick", 5.0, 1.0, 5.02, 0))        # the same hit again

    def test_wobble_never_black(self):
        kit = Kit(N)
        for i in range(80):
            _, lit = kit.play(i * 0.025, np.zeros(N), np.full(N, 0.6), ctx(wobble_on=1.0, wobble=1.0, wobble_hz=4))
            self.assertGreaterEqual(lit.min(), 0.12 - 1e-9)

    def test_drop_runs_white_hot(self):
        kit = Kit(N)
        _, lit = kit.play(1.0, np.zeros(N), np.zeros(N), ctx(drop_since=0.07))
        self.assertTrue(kit.white.any())
        self.assertGreater(lit[N // 2], 0.8)                           # lit behind the front
        self.assertLess(lit[0], 0.2)                                   # the front has not reached the ends yet

    def test_the_outgoing_look_keeps_its_own_wave_as_the_new_one_glides_in(self):
        """At the start of a look's glide the bar still shows the old look's wobble: its aim and comet count, not
        the new look's (the wave never snaps direction)."""
        old, new = Look(aim="right", count=2), Look(aim="left", count=4)
        stay, swap = Kit(N, seed=3), Kit(N, seed=3)
        stay.cue(old, None)
        swap.cue(old, None)
        c = ctx(wobble_on=1.0, wobble=0.5, wobble_hz=2.0)
        for i in range(40):
            stay.play(i * 0.025, np.zeros(N), np.full(N, 0.6), c)
            swap.play(i * 0.025, np.zeros(N), np.full(N, 0.6), c)
        swap.cue(new, None)
        _, kept = stay.play(1.0, np.zeros(N), np.full(N, 0.6), c)
        _, gliding = swap.play(1.0, np.zeros(N), np.full(N, 0.6), c)      # the glide's first frame: all old
        np.testing.assert_allclose(gliding, kept, atol=1e-9)

    def test_the_outgoing_looks_treatment_is_kept_from_when_it_left(self):
        """The old look glides out in the treatment it had (a pump), even if the wobble takes the lead meanwhile."""
        kit = Kit(N)
        kit.cue(Look(wobble="pump"), None)
        kit.cue(Look(wobble="carve", aim="in"), None)
        kit.cue(Look(wobble="carve", aim="in"), None, lead="wobble")
        self.assertEqual(kit.old_how, "pump")

    def test_a_spark_on_a_bar_of_one_or_two_leds_lights_where_it_falls(self):
        for n in (1, 2):
            kit = Kit(n)
            k, w, _, _ = kit._club([], [(1.0, 0.0, 1.0)], 1.0)
            self.assertGreater(k[0], 0.5, n)
            self.assertGreater(w[0], 0.5, n)

    def test_kit_off_changes_nothing(self):
        kit = Kit(N)
        kit.heard("kick", 1.0, 1.0, 1.0, 0)
        pos, lit = np.linspace(0, 1, N), np.full(N, 0.3)
        p2, l2 = kit.play(1.05, pos, lit, ctx(kit=0.0, drop_since=0.05, wobble_on=1.0))
        np.testing.assert_array_equal(p2, pos)
        np.testing.assert_array_equal(l2, lit)


if __name__ == "__main__":
    unittest.main()
