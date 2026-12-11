"""The colour-match test (colourtest.py, /api/colour-test, scripts/colour-match-test.ps1): lights held on fixed
colours through the outputs, every other light off, letting go by itself, and never while music or the sun test
runs. A dry run changes no light.

Run: .venv/Scripts/python.exe -m unittest tests.test_colour_test
"""
import asyncio
import unittest
from dataclasses import replace
from unittest import mock

import numpy as np

from lightdesk import clock, colourtest, housefiles, server
from lightdesk.colourtest import RELEASE_GLIDE, TAKE_GLIDE, ColourTest, parse
from lightdesk import fire
from lightdesk.colour import rgb_many, xyz_many
from lightdesk.drivers import Output, WledE131SunBulb, WledStrip
from lightdesk.translate import dark_behind_art, desk_rows
from lightdesk.outputs import Outputs
from tests.helpers import DeskCase, FixedLimit, SteppedClock, assert_same_colour
from lightdesk import profiles as profiles_mod
from tests.test_colour_profile import ATHOM, SUN, Sock, repo_lights

REGISTRY = {p.id: p for p in profiles_mod.load(housefiles.path("lights.json"))}

RED = {"rgb": [255, 36, 0], "brightness": 50}
DEEPER = {"rgb": [255, 8, 0], "brightness": 35}


class Parsing(unittest.TestCase):
    IDS = {"bar", "sconceR", "sconceL"}

    def bad(self, spec, words):
        with self.assertRaises(ValueError) as e:
            parse(spec, self.IDS)
        self.assertIn(words, str(e.exception))

    def test_a_good_ask(self):
        held, others, seconds = parse({"lights": {"bar": RED, "sconceR": {"kelvin": 3200, "brightness": 50}}},
                                      self.IDS)
        self.assertEqual(held, {"bar": Output(True, 50, rgb=(255, 36, 0)),
                                "sconceR": Output(True, 50, kelvin=3200)})
        self.assertEqual((others.on, seconds), (False, colourtest.DEFAULT_SECONDS))
        self.assertIsNone(parse({"lights": {"bar": RED}, "others": "show"}, self.IDS)[1])

    def test_bad_asks_say_why(self):
        self.bad({}, '"lights"')
        self.bad({"lights": {"nope": RED}}, "no light called")
        self.bad({"lights": {"bar": {"rgb": [255, 0, 0]}}}, "brightness")
        self.bad({"lights": {"bar": {"rgb": [255, 0, 0], "brightness": 0}}}, "brightness")
        self.bad({"lights": {"bar": {"rgb": [255, 0, 0], "kelvin": 3000, "brightness": 5}}}, "one of them")
        self.bad({"lights": {"bar": {"rgb": [256, 0, 0], "brightness": 5}}}, "rgb")
        self.bad({"lights": {"bar": {"kelvin": 900, "brightness": 5}}}, "kelvin")
        self.bad({"lights": {"bar": RED}, "others": "dim"}, '"others"')
        self.bad({"lights": {"bar": RED}, "seconds": 3600}, '"seconds"')


