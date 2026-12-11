"""Colour profiles (lightdesk/colourprofile.py, lightdesk/colour_profiles.json): each kind of light's LEDs shown the
desk's colours so they match the bar. No profile sends exactly what the desk sent before; the Athom bulbs' matrix
(fitted from the 2 Dec calibration photos) takes the bar's embers 255,36,0 to about 255,17,0 (Peter's by-eye match was
255,8,0: the eye check corrects that anchor), and their white LEDs (measured 2810 K and 4910 K) share a white in
mired, so 3200 K is CCT 73 (his by-eye match); the bar's whites (one per kelvin) live in its profile; bad settings are refused with the reason."""
import json
import shutil
import types
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import numpy as np

from lightdesk import colourprofile, desk as desk_mod, drivers, fire, housefiles, profiles, translate
from lightdesk.colourprofile import NONE, WHITE_RANGE, ColourProfile
from lightdesk.colour import rgb_many
from lightdesk.drivers import Output, WledE131SunBulb, WledStrip
from lightdesk.translate import desk_rows
from tests.helpers import close_sockets, desk_files, real_desk, wait_saved
from tests.test_e131 import Sock
from tools.virtual_room import worker

ROOT = Path(__file__).resolve().parent.parent
# Each LED alone at 255 (camera XYZ, 25 Nov photos), red's and blue's brightness rescaled by the 2 Dec hit round
# (calibration-20261202-2208): red x1.589 (616, 237 before), blue x1.2465 (1726, 724, 9515 before), colour unchanged
LEDS = {"red": [978.8, 376.6, 0], "green": [1583, 3631, 1733], "blue": [2151.5, 902.5, 11860.5],
        "warm": [56371, 52019, 14289], "cool": [60333, 65054, 46907]}
ATHOM = {"matrix": [[1.0, -0.013, -0.007], [0.022, 0.317, 0.055], [-0.008, -0.027, 0.302]],
         "white_leds": [2810, 4910], "leds": LEDS}
BULB = {"name": "B", "driver": "wled", "ip": "192.0.2.30", "protocol": "e131"}
SUN = {**BULB, "dmx_mode": 5}
EMBERS = Output(True, 100, rgb=(255, 36, 0), flame=True)


def raw_cfg() -> dict:
    """The lights.json the tests run on (the example: tests/__init__.py), as it is on disk."""
    return json.loads(housefiles.path("lights.json").read_text(encoding="utf-8"))


def repo_lights() -> dict:
    """The repo's lights as the desk builds them (the registry, profiles.load): id -> its lights.json entry with its
    colour profile under "colour", as the drivers take it."""
    return {p.id: dict(p.cfg) for p in profiles.load(housefiles.path("lights.json"))}


class Presets(unittest.TestCase):
    def test_repo_profiles(self):
        lights = repo_lights()
        self.assertEqual(lights["bar"]["colour"].name, "ws2812-bar")
        self.assertEqual(lights["bar"]["colour"].whites[0], (1900.0, 255.0, 95.7, 0.0))
        self.assertIsNone(lights["bar"]["colour"].matrix)
        for lid in ("ceiling1", "ceiling2", "ceiling3", "sconceL", "sconceR"):
            self.assertEqual(lights[lid]["colour"].name, "athom-rgbcct", lid)
            self.assertEqual(lights[lid]["colour"].white_leds, (2810.0, 4910.0), lid)
        for lc in lights.values():
            if lc.get("colour_profile") is None:
                self.assertIs(lc["colour"], NONE)

    def test_refused_with_the_reason(self):
        bad = ({"gain": 1}, {"matrix": [[1, 0], [0, 1]]}, {"matrix": [[100, 0, 0], [0, 1, 0], [0, 0, 1]]},
               {"matrix": [[1, 0, 0], [0, True, 0], [0, 0, 1]]}, {"white_point": {"green": 0.9, "blue": 0.2}},
               {"whites": [[1900, 255, 96, 0]]}, {"whites": [[2000, 255, 105, 0], [3000, 255, 199, 10]]},
               {"whites": [[1900, 255, 96, 5], [3000, 255, 199, 10]]}, {"whites": [[1900, 0, 96, 0], [3000, 255, 199, 10]]},
               {"whites": [[1900, 255, 96, 0], [3000, 255, 199]]}, {"whites": [[1900, 255, 96, 0], [1900, 255, 199, 10]]},
               {"whites": [[1900, 255, 96, 0], [99000, 255, 199, 10]]}, {"whites": [[1900, 255, 96, 0], [3000, -1, 199, 10]]},
               {"white_leds": [6500, 2700]}, {"white_leds": [2700]},
               {"white_leds": [500, 6500]}, {"matrix": [[1, 0, 0], [1, 0, 0], [0, 0, 1]]}, [1, 2])
        for preset in bad:
            with self.assertRaises(ValueError, msg=preset):
                ColourProfile.parse("p", preset)
        lc = {"name": "L", "driver": "wled", "colour_profile": "p"}
        for light, presets in ((lc, {}), ({**lc, "colour_profile": "q"}, {"p": {}}),
                               ({**lc, "driver": "wisp"}, {"p": {}}),
                               ({"name": "L", "driver": "wled", "white_point": {}}, {}), (lc, [])):
            with self.assertRaises(ValueError, msg=(light, presets)):
                profiles.build(light, profiles.colour_profiles(presets))
        self.assertEqual(ColourProfile.parse("p", {"_note": "x"}), ColourProfile("p"))

    def test_desk_loads_the_repo_lights(self):
        with tempfile.TemporaryDirectory() as folder:
            desk = real_desk(self.addCleanup, folder)
            self.assertEqual(desk.lights["sconceR"].driver.colour.name, "athom-rgbcct")
            self.assertEqual(desk.lights["ceiling2"].driver.colour.name, "athom-rgbcct")
            self.assertEqual(desk.lights["bar"].driver.colour.name, "ws2812-bar")
            self.assertIsNotNone(desk.lights["bar"].driver.colour.whites)


