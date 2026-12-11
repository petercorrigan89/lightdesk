"""Pastels on the Athom bulbs: true colour without the room going darker (Peter, 27 Nov: "the room must not
suddenly feel darker when a pastel palette comes on").

Each palette is shown on a bulb as the desk sends it (WledE131SunBulb.frame: the dimmer through WLED's curve and the
five LEDs) and its light worked out from the profile's measured LEDs (their XYZ at full). A pastel palette (its
colours hold half or more of a warm white, in the desk's colours: white_in) is checked against the
normal palettes (under a third of a warm white, not deep): at the same level its room light is at least theirs, and
the bulb follows the desk's own light model (colour.light_output with no model: the reference light's, the bar's, which evens a palette's colours and weighs
palettes) the same for both, so the desk's levels mean the same light whatever the palette. Each pastel keeps the
colour of the colour LEDs alone (true colour, not drifting back to warm white).

The desk itself is not run; no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_pastel_room_light
"""
import statistics
import unittest

from lightdesk.colour import from_kelvin, light_output
from lightdesk.profiles import colour_profiles
from lightdesk.drivers import Output, WledE131SunBulb, wled_pwm_light
from lightdesk.colournames import COLOURS
from lightdesk.palettes import PALETTES
from lightdesk.perception import deep_amount
from tests.test_e131 import Sock

PROFILE = colour_profiles()["athom-rgbcct"]
PASTEL = 0.5          # a pastel palette's colours hold at least half a warm white on average
NORMAL = 1 / 3        # a normal palette's colours, under a third (and it isn't a deep palette)
FOLLOWS = 0.30        # a pastel palette's light per unit of the desk's light model, within 30% of a normal one's


def bulb(**cfg) -> WledE131SunBulb:
    return WledE131SunBulb({"name": "b", "driver": "wled", "ip": "192.0.2.1", "protocol": "e131",
                            "colour": PROFILE, **cfg}, sock=Sock())


def shown(drv: WledE131SunBulb, rgb, level: float = 100) -> tuple[float, float, float]:
    """The XYZ a bulb gives for a colour at a level: its frame's LEDs through the measured LEDs, times the light
    WLED's dimmer curve lets through."""
    dim, leds = drv.frame(Output(True, level, rgb=rgb))
    k = wled_pwm_light(dim)
    return tuple(k * sum(c / 255 * led[i] for c, led in zip(leds, PROFILE.leds)) for i in range(3))


def xy(xyz) -> tuple[float, float]:
    s = sum(xyz)
    return xyz[0] / s, xyz[1] / s


def white_in(rgb) -> float:
    """How much of a full warm white (at the warm LEDs' kelvin) a colour holds, in the desk's colours: what makes a
    palette pastel here (the bulbs show it on the colour LEDs alone, translate.BulbTranslator)."""
    return min(c / t for c, t in zip(rgb, from_kelvin(PROFILE.warm).to_rgb(rounded=True)))


def palettes():
    """(name, colours, warm white held on average) for every palette."""
    for p in PALETTES:
        cs = [COLOURS[c] for c in p["colours"] if c in COLOURS]
        if cs:
            yield p["name"], cs, statistics.mean(white_in(c) for c in cs)


class PastelRoomLight(unittest.TestCase):
    def setUp(self):
        self.bulb = bulb()
        self.pastel, self.normal = [], []
        for name, cs, white in palettes():
            light = statistics.mean(shown(self.bulb, c)[1] for c in cs)
            desk = statistics.mean(light_output(c) for c in cs)
            if white >= PASTEL:
                self.pastel.append((name, light, desk))
            elif white < NORMAL and deep_amount(cs) == 0:
                self.normal.append((name, light, desk))

    def test_there_are_pastel_and_normal_palettes_to_compare(self):
        for names in ("Moonlight", "Lavender haze", "Golden hour", "Candlelit"):
            self.assertIn(names, [n for n, *_ in self.pastel])
        for names in ("Main stage", "Full spectrum", "Aurora"):
            self.assertIn(names, [n for n, *_ in self.normal])

    def test_a_pastel_palette_gives_at_least_a_normal_palettes_light(self):
        """At the same level, every pastel palette lights the room at least as much as the middle normal palette
        (they are 1.1 to 1.8 times it: pastels are lighter colours)."""
        normal = statistics.median(light for _, light, _ in self.normal)
        for name, light, _ in self.pastel:
            with self.subTest(name):
                self.assertGreaterEqual(light, normal)

    def test_the_bulb_follows_the_desks_light_model_for_pastels_as_for_normal_palettes(self):
        """The bulb's light per unit of the desk's light model is the same for a pastel palette as for a normal one,
        within 30%: so a level is the same light whatever the palette, and a pastel is neither dimmer than the desk
        thinks nor the old overdriven warm white (before 27 Nov, 9 to 15 times a normal palette's)."""
        normal = statistics.median(light / desk for _, light, desk in self.normal)
        for name, light, desk in self.pastel:
            with self.subTest(name):
                self.assertAlmostEqual(light / desk / normal, 1.0, delta=FOLLOWS)


class PastelHue(unittest.TestCase):
    def test_a_pastel_is_the_colour_leds_true_colour(self):
        """A pastel is the colour LEDs alone, the white LEDs dark (the profile's true colour, as the pixel lights show
        it), at full level and dim: nothing to drift it back to warm white."""
        sun = bulb()
        pastels = [n for n, rgb in COLOURS.items() if white_in(rgb) >= PASTEL]
        self.assertIn("Peach", pastels)
        self.assertIn("Moonlight", pastels)
        for name in pastels:
            for level in (100, 30):
                with self.subTest(name, level=level):
                    self.assertEqual(sun.frame(Output(True, level, rgb=COLOURS[name]))[1][3:], (0, 0))


if __name__ == "__main__":
    unittest.main()
