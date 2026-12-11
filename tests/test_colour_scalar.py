"""One colour's sums (plain floats) give exactly the numbers many colours' sums (numpy) give: DeskColour takes the
quick way for one colour, so it must not move a single bit."""

import math
import random
import unittest

import numpy as np

from lightdesk.colour import DeskColour, from_kelvin, rgb_many, rgb_one, swatch, white_swatch, xyz_many, xyz_one


def _same(a, b) -> bool:
    return all((x == y and math.copysign(1, x) == math.copysign(1, y)) or (math.isnan(x) and math.isnan(y))
               for x, y in zip(a, b, strict=True))


def _rows(seed: int, n: int) -> list[tuple[float, float, float]]:
    rnd = random.Random(seed)
    edges = [0.0, -0.0, 1.0, 254.5, 255.0, 256.0, -3.0, 0.5, 1e-12, -1e-12, 1e6, -1e6, 1e300, -1e300,
             math.inf, -math.inf, math.nan, 5e-10, 1.5e-9, 2.5e-9, 0.5e-9, -0.5e-9]
    rows = [(rnd.choice(edges), rnd.choice(edges), rnd.choice(edges)) for _ in range(n)]
    rows += [tuple(rnd.uniform(-20, 275) for _ in range(3)) for _ in range(n)]
    rows += [tuple(float(rnd.randint(0, 255)) for _ in range(3)) for _ in range(n)]
    rows += [tuple(rnd.uniform(0, 1.2) for _ in range(3)) for _ in range(n)]
    return rows


class OneIsMany(unittest.TestCase):
    def test_rgb_to_xyz(self):
        rows = _rows(1, 3000)
        many = xyz_many(rows)
        for row, want in zip(rows, many, strict=True):
            self.assertTrue(_same(xyz_one(*row), want.tolist()), row)

    def test_xyz_to_rgb(self):
        rows = _rows(2, 3000)
        with np.errstate(invalid="ignore", over="ignore"):
            many = rgb_many(rows)
        for row, want in zip(rows, many, strict=True):
            self.assertTrue(_same(rgb_one(*row), want.tolist()), row)

    def test_round_trip_of_every_bar_value(self):
        rows = [(float(r), float(g), float(b)) for r in range(0, 256, 5) for g in range(0, 256, 17) for b in (0, 128, 255)]
        back = rgb_many(xyz_many(rows))
        for row, want in zip(rows, back, strict=True):
            self.assertTrue(_same(rgb_one(*xyz_one(*row)), want.tolist()), row)
            self.assertEqual(want.tolist(), list(row))           # 255 stays 255, as before

    def test_desk_colour_takes_either_way_to_the_same_place(self):
        rnd = random.Random(3)
        for _ in range(2000):
            rgb = [rnd.uniform(0, 255) for _ in range(3)]
            quick = DeskColour.from_rgb(tuple(rgb))
            slow = DeskColour(xyz_many(np.array(rgb))[0])
            self.assertEqual(quick.xyz, slow.xyz)
            self.assertEqual(DeskColour.from_rgb(rgb).xyz, slow.xyz)          # a list too
            self.assertEqual(DeskColour.from_rgb(np.array(rgb)).xyz, slow.xyz)  # numpy's way
            self.assertTrue(_same(quick.to_rgb(), rgb_many(quick.xyz)[0].tolist()))
            self.assertEqual(quick.to_rgb(rounded=True), tuple(int(round(c)) for c in rgb_many(quick.xyz)[0]))
        self.assertEqual(DeskColour((1, 2, 3)).xyz, (1.0, 2.0, 3.0))
        self.assertEqual(DeskColour((np.float64(1), np.int64(2), 3.0)).xyz, (1.0, 2.0, 3.0))
        self.assertTrue(all(type(v) is float for v in DeskColour((np.float64(1), 2, 3)).xyz))


class WhiteSwatch(unittest.TestCase):
    """The white swatch kept per kelvin is the swatch of that white, for every kelvin the desk can ask for."""

    def test_same_as_working_it_out(self):
        for k in [*range(1000, 12001, 50), 2700.0, 6500.5, 1500.25, 40000, 500]:
            self.assertEqual(white_swatch(k), swatch(from_kelvin(k).to_rgb()), k)
            self.assertEqual(white_swatch(k), swatch(from_kelvin(k).to_rgb()), k)


def _finite(seed: int, n: int) -> list[tuple[float, float, float]]:
    return [r for r in _rows(seed, n) if all(math.isfinite(c) and abs(c) < 1e200 for c in r)]


