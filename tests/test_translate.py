"""One translator per profile (lightdesk/translate.py): desk colour (colour.DeskColour, CIE XYZ) to each light's own
channels. The seeds give today's numbers exactly (pinned below from the renderers they replace), an RGBW strip is
data, a WLED light with no profile is refused, and --dry-run says what each light's translator does. No sound, no
lights."""

import unittest

import numpy as np

from lightdesk import translate
from lightdesk.colour import DeskColour, from_kelvin, rgb_many, xyz_many
from lightdesk.colourprofile import NONE
from lightdesk.drivers import WispDriver, WledE131SunBulb, WledStrip
from lightdesk.profiles import colour_profiles
from lightdesk.translate import BulbLeds, BulbTranslator, LampTranslator, StripTranslator

PROFILES = colour_profiles()
BAR, ATHOM = PROFILES["ws2812-bar"], PROFILES["athom-rgbcct"]
COLOURS = [(255, 36, 0), (255, 255, 255), (40, 90, 200)]


def close(test, got, want, places=3):
    for g, w in zip(np.ravel(got), np.ravel(want)):
        test.assertAlmostEqual(float(g), float(w), places=places)


class DeskColourRoundTrip(unittest.TestCase):
    def test_bar_rgb_comes_back(self):
        rng = np.random.default_rng(3)
        for rgb in rng.uniform(0, 255, (200, 3)):
            close(self, DeskColour.from_rgb(tuple(rgb)).to_rgb(), rgb, 6)
        frame = rng.uniform(0, 255, (50, 3))
        close(self, rgb_many(xyz_many(frame)), frame, 6)

    def test_white_is_y_one_and_keeps_its_kelvin(self):
        self.assertAlmostEqual(DeskColour.from_rgb((255, 255, 255)).light, 1.0, places=6)
        self.assertEqual(from_kelvin(2200).white_k, 2200)


class Seeds(unittest.TestCase):
    """Today's numbers, from output_stage.PixelRenderer/BulbRenderer and drivers.lamp_level before they retired."""

    def test_the_bar(self):
        t = StripTranslator(BAR, WledStrip.LEVEL, 55, 0, 0, 0)
        levels, k = t.drive(xyz_many(np.array(COLOURS, dtype=float)))
        close(self, levels, [(128.4961, 18.1406, 0.0), (71.3027, 128.4961, 41.6057), (20.1562, 45.3516, 100.7812)])

    def test_the_bulbs(self):
        t = BulbTranslator(ATHOM)
        # Colours follow the 2 Dec camera fit (calibration-20261202-1736), so they're no longer the retired renderers'.
        want = [(254.532, 17.022, 0.0, 0.0, 0.0), (249.9, 100.47, 68.085, 0.0, 0.0), (37.43, 40.41, 57.65, 0.0, 0.0)]
        for rgb, w in zip(COLOURS, want):
            close(self, t.leds(t.desk(rgb), 0.8), w)
        # Held at the hold's last mix: with the hit round's brighter red (calibration-20261202-2208) the red LED tops
        # out at 255 by then, so the hold ends at about 2630 K (2660 K before).
        close(self, t.leds(t.desk(None, 2200), 0.5), (255.0, 0.0, 12.1322, 242.8678, 0.0))

    def test_the_lamps(self):
        want = [(255.0, 36.0, 0.0), (255.0, 255.0, 255.0), (46.4504, 104.5134, 232.2519)]
        for rgb, w in zip(COLOURS, want):
            close(self, LampTranslator().drive(DeskColour.from_rgb(rgb)), w)


class BulbLedsByName(unittest.TestCase):
    def test_fields(self):
        v = BulbLeds(red=1, green=2, blue=3, warm=4, cool=5)
        self.assertEqual(BulbLeds._fields, ("red", "green", "blue", "warm", "cool"))
        self.assertEqual(v.colour, (1, 2, 3))
        self.assertEqual(v.scaled(2).cool, 10)
        self.assertEqual(v.plus(BulbLeds(warm=1)).warm, 5)
        self.assertEqual(BulbLeds(), (0, 0, 0, 0, 0))