class CalibrationAsks(unittest.TestCase):
    """The calibration capture's asks (scripts/calibration-capture.ps1): a sun step, raw LED levels, the dark frame."""
    IDS = {"bar", "sconceR", "lamp1"}
    PROFILES = {lid: p for lid, p in REGISTRY.items() if lid in ("bar", "sconceR")}   # 3 and 5 raw channels

    def sun(self, lid, hour, gain=1.0):
        return Output(True, 40, rgb=(255, 90, 10), exact=40.0) if lid == "sconceR" else Output(False, 1)

    def ask(self, spec):
        return parse(spec, self.IDS, self.sun, self.PROFILES)

    def bad(self, spec, words, sun=True):
        with self.assertRaises(ValueError) as e:
            parse(spec, self.IDS, self.sun if sun else None, self.PROFILES)
        self.assertIn(words, str(e.exception))

    def test_good_asks(self):
        held, others, seconds = self.ask({"lights": {"sconceR": {"sun_step": "20:00"}}, "seconds": 30})
        self.assertEqual(held["sconceR"], Output(True, 40, rgb=(255, 90, 10), exact=40.0))
        self.assertEqual((others.on, seconds), (False, 30))
        held = self.ask({"lights": {"sconceR": {"raw": [0, 0, 0, 255, 0]}, "bar": {"raw": [128, 128, 128]}}})[0]
        self.assertEqual(held["sconceR"].raw, (0, 0, 0, 255, 0))
        self.assertEqual(held["bar"].raw, (128, 128, 128))
        self.assertEqual(self.ask({"dark": True}), ({}, Output(False, 1), colourtest.DEFAULT_SECONDS))

    def test_bad_asks_say_why(self):
        self.bad({"lights": {"sconceR": {"sun_step": "8pm"}}}, "HH:MM")
        self.bad({"lights": {"sconceR": {"sun_step": "24:00"}}}, "HH:MM")
        self.bad({"lights": {"sconceR": {"sun_step": "20:00"}}}, "sun_step", sun=False)
        self.bad({"lights": {"lamp1": {"raw": [255, 0, 0]}}}, "bar and the WLED bulbs only")
        self.bad({"lights": {"bar": {"raw": [255, 0, 0, 0, 0]}}}, "raw")
        self.bad({"lights": {"sconceR": {"raw": [255, 255, 255, 255, 0]}}}, "510")
        self.bad({"lights": {"sconceR": {"raw": [256, 0, 0, 0, 0]}}}, "raw")


class RawPastTheProfile(unittest.TestCase):
    """Raw levels reach the LEDs untouched: no colour matrix, no whites, no dither, the white LEDs as asked."""
    RAW = Output(True, 100, rgb=(10, 200, 30), exact=100.0, raw=(10, 200, 30, 255, 0))

    def test_mode_5_drives_each_white_led_on_its_own(self):
        drv = WledE131SunBulb({**SUN, "colour": ATHOM}, sock=Sock())
        self.assertEqual(drv.frame(self.RAW), (255, (10, 200, 30, 255, 0)))
        self.assertEqual(drv.frame(replace_raw(self.RAW, (0, 0, 0, 0, 255)))[1], (0, 0, 0, 0, 255))

    def test_the_bar_skips_its_whites(self):
        drv = WledStrip(repo_lights()["bar"], Sock())
        frame = np.tile([32.0, 25.0, 16.0], (drv.pixels, 1))        # 3200 K at an eighth (under the power cap)
        drv.send_pixels(frame, raw=True)
        np.testing.assert_array_equal(np.asarray(drv.last_frame), np.tile([32, 25, 16], (drv.pixels, 1)))
        drv.send_pixels(xyz_many(frame))                                   # (the same, as desk colour)
        self.assertLess(drv.last_frame[0][2], 16 * 0.5)                    # normally its whites (and LEVEL) apply


def replace_raw(out, levels):
    return replace(out, rgb=tuple(levels[:3]), raw=tuple(levels))


