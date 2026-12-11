"""The light registry (profiles.py): every light worked out once from lights.json, capability flags instead of kind
branches, colour channels by name on an N-channel wire. PR 3 (docs/done/phase1-03-colour.md)."""
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

from lightdesk import __main__ as main, housefiles, profiles, translate
from lightdesk.colour import xyz_many
from lightdesk.colourprofile import LED_NAMES, NONE, WHITE_PASTEL, WHITE_RANGE, ColourProfile
from lightdesk.drivers import DDP_TYPES, WispDriver, WledE131SunBulb, WledStrip
from tests.test_e131 import Sock

RGBW = profiles.colour_profiles({"rgbw-test": {"channels": ["red", "green", "blue", "white"]}})


def rgbw_strip(pixels: int = 4) -> profiles.Profile:
    """A made-up RGBW strip (as the vine will be): its four channels come from its colour profile, as data."""
    return profiles.build({"id": "v", "name": "Vine", "driver": "wled", "ip": "192.0.2.9", "pixels": pixels,
                           "colour_profile": "rgbw-test"}, RGBW)


class TheRepoLights(unittest.TestCase):
    def setUp(self):
        self.reg = profiles.load(housefiles.path("lights.json"))

    def test_every_installed_light_and_no_planned_one(self):
        raw = json.loads((housefiles.path("lights.json")).read_text(encoding="utf-8"))["lights"]
        self.assertEqual([p.id for p in self.reg], [lc["id"] for lc in raw if not lc.get("planned")])
        self.assertEqual(self.reg.planned, tuple(lc["id"] for lc in raw if lc.get("planned")))
        for i in self.reg.planned:
            self.assertIsNone(self.reg.get(i))

    def test_kinds_drivers_channels_and_flags(self):
        bar, bulb = self.reg["bar"], self.reg["sconceR"]
        self.assertEqual((bar.kind, bar.protocol, bar.driver, bar.channels), ("strip", "ddp", WledStrip,
                                                                              ("red", "green", "blue")))
        self.assertTrue(bar.frame and bar.fine and bar.deep and bar.findable and bar.raw and not bar.fallback_white)
        self.assertEqual((bulb.kind, bulb.protocol, bulb.driver, bulb.channels), ("bulb", "e131", WledE131SunBulb,
                                                                                  LED_NAMES))
        self.assertTrue(bulb.deep and bulb.fallback_white and bulb.raw and not bulb.frame)
        self.assertEqual((bar.raw_channels, bulb.raw_channels, bulb.raw_cap), (3, 5, WledE131SunBulb.RAW_CAP))
        lamps = [p for p in self.reg if p.driver is WispDriver]
        self.assertTrue(lamps)
        for p in lamps:
            self.assertTrue(p.palette and p.slow and not p.deep and not p.raw)
            self.assertIsNone(p.raw_channels)
            self.assertIs(p.colour, NONE)

    def test_every_light_has_the_white_range_and_an_empty_override(self):
        for p in self.reg:
            self.assertEqual(p.white, WHITE_RANGE, p.id)
            self.assertEqual(dict(p.override), {}, p.id)
            self.assertEqual(p.cfg["channels"], p.channels, p.id)
            self.assertIs(p.cfg["colour"], p.colour, p.id)

    def test_describe_is_a_line_a_light(self):
        lines = profiles.describe(self.reg)
        self.assertEqual(len(lines), len(self.reg) + len(self.reg.planned))
        self.assertIn("bar (", lines[[p.id for p in self.reg].index("bar")])
        self.assertIn("channels red, green, blue, warm, cool", "\n".join(lines))