class BulbOneColour(unittest.TestCase):
    """The bulb's colour maths for one colour (ColourProfile.colour_one, shown_one; BulbTranslator.leds, seen) gives
    exactly the numbers the many-colour path gives, and seen() exactly what it gave worked out with numpy."""

    @classmethod
    def setUpClass(cls):
        from tests.test_flash_guard import light
        cls.tr = light("bulb").driver.translator
        cls.profile = cls.tr.profile

    def test_profile_one_is_many(self):
        rows = _finite(4, 2000)
        for many, one in ((self.profile.colour, self.profile.colour_one), (self.profile.shown, self.profile.shown_one)):
            got = many(np.array(rows))
            for row, want in zip(rows, got, strict=True):
                self.assertTrue(_same(one(*row), want.tolist()), row)
                self.assertTrue(_same(one(*row), many(np.array(row)).tolist()), row)

    def test_colour_light_as_numpy_had_it(self):
        # The old numpy dot's last bit depends on the BLAS: Windows sums left to right, Linux's OpenBLAS (CI, the Pi)
        # may fuse a multiply-add, e.g. (5e-10, -3.0, 256.0). colour_light is the plain left-to-right sum on every
        # platform, and within a rounding step of the dot wherever it runs.
        weights = self.profile._colour_y
        w0, w1, w2 = (float(w) for w in weights)
        for row in _finite(5, 2000):
            r, g, b = row
            got = self.profile.colour_light(row)
            self.assertTrue(_same([got], [r * w0 + g * w1 + b * w2]), row)
            step = 2 * math.ulp(max(abs(r * w0), abs(g * w1), abs(b * w2), abs(got)))
            self.assertLessEqual(abs(got - float(np.asarray(row, dtype=float) @ weights)), step, row)

    def test_seen_as_numpy_had_it(self):
        from lightdesk.translate import BulbLeds, seen_colour
        tr, p = self.tr, self.profile

        def numpy_seen(v):
            on = np.asarray(v.colour, dtype=float) + (v.warm * p.warm_on_colour_leds + v.cool * p.cool_on_colour_leds) / 255
            got = tr.light(v)
            light = p.colour_light(on) if got is None else got
            y = max(0.0, light / tr._full) if tr._full > 0 else 0.0
            on = np.clip(on, 0.0, None)
            top = on.max()
            rgb = np.asarray(p.shown(on * 100 / top), dtype=float) if top > 1e-9 else np.zeros(3)
            return np.array([y]), seen_colour(rgb)

        rnd = random.Random(5)
        picks = (0.0, 0.0, 1e-12, 1.0, 128.0, 254.9, 255.0)
        for i in range(3000):
            v = BulbLeds(*(rnd.choice(picks) if i % 3 == 0 else rnd.uniform(0, 255) for _ in range(5)))
            y, colour = tr._seen_leds(v)
            want_y, want_colour = numpy_seen(v)
            self.assertTrue(_same(y.tolist(), want_y.tolist()) and colour.shape == want_colour.shape == (1, 3), v)
            self.assertTrue(_same(colour[0].tolist(), want_colour[0].tolist()), v)

    def test_leds_as_numpy_had_them(self):
        rnd = random.Random(6)
        for _ in range(2000):
            desk = DeskColour.from_rgb(tuple(rnd.uniform(0, 255) for _ in range(3)))
            want = [float(c) for c in np.asarray(self.profile.colour(np.array(desk.to_rgb())), dtype=float)]
            self.assertTrue(_same(self.tr.leds(desk, 1.0).colour, want))


class Hundredths(unittest.TestCase):
    """engine.hundredths is round(v, 2) exactly as before: numpy's way for numpy's numbers, Python's for plain ones
    (so a memo keyed by it hits exactly as before)."""

    def test_as_numpy(self):
        from lightdesk.engine import hundredths
        rnd = random.Random(7)
        vals = [rnd.uniform(-2, 2) for _ in range(20000)] + [k / 1000 for k in range(-3000, 3001)] +                [k / 200 for k in range(-400, 401)] + [0.0, -0.0, 1e300, -1e300, math.inf, -math.inf, 4.5e13, 1e-320]
        for v in vals:
            self.assertEqual(hundredths(np.float64(v)), round(np.float64(v), 2), v)
            self.assertEqual(hundredths(v), round(v, 2), v)
        self.assertEqual(hundredths(0.645), 0.65)               # (numpy's way gives 0.64)
        self.assertTrue(math.isnan(hundredths(np.float64(math.nan))))


if __name__ == "__main__":
    unittest.main()