class TheHold(unittest.TestCase):
    def setUp(self):
        self.clock = SteppedClock(1000.0)
        self.ct = ColourTest(self.clock)

    def show(self, seconds=60):
        self.ct.show({"bar": Output(True, 50, rgb=(255, 36, 0))}, Output(False, 1), seconds)

    def test_it_glides_in_holds_and_lets_go_by_itself(self):
        ct, c = self.ct, self.clock
        self.assertIsNone(ct.output("bar", c.t))
        self.show(seconds=30)
        self.assertTrue(ct.running())
        self.assertLess(ct.output("bar", c.t + TAKE_GLIDE / 2)[0], 1)
        c.t += TAKE_GLIDE
        self.assertEqual(ct.output("bar", c.t), (1.0, Output(True, 50, rgb=(255, 36, 0))))
        self.assertEqual(ct.output("hall1", c.t), (1.0, Output(False, 1)))       # every other light: off
        c.t += 30                                                                  # the timeout, nothing heard
        self.assertEqual(ct.seconds_left(), 0)
        self.assertLess(ct.output("bar", c.t + RELEASE_GLIDE / 2)[0], 1)
        c.t += RELEASE_GLIDE
        self.assertIsNone(ct.output("bar", c.t))
        self.assertFalse(ct.running())
        self.assertEqual(ct.held, {})

    def test_showing_again_changes_at_once_and_restarts_the_timeout(self):
        ct, c = self.ct, self.clock
        self.show()
        c.t += 50
        ct.show({"bar": Output(True, 35, rgb=(255, 8, 0))}, None, 60)
        self.assertEqual(ct.output("bar", c.t), (1.0, Output(True, 35, rgb=(255, 8, 0))))
        self.assertIsNone(ct.output("hall1", c.t))                                # "others": "show"
        c.t += 50
        self.assertEqual(ct.output("bar", c.t)[0], 1.0)                           # 100 s in: still held

    def test_the_share_never_jumps_or_turns_back_on_itself(self):
        ct, c = self.ct, self.clock
        self.show()
        c.t += 0.2 * TAKE_GLIDE
        ct.stop()                                                  # stopped part way in: straight back from there
        at_stop = ct.share(c.t)
        later = [ct.share(c.t + d) for d in (0.05, 0.2, 0.4)]
        self.assertAlmostEqual(at_stop, 0.2)
        self.assertTrue(at_stop > later[0] > later[1] > later[2])
        c.t += 100
        self.assertFalse(ct.running())
        self.show(seconds=30)                                      # timed out, then shown again part way back
        c.t += 30 + RELEASE_GLIDE / 2
        before = ct.share(c.t)
        self.show()
        self.assertAlmostEqual(ct.share(c.t), before)
        self.assertAlmostEqual(ct.share(c.t + TAKE_GLIDE / 4), before + 0.25)

    def test_stop_glides_back(self):
        ct, c = self.ct, self.clock
        self.show()
        c.t += 5
        ct.stop()
        self.assertTrue(ct.running())
        self.assertEqual(ct.seconds_left(), 0)
        c.t += RELEASE_GLIDE / 2
        self.assertTrue(0 < ct.output("bar", c.t)[0] < 1)
        c.t += RELEASE_GLIDE / 2
        self.assertIsNone(ct.output("bar", c.t))
        self.assertFalse(ct.running())


