"""Music's learnt rest (_rest_seen): what clears it and which frames it learns from (re-audit 3, 5 Dec)."""
import unittest
from unittest import mock

from lightdesk.engine import REST_LIT, Engine

RED, BLUE, GOLD = (255.0, 0.0, 0.0), (0.0, 0.0, 255.0), (255.0, 200.0, 0.0)


def make_engine():
    e = Engine({"a": 0}, {"a": (0.5, 0.5)}, {"a": "floor"}, None, lambda: 20.0, 0.0)
    e.configure(mode="music", colours=[RED, BLUE])
    return e


class WhatClearsTheRest(unittest.TestCase):
    def test_a_retune_mid_song_keeps_the_rest(self):
        """Music's flow has walked off the room's palette; the phone hands the same palette back (a retune): the
        rest Music learnt this song stays."""
        e = make_engine()
        e._rest_seen["a"] = (0.4, 10.0)
        e.colours = [GOLD, BLUE]                                 # (Music's flow, a palette of its own)
        e.configure(colours=[RED, BLUE], now=11.0)
        self.assertEqual(e._rest_seen.get("a"), (0.4, 10.0))

    def test_a_new_palette_clears_it(self):
        e = make_engine()
        e._rest_seen["a"] = (0.4, 10.0)
        e.configure(colours=[GOLD, BLUE], now=11.0)
        self.assertEqual(e._rest_seen, {})


class WhatTheRestLearnsFrom(unittest.TestCase):
    def sample(self, black):
        e = make_engine()
        e.song.section = "groove"
        e.director.cues.black = black
        with mock.patch.object(e.director, "drop_since", return_value=None), \
                mock.patch.object(e, "_keeping", return_value=0.0), \
                mock.patch.object(e, "_room", return_value=1.0), \
                mock.patch.object(e, "_music_colour", return_value=(RED, 0, 0, 0, False)), \
                mock.patch.object(e, "_rest", return_value=0.5):
            e._seen_rest("a", RED, 0.3, 5.0)
        return e._rest_seen

    def test_the_grooves_lit_light_counts(self):
        self.assertIn("a", self.sample(1.0))

    def test_a_gaps_blackout_does_not(self):
        self.assertEqual(self.sample(REST_LIT - 0.01), {})
        self.assertEqual(self.sample(0.0), {})


if __name__ == "__main__":
    unittest.main()
