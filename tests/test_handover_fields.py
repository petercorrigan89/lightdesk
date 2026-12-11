"""A handover to firelight (Output.under) kept whole on its way out (25 Nov 2026 audit of the bulb colour fixes).

- looks.blend carries every field (under, flame, exact; raw only at its end), so a fade in the middle of the
  handover doesn't drop the bulbs' white share and jump ~50x.
- An end with no colour at all (the colour test's "others off", Output(False, 1)) holds the other end's: blending
  to it used to call from_kelvin(None).to_rgb(rounded=True), the Pi's "send failed ('<' not supported between instances of 'NoneType'
  and 'int')" for Ceiling 1-3 at 16:36 and 16:41 on 25 Nov, while the calibration capture held them off.
- The flash limit sees the white share (a flame mostly on its white LEDs isn't saturated red), and a held frame keeps
  the previous frame's share with its colour.
- Re-audit (25 Nov): a white fading into a handover (or a plain colour) starts all on its white LEDs, not on the
  colour LEDs in one frame; the exact level eases without a floor; a held frame with nothing sent yet keeps its white
  share; a flame fades out over the blend instead of going in its first frame.

Run: .venv/Scripts/python.exe -m unittest tests.test_handover_fields
"""
import unittest
from types import SimpleNamespace

from lightdesk import colourtest
from lightdesk.colour import DeskColour
from lightdesk.drivers import Output, WledE131SunBulb
from lightdesk.looks import blend
from lightdesk.output_stage import FlashGuard
from lightdesk.safety import is_saturated_red
from tests.test_colour_profile import ATHOM
from tests.test_e131 import Sock
from tests.helpers import FixedLimit

FIRE = Output(True, 60, rgb=(255, 40, 0), exact=60.4, flame=True, under=(3500, 0.8))


class Blend(unittest.TestCase):
    def test_a_fade_mid_handover_keeps_the_white_share(self):
        later = Output(True, 40, rgb=(255, 30, 0), exact=40.2, flame=True, under=(3400, 0.6))
        mid = blend(FIRE, later, 0.5)
        self.assertTrue(mid.flame)
        self.assertAlmostEqual(mid.exact, (FIRE.exact + later.exact) / 2)          # each half way between
        self.assertAlmostEqual(mid.under[0], (FIRE.under[0] + later.under[0]) / 2)
        self.assertAlmostEqual(mid.under[1], (FIRE.under[1] + later.under[1]) / 2)

    def test_fading_out_of_the_handover_eases_the_share(self):
        """To a plain colour (no white share): the share fades from 0.8 to 0, it doesn't vanish at the start."""
        plain = Output(True, 60, rgb=(255, 40, 0), flame=True)
        self.assertAlmostEqual(blend(FIRE, plain, 0.5).under[1], 0.4)
        self.assertAlmostEqual(blend(plain, FIRE, 0.5).under[1], 0.4)
        self.assertIsNone(blend(plain, plain, 0.5).under)
        self.assertAlmostEqual(blend(FIRE, Output(True, 60, rgb=(255, 40, 0)), 0.5).flame, 0.5)   # eased (FlameEases)

    def test_raw_only_at_its_end(self):
        hold = Output(True, 100, rgb=(10, 20, 30), exact=100.0, raw=(10, 20, 30, 0, 0))
        self.assertIsNone(blend(FIRE, hold, 0.5).raw)
        self.assertEqual(blend(FIRE, hold, 1.0).raw, hold.raw)

    def test_fading_to_the_colour_tests_off_doesnt_crash(self):
        """The Pi's 25 Nov send failures: the ceilings mid-handover, faded to the calibration's "others off"."""
        for t in (0.0, 0.3, 0.7, 0.99):
            down = blend(FIRE, colourtest.OFF, t)
            self.assertEqual(down.rgb[:2], (255, 40))         # its colour held while it dims
            up = blend(colourtest.OFF, FIRE, t)
            self.assertEqual(up.rgb[:2], (255, 40))
        self.assertFalse(blend(FIRE, colourtest.OFF, 1.0).on)
        self.assertFalse(blend(colourtest.OFF, colourtest.OFF, 0.5).on)


