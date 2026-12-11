"""Intentional colour, step 1: every palette's colours get jobs (key, fill, accent, shadow) from Peter's order
(primary, secondary, tertiary), each at its own level (a near-black key lifted), never reshuffled by lightness."""
import unittest

from lightdesk.colournames import COLOURS
from lightdesk.palettes import PALETTES, ROLE_NAMES, _headroom, roles


def rgbs_of(p):
    return [COLOURS[c] for c in p["colours"]]


class RolesTest(unittest.TestCase):
    def check(self, rgbs, names=None, label=""):
        r = roles(rgbs, names)
        for j in ROLE_NAMES:
            self.assertEqual(len(r.of(j)), 3, label)
            self.assertTrue(all(0 <= c <= 255.5 for c in r.of(j)), (label, j, r.of(j)))
        for j, g in zip(ROLE_NAMES, r.gain):
            # every job can be shown: its level never takes its brightest channel past full
            self.assertLessEqual(g, _headroom(r.of(j)) + 1e-6, (label, j, r.gain))
            self.assertGreaterEqual(g, 0.35 - 1e-9, (label, r.gain))
            self.assertLessEqual(r.L[ROLE_NAMES.index(j)], 1.0, (label, j))
        self.assertLessEqual(r.L[3], r.L[0] + 1e-6, (label, "shadow above key", r.L))
        return r

    def test_every_built_in_palette(self):
        for p in PALETTES:
            rgbs = rgbs_of(p)
            r = self.check(rgbs, p["colours"], p["name"])
            # his order is the jobs: primary leads, secondary fills, tertiary is the accent
            self.assertEqual(r.index[0], 0, p["name"])
            self.assertEqual(r.key, tuple(float(c) for c in rgbs[0]))
            if len(rgbs) >= 2:
                self.assertEqual(r.index[1], 1, p["name"])
            if len(rgbs) >= 3:
                self.assertEqual(r.index[2], 2, p["name"])
            self.assertTrue(r.line.endswith("."), p["name"])
            used = {i for i in r.index if i is not None}
            self.assertEqual(sorted(used | set(r.rest)), list(range(len(rgbs))), p["name"])

    def test_near_black_palettes(self):
        r = roles([(0, 0, 0)])
        self.assertLessEqual(r.L[3], r.L[0] + 1e-6)          # no shadow above a black key
        self.check([(20, 0, 5), (15, 0, 20), (10, 0, 10)], label="near black")

    def test_names_shorter_than_colours(self):
        r = roles([(200, 0, 60), (90, 0, 140), (40, 0, 60)], ["Crimson"])
        self.assertTrue(r.line.startswith("Crimson leads"))

    def test_short_palettes_get_all_four_jobs(self):
        r = self.check([(200, 0, 60)], label="one")
        self.assertEqual(set(r.made), {"fill", "accent", "shadow"})
        r = self.check([(200, 0, 60), (90, 0, 140)], label="two")
        self.assertIn("accent", r.made)

    def test_deep_palette_stays_deep(self):
        # a deep favez-like palette: no job made from it comes out pale or bluer than his colours
        deep = [(140, 0, 20), (90, 0, 110), (120, 0, 200), (60, 0, 30)]
        r = self.check(deep, label="deep")
        self.assertEqual(r.made, ())
        for j in ROLE_NAMES:
            R, G, B = r.of(j)
            self.assertLess(G, 1, j)                    # nothing greener or whiter than his colours

    def test_close_lightness_keeps_his_order_and_levels(self):
        # two colours of the same lightness: each keeps its place and its own level
        same = [(200, 30, 30), (30, 120, 200), (150, 150, 0)]
        r = self.check(same, label="same")
        self.assertEqual(r.index[:3], (0, 1, 2))
        self.assertEqual(r.gain, (1.0, 1.0, 1.0, 1.0))



class RolesCached(unittest.TestCase):
    def test_the_jobs_are_worked_out_once_per_palette(self):
        # The engine asks for every light, every frame: uncached, the search held Music to a few frames a second on
        # the Pi (11-16 Nov). The same palette gives the very same answer, without searching again.
        cols = [COLOURS[n] for n in list(COLOURS)[:4]]
        first = roles(cols)
        self.assertIs(roles([tuple(c) for c in cols]), first)


class NoWhiteAccent(unittest.TestCase):
    def test_a_made_accent_is_never_near_white(self):
        """His rule, no white: a one- or two-colour palette of pale colours (white, cream) still gets a coloured accent."""
        import colorsys
        white, cream = (255, 255, 255), (255, 240, 200)
        for rgbs in ([white], [cream], [white, cream], [cream, white], [(250, 250, 245), white]):
            r = RolesTest.check(self, rgbs, label=str(rgbs))
            self.assertIn("accent", r.made)
            _, sat, _ = colorsys.rgb_to_hsv(*(c / 255 for c in r.of("accent")))
            self.assertGreaterEqual(sat, 0.25, (rgbs, r.of("accent")))


if __name__ == "__main__":
    unittest.main()