class NoProfileIsAsBefore(unittest.TestCase):
    """Without a profile: whites linear in kelvin across WHITE_RANGE, the seam at its warm end, colours as sent."""

    def test_share_and_kelvin(self):
        lo, hi = WHITE_RANGE
        for k in (lo - 500, lo, 3200, 4750, hi, hi + 500):
            self.assertAlmostEqual(NONE.share(k), (min(hi, max(lo, k)) - lo) / (hi - lo))
        self.assertEqual(NONE.warm, lo)
        for c in (0, 15, 128, 255):
            self.assertAlmostEqual(NONE.kelvin(c / 255), lo + c / 255 * (hi - lo))

    def test_bulb_numbers(self):
        drv = WledE131SunBulb(dict(SUN), sock=Sock())
        self.assertEqual(drv.frame(EMBERS)[1][:3], (255, 36, 0))
        np.testing.assert_allclose(NONE.colour((255, 36, 0)), (255, 36, 0))


class Athom(unittest.TestCase):
    def bulb(self, cfg):
        return WledE131SunBulb({**cfg, "colour": ATHOM}, sock=Sock())

    def test_embers(self):
        self.assertEqual(self.bulb(SUN).frame(EMBERS)[1], (255, 17, 0, 0, 0))

    def test_the_repo_profile_is_this_one(self):
        """The tests here use the shipped Athom profile, so the ember check is the real one."""
        self.assertEqual(repo_lights()["sconceR"]["colour"], ColourProfile.parse(
            "athom-rgbcct", {**ATHOM, "channels": ["red", "green", "blue", "warm", "cool"]}))

    def test_3200k(self):
        dim, leds = self.bulb(SUN).frame(Output(True, 100, kelvin=3200))
        self.assertEqual(leds[:3], (0, 0, 0))
        warm, cool = leds[3:]
        self.assertEqual(warm, 255)
        self.assertAlmostEqual(cool / 255, 0.285 / (1 - 0.285), delta=0.01)   # lifted so the warm one is 255

    def test_whites_glide_through_the_seam(self):
        """Across the warm LEDs' own kelvin (2810 K with this profile) the mode-5 bulb's light doesn't step: under 1%
        brightness and 0.004 u'v' a 5 K step (the LED values themselves can move faster: red is weak, so near 2810 K it
        climbs about 10 a kelvin for a small part of the light)."""
        drv = self.bulb(SUN)
        seen = [WhitesBelowTheWarmLeds.xyz(drv.mix(Output(True, 100, kelvin=k))) for k in np.arange(2600, 3005, 5)]
        for a, b in zip(seen, seen[1:]):
            self.assertLess(abs(b[1] - a[1]) / a[1], 0.01)
            self.assertLess(float(np.hypot(*(colourprofile.uv(b) - colourprofile.uv(a)))), 0.004)

    def test_reading_back_is_the_inverse(self):
        p = ColourProfile.parse("athom", ATHOM)
        for k in (2810, 3200, 4000, 4910):                  # (its white LEDs' own range: past the ends it holds there)
            self.assertAlmostEqual(p.kelvin(p.share(k)), k, delta=1e-6)
        self.assertEqual((p.kelvin(p.share(2700)), p.kelvin(p.share(6500))), (2810.0, 4910.0))

    def test_red_gains_a_little_green_green_and_blue_come_down(self):
        """Their red LED is deeper than the bar's (a little green goes in with it); their green and blue LEDs are
        stronger for their share (they come down: green to about a third, blue to 0.3 with a
        little green)."""
        p = ColourProfile.parse("athom", ATHOM)
        np.testing.assert_allclose(p.colour((0, 0, 255)), (0, 0.055 * 255, 0.302 * 255))
        np.testing.assert_allclose(p.colour((0, 255, 0)), (0, 0.317 * 255, 0))
        np.testing.assert_allclose(p.colour((255, 0, 0)), (255, 0.022 * 255, 0))

    def test_the_fit_never_sends_below_zero(self):
        """The 2 Dec fit has small negative numbers (a pure colour the bar shows is past what the bulbs' LEDs can
        show): what would go below 0 is sent as 0, never wrapped or refused, and the rest is untouched."""
        p = ColourProfile.parse("athom", ATHOM)
        sent = p.colour([(255, 36, 0), (0, 200, 255), (0, 0, 255), (0, 255, 0)])
        self.assertTrue((sent >= 0).all())
        np.testing.assert_allclose(sent[0], (255 - 0.013 * 36, 0.022 * 255 + 0.317 * 36, 0))
        np.testing.assert_allclose(sent[1], (0, 0.317 * 200 + 0.055 * 255, 0.302 * 255 - 0.027 * 200))

    def test_shown_undoes_it(self):
        """The virtual room shows a bulb's colour LEDs as they look: what it was sent, the profile undone."""
        p = ColourProfile.parse("athom", ATHOM)
        for rgb in ((255, 120, 40), (200, 180, 160), (120, 200, 230)):      # (ones the bulbs can show: none sent below 0)
            np.testing.assert_allclose(p.shown(p.colour(rgb)), rgb, atol=1e-9)
        np.testing.assert_allclose(NONE.shown((255, 8, 0)), (255, 8, 0))