class WhiteIntoColour(unittest.TestCase):
    """A fade from a white into a colour starts as the white (fade_white share 1), on every light, whatever its
    kelvin; it never marks the white as a handover's white-LED share (under)."""

    def bulb(self):
        return WledE131SunBulb({"name": "B", "driver": "wled", "ip": "192.0.2.31", "protocol": "e131",
                                "dmx_mode": 5, "colour": ATHOM}, sock=Sock())

    def test_the_first_frame_is_the_white(self):
        bulb = self.bulb()
        tos = (Output(True, 60, rgb=(255, 120, 30), under=(2950, 0.9)), Output(True, 60, rgb=(255, 120, 30)), FIRE)
        for white, to in ((w, t) for w in (Output(True, 60, kelvin=3000), Output(True, 60, kelvin=2400)) for t in tos):
            first = blend(white, to, 0.0)                               # (2400 K: warmer than the warm LEDs)
            self.assertEqual(first.fade_white, (white.kelvin, 1.0), to)
            self.assertEqual(first.under, to.under and (to.under[0], 0.0), to)
            for x, y in zip(bulb.mix(first), bulb.mix(white)):
                self.assertAlmostEqual(x, y, delta=0.5, msg=(white, to))

    def test_it_eases_onto_the_colour(self):
        to = Output(True, 60, rgb=(255, 120, 30), under=(2950, 0.9))
        steps = [blend(Output(True, 60, kelvin=3000), to, t / 10) for t in range(11)]
        fading = [o.fade_white[1] if o.fade_white else 0.0 for o in steps]   # (t = 1: the colour itself)
        self.assertEqual(fading, sorted(fading, reverse=True))
        self.assertEqual((fading[0], fading[-1]), (1.0, 0.0))
        handing = [o.under[1] for o in steps]                       # the colour's own handover comes in with it
        self.assertEqual(handing, sorted(handing))
        self.assertAlmostEqual(handing[-1], 0.9)
        back = blend(to, Output(True, 60, kelvin=3000), 0.9)          # and back: towards all white
        self.assertGreater(back.fade_white[1], 0.95)
        self.assertLess(back.under[1], 0.1)

    def test_a_white_warmer_than_the_white_leds_fades_into_a_colour_without_a_jump(self):
        """2400 K is warmer than the Athom white LEDs (2810 K): shown as the warm LEDs with red and blue mixed in
        (ColourProfile.warm_white), and a fade from it starts there and eases on in small steps."""
        bulb = self.bulb()
        white = Output(True, 60, kelvin=2400)
        for to in (Output(True, 60, rgb=(255, 120, 30)), FIRE):
            seen = [bulb.leds(blend(white, to, t / 100)) for t in range(101)]
            self.assertTrue(all(abs(x - y) < 1e-6 for x, y in zip(seen[0], bulb.leds(white))), to)
            self.assertEqual(seen[0][4], 0.0)                        # (no cool white)
            for a, b in zip(seen, seen[1:]):
                self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 6, to)


class HandoverOnTheWhiteLeds(unittest.TestCase):
    """A handover's white-LED share (under) is always on the white LEDs, at their warmest if the sun's white is
    warmer: the room doesn't drop into the far dimmer colour look as the sun's white goes under 2810 K."""

    def test_under_the_warm_leds_it_stays_on_them(self):
        """At the warm LEDs or warmer the white handed over from is warm: never any cool LEDs. With the dusk balance
        at warm white (1, the mix before 27 Nov) it is half the drive on the warm LEDs; at its default (0) the white
        LEDs give at most half the bulb's light."""
        from lightdesk.translate import BulbLeds, BulbTranslator
        bulb = WhiteIntoColour.bulb(self)
        lo = bulb.colour.warm
        old = BulbTranslator(bulb.colour, dusk_warm_white=1.0)
        for k in (lo, lo - 60, 2400, 2000):
            out = Output(True, 60, rgb=(255, 40, 0), flame=True, under=(k, 0.5))
            r, g, b, warm, cool = old.leds(old.desk(out.rgb), 0.6, out.under)
            r0, g0, b0, *_ = bulb.leds(Output(True, 60, rgb=(255, 40, 0), flame=True))
            self.assertAlmostEqual(warm + cool, 255 * 0.5, delta=0.01, msg=k)
            self.assertEqual(cool, 0.0, k)
            for x, y in ((r, r0), (g, g0), (b, b0)):
                self.assertAlmostEqual(x, y * 0.5, delta=0.01, msg=k)
            mix = bulb.leds(out)
            self.assertEqual(mix.cool, 0.0, k)
            if bulb.translator.light(mix) is not None:
                white = bulb.translator.light(BulbLeds(warm=mix.warm, cool=mix.cool))
                self.assertLessEqual(white, 0.5 * bulb.translator.light(mix) + 1e-6, k)

    def test_no_floor(self):
        a, b = Output(True, 1, exact=0.3), Output(True, 1, exact=0.5)
        seen = [blend(a, b, t / 20).exact for t in range(20)]
        self.assertAlmostEqual(seen[0], 0.3)
        self.assertTrue(all(0.3 <= x <= 0.5 for x in seen), seen)
        self.assertEqual(seen, sorted(seen))

    def test_to_and_from_off_never_rises(self):
        lit = Output(True, 1, rgb=(255, 0, 0), exact=0.3)
        for t in range(20):
            self.assertLessEqual(blend(lit, Output(False, 1), t / 20).exact, 0.3)
            self.assertLessEqual(blend(Output(False, 1), lit, t / 20).exact, 0.3)