class OnTheDesk(DeskCase):
    def setUp(self):
        super().setUp()
        self.clock = SteppedClock(1000.0)
        self.desk.colour_test.clock = self.clock
        p = mock.patch.object(server, "desk", self.desk)
        p.start()
        self.addCleanup(p.stop)
        self.sent = {}
        for light in self.desk.lights.values():
            drv = light.driver
            drv.online = True
            drv.apply = lambda out, lap=None, i=light.id: self.sent.__setitem__(i, out)
            drv.send_pixels = lambda f, i=light.id, **_: self.sent.__setitem__(i, np.asarray(f, dtype=float))
            drv.send_palette = lambda p, *_, i=light.id: self.sent.__setitem__(i, np.asarray(p, dtype=float))
        self.outputs = Outputs(self.desk)
        self.desk.boss.output = lambda light, now=None: Output(True, 80, kelvin=2700)    # the show underneath

    def post(self, body):
        return asyncio.run(server.colour_test_post(body))

    def get(self):
        return asyncio.run(server.colour_test_get())

    def send_all(self):
        for light in self.desk.lights.values():
            self.outputs.send(light, self.clock.t)

    def show(self, sconce=RED, dry=False):
        return self.post({"action": "show", "lights": {"bar": RED, "sconceR": sconce}, "dry_run": dry})

    def test_held_lights_get_their_colours_and_the_rest_go_off_through_the_outputs(self):
        st = self.show(DEEPER)
        self.assertTrue(st["running"])
        self.clock.t += TAKE_GLIDE
        self.send_all()
        self.assertEqual(self.sent["sconceR"], Output(True, 35, rgb=(255, 8, 0)))
        bar = self.desk.lights["bar"]
        want = desk_rows(Output(True, 50, rgb=(255, 36, 0)), bar.profile.pixels)
        zones = bar.profile.zones
        np.testing.assert_allclose(self.sent["bar"], want if zones is None else zones.blank(want))
        for i, got in self.sent.items():
            if i not in ("bar", "sconceR"):
                off = got.on is False if isinstance(got, Output) else not got.any()
                self.assertTrue(off, i)
        self.assertEqual(self.desk.lights["sconceR"].last_sent, Output(True, 35, rgb=(255, 8, 0)))

    def test_stop_puts_the_show_back(self):
        self.show()
        self.clock.t += TAKE_GLIDE
        self.post({"action": "stop"})
        self.clock.t += RELEASE_GLIDE
        self.send_all()
        self.assertEqual(self.sent["sconceR"], Output(True, 80, kelvin=2700))
        self.assertEqual(self.sent["hall1"], Output(True, 80, kelvin=2700))
        self.assertFalse(self.get()["running"])

    def test_status_names_the_colours_and_the_wire_numbers(self):
        self.show({"kelvin": 3200, "brightness": 50})
        self.clock.t += TAKE_GLIDE
        self.send_all()                                         # (the wire is what was really sent)
        st = self.get()
        lights = {x["id"]: x for x in st["lights"]}
        self.assertIn("RGB 255,36,0", lights["bar"]["shows"])
        self.assertTrue(lights["sconceR"]["shows"].startswith("3200 K"))
        self.assertEqual(len(lights["bar"]["wire"]["led"]), 3)
        self.assertIn("channels", lights["sconceR"]["wire"])
        self.assertGreater(st["secondsLeft"], 0)

    def test_a_dry_run_changes_no_light(self):
        st = self.show(DEEPER, dry=True)
        self.assertTrue(st["dryRun"])
        self.assertFalse(st["running"])
        self.assertEqual({x["id"] for x in st["lights"]}, {"bar", "sconceR"})
        self.assertFalse(self.desk.colour_test.running())
        self.clock.t += TAKE_GLIDE
        self.send_all()
        self.assertEqual(self.sent["sconceR"], Output(True, 80, kelvin=2700))

    def test_refused_while_music_plays(self):
        self.desk.house.hearing.situation = "music"
        st = self.show()
        self.assertIn("music is playing", st.body.decode())
        self.assertEqual(st.status_code, 409)
        self.assertFalse(self.desk.colour_test.running())
        self.assertTrue(self.get()["music"])

    def test_refused_while_the_sun_test_runs_and_the_sun_test_waits_for_it(self):
        with mock.patch.object(clock.CLOCK, "running", return_value=True):
            st = self.show()
        self.assertEqual(st.status_code, 409)
        self.assertIn("Follows-the-sun", st.body.decode())
        self.show()
        self.assertIn("colour test", self.desk.start_sun_test(None))

    def test_bad_asks_are_refused_with_the_reason(self):
        st = self.post({"action": "show", "lights": {"nope": RED}})
        self.assertIn("no light called", st.body.decode())
        self.assertEqual(self.post({"action": "dance"}).status_code, 400)

    def test_a_sun_step_is_held_through_the_outputs(self):
        st = self.post({"action": "show", "lights": {"sconceR": {"sun_step": "23:30"}, "bar": {"sun_step": "17:00"}}})
        self.assertTrue(st["running"], st)
        self.clock.t += TAKE_GLIDE
        self.send_all()
        self.assertEqual(self.sent["sconceR"], self.desk._sun_step("sconceR", 23.5))
        self.assertIsNone(self.sent["sconceR"].raw)

    def test_full_is_the_same_colour_with_the_brightest_channel_at_255(self):
        for hour in ("17:00", "18:25", "20:00", "22:00", "23:30"):
            st = self.post({"action": "show", "lights": {"bar": {"sun_step": hour, "full": True},
                                                          "sconceR": {"sun_step": hour, "full": True}}})
            h, m = (int(p) for p in hour.split(":"))
            for x in st["lights"]:
                with self.subTest(hour=hour, light=x["id"]):
                    step = self.desk._sun_step(x["id"], h + m / 60)
                    full = self.desk.colour_test.held[x["id"]]
                    self.assertEqual((full.on, full.brightness, full.exact), (True, 100, 100.0))
                    self.assertEqual((full.rgb, full.kelvin, full.flame), (step.rgb, step.kelvin, step.flame))
                    wire = x["wire"]
                    if "led" in wire:        # the bar: its brightest at 255 on the desk, then LEVEL and the power cap
                        self.assertAlmostEqual(rgb_many(desk_rows(full, 1)).max(), 255, places=6)
                        self.assertGreater(max(wire["led"]), 0, wire)
                    else:
                        self.assertEqual(max(wire["channels"]), 255, wire)

    def test_brightness_scales_the_step_as_the_master_does(self):
        st = self.post({"action": "show", "lights": {"bar": {"sun_step": "23:30", "brightness": 0.25}}})
        self.assertTrue(st["running"], st)
        self.assertEqual(self.desk.colour_test.held["bar"], self.desk._sun_step("bar", 23.5, 0.25))
        self.assertAlmostEqual(self.desk.colour_test.held["bar"].exact, self.desk._sun_step("bar", 23.5).exact * 0.25)
        for b, words in ((0, "above 0"), (1.5, "above 0"), (True, "above 0"), ("half", "above 0")):
            with self.subTest(b=b):
                self.assertIn(words, self.post({"action": "show", "lights": {
                    "bar": {"sun_step": "23:30", "brightness": b}}}).body.decode())
        self.assertIn("not both", self.post({"action": "show", "lights": {
            "bar": {"sun_step": "23:30", "full": True, "brightness": 0.5}}}).body.decode())

    def test_full_asks_that_cannot_work_are_refused(self):
        self.assertIn("true or false", self.post({"action": "show", "lights": {
            "bar": {"sun_step": "22:00", "full": "yes"}}}).body.decode())
        with mock.patch.object(self.desk, "_sun_step", return_value=Output(False, 1, rgb=(0, 0, 0))):
            self.assertIn("is off at", self.post({"action": "show", "lights": {
                "bar": {"sun_step": "22:00", "full": True}}}).body.decode())

    def test_raw_reaches_the_bar_and_the_bulb_and_the_status_shows_it(self):
        st = self.post({"action": "show", "lights": {"bar": {"raw": [0, 100, 0]},       # (under the power cap)
                                                      "sconceR": {"raw": [0, 0, 0, 0, 255]}}})
        lights = {x["id"]: x for x in st["lights"]}
        self.assertEqual(lights["bar"]["wire"], {"led": [0, 100, 0], "index": 0, "raw": True})
        self.clock.t += TAKE_GLIDE
        raw_flags = []
        self.desk.lights["bar"].driver.send_pixels = lambda f, raw=False, out=None: raw_flags.append(raw)
        self.send_all()
        self.assertEqual(raw_flags, [True])
        self.assertEqual(self.sent["sconceR"].raw, (0, 0, 0, 0, 255))

    def held_raw(self, levels):
        """The bar held settled on raw levels (as colourtest._raw makes them), whatever its channels."""
        hold = Output(True, 100, rgb=(0, 100, 0), exact=100.0, raw=tuple(levels))
        real = self.desk.colour_test.output
        self.desk.colour_test.output = lambda lid, now: (1.0, hold) if lid == "bar" else real(lid, now)
        bar = self.desk.lights["bar"]
        sent = []
        bar.driver.send_frame = lambda f, raw=False, on=None, out=None: sent.append((np.asarray(f, dtype=float), raw))
        return hold, bar, sent

    def test_a_raw_hold_on_a_four_channel_strip_sends_its_levels_and_keeps_desk_colour(self):
        # Review of PR 3 (2 Dec): the raw levels went through the flash limit as if they were red, green, blue
        # (n x 4 on an RGBW strip broke it), and light.frame kept LED levels, so the next fade started from them.
        self.desk.lights["bar"].driver.channels = ("red", "green", "blue", "white")   # an RGBW strip
        hold, bar, sent = self.held_raw((0, 100, 0, 200))
        self.outputs.send(bar, self.clock.t)
        (wire, raw), = sent
        self.assertTrue(raw)
        shows = dark_behind_art(bar.profile, desk_rows(hold, bar.profile.pixels))
        lit = shows.any(axis=1)
        self.assertEqual(wire.shape, (bar.profile.pixels, 4))
        np.testing.assert_array_equal(wire[lit], np.tile([0, 100, 0, 200], (int(lit.sum()), 1)))
        self.assertFalse(wire[~lit].any())                     # dark behind the art, as every strip frame
        np.testing.assert_allclose(bar.frame, shows)            # what it shows, as desk colour: the next fade's start
        self.assertEqual(bar.last_sent.raw, (0, 100, 0, 200))

    def test_a_raw_hold_the_limit_holds_back_sends_no_levels(self):
        # As a light of one colour: no calibration levels go out past the flash limit (output_stage.FlashGuard).
        _, bar, sent = self.held_raw((0, 100, 0))
        self.desk.boss.limit = FixedLimit(lambda lid, now, colour, level: (colour, level * 0.5))
        self.desk.boss.guard.limit = self.desk.boss.limit
        self.outputs.send(bar, self.clock.t)
        (wire, raw), = sent
        self.assertFalse(raw)
        np.testing.assert_allclose(wire, bar.frame)
        self.assertIsNone(bar.last_sent.raw)
        self.assertTrue(wire.any())                             # dimmed, not dark

    def test_the_wire_numbers_are_what_the_guard_let_out(self):
        # Audit of PR 20: colourtest.wire worked the wire out again from the hold, on its own path, so a hold the
        # flash guard held back still read as its raw levels. It reads what Outputs.send sent.
        hold, bar, sent = self.held_raw((0, 100, 0))
        self.desk.boss.limit = FixedLimit(lambda lid, now, colour, level: (colour, level * 0.5))
        self.desk.boss.guard.limit = self.desk.boss.limit
        self.outputs.send(bar, self.clock.t)
        (wire, raw), = sent
        got = colourtest.wire(bar)
        self.assertNotIn("raw", got)                            # held back: no levels went out
        led = bar.driver.corrected(wire, raw)[got["index"]]
        self.assertEqual(got["led"], [int(c) for c in led])
        self.assertEqual(colourtest.wire(bar, hold), {"led": [0, 100, 0], "index": got["index"], "raw": True})

    def test_the_dark_frame_turns_everything_off_then_lets_go(self):
        st = self.post({"action": "show", "dark": True, "seconds": 5})
        self.assertTrue(st["running"], st)
        self.clock.t += TAKE_GLIDE
        self.send_all()
        for i, got in self.sent.items():
            off = got.on is False if isinstance(got, Output) else not got.any()
            self.assertTrue(off, i)
        self.clock.t += 5 + RELEASE_GLIDE
        self.send_all()
        self.assertEqual(self.sent["hall1"], Output(True, 80, kelvin=2700))
        self.assertFalse(self.get()["running"])

    def test_no_hold_leaves_the_show_alone(self):
        self.send_all()
        self.assertEqual(self.sent["sconceR"], Output(True, 80, kelvin=2700))
        self.assertIsNone(self.desk.colour_test.output("sconceR", self.clock.t))



