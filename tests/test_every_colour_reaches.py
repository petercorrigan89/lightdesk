"""Every colour of his palette comes through (his rule, 27 Nov: 'all colours must come through, not necessarily in
turns'). For palettes of one colour up to the longest built-in one, in every vibe, each colour reaches a light at some
moment of a song: on a light's job, or on the bar's gradient."""
import unittest

from lightdesk.engine import MOMENT_JOBS
from lightdesk.colournames import COLOURS
from lightdesk.palettes import PALETTES
from lightdesk.vibes import BUILT_IN
from tests.helpers import at_bar
from tests.test_jobs_by_moment import engine, phrase

LONGEST = max(PALETTES, key=lambda p: len(p["colours"]))
SPECTRUM = [COLOURS[n] for n in LONGEST["colours"]]


def reached(e) -> set:
    """Every colour a light or the bar is given over a song: the phrases turn the colours as the desk does (its colour
    turns and the key-and-fill swap, over 64 phrases), and at each state reached every section, a big and a lesser peak
    and the drop's bar."""
    e.song.section, e.song.section_bars = "groove", 9999
    e._recolour(0.0, 0.0, first=True)
    states = {}
    for bar in range(8, 8 * 65, 8):
        phrase(e, bar)
        states.setdefault((e.roles(), e.swap), (e.turn, e.swap))
    seen = set()
    for turn, swap in states.values():
        for section in MOMENT_JOBS:
            for big, drop in ((False, False), (True, False), (True, True)):
                e.turn, e.swap, e.song.section, e.big_peak = turn, swap, section, big
                at_bar(e, 9)
                e.heard_drop_bar = 9 if drop else None
                e._recolour(0.0, 0.0, first=True)
                for g in e.light_colour.values():
                    seen.add(tuple(round(c) for c in g.to))
                    seen.update(tuple(round(c) for c in rgb) for rgb in e._bar_colours(g.to))
    return seen


class EveryColourComesThrough(unittest.TestCase):
    def test_the_longest_palette_is_the_one_tested(self):
        self.assertEqual(len(SPECTRUM), max(len(p["colours"]) for p in PALETTES))

    def test_every_colour_reaches_the_lights_in_every_vibe(self):
        for vibe in BUILT_IN:
            for n in range(1, len(SPECTRUM) + 1):
                with self.subTest(vibe=vibe, colours=n):
                    e = engine(SPECTRUM[:n])
                    e.configure(vibe=vibe)
                    missing = set(SPECTRUM[:n]) - reached(e)
                    self.assertFalse(missing, f"never reach the lights: {sorted(missing)}")

    def test_the_bar_carries_as_many_colours_as_the_vibe_puts_in_play(self):
        """At a peak the bar carries the vibe's colours (Hype's four, the accent among them); elsewhere it keeps his
        accent back, so at most three."""
        for vibe, d in BUILT_IN.items():
            with self.subTest(vibe=vibe):
                e = engine(SPECTRUM)
                e.configure(vibe=vibe)
                e.song.section = "peak"
                self.assertEqual(len(e._bar_colours(SPECTRUM[0])), max(2, d["colours"]))
                e.song.section = "groove"
                cols = e._bar_colours(SPECTRUM[0])
                self.assertEqual(len(cols), max(2, min(3, d["colours"])))
                self.assertNotIn(e.roles().accent, cols[1:])


if __name__ == "__main__":
    unittest.main()


class FillTurnsHoldThroughAWalk(unittest.TestCase):
    def test_the_turns_come_from_the_palette_being_walked_to(self):
        """While the colours walk to a new palette, its jobs set the fill turns, so a colour crossing the shadow's
        lightness part way through can't make the fill jump to another colour (review, 27 Nov)."""
        from lightdesk.palettes import roles
        e = engine(SPECTRUM[:6])
        e.target = [tuple(float(c) for c in rgb) for rgb in SPECTRUM[1:7]]
        self.assertEqual(e._fill_turns(), [1] + [k for k in roles(e.target).rest if k < len(e.colours)])
        e.target = None
        self.assertEqual(e._fill_turns(), [1] + list(roles(e.colours).rest))