class Bar(unittest.TestCase):
    def test_strip_and_colour_test_wire_agree(self):
        drv = WledStrip(repo_lights()["bar"], Sock())
        frame = desk_rows(Output(True, 80, kelvin=3200), drv.pixels)
        drv.send_pixels(frame)
        np.testing.assert_array_equal(np.asarray(drv.last_frame)[0], drv.corrected(frame)[0])
        self.assertLess(drv.last_frame[0][2], rgb_many(frame)[0][2] * 0.5)     # its whites are applied

    def test_whites_add_green_where_true_kelvin_wants_it(self):
        """True 3461 K wants a quarter more green on the bar (calibration 20261125): it's added in whites only,
        never past the colour's own brightest level, and a colour with no white in it is left alone."""
        p = ColourProfile.parse("bar", {"whites": [[1900, 255, 96, 0], [3500, 255, 240, 27], [6600, 165, 255, 93]],
                                        "white_near": [0.02, 0.15], "white_fire": [1900, 2600]})
        warm_white, ember, full = translate.for_light(WledStrip, p).whites(
            [fire.fire_rgb(3500), (255, 36, 0), (255, 255, 255)])
        self.assertGreater(warm_white[1], fire.fire_rgb(3500)[1] * 1.2)
        self.assertLess(warm_white[2], fire.fire_rgb(3500)[2] * 0.25)
        np.testing.assert_allclose(ember, (255, 36, 0))
        self.assertEqual(full.max(), 255)



class TheHandover(unittest.TestCase):
    """A colour handing over to firelight (Output.under) fades out the white the bulb showed before dusk: its white
    LEDs split as that white's were (translate.BulbTranslator.handover)."""

    def test_the_white_handed_over_from_is_the_white_before_dusk(self):
        warm, cool = Athom().bulb(SUN).mix(Output(True, 70, rgb=(255, 150, 60), under=(3500, 0.4)))[3:]
        self.assertGreater(warm + cool, 0)
        self.assertAlmostEqual(cool / (warm + cool), ColourProfile.parse("athom", ATHOM).share(3500), places=9)


