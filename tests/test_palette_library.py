"""The colour library and the built-in palettes (lightdesk/palettes.py).

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import colorsys
import unittest

from lightdesk.colour import lightness, with_lightness
from lightdesk.colournames import COLOURS
from lightdesk.palettes import CATEGORY_ORDER, PALETTES, PaletteFlow, palette_traits
from lightdesk.perception import deep_amount


def hue(rgb):
    h, s, _ = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    return h * 360, s


class Library(unittest.TestCase):
    def test_every_palette_colour_exists(self):
        for p in PALETTES:
            for c in p["colours"]:
                self.assertIn(c, COLOURS, f"{p['name']}: {c}")
            self.assertIn(p["category"], CATEGORY_ORDER, p["name"])
            self.assertTrue(p.get("mood"), p["name"])

    def test_ids_and_names_unique(self):
        self.assertEqual(len({p["id"] for p in PALETTES}), len(PALETTES))
        self.assertEqual(len({n.lower() for n in COLOURS}), len(COLOURS))

    def test_no_gap_in_the_purples(self):
        """True purples (hue 266-323) were missing: no saturated colour more than 15 degrees from the next."""
        hues = sorted(h for h, s in map(hue, COLOURS.values()) if s > 0.6 and 260 <= h <= 330)
        self.assertGreaterEqual(len([h for h in hues if 266 <= h <= 323]), 5)
        for a, b in zip(hues, hues[1:]):
            self.assertLessEqual(b - a, 15, f"gap from {a:.0f} to {b:.0f}")

    def test_deep_colours(self):
        """Enough dark, pure purples and reds: lightness under 0.45 and no washing out."""
        deep = [n for n, rgb in COLOURS.items() if lightness(rgb) < 0.45 and hue(rgb)[1] > 0.85
                and (hue(rgb)[0] >= 266 or hue(rgb)[0] <= 10)]
        self.assertGreaterEqual(len(deep), 6, deep)


class Lifting(unittest.TestCase):
    def test_lifted_deep_colours_stay_pure(self):
        """Raising a deep colour's lightness (the bar's equal-lightness patterns) mustn't add white."""
        for name in ("Wine", "Oxblood", "Deep Purple (L797)", "Grape", "Burgundy", "Congo Blue (L181)"):
            rgb = COLOURS[name]
            out = with_lightness(rgb, 0.5)
            h0, s0 = hue(rgb)
            h1, s1 = hue(out)
            d = min(abs(h0 - h1), 360 - abs(h0 - h1))
            self.assertLess(d, 3, name)
            self.assertGreater(s1, s0 - 0.05, name)       # (HSV saturation is measured after gamma)
            self.assertLess(min(out), 0.15 * max(out) + 1, name)

    def test_lightness_reached(self):
        for rgb in [(120, 0, 80), (68, 214, 214), (246, 171, 107), (20, 30, 200)]:
            for L in (0.5, 0.65, 0.8):
                self.assertAlmostEqual(lightness(with_lightness(rgb, L)), L, delta=0.01)


class Deep(unittest.TestCase):
    def test_only_deep_palettes_count(self):
        """The engine keeps deep palettes deep (less soft white, lower lightness floor); the rest unchanged."""
        amount = {p["id"]: deep_amount([COLOURS[c] for c in p["colours"]]) for p in PALETTES}
        for pid in ("deep-reds-purples", "velvet-night"):
            self.assertGreater(amount[pid], 0.9, pid)
        for pid in ("golden-hour", "monets-water", "neon-night", "velvet-bloom", "lava-lamp", "romance"):
            self.assertEqual(amount[pid], 0.0, pid)


class Flow(unittest.TestCase):
    def test_depth_trait(self):
        deep = palette_traits([COLOURS[c] for c in ("Wine", "Oxblood", "Grape")])
        light = palette_traits([COLOURS[c] for c in ("Apricot", "Aqua", "Pale gold")])
        self.assertGreater(deep["depth"], 0.7)
        self.assertLess(light["depth"], 0.1)

    def test_minor_keys_lean_deep(self):
        pool = [(p["name"], [COLOURS[c] for c in p["colours"]]) for p in PALETTES]
        depth = {n: palette_traits(r)["depth"] for n, r in pool}
        start = [COLOURS[c] for c in ("Golden Amber (L134)", "Peach")]

        def mean_depth(mood):
            flow, total = PaletteFlow(pool), 0.0
            flow.rng.seed(1)
            for _ in range(200):
                flow.recent = []
                total += depth[flow.choose(start, mood, 0.4)[0]]
            return total / 200

        self.assertGreater(mean_depth(-1.0), mean_depth(1.0))


if __name__ == "__main__":
    unittest.main()