class RgbwStripIsData(unittest.TestCase):
    """The RGBW vine: four channels named in its profile, the same translator; its white LED dark from a colour (the
    least-drive white solve is an open question), its own level in a raw frame."""

    def setUp(self):
        self.t = StripTranslator(BAR, WledStrip.LEVEL, 55, 0, 0, 0, ("green", "red", "blue", "white"))
        self.rgb = StripTranslator(BAR, WledStrip.LEVEL, 55, 0, 0, 0)

    def test_colour_lands_by_name(self):
        desk = xyz_many(np.array(COLOURS, dtype=float))
        four, _ = self.t.drive(desk)
        three, _ = self.rgb.drive(desk)
        self.assertEqual(four.shape, (3, 4))
        close(self, four[:, [1, 0, 2]], three)
        self.assertTrue(np.all(four[:, self.t.channels.index("white")] == 0))

    def test_raw_is_the_four_levels(self):
        raw = np.array([[10, 20, 30, 40]], dtype=float)
        close(self, self.t.drive(raw, raw=True)[0], raw)

    def test_the_power_cap_counts_the_white(self):
        t = StripTranslator(BAR, 1.0, 55, 400, 0, 0, ("red", "green", "blue", "white"))
        levels, _ = t.drive(np.full((60, 4), 255.0), raw=True)
        mA = levels.sum() * 55 / 765 + 60
        self.assertLessEqual(mA, 400 + 1e-6)


class ForLight(unittest.TestCase):
    def test_each_kind(self):
        self.assertIsInstance(translate.for_light(WledStrip, BAR), StripTranslator)
        self.assertIsInstance(translate.for_light(WledE131SunBulb, ATHOM), BulbTranslator)
        self.assertIsInstance(translate.for_light(WispDriver, NONE, gain=0.7), LampTranslator)

    def test_a_strip_runs_under_the_model_its_driver_last_read(self):
        """The one place a translator is made: the driver passes WLED's current model in as data."""
        bar = WledStrip({"name": "Bar", "ip": "0.0.0.0", "pixels": 10, "colour_profile": "ws2812-bar"})
        bar.colour, bar.led_ma, bar.power_ma = BAR, 40, 900
        t = bar.translator
        self.assertEqual((t.led_ma, t.power_ma, t.level), (40, 900, WledStrip.LEVEL))
        default = translate.for_light(WledStrip, BAR)
        self.assertEqual((default.led_ma, default.power_ma), (WledStrip.LED_MA, WledStrip.POWER_MA))

    def test_describe_says_how(self):
        self.assertIn("red, green, blue", translate.for_light(WledStrip, BAR).describe())
        self.assertIn("warm, cool", BulbTranslator(ATHOM).describe())
        self.assertIn("trim 0.7", LampTranslator(0.7).describe())