class WhitesBelowTheWarmLeds(unittest.TestCase):
    """A white warmer than the warm white LEDs (under 2810 K on the Athom bulbs) is the warm LEDs with red and blue
    mixed in (ColourProfile.warm_white), as bright as the white LEDs' brightness line carried on: no step or bend in
    brightness at 2810 K (the old orange colour look fell to a third of the light just under it, 17.9k against 52k at
    2700 K). Brightness is worked out from each LED's measured light (LEDS)."""

    def bulb(self):
        return WledE131SunBulb({**SUN, "colour": ATHOM}, sock=Sock())

    @staticmethod
    def xyz(mix):
        return np.asarray(mix[:5], float) @ np.array([LEDS[n] for n in colourprofile.LED_NAMES], float) / 255

    @staticmethod
    def line(k):
        """The white LEDs' brightness (Y), straight in mired from the warm LED's to the cool's, carried on."""
        yw, yc, mw, mc = LEDS["warm"][1], LEDS["cool"][1], 1e6 / 2810, 1e6 / 4910
        return yw + (yc - yw) * (mw - 1e6 / k) / (mw - mc)

    def off(self, mix, k):
        return float(np.hypot(*(colourprofile.uv(self.xyz(mix)) - colourprofile.black_body_uv(k))))

    def test_a_sweep_has_no_jump(self):
        """2000 K to 3200 K in 10 K steps: the light moves under 2% in brightness and 0.004 u'v' a step."""
        sun = self.bulb()
        seen = [self.xyz(sun.mix(Output(True, 100, kelvin=k))) for k in range(2000, 3210, 10)]
        for k, a, b in zip(range(2000, 3210, 10), seen, seen[1:]):
            self.assertLess(abs(b[1] - a[1]) / a[1], 0.02, k)
            self.assertLess(float(np.hypot(*(colourprofile.uv(b) - colourprofile.uv(a)))), 0.004, k)

    def test_the_warm_leds_on_the_colour_leds_are_the_measured_leds(self):
        """ColourProfile.warm_on_colour_leds (27 Nov): the colour LED values that give the warm white LED's light and
        colour, from the measured LEDs (far more light than the colour LEDs give, and a touch less blue than they can
        mix). A colour with a base keeps its light and its colour: what the colour LEDs give up, the warm LED gives
        back exactly (matched on light alone, a pastel drifted toward warm white)."""
        from lightdesk.colour import from_kelvin
        sun = self.bulb()
        warm = sun.colour.warm_on_colour_leds
        np.testing.assert_allclose(self.xyz((*warm, 0, 0)), LEDS["warm"], rtol=1e-9)
        np.testing.assert_allclose(warm, (10691, 2561, -67), atol=1)   # (16988, 2561, -84 on the 25 Nov LEDs)
        plain = colourprofile.ColourProfile.parse("plain", {"matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]})
        np.testing.assert_allclose(plain.warm_on_colour_leds, plain.colour(from_kelvin(plain.warm).to_rgb(rounded=True)))

    def test_a_sunset_sweep_never_jumps_in_brightness(self):
        """3000 K down to 2000 K in 1 K steps (about 40x a real sunset's change a frame): under 4% a step (the
        brief), and in fact well under 1%."""
        sun = self.bulb()
        ys = [self.xyz(sun.mix(Output(True, 100, kelvin=k)))[1] for k in range(3000, 1999, -1)]
        steps = np.abs(np.diff(ys)) / np.array(ys[:-1])
        self.assertLess(steps.max(), 0.01)

    def test_brightness_carries_straight_on_through_the_warm_leds(self):
        """The same straight line in mired either side of 2810 K: no step and no bend, down to the warmest the bulb
        shows truly (about 2630 K)."""
        sun = self.bulb()
        for k in (4000, 3200, 2900, 2811, 2810, 2809, 2780, 2750, 2700, 2670):
            y = self.xyz(sun.mix(Output(True, 100, kelvin=k)))[1]
            self.assertAlmostEqual(y / self.line(k), 1.0, delta=0.004, msg=k)

    def test_at_the_warm_leds_it_is_the_warm_led_alone(self):
        p = ColourProfile.parse("athom", ATHOM)
        self.assertIsNone(p.warm_white(2810))
        np.testing.assert_allclose(p.warm_white(2809.999), (0, 0, 0, 255), atol=0.5)

    def test_2700_k_and_up_is_as_true_as_the_warm_leds(self):
        """Within the warm white LED's own error from black-body (0.0071 u'v'), at full brightness."""
        sun = self.bulb()
        for k in range(2810, 2699, -10):
            self.assertLessEqual(self.off(sun.mix(Output(True, 100, kelvin=k)), k), 0.0072, k)
        self.assertLess(self.off(sun.mix(Output(True, 100, kelvin=2700)), 2700), 0.0077)  # (the old look's error)

    def test_the_colour_moves_no_faster_than_black_body_does(self):
        """The warm LED's tint is let go over WARM_BAND_MIRED: a white's colour moves at most a little faster than
        black-body's own (0.00036 u'v' a mired here), never a visible jump."""
        p = ColourProfile.parse("athom", ATHOM)
        mixes = [p.warm_white(1e6 / (1e6 / 2810 + m)) for m in np.arange(0.25, 40, 0.25)]
        seen = [colourprofile.uv(self.xyz((*x, 0))) for x in mixes]
        moves = [float(np.hypot(*(b - a))) / 0.25 for a, b in zip(seen, seen[1:])]
        self.assertLess(max(moves), 0.0006)

    def test_no_cool_white_and_none_of_the_green(self):
        sun = self.bulb()
        for k in (2780, 2700, 2500, 2000):
            r, g, b, warm, cool = sun.mix(Output(True, 100, kelvin=k))
            self.assertEqual(cool, 0, k)
            self.assertLess(g, 0.5, k)
            self.assertGreater(warm, 240, k)

    # Warmer than the bulb shows both bright and true (about 2630 K), the light's level decides (Peter, 25 Nov: "both,
    # with the look deciding"): 50% and up it holds there at full brightness, 20% and down it goes on to true colour.

    def test_bright_it_holds_at_the_warmest_true_mix(self):
        """At 50% and up, 2000-2600 K are all the hold's last mix: full brightness (the line at about 2630 K)."""
        sun = self.bulb()
        hold = 1e6 / colourprofile._warm_whites(sun.colour)[0][-1][0]
        self.assertAlmostEqual(hold, 2632, delta=15)   # (2660 on the 25 Nov LEDs; the 2 Dec hit round's red)
        for level in (100, 60, 50):
            for k in (2600, 2300, 2000):
                y = self.xyz(sun.mix(Output(True, level, kelvin=k)))[1] / (level / 100)
                self.assertAlmostEqual(y / self.line(hold), 1.0, delta=0.004, msg=(level, k))

    def test_dim_it_goes_on_to_true_colour(self):
        """At 20% and down, within the warm LED's own error of black-body down to 2150 K, as dim as that forces:
        about 7% of the line at 2000 K (4% on the 25 Nov LEDs: the hit round's red is brighter), where the truest the
        LEDs can do is about 0.009 off."""
        sun = self.bulb()
        for level in (20, 10, 2):
            for k in range(2650, 2149, -50):
                self.assertLessEqual(self.off(sun.mix(Output(True, level, kelvin=k)), k), 0.0073, (level, k))  # (rows: 0.0072)
            out = Output(True, level, kelvin=2000)
            self.assertLess(self.off(sun.mix(out), 2000), 0.0095, level)
            share = self.xyz(sun.mix(out))[1] / (level / 100) / self.line(2000)
            self.assertTrue(0.055 < share < 0.085, (level, share))   # (measured 0.068)

    def test_the_level_glides_between_them(self):
        """A fade from 100% to 0.1% in 0.1% steps at 2000, 2300 and 2600 K: the colour moves under 0.001 u'v' a
        step and the mix's own brightness (on top of the fade's) under 2%; no step at 20% or 50%."""
        sun = self.bulb()
        for k in (2000, 2300, 2600):
            levels = [lv / 10 for lv in range(1000, 0, -1)]
            full = [self.xyz(sun.leds(Output(True, lv, kelvin=k))) for lv in levels]
            for lv, a, b in zip(levels, full, full[1:]):
                self.assertLess(abs(b[1] - a[1]) / a[1], 0.02, (k, lv))
                self.assertLess(float(np.hypot(*(colourprofile.uv(b) - colourprofile.uv(a)))), 0.001, (k, lv))

    def test_a_dim_sunset_sweep_never_jumps(self):
        """3000 K down to 2000 K in 1 K steps at 10% and 35%: under 4% in brightness a step (the sunset brief) and
        0.001 u'v'."""
        sun = self.bulb()
        for level in (10, 35):
            seen = [self.xyz(sun.mix(Output(True, level, kelvin=k))) for k in range(3000, 1999, -1)]
            for k, a, b in zip(range(3000, 1999, -1), seen, seen[1:]):
                self.assertLess(abs(b[1] - a[1]) / a[1], 0.04, (level, k))
                self.assertLess(float(np.hypot(*(colourprofile.uv(b) - colourprofile.uv(a)))), 0.001, (level, k))

    def test_deep_share(self):
        self.assertEqual(colourprofile.deep_share(1.0), 0)
        self.assertEqual(colourprofile.deep_share(colourprofile.HOLD_LEVEL), 0)
        self.assertEqual(colourprofile.deep_share(colourprofile.DEEP_LEVEL), 1)
        self.assertEqual(colourprofile.deep_share(0.0), 1)
        shares = [colourprofile.deep_share(lv / 1000) for lv in range(1001)]
        self.assertTrue(all(a >= b for a, b in zip(shares, shares[1:])))

    def test_the_tables_are_worked_out_at_load_never_in_a_tick(self):
        """Audit, 25 Nov: they take seconds on the Pi 3, and were first worked out in the output tick (every light
        froze). Now parse() works them out, so a tick never does."""
        colourprofile._WARM_CACHE.clear()
        sun = self.bulb()
        self.assertEqual(len(colourprofile._WARM_CACHE), 1)
        refuse = mock.Mock(side_effect=AssertionError("worked a table out in a tick"))
        with mock.patch.object(colourprofile, "_nearest_mix", refuse), \
                mock.patch.object(colourprofile, "_truest", refuse), mock.patch.object(drivers, "record_bulb"), \
                mock.patch.object(WledE131SunBulb, "_want_state"):
            for k in (2800, 2600, 2300, 2000):
                for level in (100, 35, 5):
                    sun.mix(Output(True, level, kelvin=k))
                    sun.apply(Output(True, level, kelvin=k))
        refuse.assert_not_called()

    def test_a_warm_led_far_off_black_body_still_works(self):
        """Audit, 25 Nov: a warm LED already further off black-body than WARM_TOLERANCE gives a one-row hold table,
        which raised IndexError."""
        far = {**ATHOM, "leds": {**LEDS, "warm": LEDS["warm"][:2] + [30000]}}
        sun = WledE131SunBulb({**SUN, "colour": far}, sock=Sock())
        self.assertEqual(len(colourprofile._warm_whites(sun.colour)[0]), 1)
        for level in (100, 10):
            for k in (2700, 2300, 2000):
                self.assertGreater(sum(sun.mix(Output(True, level, kelvin=k))), 0)

    def test_the_bulb_reports_the_white_it_shows(self):
        """Audit, 25 Nov: bright, a 2000 K white holds at about 2763 K (the hold's mix's own McCamy; 2790 on the 25 Nov
        LEDs), so that's the warmth it reports; dim, it reports about what was asked for; at or above the warm LEDs,
        exactly what was asked for."""
        sun = self.bulb()
        with mock.patch.object(drivers, "record_bulb"), mock.patch.object(WledE131SunBulb, "_want_state"):
            sun.apply(Output(True, 100, kelvin=2000))
            self.assertAlmostEqual(sun.reported()["bulbKelvin"], 2763, delta=10)
            sun.apply(Output(True, 5, kelvin=2000))
            self.assertAlmostEqual(sun.reported()["bulbKelvin"], 2000, delta=100)
            sun.apply(Output(True, 100, kelvin=4100))
            self.assertEqual(sun.reported(), {"bulbKelvin": 4100})

    def test_without_measured_leds_a_warmer_white_stays_on_the_warm_leds(self):
        sun = WledE131SunBulb({**SUN, "colour": {k: v for k, v in ATHOM.items() if k != "leds"}}, sock=Sock())
        for k in (2700, 2000):
            self.assertEqual(sun.mix(Output(True, 100, kelvin=k)), (0, 0, 0, 255, 0))

    # Round 3 audit, 25 Nov.

    def test_a_dim_sunset_has_no_bend_where_the_hold_ends(self):
        """1 K steps from 2760 to 2360 K at 5, 20, 35 and 50%: log brightness bends under 0.2% a step (it bent 0.8%
        in one step at 2660 K, where the red LED tops out: a dip in a slow sunset)."""
        p = ColourProfile.parse("athom", ATHOM)
        for level in (0.05, 0.20, 0.35, 0.50):
            ys = [self.xyz((*p.warm_white(k, level), 0))[1] for k in range(2760, 2359, -1)]
            bends = np.abs(np.diff(np.log(ys), 2))
            self.assertLess(bends.max(), 0.002, (level, 2760 - 1 - int(bends.argmax())))

    def test_the_deep_is_as_true_as_the_hold(self):
        """Its rounded brightness keeps every deep row within WARM_TOLERANCE of black-body down to 2150 K."""
        p = ColourProfile.parse("athom", ATHOM)
        deep = colourprofile._warm_whites(p)[1]
        for m, x in deep:
            if 1e6 / m >= 2150:
                self.assertLessEqual(self.off((*x, 0), 1e6 / m), colourprofile.WARM_TOLERANCE + 1e-4, 1e6 / m)

    def test_a_table_curves_through_its_rows_and_never_overshoots(self):
        t = colourprofile._Table([(0.0, (0, 0, 0, 255)), (1.0, (0, 0, 0, 255)), (2.0, (100, 0, 50, 200)),
                                  (3.0, (100, 0, 60, 200)), (5.0, (255, 0, 60, 7))])
        for m, x in t:
            np.testing.assert_allclose(t.at(m), x, atol=1e-9)
        for i in range(len(t) - 1):
            (m0, x0), (m1, x1) = t[i], t[i + 1]
            for m in np.linspace(m0, m1, 21):
                for c, a, b in zip(t.at(m), x0, x1):
                    self.assertTrue(min(a, b) - 1e-9 <= c <= max(a, b) + 1e-9, (m, c, a, b))
        self.assertEqual(colourprofile._Table([(1.0, (0, 0, 0, 255))]).at(3.0), (0, 0, 0, 255))

    def test_a_frame_never_works_out_the_shown_kelvin(self):
        """It's worked out when asked for (reported), not in every frame (it was most of a warm white's frame)."""
        sun = self.bulb()
        refuse = mock.Mock(side_effect=AssertionError("shown_kelvin in a frame"))
        with (mock.patch.object(drivers, "record_bulb"), mock.patch.object(WledE131SunBulb, "_want_state"),
              mock.patch.object(ColourProfile, "shown_kelvin", refuse)):
            for k in (4000, 2600, 2000):
                sun.apply(Output(True, 35, kelvin=k))
        refuse.assert_not_called()
        self.assertEqual(sun._white_sent, (2000, 0.35))

    def test_without_measured_leds_the_shown_kelvin_is_the_warm_leds(self):
        p = ColourProfile.parse("athom", {k: v for k, v in ATHOM.items() if k != "leds"})
        self.assertEqual(p.shown_kelvin(2000), p.warm)
        self.assertEqual(p.shown_kelvin(4000), 4000)

    def test_the_shown_kelvin_stops_at_the_cool_leds(self):
        """Past the cool LEDs the bulb is all cool white, so that is what it shows (it said the kelvin asked for)."""
        p = ColourProfile.parse("athom", ATHOM)
        for k in (4910, 5064, 6500, 9000):
            self.assertAlmostEqual(p.shown_kelvin(k), 4910, places=6)
        self.assertAlmostEqual(p.shown_kelvin(4000), 4000, places=6)

    def test_without_white_leds_the_shown_kelvin_stops_at_the_desks_whites(self):
        """A profile with no "white_leds" is on WHITE_RANGE's whites: both ends hold, as share() does."""
        p = ColourProfile.parse("plain", {})
        lo, hi = WHITE_RANGE
        self.assertEqual((p.shown_kelvin(1900), p.shown_kelvin(4000), p.shown_kelvin(9000)), (lo, 4000, hi))


class Leds(unittest.TestCase):
    """The "leds" of a colour profile: each LED's light alone at 255 (XYZ), red, green, blue, warm and cool."""

    def test_they_are_read(self):
        p = ColourProfile.parse("athom", ATHOM)
        self.assertEqual(p.leds, tuple(tuple(LEDS[n]) for n in colourprofile.LED_NAMES))
        self.assertIsNone(ColourProfile.parse("x", {"white_leds": [2810, 4910]}).leds)

    def test_a_bad_one_is_refused(self):
        for bad in ([1, 2, 3], {**LEDS, "red": [1, 2]}, {**LEDS, "red": [-1, 2, 3]}, {**LEDS, "red": [1, 0, 3]},
                    {k: v for k, v in LEDS.items() if k != "cool"}, {**LEDS, "amber": [1, 2, 3]},
                    {**LEDS, "red": ["a", 2, 3]}, {**LEDS, "blue": [2 * v for v in LEDS["green"]]}):
            with self.assertRaises(ValueError, msg=bad):
                ColourProfile.parse("x", {"white_leds": [2810, 4910], "leds": bad})

    def test_they_need_the_white_leds_kelvin(self):
        with self.assertRaises(ValueError):
            ColourProfile.parse("x", {"leds": LEDS})


class FitKeepsTheHue(unittest.TestCase):
    """A correction past 255 scales the colour down as a whole: the same hue at every level (clipping each channel
    at 255 shifted bright colours only)."""

    def hue(self, f):
        f = np.asarray(f, dtype=float)
        return f / f.max()

    def test_whites_with_green_past_red(self):
        p = ColourProfile("bar", None, ((1900.0, 255.0, 96.0, 0.0), (6600.0, 165.0, 255.0, 93.0)),
                          white_near=(0.02, 0.15), white_fire=(1900.0, 2600.0))
        strip = translate.for_light(WledStrip, p)
        white = fire.fire_rgb(6000)
        full, half = strip.whites([white, np.multiply(white, 0.5)])
        np.testing.assert_allclose(self.hue(full), self.hue(half))
        self.assertLessEqual(full.max(), 255.0)

    def test_matrix_above_one(self):
        p = ColourProfile("x", ((1.3, 0, 0), (0, 1, 0), (0, 0, 1)), None, None)
        full, half = p.colour([(254, 128, 0), (127, 64, 0)])
        np.testing.assert_allclose(self.hue(full), self.hue(half))
        self.assertAlmostEqual(full[0], 255.0)


if __name__ == "__main__":
    unittest.main()


# The Pi's lights.json on 26 Nov: its own "colour_profiles" from before the calibration (they never shipped).
STALE = {"ws2812-bar": {"white_point": {"green": 0.92, "blue": 0.6}},
         "athom-rgbcct": {"matrix": [[1, 0, 0], [-0.11, 1, 0], [0, 0, 1]], "white_leds": [2700, 6500]}}


def old_shape() -> dict:
    """The repo's lights.json in its shape before 25 Nov, as the Pi's older nightly backups have it: no colour
    profile names, the bar's white point on the bar itself."""
    cfg = raw_cfg()
    for lc in cfg["lights"]:
        lc.pop("colour_profile", None)
        if lc["id"] == "bar":
            lc["white_point"] = {"green": 0.92, "blue": 0.6}
    return cfg


class Shipped(unittest.TestCase):
    """26 Nov: the measured profiles sat in lights.json, which a deploy never overwrites, so the Pi kept its
    uncalibrated ones (Athom bulbs at 2700 K, no measured LEDs). They ship with the code now, the one source."""

    def test_the_repos_lights_json_has_none(self):
        self.assertNotIn("colour_profiles", raw_cfg())

    def test_the_measured_athom_profile_ships(self):
        preset = {k: v for k, v in profiles.presets()["athom-rgbcct"].items() if not k.startswith("_")}
        self.assertEqual(preset, {**ATHOM, "channels": ["red", "green", "blue", "warm", "cool"]})
        self.assertEqual(profiles.presets()["ws2812-bar"]["whites"][0], [1900, 255, 95.7, 0])
        self.assertNotIn("white_point", profiles.presets()["ws2812-bar"])

    def test_the_profiles_ship_with_the_code(self):
        """A deploy copies the lightdesk folder whole, and keeps a house's own data files (pi-release.sh
        DATA_FILES) out; the profiles must be code, not one of those."""
        self.assertEqual(profiles.PROFILES.parent, ROOT / "lightdesk")
        release = (ROOT / "scripts" / "pi" / "pi-release.sh").read_text(encoding="utf-8")
        data = next(line for line in release.splitlines() if line.startswith("DATA_FILES="))
        self.assertNotIn("colour_profiles", data)

    def test_a_house_with_stale_profiles_gets_the_measured_ones(self):
        cfg = raw_cfg()
        cfg["colour_profiles"] = STALE
        with self.assertLogs("lightdesk", "INFO") as said:
            cfg = profiles.migrate(cfg)
        self.assertNotIn("colour_profiles", cfg)
        self.assertIn("ignored", said.output[0])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lights.json"
            path.write_text(json.dumps({**raw_cfg(), "colour_profiles": STALE}), encoding="utf-8")
            with self.assertLogs("lightdesk", "INFO"):
                lights = {p.id: p.colour for p in profiles.load(path)}
        self.assertEqual(lights["ceiling1"].white_leds, (2810, 4910))
        self.assertIsNotNone(lights["ceiling1"].leds)
        self.assertEqual(len(lights["bar"].whites), 20)

    def test_a_misspelt_profile_is_refused(self):
        cfg = raw_cfg()
        cfg["lights"][0]["colour_profile"] = "athom-rgbct"
        with self.assertRaisesRegex(ValueError, "'athom-rgbct'"):
            profiles.build(cfg["lights"][0])

    def test_a_strips_whites_are_whole_and_only_a_strips(self):
        """Its whites' numbers are all data, together; a bulb given whites is refused, not left to ignore them."""
        rows = [[1900, 255, 96, 0], [3000, 255, 199, 10]]
        for preset in ({"whites": rows}, {"white_near": [0.02, 0.15]},
                       {"whites": rows, "white_near": [0.15, 0.02], "white_fire": [1900, 2600]},
                       {"whites": rows, "white_near": [0.02, 0.15], "white_fire": [1800, 2600]}):
            with self.assertRaisesRegex(ValueError, "white", msg=preset):
                ColourProfile.parse("p", preset)
        bulb = next(lc for lc in raw_cfg()["lights"] if lc["id"] == "ceiling1")
        with self.assertRaisesRegex(ValueError, "only a strip"):
            profiles.build({**bulb, "colour_profile": "ws2812-bar"})

    def test_a_lights_white_range_comes_from_its_entry(self):
        # Review of PR 3 (2 Dec): Profile.white was never set, so the engine's per-light white range was always the
        # default. A light's "white" is its range; without one, the desk's WHITE_RANGE; a bad one is refused.
        bulb = next(lc for lc in raw_cfg()["lights"] if lc["id"] == "ceiling1")
        self.assertEqual(profiles.build(bulb).white, WHITE_RANGE)
        self.assertEqual(profiles.build({**bulb, "white": [2700, 5000]}).white, (2700, 5000))
        for bad in ([5000, 2700], [2700], [2700.5, 5000], "2700-5000", [True, 5000], [500, 5000]):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, r"\"white\" is \[warmest, coldest\]"):
                profiles.build({**bulb, "white": bad})


class OlderShape(unittest.TestCase):
    """Audit, 25 Nov: the virtual room's worker crashed on a Pi backup in the old shape, reading lights.json its own
    way. One reader (profiles.read) brings an older file up to date, for the desk and the worker alike. Since
    26 Nov an old per-light white point is dropped, said in the log: the shipped profiles are the one source. Since
    1 Dec a WLED light that names no profile is given the one its kind can send, or refused at load, naming it (the
    Pi's live file is the master and must keep loading)."""

    def setUp(self):
        self.state = Path(tempfile.mkdtemp(prefix="old-shape-"))
        self.addCleanup(shutil.rmtree, self.state, True)
        desk_files(self.state, ("room.json", "looks.json"))
        (self.state / "lights.json").write_text(json.dumps(old_shape()), encoding="utf-8")

    def test_the_desk_loads_it(self):
        for p in (mock.patch.object(desk_mod.listener, "start"), mock.patch.object(desk_mod.listener, "stop")):
            p.start()
            self.addCleanup(p.stop)
        with self.assertLogs("lightdesk", "INFO") as said:
            desk = desk_mod.Desk(self.state / "lights.json")
        self.addCleanup(wait_saved, 10.0)
        self.addCleanup(close_sockets, desk)
        self.assertTrue(any("given 'ws2812-bar'" in line for line in said.output))
        shipped = profiles.colour_profiles()
        self.assertEqual(desk.lights["bar"].driver.colour, shipped["ws2812-bar"])
        self.assertEqual(desk.lights["ceiling1"].driver.colour, shipped["athom-rgbcct"])

    def test_the_virtual_rooms_worker_loads_it(self):
        work = self.state / "work"
        lights = worker.prepare(self.state, work)
        self.assertEqual(lights["bar"][0], "wled")
        self.assertEqual(profiles.load(work / "lights.json")["bar"].colour.name, "ws2812-bar")

    def test_an_unprofiled_light_with_no_one_fit_is_refused(self):
        """Two shipped profiles a strip could send: which the bar is can't be guessed, so load refuses, naming it."""
        bar = profiles.colour_profiles()["ws2812-bar"]
        two = {**profiles.colour_profiles(), "other-strip": replace(bar, name="other-strip")}
        with mock.patch.object(profiles, "colour_profiles", return_value=two):
            with self.assertRaisesRegex(ValueError, r"^Light bar: names no \"colour_profile\".*ws2812-bar, other-strip"):
                profiles.load(self.state / "lights.json")

    def test_the_workers_copy_has_no_profiles_to_ignore(self):
        """Audit, 26 Nov: the worker wrote load()'s shipped profiles into its copy, so every run's log said the
        copy's own "colour_profiles" were ignored and to delete them."""
        (self.state / "lights.json").write_text(json.dumps(raw_cfg()), encoding="utf-8")
        work = self.state / "work"
        worker.prepare(self.state, work)
        self.assertNotIn("colour_profiles", json.loads((work / "lights.json").read_text(encoding="utf-8")))
        with self.assertNoLogs("lightdesk", "INFO"):
            reg = profiles.load(work / "lights.json")
        self.assertEqual(reg["bar"].colour, profiles.colour_profiles()["ws2812-bar"])

    def test_the_worker_refuses_a_desk_older_than_the_loader(self):
        """Audit, 25 Nov: a git:<ref> from before the loader (and mode-5-only bulbs) is refused in one clear line,
        not an AttributeError further in: A/Bs compare new against new."""
        import lightdesk
        with (mock.patch.object(lightdesk, "profiles", types.SimpleNamespace()),
              mock.patch.object(lightdesk, "colourprofile", types.SimpleNamespace()),
              self.assertRaises(SystemExit) as caught):
            worker.prepare(self.state, self.state / "work")
        self.assertEqual(caught.exception.code, worker.TOO_OLD)
        self.assertIn("compare new against new", worker.TOO_OLD)

    def test_the_new_shape_is_unchanged(self):
        self.assertEqual(profiles.migrate(raw_cfg()), raw_cfg())

    def test_a_named_profile_has_its_own_whites(self):
        cfg = raw_cfg()
        bar = next(lc for lc in cfg["lights"] if lc["id"] == "bar")
        bar["white_point"] = {"green": 0.92, "blue": 0.6}
        with self.assertLogs("lightdesk", "INFO") as said:
            profiles.migrate(cfg)
        self.assertNotIn("white_point", bar)
        self.assertIn("'ws2812-bar' has its own", said.output[0])

    def test_an_old_white_gain_is_dropped(self):
        cfg = raw_cfg()
        bulb = next(lc for lc in cfg["lights"] if lc.get("colour_profile") == "athom-rgbcct")
        bulb["colour_white_gain"] = 1.0
        with self.assertLogs("lightdesk", "INFO") as said:
            profiles.migrate(cfg)
        self.assertNotIn("colour_white_gain", bulb)
        self.assertIn("colour_white_gain", said.output[0])
