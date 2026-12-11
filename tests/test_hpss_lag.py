"""MUS-08: the drums-versus-held-notes split (sensing.Separator) is causal, so it adds no buffering, but a new held note
counts as a hit until the median of its last 9 looks fills with it. tools/hpss_lag measures that through the real
listener; this pins what it measured (on 4 Dec: heard 27 ms after the note's start, called held at 91-112 ms, so 3-4
blocks of the separator's own lag), so a change to the separator's window or the look shows here and in sensing.py's
docstring together."""
import unittest

from lightdesk import audio
from tools.hpss_lag import measure

BLOCK_MS = audio.BLOCK / audio.RATE * 1000


class HeldNoteLag(unittest.TestCase):
    def test_a_held_note_counts_as_a_hit_for_a_few_blocks(self):
        for seed in (1, 2, 3, 4):
            with self.subTest(seed=seed):
                m = measure(seed)
                self.assertLessEqual(m["heardMs"], 2 * BLOCK_MS, m)           # the look has it within two blocks
                self.assertGreaterEqual(m["separatorLagMs"], 2.5 * BLOCK_MS, m)   # not instant: about half of 9 looks
                self.assertLessEqual(m["separatorLagMs"], 4.5 * BLOCK_MS, m)
                self.assertLess(m["heldMs"], m["settledMs"], m)               # the smoothed share follows, later


if __name__ == "__main__":
    unittest.main()