class LightModels(unittest.TestCase):
    """Each light's model of the light a colour gives (gives(), PR 4): colour.light_output asks it, by light_key, and
    with no model asks the reference light (the bar), so there is one measure of light."""
    COLOURS = ((255, 255, 255), (255, 0, 0), (0, 255, 0), (0, 0, 255), (150, 0, 70), (90, 0, 255), (255, 120, 40))

    def models(self):
        profiles = colour_profiles()
        return {"strip": translate.for_light(WledStrip, profiles["ws2812-bar"]),
                "bulb": translate.for_light(WledE131SunBulb, profiles["athom-rgbcct"])}

    def test_white_is_one_black_is_none(self):
        for kind, m in self.models().items():
            self.assertAlmostEqual(m.gives((255, 255, 255)), 1.0, places=6, msg=kind)
            self.assertEqual(m.gives((0, 0, 0)), 0.0, kind)
            for c in self.COLOURS:
                self.assertGreater(m.gives(c), 0.0, (kind, c))
            for ch in range(3):          # more of a channel, more light
                lo, hi = [0, 0, 0], [0, 0, 0]
                lo[ch], hi[ch] = 100, 200
                self.assertGreater(m.gives(hi), m.gives(lo), (kind, ch))

    def test_the_models_differ_where_the_leds_do(self):
        m = self.models()
        self.assertNotAlmostEqual(m["strip"].gives((255, 0, 0)), m["bulb"].gives((255, 0, 0)), places=2)

    def test_light_key_says_what_gives_depends_on(self):
        profiles = colour_profiles()
        a = translate.for_light(WledStrip, profiles["ws2812-bar"])
        b = translate.for_light(WledStrip, profiles["ws2812-bar"], model=(30.0, 1000.0))
        self.assertEqual(a.light_key, b.light_key)
        for c in self.COLOURS:
            self.assertAlmostEqual(a.gives(c), b.gives(c), places=9, msg=c)
        bulb = self.models()["bulb"]
        self.assertEqual(bulb.light_key, translate.for_light(WledE131SunBulb, profiles["athom-rgbcct"]).light_key)
        self.assertNotEqual(a.light_key, bulb.light_key)
        dusk = BulbTranslator(profiles["athom-rgbcct"], dusk_warm_white=1.0)   # the dusk balance is a handover's only
        self.assertEqual(dusk.light_key, bulb.light_key)
        for c in self.COLOURS:
            self.assertAlmostEqual(dusk.gives(c), bulb.gives(c), places=9, msg=c)
        self.assertEqual(LampTranslator().light_key, ("lamps",))

    def test_the_bars_white_cap_is_judged_in_its_measured_light(self):
        """Step 2 judges light by the bar's measured LEDs (colour_light), not Rec. 709's weights, so a pale colour is
        trimmed to give exactly its white's light. Pinned on a pale violet (255, 210, 255): measured, its LEDs come to
        (110.95, 91.37, 110.95), k 0.8634; on Rec. 709's weights they were about (126, 104, 126). A deep colour isn't
        touched either way."""
        t = translate.for_light(WledStrip, BAR)
        led, k = t._capped(np.array([[255, 210, 255], [255, 0, 0], [90, 0, 255]], dtype=float))
        close(self, led[0], (110.95, 91.37, 110.95), places=2)
        self.assertAlmostEqual(float(k[0]), 0.8634, places=4)
        self.assertAlmostEqual(float(led[0] @ t.light), float(t.white() @ t.light), places=6)
        np.testing.assert_array_equal(k[1:], 1.0)

    def test_light_output_asks_the_model(self):
        from lightdesk.colour import light_output
        for kind, m in self.models().items():
            for c in self.COLOURS:
                self.assertEqual(light_output(c, m), m.gives(c), (kind, c))

    def test_light_many_on_every_model(self):
        """light_many measures rows of colours on any light's model (a bulb has no gives_many: colour by colour), the
        same as light_output colour by colour."""
        from lightdesk.colour import light_many, light_output
        for kind, m in {**self.models(), "lamps": LampTranslator(), "reference": None}.items():
            got = light_many(np.array(self.COLOURS, dtype=float), m)
            self.assertEqual(got.shape, (len(self.COLOURS),), kind)
            for g, c in zip(got, self.COLOURS):
                self.assertAlmostEqual(float(g), light_output(c, m), places=12, msg=(kind, c))

    def test_no_model_is_the_reference_light(self):
        from lightdesk.colour import light_output
        from lightdesk.profiles import REFERENCE, reference
        ref = reference()
        self.assertIsInstance(ref, StripTranslator)
        self.assertEqual(ref.profile.name, REFERENCE)
        self.assertIs(reference(), ref)
        lamps = LampTranslator()
        for c in self.COLOURS:
            self.assertEqual(light_output(c), ref.gives(c), c)
            self.assertEqual(lamps.gives(c), ref.gives(c), c)    # (lamps show no colour: the reference stands in)


class LampsSeenAtOnce(unittest.TestCase):
    """Step 3: the lamps' guard measure (seen) works out a whole palette in one step. It must come out as each colour
    one by one: sent() as the wisp gets it, its light by light_output, its colour by seen_colour."""

    def test_a_palette_at_once_is_each_colour_as_sent(self):
        from lightdesk.colour import light_output
        rng = np.random.default_rng(4)
        for gain in (1.0, 0.6, 1.3):
            lamps = LampTranslator(gain)
            for _ in range(200):
                k = int(rng.integers(1, 9))
                rgb = rng.uniform(0, 255, (k, 3)) * rng.choice([0, 0.0003, 0.01, 0.2, 1.0], (k, 1))
                frame = xyz_many(rgb)
                y, colour = lamps.seen(frame)
                shown = np.array([lamps.sent(DeskColour(row)) for row in frame], dtype=float)
                top = shown.max(axis=1)
                want = [(t / 255) ** translate.LAMP_GAMMA * light_output(s * 255 / t) if t > 0 else 0.0
                        for s, t in zip(shown, top)]
                np.testing.assert_allclose(y, want, rtol=0, atol=1e-12)
                np.testing.assert_array_equal(colour, translate.seen_colour(shown))

    def test_a_strip_gives_many_as_it_gives_one(self):
        bar = translate.for_light(WledStrip, colour_profiles()["bar"] if "bar" in colour_profiles()
                                  else next(iter(colour_profiles().values())))
        rows = np.random.default_rng(5).uniform(0, 255, (20, 3))
        np.testing.assert_allclose(bar.gives_many(rows), [bar.gives(r) for r in rows], rtol=0, atol=1e-15)


if __name__ == "__main__":
    unittest.main()
