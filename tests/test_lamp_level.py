"""The lamps as bright as the room (Peter, 19 Oct: "my lamps go down to a very low brightness, maybe even off at
times ... They are currently either pretty dim, or seemingly off").

Every lamp puts each colour value through a gamma 2.6 table, then scales it by its own brightness setting
(Lamp OS core/frame_buffer.cpp and Adafruit_NeoPixel setPixelColor). Below is that maths, to check what the
LEDs give for what the desk sends.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import unittest

from lightdesk.colour import DeskColour, xyz_many
from lightdesk.drivers import WispDriver, stepped
from lightdesk.translate import LAMP_DARK, LAMP_FLOOR, LAMP_GAMMA_TABLE, LampTranslator


def lamp_level(rgb, gain: float = 1.0) -> tuple:
    """What the lamps are sent for a colour (bar RGB, as light) through their translator, at this trim."""
    return LampTranslator(gain).drive(DeskColour.from_rgb(rgb))


def leds(value: float, setting: int = 230) -> int:
    """What a lamp's LED is driven at (0-255) for a value from the wisp, with the lamp's brightness at
    `setting` of 255 (its hardware cap times its own brightness)."""
    v = int(round(value))
    return (LAMP_GAMMA_TABLE[v] * (setting + 1)) >> 8


def light(rgb, setting: int = 230) -> float:
    """The lamp's light for its brightest channel, as a share of what it gives at full."""
    return leds(max(rgb), setting) / leds(255, setting)


class LampLevel(unittest.TestCase):
    def test_table_is_the_lamps(self):
        """Adafruit NeoPixel's gamma8: 0 up to 23, then 1, and 255 at the top (gamma 2.6)."""
        g = LAMP_GAMMA_TABLE
        self.assertEqual(len(g), 256)
        self.assertEqual((g[23], g[24], g[36], g[44], g[128], g[255]), (0, 1, 2, 3, 42, 255))
        self.assertEqual(list(g), sorted(g))

    def test_it_was_off(self):
        """The cause: Theatre's Bright at master 14% sent the lamps 14/255, which the lamps show as nothing."""
        self.assertEqual(leds(14), 0)
        self.assertEqual(leds(0.4 * 0.14 * 255), 0)

    def test_lamps_give_the_light_the_room_asks_for(self):
        """X% from the desk gives X% of the lamps' light (as the bar does), within what 8 bits allow."""
        for pct in (5, 10, 20, 40, 70, 100):
            sent = lamp_level((pct * 2.55, 0, 0))
            got = light(sent)
            self.assertAlmostEqual(got, pct / 100, delta=max(0.012, 0.06 * pct / 100), msg=pct)

    def test_never_off_while_the_room_is_lit(self):
        """However low the room goes, a lit lamp keeps its LEDs on, even with its own brightness at 40%."""
        for top in (LAMP_DARK, 0.2, 0.5, 1, 2, 5, 14, 20):
            sent = lamp_level((top, top * 0.3, 0))
            self.assertGreaterEqual(max(sent), LAMP_FLOOR, top)
            self.assertGreater(leds(max(sent), setting=int(230 * 0.4)), 0, top)

    def test_off_is_off(self):
        self.assertEqual(lamp_level((0, 0, 0)), (0, 0, 0))
        self.assertEqual(lamp_level((LAMP_DARK * 0.9, 0, 0)), (0, 0, 0))

    def test_full_is_full_and_hue_kept(self):
        """At full the lamps get what they always got; lower down a colour keeps its proportions."""
        self.assertEqual(tuple(round(c) for c in lamp_level((255, 120, 0))), (255, 120, 0))
        for rgb in ((200, 60, 120), (30, 10, 20), (3, 1, 2)):
            out = lamp_level(rgb)
            self.assertAlmostEqual(out[1] / out[0], rgb[1] / rgb[0], places=6)
            self.assertAlmostEqual(out[2] / out[0], rgb[2] / rgb[0], places=6)

    def test_smooth_no_steps(self):
        """Up the whole range in fine steps: never down, and never more than a few values at a time (the
        steepest part is just above the floor), so the lamps' own fades carry it."""
        prev = None
        for i in range(10, 25501):
            top = i / 100
            sent = round(max(lamp_level((top, top / 2, 0))))
            if prev is not None:
                self.assertGreaterEqual(sent, prev, top)
                self.assertLessEqual(sent - prev, 1, top)
            prev = sent

    def test_trim(self):
        """lights.json "level": 0.5 gives half the light, 2 twice (up to full)."""
        half = light(lamp_level((102, 0, 0), gain=0.5))
        self.assertAlmostEqual(half, 0.2, delta=0.02)
        self.assertAlmostEqual(light(lamp_level((51, 0, 0), gain=2)), 0.4, delta=0.03)
        self.assertEqual(round(max(lamp_level((200, 0, 0), gain=2))), 255)

    def test_driver_sends_the_curve(self):
        w = WispDriver({"level": 1.0})
        sent = []
        w.ser = object()
        w._write = sent.append
        w.send_palette(xyz_many([(14, 4, 9), (0, 0, 0)]))      # (the bar's RGB, as desk colour)
        self.assertGreaterEqual(sent[0][0][0], LAMP_FLOOR)
        self.assertEqual(sent[0][1], (0, 0, 0))
        self.assertTrue(all(isinstance(c, int) for rgb in sent[0] for c in rgb))
        w.send_palette(xyz_many([(0, 0, 0)]))
        self.assertEqual(sent[1], [(0, 0, 0)])                  # all black still turns the lamps off
        dim = WispDriver({"level": 0.5})
        dim.ser = object()
        dim._write = sent.append
        dim.send_palette(xyz_many([(128, 0, 0)]))
        self.assertLess(sent[2][0][0], lamp_level((128, 0, 0))[0])

    def test_twins_of_dim_lamp_colours_show_alike(self):
        """The runs sent to the wisp: at the lamps' floor every stop gives the same LEDs."""
        for rgb in ((14, 4, 9), (5, 5, 5), (1, 0, 3)):
            col = tuple(round(c) for c in lamp_level(rgb))
            out = stepped([col, (0, 0, 0)])
            self.assertEqual(len({tuple(leds(c) for c in twin) for twin in out[:25]}), 1, (rgb, out[:2]))


if __name__ == "__main__":
    unittest.main()