class Refused(unittest.TestCase):
    def test_what_it_cant_run_names_the_light(self):
        for lc, words in (({"name": "X", "driver": "hue"}, "unknown driver"),
                          ({"name": "X", "driver": "wled", "protocol": "artnet"}, "unknown protocol"),
                          ({"name": "X", "driver": "wled", "colour_profile": "nope"}, "'nope'"),
                          ({"name": "X", "driver": "wisp", "colour_profile": "ws2812-bar"}, "only WLED"),
                          ({"name": "X", "driver": "wled", "pixels": 9, "colour_profile": "athom-rgbcct"},
                           "can't send the channels")):
            with self.assertRaisesRegex(ValueError, words, msg=lc):
                profiles.build(lc)

    def test_a_bulb_cant_take_a_strips_rgbw(self):
        with self.assertRaisesRegex(ValueError, "^B: a bulb can't send"):
            profiles.build({"name": "B", "driver": "wled", "colour_profile": "rgbw-test"}, RGBW)


class RgbwStrip(unittest.TestCase):
    """The whole class, not one device: a four-channel strip is data (its colour profile's "channels")."""

    def test_its_profile(self):
        p = rgbw_strip()
        self.assertEqual((p.kind, p.channels, p.raw_channels), ("strip", ("red", "green", "blue", "white"), 4))

    def test_it_goes_out_as_ddp_rgbw(self):
        sock = Sock()
        d = WledStrip(dict(rgbw_strip().cfg), sock)
        d.send_pixels(np.tile([10.0, 20.0, 30.0, 40.0], (4, 1)), raw=True)
        self.assertEqual(d.last_frame.shape, (4, 4))
        np.testing.assert_array_equal(d.last_frame[0], [10, 20, 30, 40])
        np.testing.assert_array_equal(d.shown_frame[0], [10, 20, 30])
        packet = sock.sent[-1][0]
        self.assertEqual(packet[2], DDP_TYPES[4])
        self.assertEqual(packet[10:], bytes([10, 20, 30, 40] * 4))

    def test_a_colour_leaves_its_white_dark(self):
        sock = Sock()
        d = WledStrip(dict(rgbw_strip().cfg), sock)
        d.send_pixels(xyz_many(np.full((4, 3), 100.0)))     # (the bar's RGB, as desk colour)
        self.assertEqual(d.last_frame.shape, (4, 4))
        self.assertTrue((d.last_frame[:, 3] == 0).all() and (d.last_frame[:, :3] > 0).all())

    def test_its_hold_is_rrggbbww(self):
        d = WledStrip(dict(rgbw_strip(2).cfg), Sock())
        body = d.hold_body(np.array([[1, 2, 3, 4], [255, 0, 0, 16]], dtype=float))
        self.assertEqual(len(body["seg"][0]["i"][0]), 8)


RGBW_CHANNELS = ("red", "green", "blue", "white")


def rgbw(white, pastel=None) -> translate.StripTranslator:
    """A made-up RGBW strip's translator, its white LED (as the colour LEDs at 255) as data."""
    preset = {"channels": list(RGBW_CHANNELS), "white_channel": white}
    if pastel is not None:
        preset["white_pastel"] = pastel
    return translate.for_light(WledStrip, ColourProfile.parse("rgbw", preset), RGBW_CHANNELS)


