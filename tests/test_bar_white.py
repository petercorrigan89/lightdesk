"""The light bar's whites (its colour profile's "whites", lightdesk/colour_profiles.json, one per kelvin): its RGB whites made from the
desk's curve read colder than true kelvin, so whites on the bar are moved onto its own. Warmer settings keep less
blue and no more green to red all along the Follows the sun curve, with no step; firelight and the show's colours are
left alone, dimming never shifts the colour, other lights are unaffected, and the driver applies it in one place."""
import unittest
from dataclasses import replace

import numpy as np

from lightdesk import fire, housefiles, sun
from lightdesk.colour import from_kelvin, rgb_many, xyz_many
from lightdesk import profiles, translate
from lightdesk.drivers import Output, WledE131SunBulb, WledStrip
from lightdesk.translate import desk_rows
from tests.helpers import DeskCase, PLACE, pin_wall_clock

KS = np.arange(600.0, 6605.0, 5.0)       # embers to 6600 K, every 5 K


def lights() -> list[dict]:
    return [dict(p.cfg) for p in profiles.load(housefiles.path("lights.json"))]


def bar_cfg() -> dict:
    return next(lc for lc in lights() if lc["id"] == "bar")


class FakeSock:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append(data)


def bar(cfg=None) -> WledStrip:
    return WledStrip(cfg or bar_cfg(), FakeSock())


def sent(d: WledStrip) -> np.ndarray:
    return np.asarray(d.last_frame, dtype=float)