class FlameEases(unittest.TestCase):
    def test_a_flame_fades_out_over_the_blend(self):
        soft = Output(True, 60, rgb=(255, 150, 60))
        flames = [blend(FIRE, soft, t / 10).flame for t in range(10)]
        self.assertAlmostEqual(flames[0], 1.0)
        self.assertEqual(flames, sorted(flames, reverse=True))
        self.assertGreater(flames[1], 0.9)
        bulb = WhiteIntoColour.bulb(self)                             # its first frame shows as the flame did
        for x, y in zip(bulb.mix(blend(FIRE, soft, 0.0)), bulb.mix(FIRE)):
            self.assertAlmostEqual(x, y, delta=0.5)


class Gate(unittest.TestCase):
    """The flash guard (output_stage.FlashGuard) judges a handover output by the light it shows."""

    def guard(self, limit):
        return FlashGuard(FixedLimit(limit))   # the test sets the decision; the rest is the real limit

    def test_the_gate_sees_the_white_share(self):
        seen = []
        g = self.guard(lambda lid, now, colour, level, lit=None: (seen.append(colour), (colour, level))[1])
        light = SimpleNamespace(id="c", last_sent=None, driver=None)
        self.assertIs(g.apply(light, 0.0, FIRE, None, False)[0], FIRE)   # passed: sent as it is
        self.assertFalse(is_saturated_red(seen[0]))                  # mostly white, not a red flash
        g.apply(light, 0.0, Output(True, 60, rgb=(255, 40, 0), flame=True), None, False)
        self.assertTrue(is_saturated_red(seen[1]))

    def test_a_held_colour_keeps_its_own_white_share(self):
        g = self.guard(lambda lid, now, colour, level, lit=None: ((1.0, 2.0, 3.0), level))   # the limit holds the colour back
        prev = Output(True, 60, rgb=(200, 120, 60), under=(3000, 0.3))
        held = g.apply(SimpleNamespace(id="c", last_sent=prev, driver=None), 0.0, FIRE, None, False)[0]
        self.assertEqual((held.rgb, held.under, held.flame), (prev.rgb, prev.under, prev.flame))

    def test_a_held_colour_with_nothing_sent_is_the_colour_the_gate_saw(self):
        """Nothing sent yet, the light shows the limit's colour (a handover mid-way keeps its light)."""
        seen = DeskColour.from_rgb((255.0, 90.0, 10.0)).xyz          # an earlier, oranger fire
        g = self.guard(lambda lid, now, colour, level, lit=None: (seen, level))
        cold = g.apply(SimpleNamespace(id="c", last_sent=None, driver=None), 0.0, FIRE, None, False)[0]
        self.assertIsNone(cold.kelvin)
        self.assertEqual(tuple(round(c) for c in cold.rgb), (255, 90, 10))

    def test_the_gate_sees_a_bulb_by_its_own_light(self):
        """On the Athom profile at the dusk default (a share of light), a flame with 80% of its light on the white
        LEDs is seen as mostly white; with 1% it's the flame, saturated red."""
        bulb = WledE131SunBulb({"name": "B", "driver": "wled", "ip": "192.0.2.31", "protocol": "e131",
                                "dmx_mode": 5, "colour": ATHOM}, sock=Sock())
        seen = []
        g = self.guard(lambda lid, now, colour, level, lit=None: (seen.append(colour), (colour, level))[1])
        light = SimpleNamespace(id="b", last_sent=None, driver=bulb)
        for s in (0.8, 0.01):
            g.apply(light, 0.0, Output(True, 60, rgb=(255, 40, 0), flame=True, under=(3000, s)), None, False)
        self.assertFalse(is_saturated_red(seen[0]))
        self.assertTrue(is_saturated_red(seen[1]))


if __name__ == "__main__":
    unittest.main()