class RgbwWhite(unittest.TestCase):
    """The white LED is data (white_channel): it takes the least drive, the colour and its light unchanged."""
    WHITE_LED = [200, 180, 150]           # made up: at 255 it stands in for 530 of the colour LEDs' levels

    def setUp(self):
        self.t = rgbw(self.WHITE_LED)
        self.plain = translate.for_light(WledStrip, ColourProfile.parse("rgb", {"channels": list(RGBW_CHANNELS)}),
                                         RGBW_CHANNELS)

    def colour(self, out):
        """What the levels show, as the colour LEDs."""
        return out[:, :3] + out[:, 3:] * np.asarray(self.WHITE_LED) / 255

    def test_a_white_goes_to_the_white_led_for_less_drive_and_the_same_colour(self):
        desk = np.array([[0.95, 1.0, 1.09], [0.5, 0.48, 0.35]]) * 0.6     # (XYZ) a white and a warm pastel
        out, k = self.t.leds(desk)
        plain, plain_k = self.plain.leds(desk)
        np.testing.assert_allclose(self.colour(out), plain[:, :3], atol=1e-9)
        np.testing.assert_array_equal(k, plain_k)
        self.assertTrue((out[:, 3] > 0).all())
        self.assertTrue((out.sum(axis=1) < plain.sum(axis=1)).all())

    def test_a_saturated_colour_leaves_it_dark(self):
        desk = np.array([[0.412, 0.213, 0.019], [0.358, 0.715, 0.119], [0.180, 0.072, 0.950]]) * 0.6   # red, green, blue
        out, _ = self.t.leds(desk)
        self.assertTrue((out[:, 3] == 0).all())

    def test_dimming_never_shifts_the_split(self):
        desk = np.array([[0.95, 1.0, 1.09]]) * 0.6
        full, _ = self.t.leds(desk)
        half, _ = self.t.leds(desk / 2)
        np.testing.assert_allclose(half, full / 2, atol=1e-9)

    def test_whites_only_by_its_pastel_setting(self):
        """white_pastel narrowed: the warm pastel keeps its white dark, the white still uses it."""
        out, _ = rgbw(self.WHITE_LED, [0.1, 0.2]).leds(np.array([[0.95, 1.0, 1.09], [0.5, 0.48, 0.35]]) * 0.6)
        self.assertGreater(out[0, 3], 0)
        self.assertEqual(out[1, 3], 0)

    def test_a_white_led_that_saves_no_drive_stays_dark(self):
        out, _ = rgbw([80, 80, 80]).leds(np.array([[0.95, 1.0, 1.09]]) * 0.6)
        self.assertEqual(out[0, 3], 0)

    def test_the_power_cap_counts_it(self):
        self.assertTrue((self.t.cap(np.array([[0, 0, 0, 255.0]] * 400)) < 1).all())

    def test_its_settings_are_data_with_a_default(self):
        self.assertEqual(rgbw(self.WHITE_LED).profile.white_pastel, WHITE_PASTEL)
        for preset in ({"channels": ["red", "green", "blue"], "white_channel": [1, 1, 1]},
                       {"channels": list(RGBW_CHANNELS), "white_pastel": [0.1, 0.2]},
                       {"channels": list(RGBW_CHANNELS), "white_channel": [0, 0, 0]},
                       {"channels": list(RGBW_CHANNELS), "white_channel": [1, 1, 1], "white_pastel": [0.6, 0.3]}):
            with self.assertRaisesRegex(ValueError, "white_", msg=preset):
                ColourProfile.parse("p", preset)


class DryRun(unittest.TestCase):
    def test_it_prints_the_registry(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main.dry_run(housefiles.path("lights.json")), 0)
        self.assertEqual(out.getvalue().splitlines(), profiles.describe(profiles.load(housefiles.path("lights.json"))))

    def test_a_file_it_cant_run_says_why(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        cfg = json.loads((housefiles.path("lights.json")).read_text(encoding="utf-8"))
        cfg["lights"][0]["driver"] = "hue"
        (tmp / "lights.json").write_text(json.dumps(cfg), encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main.dry_run(tmp / "lights.json"), 1)
        self.assertIn("unknown driver", out.getvalue())

    def test_a_badly_shaped_file_says_why(self):
        """A file that isn't lights.json's shape is refused with the reason, never a traceback."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        for cfg, why in (([], "is a list, not an object"), ("lights", "is a str, not an object"),
                         ({"lights": {"bar": {}}}, '"lights" is a dict'), ({"lights": ["bar"]}, "light 1"),
                         ({"lights": [{"id": "a", "driver": "wisp"}, 3]}, "light 2 in")):
            (tmp / "lights.json").write_text(json.dumps(cfg), encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main.dry_run(tmp / "lights.json"), 1, cfg)
            self.assertIn("lights.json can't run", out.getvalue())
            self.assertIn(why, out.getvalue(), cfg)


if __name__ == "__main__":
    unittest.main()