class BarWhite(unittest.TestCase):
    def setUp(self):
        self.strip = translate.for_light(WledStrip, bar_cfg()["colour"])

    def corrected(self, rgb):
        return self.strip.whites(np.asarray([rgb], dtype=float))[0]

    def test_true_kelvin_from_the_camera_model(self):
        """26 Nov camera match to the bulbs: 3461 K on the bar has green at full, red a little under and little
        blue (about 240, 255, 15)."""
        r, g, b = self.corrected(fire.fire_rgb(3461))
        self.assertAlmostEqual(g, 255.0)
        self.assertTrue(232 <= r <= 247, r)
        self.assertTrue(10 <= b <= 20, b)

    def test_warmer_than_uncorrected(self):
        for k in (3000, 4000, 5000):
            before = np.asarray(fire.fire_rgb(k))
            after = self.corrected(before)
            self.assertLess(after[2] / after[0], before[2] / before[0] * 0.5, k)   # far less blue to red

    def test_whole_curve_smooth(self):
        """No step: no channel moves more per 5 K than the uncorrected curve's biggest step allows."""
        raw = fire.fire_rgb_many(KS)
        steps = np.abs(np.diff(self.strip.whites(raw), axis=0)).max(axis=0)
        raw_steps = np.abs(np.diff(raw, axis=0)).max(axis=0)
        self.assertTrue((steps <= raw_steps.max() * 1.5).all(), (steps, raw_steps))

    def test_warmer_settings_keep_less_blue(self):
        """Audit, 25 Nov: the old one-share white point ramped in faster than the curve's blue grew, so from about
        2255 K to 2670 K blue to red fell as it cooled. Now blue to red and green to red never fall as it cools."""
        out = self.strip.whites(fire.fire_rgb_many(KS))
        self.assertTrue((np.diff(out[:, 2] / out[:, 0]) >= -1e-9).all())
        self.assertTrue((np.diff(out[:, 1] / out[:, 0]) >= -1e-9).all())

    def test_firelight_untouched_and_no_blue_while_warm(self):
        for k in (850, 1000, 1500, 1850, 1900):
            np.testing.assert_allclose(self.corrected(fire.fire_rgb(k)), fire.fire_rgb(k))
        for k in (2000, 2300, 2500):          # the bar's rows have no blue here
            self.assertEqual(self.corrected(fire.fire_rgb(k))[2], 0.0, k)

    def test_show_colours_untouched(self):
        for rgb in ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 191, 0), (255, 0, 255), (120, 0, 255),
                    (0, 200, 255), (255, 60, 160), (90, 140, 255), (40, 255, 120), (0, 0, 0),
                    (200, 200, 255), (210, 225, 255)):   # pale blues: past the coolest white, not taken for it
            np.testing.assert_allclose(self.corrected(rgb), rgb, err_msg=str(rgb))

    def test_dimming_keeps_the_colour(self):
        for k in (2400, 3500, 5500):          # (5500 K: scaled to its brightest channel, green past red)
            full = self.corrected(fire.fire_rgb(k))
            for s in (0.5, 0.1, 0.02):
                np.testing.assert_allclose(self.corrected(np.asarray(fire.fire_rgb(k)) * s), full * s, rtol=1e-9)

    def test_warmer_never_has_more_green_or_blue_on_the_wire(self):
        """Audit, 26 Nov: the white curve was rounded to whole levels before the bar's whites worked on it, so
        green dipped up to 0.28 of a level and 7 steps went the wrong way on the wire. It rounds once now, at
        the wire: over 1900-6600 K, at any level, warmer keeps no more green or blue to red. Where the whole bar is
        bright enough for its power cap (27 Nov), each frame is scaled by its own factor before that one rounding,
        so there the ratio may move by the rounding (half a step of each channel, on two frames), never more."""
        for level in (1.0, 0.6, 0.2, 0.05):
            for way in ("pixels", "flat"):
                d = bar()
                wire, capped = [], []
                for k in np.arange(1900.0, 6601.0, 10.0):
                    if way == "pixels":
                        frame = xyz_many(np.tile(np.asarray(fire.fire_rgb(k)) * level, (d.pixels, 1)))
                    else:
                        frame = desk_rows(Output(on=True, brightness=level * 100, kelvin=k), d.pixels)
                    d.send_pixels(frame)
                    wire.append(sent(d)[0])
                    capped.append(float(not np.allclose(d.shown_frame, rgb_many(frame))))
                wire, capped = np.asarray(wire), np.asarray(capped)
                for c, name in ((1, "green"), (2, "blue")):
                    steps = np.diff(wire[:, c] / wire[:, 0])
                    slack = 2 * (0.5 / wire[:, 0] + 0.5 * wire[:, c] / wire[:, 0] ** 2) * capped
                    self.assertTrue((steps >= -slack[1:]).all(), f"{name} to red, {way}, level {level}")

    def test_never_brighter_than_asked(self):
        out = self.strip.whites(fire.fire_rgb_many(KS))
        self.assertTrue((out.max(axis=1) <= 255.0 + 1e-9).all())

    def test_theatre_bias_white_warmed(self):
        before = np.asarray(from_kelvin(6500).to_rgb(rounded=True), dtype=float)
        after = self.corrected(before)
        self.assertLess(after[2], before[2] * 0.5)

    def test_driver_applies_it_in_one_place(self):
        """Both of the bar's ways in (a pixel frame, one flat colour) go through it; with no profile the
        driver sends what it's given."""
        d, plain = bar(), bar({**bar_cfg(), "colour": None})
        white = Output(on=True, brightness=30, kelvin=3000)          # (under the power cap)
        for drv in (d, plain):
            drv.send_pixels(desk_rows(white, drv.pixels))
        want = rgb_many(desk_rows(white, 1))[0]
        np.testing.assert_allclose(sent(plain)[0], np.rint(want * WledStrip.LEVEL))      # (under the power cap)
        np.testing.assert_allclose(sent(d)[0], np.rint(self.corrected(want) * WledStrip.LEVEL))
        np.testing.assert_allclose(d.shown_frame[0], want)     # the app is shown the colour as meant

    def test_other_lights_unaffected(self):
        cfgs = lights()
        self.assertEqual([lc["id"] for lc in cfgs if lc["colour"].whites is not None], ["bar"])
        b = WledE131SunBulb(next(lc for lc in cfgs if lc["id"] == "sconceL"), sock=FakeSock())
        self.assertEqual(b.mix(Output(on=True, brightness=80, kelvin=3000))[:3], (0, 0, 0))     # a bulb's white is its own white LEDs: no colour mixed in