STEP_HOURS = (17.0, 18 + 25 / 60, 20.0, 22.0, 23.5, 1.0, 4.0)


class SunStepIsTheShow(DeskCase):
    """A held sun step is the frame a real Follows-the-sun show sends that light at that hour, with the fire's flicker
    at (almost) zero: every light, every step. The flicker is a hair above zero so the flame flag still shows."""

    def frame(self, light_id, hour, master=100):
        d = self.desk
        d.mode_settings["living"]["palette"] = "white-sun"
        with mock.patch.object(clock, "hour", return_value=hour),                 mock.patch.object(fire, "flicker", return_value=1e-12),                 mock.patch.object(fire, "torch", return_value=1e-12),                 mock.patch.object(fire, "fixture_flame", return_value=1e-12):
            d.master = master
            d.set_mode("living")
            show, now = d.run, 1000.0
            for light in d.lights.values():
                light.trim = 1.0
            for k in range(600):                    # long enough for the slew and the echo's drift to settle
                live = {i: d.boss.show_output(show, l, now + k / 15) for i, l in d.lights.items()}
            held = {i: d._sun_step(i, hour, master / 100) for i in d.lights}
        return live, held

    def test_every_light_every_step(self):
        self.check([(hour, 100) for hour in STEP_HOURS])

    def test_brightness_is_the_master_fader(self):
        """A step held at a brightness is the show at that master: the desk's own scaling, nothing new."""
        self.check([(23.5, m) for m in (50, 25, 10, 5, 2)])

    def check(self, cases):
        for hour, master in cases:
            live, held = self.frame(None, hour, master)
            for i in self.desk.lights:
                with self.subTest(hour=hour, master=master, light=i):
                    a, b = live[i], held[i]
                    self.assertEqual(a.on, b.on)
                    if not a.on:
                        continue
                    self.assertAlmostEqual(a.exact, b.exact, places=6)
                    self.assertEqual((a.kelvin, a.flame), (b.kelvin, b.flame))
                    assert_same_colour(self, a.rgb, b.rgb)


if __name__ == "__main__":
    unittest.main()