class FlatFrameLevel(unittest.TestCase):
    """26 Nov: a flat frame scaled by the whole-percent brightness, so the bar stepped a whole percent at a time
    (and 0.4 % showed as 1 %) while the engine gave it finer. It uses the exact level; the wire rounds once."""

    def test_the_exact_level_scales_the_frame(self):
        rgb = (200.0, 100.0, 50.0)
        for exact, rounded in ((0.4, 1), (12.6, 13), (99.5, 100)):
            with self.subTest(exact=exact):
                frame = desk_rows(Output(True, rounded, rgb=rgb, exact=exact), 3)
                np.testing.assert_allclose(rgb_many(frame), np.tile(np.asarray(rgb) * exact / 100, (3, 1)))

    def test_without_an_exact_level_the_brightness_scales_it(self):
        np.testing.assert_allclose(rgb_many(desk_rows(Output(True, 40, rgb=(100, 0, 0)), 2)), [[40, 0, 0]] * 2)

    def test_steps_between_whole_percents_reach_the_wire(self):
        d, rows = bar(), []
        for level in (10.0, 10.25, 10.5, 10.75, 11.0):
            d.send_pixels(desk_rows(Output(True, round(level), rgb=(255.0, 255.0, 255.0), exact=level), d.pixels))
            rows.append(sum(sent(d)[0]))
        self.assertEqual(rows, sorted(rows))
        self.assertGreater(len(set(rows)), 2)              # more than the two whole percents


class FirelightThroughTheEngine(DeskCase):
    """Audit, 26 Nov: the engine rounded firelight to whole levels before the bar got it, then the bar rounded again
    at its wire, so on the evening's slide to embers green stepped the wrong way on the bar (6-8 levels at full).
    The engine's colour now stays unrounded to the one rounding, the bar's wire."""

    def wire(self, outs, level, early=False, capped=False):
        """The bar's first LED, as sent, for each of these Outputs at this level (early: rounded first, as before);
        capped: and whether the power cap scaled each frame (1 or 0)."""
        d, rows, caps = bar(), [], []
        for o in outs:
            rgb = tuple(round(c) for c in o.rgb) if early else o.rgb
            frame = desk_rows(replace(o, rgb=rgb, brightness=round(level), exact=level), d.pixels)
            d.send_pixels(frame)
            rows.append(sent(d)[0])
            caps.append(float(not np.allclose(d.shown_frame, rgb_many(frame))))
        return (np.asarray(rows), np.asarray(caps)) if capped else np.asarray(rows)

    def test_warmer_never_has_more_green_or_blue_on_the_wire(self):
        """Follows the sun's firelight from sunset to six hours after, every 18 s, as the engine gives it to the bar
        (Desk._sun_step: the live frame's own pieces, flicker at zero), sent at a held level: later is warmer, so on
        the wire green and blue to red never rise. Where the whole bar is bright enough for its power cap (27 Nov),
        each frame is scaled by its own factor before the one rounding, so there the ratio may move by that rounding
        (half a step of each channel, on two frames), never more."""
        pin_wall_clock(self.addCleanup, 12.0)                         # (one date: sunset and the slide don't move with the season)
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        dusk = sun.sun_times()[1]
        outs = [self.desk._sun_step("bar", float(h)) for h in np.arange(dusk, dusk + 6.0, 0.005)]
        outs = [o for o in outs if o.on and o.rgb is not None]       # (firelit: the bar in colour)
        self.assertGreater(len(outs), 1000)
        for level in (100.0, 60.0, 20.0, 5.0):
            wire, capped = self.wire(outs, level, capped=True)
            for c, name in ((1, "green"), (2, "blue")):
                rises = np.diff(wire[:, c] / wire[:, 0])
                slack = 2 * (0.5 / wire[:, 0] + 0.5 * wire[:, c] / wire[:, 0] ** 2) * capped
                self.assertTrue((rises <= slack[1:]).all(), f"{name} to red rose, level {level}")
        early = self.wire(outs, 100.0, early=True)                   # (the check sees the fault it guards against)
        self.assertGreater(np.diff(early[:, 1] / early[:, 0]).max(), 0.0)


if __name__ == "__main__":
    unittest.main()
