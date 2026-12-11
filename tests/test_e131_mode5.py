"""The E1.31 bulb in DMX mode 5 (WledE131SunBulb): "protocol": "e131", "dmx_mode": 5 in lights.json, its five PWM pins
split into three LEDs (RGB, warm white, cool white) by tools/bulb_to_3bus.py. The desk drives every channel each
frame: a 10-slot packet [dimmer, r, g, b, warm, 0, 0, cool, 0, 0]. A white is the warm/cool split, a flame is the
colour LEDs with a dim warm glow. When the stream stops it falls back to warm white
(WledE131SunBulb.state_body); its LED and E1.31 settings are only read and warned about. The two scripts that change and
restore those settings are checked without a bulb.

Then a compressed day on the virtual room, muted: Follows the sun from noon through sunset and firelight to midnight,
every bulb on mode 5, every frame through the real drivers to the virtual bulbs.

No lights contacted, nothing heard, a fake clock.

Run: .venv/Scripts/python.exe -m unittest tests.test_e131_mode5
"""
import asyncio
import json
import tempfile
import subprocess
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from lightdesk import drivers
from lightdesk import sun
from lightdesk import profiles
from lightdesk.colour import from_kelvin
from lightdesk.drivers import Output, WledDriver, WledE131SunBulb, wled_pwm_bri, wled_pwm_light
from lightdesk.colourprofile import WHITE_RANGE
from lightdesk.profiles import build
from tests.helpers import FRAME, OnAClock
from tests.test_e131 import Sock
from tools import bulb_restore_cfg, bulb_to_3bus
from tools.virtual_room import capture
from tools.virtual_room.capture import Hub

IP = "192.0.2.20"
CFG = {"name": "Sun bulb", "colour_profile": "athom-rgbcct", "driver": "wled", "ip": IP, "protocol": "e131", "dmx_mode": 5}
LO, HI = WHITE_RANGE


def slots_of(packet: bytes) -> bytes:
    """The DMX slots of an E1.31 packet (after the start code)."""
    return capture._e131_slots(packet)[1]


class Profile(unittest.TestCase):
    def test_every_bulb_is_mode_5_without_saying_so(self):
        with self.assertNoLogs(profiles.log, "WARNING"):
            p = build({"name": "B", "colour_profile": "athom-rgbcct", "driver": "wled", "ip": IP})
        self.assertIs(p.driver, WledE131SunBulb)

    def test_an_old_lights_json_is_logged_once_and_the_bulb_runs_on_mode_5(self):
        """The old "protocol"/"dmx_mode" keys (any mode, the old 7 too) mustn't stop the desk: one warning, mode 5."""
        for cfg in (CFG, {**CFG, "dmx_mode": 7}, {**CFG, "dmx_mode": "5"}, {"name": "B", "colour_profile": "athom-rgbcct", "driver": "wled", "ip": IP, "dmx_mode": 5}):
            with self.assertLogs(profiles.log, "WARNING") as logs:
                p = build(cfg)
            self.assertEqual(len(logs.records), 1, cfg)
            self.assertIs(p.driver, WledE131SunBulb, cfg)

    def test_a_ddp_bulb_is_logged_and_runs_mode_5(self):
        """DDP bulbs are retired: an old lights.json saying "ddp" for a bulb mustn't stop the desk."""
        with self.assertLogs(profiles.log, "WARNING"):
            p = build({"name": "B", "colour_profile": "athom-rgbcct", "driver": "wled", "ip": IP, "protocol": "ddp"})
        self.assertEqual(p.protocol, "e131")
        self.assertIs(p.driver, WledE131SunBulb)


class Frame(unittest.TestCase):
    """The frame for each kind of output: [dimmer, r, g, b, warm, 0, 0, cool, 0, 0]."""

    def setUp(self):
        self.drv = WledE131SunBulb(dict(CFG), sock=Sock())
        p = mock.patch.object(WledE131SunBulb, "_want_state")      # (its JSON state: FallsBack, below)
        p.start()
        self.addCleanup(p.stop)

    def light(self, out):
        """Each LED's light (0-255) for an output, as the bulb gives it: the frame through WLED's brightness curve."""
        dim, leds = self.drv.frame(out)
        return [c * wled_pwm_light(dim) for c in leds]

    def test_ten_slots_in_mode_5s_order(self):
        self.assertEqual(WledE131SunBulb.slots(200, (1, 2, 3, 4, 5)), bytes((200, 1, 2, 3, 4, 0, 0, 5, 0, 0)))
        sock = Sock()
        drv = WledE131SunBulb(dict(CFG), sock=sock)
        with mock.patch.object(drivers, "record_bulb"):
            drv.apply(Output(True, 100, kelvin=HI))
        (packet, addr), = sock.sent
        self.assertEqual(addr, (IP, drivers.E131_PORT))
        self.assertEqual(slots_of(packet), bytes((255, 0, 0, 0, 0, 0, 0, 255, 0, 0)))

    def test_a_white_is_its_warm_and_cool_split_at_its_level(self):
        for k in (LO, 3875, 4750, 5625, HI):
            share = (k - LO) / (HI - LO)
            r, g, b, warm, cool = self.light(Output(True, 60, kelvin=k))
            self.assertEqual((r, g, b), (0, 0, 0), k)
            self.assertAlmostEqual(warm, (1 - share) * 153, delta=1.5, msg=k)
            self.assertAlmostEqual(cool, share * 153, delta=1.5, msg=k)

    def test_a_sweep_through_the_whites_glides_and_holds_at_the_warm_leds(self):
        """From 6500 K down to the warm LEDs (3000 K) the light never jumps: whites share warm and cool. Warmer, with
        no measured LEDs in the profile (ColourProfile.warm_white has nothing to mix), a white stays the warm LEDs
        alone: no step at the warm LEDs and no drop in light."""
        prev = None
        for k in range(HI, 1999, -25):
            now = np.array(self.light(Output(True, 80, kelvin=k)))
            if prev is not None:
                self.assertLess(np.abs(now - prev).max(), 8, k)
            prev = now
        for k in (LO, LO - 1, 2200):
            r, g, b, warm, cool = self.light(Output(True, 80, kelvin=k))
            self.assertLess(max(r, g, b, cool), 1, k)
            self.assertAlmostEqual(warm, 204, delta=1.5, msg=k)

    def test_a_flame_is_the_colour_leds_alone(self):
        """A firelight flame is its own r, g, b and no white at all, as on the pixel lights."""
        r, g, b, warm, cool = self.light(Output(True, 100, rgb=(255, 47, 0), flame=True))
        self.assertEqual((round(r), round(g), round(b), warm, cool), (255, 47, 0, 0, 0))

    def test_a_soft_colour_is_the_colour_leds_alone(self):
        """A pastel is its colour through the profile on the colour LEDs, the white LEDs dark: the colour the pixel
        lights show (they are the reference), no warm white base (retired 27 Nov, output stage step 2)."""
        r, g, b, warm, cool = self.light(Output(True, 100, rgb=(255, 180, 120)))
        self.assertEqual((warm, cool), (0, 0))
        want = np.asarray(self.drv.colour.colour((255, 180, 120)), dtype=float)
        got = np.array((r, g, b))
        np.testing.assert_allclose(got / got.max(), want / want.max(), atol=0.01)     # (the dimmer takes the top)

    def test_a_glide_between_pastels_is_smooth_on_the_colour_leds_alone(self):
        """On the Athom profile a slow glide between two pastels keeps the white LEDs dark and changes the bulb's
        light smoothly, at the mix's light."""
        from lightdesk.profiles import colour_profiles
        drv = WledE131SunBulb({**CFG, "colour": colour_profiles()["athom-rgbcct"]}, sock=Sock())
        ys = [led[1] for led in drv.colour.leds]

        def light(out):          # the bulb's light (Y) and the mix's, the dimmer taken as the mix's top
            mix = drv.mix(out)
            _, leds = drv.frame(out)
            return (max(mix) / 255 * sum(c / 255 * y for c, y in zip(leds, ys)),
                    sum(c / 255 * y for c, y in zip(mix, ys)))
        a, b = np.array((255, 182, 193)), np.array((200, 170, 255))      # pink to lavender
        seen = []
        for i in range(201):
            out = Output(True, 60, rgb=tuple(a + (b - a) * i / 200))
            shown, meant = light(out)
            self.assertAlmostEqual(shown, meant, delta=0.01 * meant, msg=i)
            seen.append((shown, meant))
            self.assertEqual(drv.frame(out)[1][3:], (0, 0), i)
        steps = [abs(y1 - y0) / y0 - abs(m1 - m0) / m0 for (y0, m0), (y1, m1) in zip(seen, seen[1:])]
        self.assertLess(max(steps), 0.015)         # no step beyond the mix's own past an 8-bit level (about 1%)

    def test_making_up_the_white_share_never_takes_a_colour_led_below_zero(self):
        """The warm LEDs' step on the colour LEDs is large on red (about 66) and a touch below 0 on blue: a make-up that
        would take a colour LED below 0 by more than rounding is not used, and what is sent is never below 0 (the cap
        is checked on the values sent). Review, 27 Nov."""
        from lightdesk.profiles import colour_profiles
        drv = WledE131SunBulb({**CFG, "colour": colour_profiles()["athom-rgbcct"]}, sock=Sock())
        for rgb, warm in (((10.0, 50.0, 50.0), 2.6), ((120.0, 110.0, 0.0), 2.4)):
            w, shown = drv.translator.whole_warm(warm, rgb, 255.0, 0.0)
            self.assertTrue(all(c >= 0 for c in shown), (rgb, shown))
            self.assertLess(abs(shown[0] - rgb[0]), 40, (rgb, shown))

    def test_making_up_the_white_share_counts_the_cool_leds_against_the_cap(self):
        """A white fading into a colour lights the cool LEDs beside a small warm share: what the colour LEDs make
        up for the warm byte's rounding never takes the frame past BULB_CAP, the cool LEDs included."""
        from lightdesk.profiles import colour_profiles
        from lightdesk.translate import BULB_CAP
        drv = WledE131SunBulb({**CFG, "colour": colour_profiles()["athom-rgbcct"]}, sock=Sock())
        rgb, warm, top = (120.0, 110.0, 100.0), 2.4, 255.0
        cap = BULB_CAP * 255 * 255 / top
        made = sum(c + 0.4 * s for c, s in zip(rgb, drv.colour.warm_on_colour_leds / 255)) + 2     # rounded to 2, the rest made up
        for cool, whole in ((0.0, 2), (cap - made - 0.01, 2), (cap - made + 0.05, 3)):
            w, shown = drv.translator.whole_warm(warm, rgb, top, cool)
            self.assertEqual(w, whole, cool)                     # still made up: rounded down to fit, else up
            self.assertLessEqual(sum(shown) + w + cool, cap + 1e-6, cool)
        # through frame: a cool white fading into a pastel hands whole_warm its cool LEDs
        out = Output(True, 100, rgb=(255, 182, 193), fade_white=(6500, 0.5))
        with mock.patch.object(drv.translator, "whole_warm", wraps=drv.translator.whole_warm) as seen:
            leds = drv.frame(out)[1]
        self.assertGreater(leds[4], 0)
        self.assertAlmostEqual(seen.call_args.args[3], leds[4], delta=0.5)

    def test_a_dim_colour_keeps_its_steps_on_the_dimmer(self):
        dim, (r, g, b, warm, cool) = self.drv.frame(Output(True, 1, exact=0.5, rgb=(255, 100, 0), flame=True))
        self.assertEqual(r, 255)
        self.assertEqual(dim, wled_pwm_bri(0.005))                      # the red

    def test_off_is_dimmer_0_and_on_but_dark_is_dimmer_1(self):
        self.assertEqual(self.drv.frame(Output(False, 50, kelvin=HI)), (0, (0, 0, 0, 0, 0)))
        self.assertEqual(self.drv.frame(Output(True, 0, exact=0.0, kelvin=HI)), (1, (0, 0, 0, 0, 0)))

    def test_reported_is_the_white_sent_and_none_for_a_colour(self):
        with mock.patch.object(drivers, "record_bulb"):
            self.drv.apply(Output(True, 50, kelvin=4100))
            self.assertEqual(self.drv.reported(), {"bulbKelvin": 4100})
            self.drv.apply(Output(True, 50, rgb=(255, 0, 0)))
            self.assertEqual(self.drv.reported(), {"bulbKelvin": None})


class Settings(unittest.TestCase):
    """Read once with the power-on setup, never written by the desk: a mismatch is warned about, and the realtime
    timeout sets the keep-alive."""

    def setUp(self):
        self.drv = WledE131SunBulb(dict(CFG), sock=Sock())

    def take(self, cfg):
        with mock.patch.object(drivers.log, "warning") as warned:
            self.drv._on_settings(cfg)
        return warned

    def test_until_its_settings_are_read_the_keep_alive_is_the_safe_one(self):
        self.assertEqual(self.drv.keep_alive, WledE131SunBulb.KEEP_ALIVE)   # never a resend every frame

    def test_a_bulb_set_up_for_it_gets_no_warning_and_its_timeout_sets_the_keep_alive(self):
        self.take(capture.WLED_E131_5_CFG).assert_not_called()
        self.assertEqual(self.drv.keep_alive, min(WledE131SunBulb.KEEP_ALIVE, 2.5 / 2.5))

    def test_a_mode_7_bulb_is_warned_about_every_setting_it_lacks(self):
        warned = self.take(capture.WLED_E131_CFG)
        self.assertEqual(warned.call_count, 1)
        said = warned.call_args.args[2]
        for path in ("if.live.dmx.mode", "hw.led.ins.0.type", "hw.led.ins.1.rgbwm", "hw.led.ins.2.ref",
                     "if.live.maxbri"):
            self.assertIn(path, said)

    def test_force_max_brightness_on_is_warned_about(self):
        cfg = json.loads(json.dumps(capture.WLED_E131_5_CFG))
        cfg["if"]["live"]["maxbri"] = True
        warned = self.take(cfg)
        self.assertEqual(warned.call_count, 1)
        self.assertIn("if.live.maxbri", warned.call_args.args[2])

    def test_realtime_on_the_main_segment_alone_is_warned_about(self):
        """With "main segment only" on, only the RGB LED takes the stream; the warm and cool stay on their preset."""
        for mso in (True, None):
            cfg = json.loads(json.dumps(capture.WLED_E131_5_CFG))
            if mso is None:
                del cfg["if"]["live"]["mso"]
            else:
                cfg["if"]["live"]["mso"] = mso
            warned = self.take(cfg)
            self.assertEqual(warned.call_count, 1, mso)
            self.assertIn("if.live.mso", warned.call_args.args[2])

    def test_a_bulb_not_split_into_three_leds_is_warned_about(self):
        self.assertIsNone(self.drv._info_mismatch({"count": 3, "rgbw": True}))
        self.assertIn("bulb_to_3bus", self.drv._info_mismatch({"count": 1, "rgbw": True}))

    def test_the_three_bus_layout_isnt_doubted_for_its_rgbw_or_lc(self):
        """WLED 0.15.4 says rgbw false for it (no one bus has colour and white) and lc colour only (white
        management Max): neither is a mismatch. Its count is; the buses themselves are the settings check's."""
        self.assertIsNone(self.drv._info_mismatch({"count": 3, "rgbw": False, "lc": 1}))
        self.assertNotIn("rgbw", self.drv._info_mismatch({"count": 1, "rgbw": False}))
        self.assertIn("LED 2 a 1-channel PWM (warm white)", [s[2] for s in self.drv.SETUP])

    def test_they_come_from_the_power_on_setup_and_a_restart_meanwhile_drops_them(self):
        """Taken on the desk's loop after the setup's read, only if it hasn't restarted since (else it goes again)."""
        drv = self.drv
        timeout = json.loads(json.dumps(capture.WLED_E131_5_CFG))
        timeout["if"]["live"]["timeout"] = 10                      # 1 s: a keep-alive of 0.4 s
        timeout["def"] = {"ps": WledE131SunBulb.BOOT_PRESET}
        drv._read_settings = lambda: timeout
        drv._save_power_on_preset = lambda: "kept"

        async def setup(restart):
            async def ask(fn, *args):
                if restart:
                    drv._came_back(restarted=True)
                return fn(*args)
            with mock.patch.object(drv, "_ask", ask), mock.patch.object(drv, "_resend"):
                await drv._power_on_step()

        asyncio.run(setup(restart=True))
        self.assertEqual((drv.keep_alive, drv._power_on_ok), (WledE131SunBulb.KEEP_ALIVE, False))
        asyncio.run(setup(restart=False))
        self.assertEqual((drv.keep_alive, drv._power_on_ok), (0.4, True))


class FallsBack(unittest.TestCase):
    """When the stream stops (desk restart, deploy, Pi down) a mode-5 bulb shows its JSON state: the desk keeps that
    at warm white (state_body, Peter, 21 Nov)."""

    @staticmethod
    def lit(body):
        """Each LED's colour in a JSON state: LED n is segment n."""
        return {seg["start"]: tuple(seg["col"][0]) for seg in body["seg"]}

    def test_the_bulb_is_one_class_on_the_wled_driver(self):
        """Audit, 25 Nov: the mode-7 and DDP paths are gone, so the layers they shared are folded into the one bulb
        class (WledBulbBase, JsonStateFallback, E131BulbBase): nothing sits between it and WledDriver."""
        self.assertIs(WledE131SunBulb.__mro__[1], WledDriver)
        for name in ("WledBulbBase", "JsonStateFallback", "E131BulbBase"):
            self.assertFalse(hasattr(drivers, name), name)

    def test_the_fallback_state_is_on_or_off_alone(self):
        """Audit, 25 Nov: with no CCT to keep, the JSON state the desk wants is on or off and nothing else."""
        drv = WledE131SunBulb({"name": "Bulb", "ip": "127.0.0.1"}, sock=mock.Mock())
        with mock.patch.object(drv, "_run"), mock.patch.object(drv, "_wake"):
            drv._want_state(1)
        self.assertIs(drv._state_want, True)
        with self.assertRaises(TypeError):
            drv._want_state(True, 0)                   # (the old warmth argument)

    def test_on_it_falls_back_to_warm_white_alone_and_off_stays_off(self):
        on = WledE131SunBulb.state_body(True)
        self.assertEqual(self.lit(on), {0: (0, 0, 0), 1: (255, 255, 255), 2: (0, 0, 0)})   # warm LED only
        self.assertTrue(on["on"])
        self.assertNotIn("bri", on)                    # no brightness while streaming: the stream's dimmer sets it
        self.assertEqual(WledE131SunBulb.state_body(False), {"on": False})
        self.assertEqual(self.lit(WledE131SunBulb.BOOT), self.lit(on))   # power-on: the same warm white

    def test_a_streaming_bulb_has_its_fallback_posted_and_the_frame_goes_again_after(self):
        """While it streams the desk posts the fallback (once, and again only when on/off changes), so whenever
        the stream stops the bulb lands on warm white, never on its boot default."""
        sock = Sock()
        drv = WledE131SunBulb(dict(CFG), sock=sock)
        posted = []
        drv._post_state = lambda st: posted.append(drv.state_body(st)) or True

        async def run():
            with mock.patch.object(drivers, "record_bulb"):
                for out in (Output(True, 80, kelvin=HI), Output(True, 60, rgb=(255, 80, 0), flame=True),
                            Output(True, 40, kelvin=LO)):
                    drv.apply(out)
                    await asyncio.sleep(0.05)
                sent = len(sock.sent)
                drv.apply(Output(True, 40, kelvin=LO))         # same frame again, before its keep-alive
                await asyncio.sleep(0.05)
                self.assertEqual(len(sock.sent), sent)
                drv.apply(Output(False, 40, kelvin=LO))
                await asyncio.sleep(0.05)
            for t in drv._tasks.values():
                t.cancel()
        asyncio.run(run())
        self.assertEqual(posted, [WledE131SunBulb.state_body(True), {"on": False}])


class Scripts(unittest.TestCase):
    """tools/bulb_to_3bus.py and its restore, without a bulb: what they would post."""
    FIVE = [{"type": 44, "start": 0, "len": 1, "pin": [4, 5, 6, 7, 10], "order": 0, "rgbwm": 3, "ref": False,
             "skip": 0, "rev": False, "freq": 19531}]

    def test_one_five_channel_bus_becomes_rgb_warm_and_cool(self):
        rgb, warm, cool = bulb_to_3bus.three_buses(self.FIVE)
        self.assertEqual((rgb["type"], rgb["pin"], rgb["rgbwm"]), (43, [4, 5, 6], 0))
        self.assertEqual((warm["type"], warm["pin"], warm["rgbwm"]), (41, [7], 4))
        self.assertEqual((cool["type"], cool["pin"], cool["rgbwm"]), (41, [10], 4))
        self.assertEqual([b["start"] for b in (rgb, warm, cool)], [0, 1, 2])
        self.assertTrue(all(b["ref"] and b["len"] == 1 and b["freq"] == 19531 for b in (rgb, warm, cool)))
        self.assertEqual(self.FIVE[0]["pin"], [4, 5, 6, 7, 10])          # the saved settings untouched
        _, warm, cool = bulb_to_3bus.three_buses(self.FIVE, swap_whites=True)
        self.assertEqual((warm["pin"], cool["pin"]), ([10], [7]))

    def test_anything_but_one_five_channel_bus_is_refused(self):
        for ins in ([], self.FIVE * 2, [{**self.FIVE[0], "pin": [4, 5, 6, 7]}]):
            with self.assertRaises(ValueError):
                bulb_to_3bus.three_buses(ins)

    LED = {"total": 1, "maxpwr": 0, "ledma": 0, "cct": False, "cr": False, "ic": False, "cb": 0, "fps": 42,
           "rgbwm": 255, "ld": False, "ins": FIVE}
    SAVED = {"hw": {"led": LED}, "if": {"live": {"en": True, "maxbri": True, "dmx": {"mode": 7}, "timeout": 25}},
             "id": {"name": "Bulb"}}

    def converted(self, **changes):
        """The settings as WLED should read them back after the change (and a restart), with any path changed."""
        cfg = json.loads(json.dumps(self.SAVED))
        body = bulb_to_3bus.change(self.SAVED)
        cfg["hw"]["led"] = {**json.loads(json.dumps(body["hw"]["led"])), "total": 3}
        cfg["if"]["live"].update(maxbri=False, dmx={"mode": 5})
        for path, value in changes.items():
            *keys, last = path.split(".")
            d = cfg
            for k in keys:
                d = d[int(k)] if isinstance(d, list) else d[k]
            d[last] = value
        return cfg

    def test_the_change_keeps_every_led_setting_and_touches_only_the_list_the_mode_and_max_brightness(self):
        """WLED resets any LED setting it isn't sent (a missing "fps" is 0, which starves its web page), so the
        whole hw.led goes, with only its list replaced."""
        body = bulb_to_3bus.change(self.SAVED)
        self.assertEqual(set(body), {"hw", "if"})
        self.assertEqual(body["if"], {"live": {"maxbri": False, "dmx": {"mode": 5}}})
        led = body["hw"]["led"]
        self.assertEqual({k: v for k, v in led.items() if k != "ins"},
                         {k: v for k, v in self.LED.items() if k != "ins"})
        self.assertEqual(led["ins"], bulb_to_3bus.three_buses(self.FIVE))
        self.assertEqual(self.SAVED["hw"]["led"]["ins"], self.FIVE)       # the saved settings untouched
        back = bulb_restore_cfg.restore_body(self.SAVED)
        self.assertEqual(back, {"hw": {"led": self.LED}, "if": {"live": self.SAVED["if"]["live"]}})

    def test_settings_read_back_right_pass_and_any_wrong_one_is_named(self):
        self.assertEqual(bulb_to_3bus.mismatches(self.SAVED, self.converted()), [])
        for path, value, said in (("hw.led.fps", 0, "fps"), ("hw.led.rgbwm", 3, "rgbwm"),
                                  ("hw.led.ins.1.freq", 0, "freq"), ("hw.led.ins.2.rgbwm", 0, "rgbwm"),
                                  ("if.live.dmx.mode", 7, "DMX mode"), ("if.live.maxbri", True, "max brightness")):
            bad = bulb_to_3bus.mismatches(self.SAVED, self.converted(**{path: value}))
            self.assertEqual(len(bad), 1, (path, bad))
            self.assertIn(said, bad[0])
        cut = self.converted()
        cut["hw"]["led"]["ins"] = cut["hw"]["led"]["ins"][:2]
        self.assertTrue(any("2 LEDs" in b for b in bulb_to_3bus.mismatches(self.SAVED, cut)))

    def test_already_converted_is_known(self):
        self.assertFalse(bulb_to_3bus.is_converted(self.SAVED))
        self.assertTrue(bulb_to_3bus.is_converted(self.converted()))
        self.assertFalse(bulb_to_3bus.is_converted(self.converted(**{"if.live.maxbri": True})))

    def lights(self, tmp, moved=None):
        """A lights.json (and addresses.json, if the bulb moved) in tmp: its path."""
        path = Path(tmp) / "lights.json"
        path.write_text(json.dumps({"lights": [
            {"id": "bulb", "name": "Bulb", "driver": "wled", "ip": "192.0.2.5", "mac": "aabbccddeeff"},
            {"id": "old", "name": "Old", "driver": "wled", "ip": "192.0.2.8"},
            {"id": "strip", "name": "Strip", "driver": "wled", "ip": "192.0.2.6", "mac": "111111111111", "pixels": 60},
            {"id": "lamp", "name": "Lamp", "driver": "wisp", "ip": "192.0.2.7", "mac": "222222222222"}]}),
            encoding="utf-8")
        if moved:
            (Path(tmp) / "addresses.json").write_text(json.dumps(moved), encoding="utf-8")
        return path

    def test_only_bulbs_in_lights_json_are_allowed_and_only_with_their_mac(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.lights(tmp)
            self.assertEqual(bulb_to_3bus.bulb_ips(path), {"192.0.2.5", "192.0.2.8"})
            for mac in ("aabbccddeeff", "AA:BB:CC:DD:EE:FF", "aa-bb-cc-dd-ee-ff"):
                bulb_to_3bus.check_ip("192.0.2.5", mac, path)
            for ip, mac in (("192.0.2.6", "111111111111"), ("192.0.2.7", "222222222222"),
                            ("192.0.2.99", "aabbccddeeff"),
                            ("192.0.2.5", "112233445566"), ("192.0.2.5", ""),     # another bulb at its address
                            ("192.0.2.8", "334455667788")):                       # no MAC in lights.json to check
                with self.assertRaises(SystemExit, msg=(ip, mac)):
                    bulb_to_3bus.check_ip(ip, mac, path)

    def test_a_bulb_that_moved_address_is_found_where_the_desk_last_saw_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.lights(tmp, {"bulb": "192.0.2.50"})
            bulb_to_3bus.check_ip("192.0.2.50", "aabbccddeeff", path)
            with self.assertRaises(SystemExit):
                bulb_to_3bus.check_ip("192.0.2.5", "aabbccddeeff", path)
            self.assertEqual(bulb_to_3bus.ip_for_mac("AA:BB:CC:DD:EE:FF", path), "192.0.2.50")
            with self.assertRaises(SystemExit):
                bulb_to_3bus.ip_for_mac("112233445566", path)
            with self.assertRaises(SystemExit):
                bulb_to_3bus.ip_for_mac("", path)

    def find(self, saved, ip, answers, moved=None):
        """find_bulb against a fake lights.json and a bulb that answers with MAC answers."""
        with tempfile.TemporaryDirectory() as tmp:
            path = self.lights(tmp, moved)
            with mock.patch.object(bulb_restore_cfg, "check_ip", lambda ip, mac: bulb_to_3bus.check_ip(ip, mac, path)), \
                    mock.patch.object(bulb_restore_cfg, "ip_for_mac", lambda mac: bulb_to_3bus.ip_for_mac(mac, path)), \
                    mock.patch.object(bulb_restore_cfg, "get_json", lambda ip, p, timeout=5: {"mac": answers}):
                return bulb_restore_cfg.find_bulb(saved, ip)

    def test_a_backup_goes_back_only_to_the_bulb_it_came_from_found_by_its_mac(self):
        saved = {**self.SAVED, "_target": {"ip": "192.0.2.5", "mac": "aabbccddeeff"}}
        self.assertEqual(self.find(saved, None, "AABBCCDDEEFF"), ("192.0.2.5", "aabbccddeeff"))
        self.assertEqual(self.find(saved, None, "aabbccddeeff", {"bulb": "192.0.2.50"}),
                         ("192.0.2.50", "aabbccddeeff"))                       # moved: still found
        for ip, answers in ((None, "112233445566"), (None, ""), ("192.0.2.8", "aabbccddeeff")):
            with self.assertRaises(SystemExit, msg=(ip, answers)):
                self.find(saved, ip, answers)

    def test_an_old_backup_without_its_mac_needs_the_address_and_the_mac_lights_json_has_there(self):
        with self.assertRaises(SystemExit):
            self.find(self.SAVED, None, "aabbccddeeff")
        self.assertEqual(self.find(self.SAVED, "192.0.2.5", "aabbccddeeff"), ("192.0.2.5", "aabbccddeeff"))
        for ip, answers in (("192.0.2.5", "112233445566"), ("192.0.2.8", "334455667788")):
            with self.assertRaises(SystemExit, msg=ip):
                self.find(self.SAVED, ip, answers)

    def test_the_power_on_settings_go_back_with_the_rest(self):
        saved = {**self.SAVED, "def": {"ps": 0, "on": True, "bri": 128}}
        self.assertEqual(bulb_restore_cfg.restore_body(saved),
                         {"hw": {"led": self.LED}, "if": {"live": saved["if"]["live"]}, "def": saved["def"]})

    def test_a_bulb_already_split_but_with_force_max_brightness_on_is_changed_again(self):
        """It keeps its three LEDs as they are; only mode 5 and force max brightness off go."""
        split = self.converted(**{"if.live.maxbri": True})
        self.assertFalse(bulb_to_3bus.is_converted(split))
        body = bulb_to_3bus.change(split)
        self.assertEqual(body["hw"]["led"], split["hw"]["led"])
        self.assertEqual(body["if"], {"live": {"maxbri": False, "dmx": {"mode": 5}}})
        self.assertEqual(bulb_to_3bus.mismatches(split, self.converted()), [])
        self.assertTrue(bulb_to_3bus.mismatches(split, split))

    def test_back_after_a_restart_only_once_its_uptime_has_started_again(self):
        """Its uptime before the restart was low (just started) or high: a bulb that hasn't restarted yet answers
        with an uptime still counting on, and isn't taken as back. Without the uptime before, never back."""
        is_back = bulb_to_3bus.is_back
        self.assertFalse(is_back(40, 35))                   # just started before: not restarted yet
        self.assertTrue(is_back(2, 35))
        self.assertFalse(is_back(90005, 90000))
        self.assertTrue(is_back(3, 90000))
        self.assertFalse(is_back(2, None))                  # not read before: can't be told
        self.assertFalse(is_back(None, 90000))

    def test_nothing_is_written_without_its_uptime_before(self):
        """Its uptime is read before the change and before a rollback: one that can't be read stops it there."""
        for ok, wrote in ((0, 0), (1, 1)):                  # (the change's read fails; the rollback's read fails)
            with self.subTest(ok=ok):
                posts, said, code, restart, save = self.main([self.SAVED, self.SAVED], "--yes", uptimes_ok=ok)
                self.assertEqual((code, len(posts), restart.call_count), ("exit", wrote, wrote))

    def test_a_restore_reads_the_uptime_before_writing_anything(self):
        """A bulb whose uptime can't be read isn't written to at all, so it can't be left half-applied."""
        saved = {**self.SAVED, "def": {"ps": 0, "on": True, "bri": 128}, "_presets": {"0": {}, "2": {"n": "x"}},
                 "_target": {"ip": "192.0.2.5", "mac": "aabbccddeeff"}}

        def unread(ip):
            raise SystemExit("its uptime couldn't be read")
        done = []
        with self.assertRaises(SystemExit):
            self.restore(saved, saved, saved["_presets"], "--yes", uptime=unread, done=done)
        self.assertEqual(done, [])
        with mock.patch.object(bulb_to_3bus, "get_json", return_value={"uptime": 900}), \
                mock.patch.object(bulb_to_3bus, "post_json") as post, \
                mock.patch.object(bulb_to_3bus, "is_back", return_value=True) as back, \
                mock.patch.object(bulb_to_3bus.time, "sleep"):
            bulb_to_3bus.restart("192.0.2.5", 40)
        post.assert_called_once()
        self.assertEqual(back.call_args.args, (900, 40))                 # told by the uptime it was given, not re-read

    def test_preset_differences_are_each_said_once(self):
        want = {"1": {"n": "a", "bri": 255, "seg": [{"id": 0}]}, "2": {"n": "b"}}
        got = {"1": {"n": "a", "bri": 128, "seg": [{"id": 0, "x": 1}], "on": True}, "3": {"n": "c"}}
        self.assertEqual(bulb_restore_cfg.preset_differences(want, got),
                         ["presets.1.bri: 128, not 255", "presets.1.on: not saved", "presets.1.seg.0.x: not saved",
                          "presets.2: missing", "presets.3: not saved"])

    def test_presets_read_back_are_compared_by_meaning(self):
        saved = {**self.SAVED, "_presets": {"0": {}, "1": {"n": "Desk warm on", "on": True, "bri": 255,
                                                           "seg": [{"id": 0, "col": [[0, 0, 0, 255]]}]}}}
        cfg = {**self.SAVED, "hw": {"led": self.LED}}
        same = {"1": {"bri": 255.0, "seg": [{"col": [[0, 0, 0, 255]], "id": 0}], "on": True, "n": "Desk warm on"}}
        self.assertFalse([b for b in bulb_restore_cfg.mismatches(saved, cfg, same) if b.startswith("presets")])
        for got in ({}, {"1": {**same["1"], "bri": 128}}, {**same, "2": {"n": "extra"}}):
            with self.subTest(got=got):
                self.assertTrue([b for b in bulb_restore_cfg.mismatches(saved, cfg, got) if b.startswith("presets")])


    def test_restart_waits_for_a_recently_started_bulb_to_start_again(self):
        uptimes = iter([30, 33, 35, 1])                     # before; still up twice; back
        clock = iter(range(0, 1000, 2))
        with mock.patch.object(bulb_to_3bus, "get_json", lambda ip, p, timeout=5: {"uptime": next(uptimes)}), \
                mock.patch.object(bulb_to_3bus, "post_json") as post, \
                mock.patch.object(bulb_to_3bus.time, "sleep"), \
                mock.patch.object(bulb_to_3bus.time, "monotonic", lambda: next(clock)):
            before = bulb_to_3bus.read_uptime("192.0.2.5")
            self.assertEqual(bulb_to_3bus.restart("192.0.2.5", before), {"uptime": 1})
        post.assert_called_once_with("192.0.2.5", "/json/state", {"rb": True})

    def test_presets_are_uploaded_as_its_own_editor_does(self):
        sent = []

        class Answer:
            def __init__(self, text):
                self.text = text

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return self.text

        def urlopen(req, timeout):
            sent.append(req)
            return Answer(b"File Uploaded!")
        presets = {"0": {}, "1": {"n": "Power on"}}
        with mock.patch.object(bulb_to_3bus.urllib.request, "urlopen", urlopen):
            bulb_to_3bus.upload_presets("192.0.2.5", presets)
        req = sent[0]
        self.assertEqual((req.full_url, req.get_method()), ("http://192.0.2.5/upload", "POST"))
        boundary = req.get_header("Content-type").split("boundary=")[1]
        self.assertIn(b'name="data"; filename="/presets.json"', req.data)
        part = req.data.split(b"\r\n\r\n", 1)[1].rsplit(f"\r\n--{boundary}--".encode(), 1)[0]
        self.assertEqual(json.loads(part), presets)
        with mock.patch.object(bulb_to_3bus.urllib.request, "urlopen", lambda req, timeout: Answer(b"PIN")):
            with self.assertRaises(OSError):
                bulb_to_3bus.upload_presets("192.0.2.5", presets)

    def test_a_restore_read_back_wrong_is_named(self):
        saved = {**self.SAVED, "def": {"ps": 0, "on": True, "bri": 128}, "_presets": {"0": {}}}
        back = json.loads(json.dumps(saved))
        back["hw"]["led"]["total"] = 1
        self.assertEqual(bulb_restore_cfg.mismatches(saved, back, {"0": {}}), [])
        for path, value, said in (("def.ps", 1, "def.ps"), ("hw.led.fps", 0, "hw.led.fps"),
                                  ("hw.led.ins.0.freq", 0, "hw.led.ins.0.freq"),
                                  ("if.live.dmx.mode", 5, "if.live.dmx.mode")):
            wrong = json.loads(json.dumps(back))
            *keys, last = path.split(".")
            d = wrong
            for k in keys:
                d = d[int(k)] if isinstance(d, list) else d[k]
            d[last] = value
            bad = bulb_restore_cfg.mismatches(saved, wrong, {"0": {}})
            self.assertEqual(len(bad), 1, (path, bad))
            self.assertTrue(bad[0].startswith(said), bad)
        self.assertEqual(bulb_restore_cfg.mismatches(saved, back, {"0": {}, "1": {}}), ["presets.1: not saved"])

    def restore(self, saved, cfg_back, presets_back, *args, uptime=None, done=None):
        """Run the restore script against a fake bulb: what it uploaded and posted (into done, if given), what it
        printed, its exit code."""
        done = [] if done is None else done

        def get(ip, path, timeout=5):
            return {"/json/cfg": cfg_back, "/presets.json": presets_back}[path]
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "saved.json"
            file.write_text(json.dumps(saved), encoding="utf-8")
            with mock.patch.object(bulb_restore_cfg, "find_bulb", return_value=("192.0.2.50", "aabbccddeeff")), \
                    mock.patch.object(bulb_restore_cfg, "get_json", get), \
                    mock.patch.object(bulb_restore_cfg, "post_json", lambda ip, p, body: done.append((ip, p, body))), \
                    mock.patch.object(bulb_restore_cfg, "upload_presets",
                                      lambda ip, presets: done.append((ip, "upload", presets))), \
                    mock.patch.object(bulb_restore_cfg, "read_uptime", uptime or (lambda ip: 7)), \
                    mock.patch.object(bulb_restore_cfg, "restart",
                                      lambda ip, before: done.append((ip, "restart", before))), \
                    mock.patch("sys.argv", ["bulb_restore_cfg.py", "--file", str(file), *args]), \
                    mock.patch("builtins.print") as said:
                code = bulb_restore_cfg.main()
        return done, " ".join(str(c.args[0]) for c in said.call_args_list), code

    def test_a_restore_puts_back_its_presets_and_power_on_settings_and_checks_them(self):
        saved = {**self.SAVED, "def": {"ps": 0, "on": True, "bri": 128}, "_presets": {"0": {}, "2": {"n": "x"}},
                 "_target": {"ip": "192.0.2.5", "mac": "aabbccddeeff"}}
        done, said, code = self.restore(saved, saved, saved["_presets"])
        self.assertEqual((done, code), ([], 0))                          # without --yes: only shown
        self.assertIn("Nothing written", said)
        done, said, code = self.restore(saved, saved, saved["_presets"], "--yes")
        self.assertEqual(done, [("192.0.2.50", "/json/cfg", bulb_restore_cfg.restore_body(saved)),  # at the address
                                ("192.0.2.50", "upload", saved["_presets"]),   # it's at now; settings, then presets
                                ("192.0.2.50", "restart", 7)])         # by its uptime read before
        self.assertEqual(code, 0)
        wrong = {**saved, "def": {"ps": 1, "on": True, "bri": 128}}
        done, said, code = self.restore(saved, wrong, {"0": {}}, "--yes")
        self.assertEqual(code, 1)
        self.assertIn("def.ps", said)
        self.assertIn("presets", said)

    def main(self, cfg_reads, *args, uptimes_ok=None):
        """Run the change script against a fake bulb: what it posted, what it printed, its exit code ("exit" if it
        stopped with SystemExit). uptimes_ok: how many uptime reads (read_uptime) answer before they fail."""
        reads = iter(cfg_reads)
        posts = []
        ups = []

        def uptime(ip):
            ups.append(ip)
            if uptimes_ok is not None and len(ups) > uptimes_ok:
                raise SystemExit("its uptime couldn't be read")
            return 50

        def get(ip, path, timeout=5):
            if path == "/presets.json":
                return {"0": {}, "1": {"n": "Power on"}}
            return next(reads) if path == "/json/cfg" else {"mac": "aabbccddeeff", "uptime": 1}
        with mock.patch.object(bulb_to_3bus, "get_json", get), \
                mock.patch.object(bulb_to_3bus, "post_json", lambda ip, path, body: posts.append((path, body))), \
                mock.patch.object(bulb_to_3bus, "restart") as restart, \
                mock.patch.object(bulb_to_3bus, "read_uptime", uptime), \
                mock.patch.object(bulb_to_3bus, "save", return_value=Path("saved.json")) as save, \
                mock.patch.object(bulb_to_3bus, "check_ip"), \
                mock.patch("sys.argv", ["bulb_to_3bus.py", "--ip", "192.0.2.5", *args]), \
                mock.patch("builtins.print") as said:
            try:
                code = bulb_to_3bus.main()
            except SystemExit:
                code = "exit"
        return posts, " ".join(str(c.args[0]) for c in said.call_args_list), code, restart, save

    def test_run_on_a_converted_bulb_it_says_so_and_writes_nothing(self):
        posts, said, code, restart, save = self.main([self.converted()], "--yes")
        self.assertEqual((posts, code), ([], 0))
        self.assertIn("already converted", said)
        restart.assert_not_called()
        save.assert_not_called()

    def test_without_yes_it_only_shows(self):
        posts, said, code, restart, save = self.main([self.SAVED])
        self.assertEqual((posts, code), ([], 0))
        save.assert_not_called()

    def test_settings_right_after_the_restart_are_kept(self):
        posts, said, code, restart, save = self.main([self.SAVED, self.converted()], "--yes")
        self.assertEqual(posts, [("/json/cfg", bulb_to_3bus.change(self.SAVED))])
        self.assertEqual((code, restart.call_count, save.call_count), (0, 1, 1))
        ip, mac, cfg, presets, _ = save.call_args.args                   # saved first: settings and presets
        self.assertEqual((ip, mac, cfg, presets),
                         ("192.0.2.5", "aabbccddeeff", self.SAVED, {"0": {}, "1": {"n": "Power on"}}))

    def test_a_backup_keeps_its_presets_power_on_settings_and_mac(self):
        cfg = {**self.SAVED, "def": {"ps": 0, "on": True, "bri": 128}}
        with tempfile.TemporaryDirectory() as tmp:
            path = bulb_to_3bus.save("192.0.2.5", "AA:BB:CC:DD:EE:FF", cfg, {"0": {}}, Path(tmp))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["def"], cfg["def"])
        self.assertEqual(saved["_presets"], {"0": {}})
        self.assertEqual(saved["_target"], {"ip": "192.0.2.5", "mac": "aabbccddeeff"})
        self.assertEqual(bulb_restore_cfg.restore_body(saved)["def"], cfg["def"])

    def test_a_bulb_that_isnt_the_one_in_lights_json_isnt_touched(self):
        with mock.patch.object(bulb_to_3bus, "check_ip", side_effect=SystemExit("not it")), \
                mock.patch.object(bulb_to_3bus, "get_json", lambda ip, p, timeout=5: {"mac": "112233445566"}), \
                mock.patch.object(bulb_to_3bus, "post_json") as post, \
                mock.patch("sys.argv", ["bulb_to_3bus.py", "--ip", "192.0.2.5", "--yes"]):
            with self.assertRaises(SystemExit):
                bulb_to_3bus.main()
        post.assert_not_called()

    def test_settings_wrong_after_the_restart_are_put_back(self):
        posts, said, code, restart, save = self.main([self.SAVED, self.converted(**{"hw.led.fps": 0})], "--yes")
        self.assertEqual(posts, [("/json/cfg", bulb_to_3bus.change(self.SAVED)),
                                 ("/json/cfg", bulb_restore_cfg.restore_body(self.SAVED))])
        self.assertEqual((code, restart.call_count), (1, 2))
        self.assertIn("fps", said)


class CompressedDay(OnAClock):
    """Follows the sun from noon to midnight in two minutes, muted, on the virtual room: every bulb on mode 5, every
    frame through the real drivers. The bulbs show the desk's whites by day and its flames by firelight, their stream
    never drops and they add no jumps of their own."""
    HOURS_A_SECOND = 0.1

    def setUp(self):
        super().setUp()
        p = mock.patch.object(drivers, "time", types.SimpleNamespace(monotonic=lambda: self.clock, time=time.time,
                                                                     sleep=time.sleep))
        p.start()
        self.addCleanup(p.stop)
        for p in (mock.patch.object(drivers, "record_bulb"), mock.patch.object(WledE131SunBulb, "_want_state")):
            p.start()
            self.addCleanup(p.stop)
        d = self.desk
        self.bulbs = [l for l in d.lights.values() if isinstance(l.driver, WledDriver) and l.profile.kind == "bulb"]
        ips = {f"192.0.2.{30 + n}": l.id for n, l in enumerate(self.bulbs)}
        self.hub = Hub(ips, {lid: "bulb" for lid in ips.values()}, {}, clock=lambda: self.clock,
                       colours={l.id: l.driver.colour for l in self.bulbs})
        self.drv = {}
        for ip, lid in ips.items():
            drv = WledE131SunBulb({**d.lights[lid].driver.cfg, "ip": ip}, sock=self.hub.udp)
            drv.online = True
            drv._json = lambda path, body=None, ip=ip: self.hub.http(ip, path, body)
            drv._on_settings(self.hub.http(ip, "json/cfg", None))       # (what the power-on setup reads)
            self.drv[lid] = drv

    def seen(self, lid) -> np.ndarray:
        """The light a virtual bulb gives (r, g, b, 0-255 each): its colour LEDs as they look and its white at its warmth."""
        m = self.hub.models[lid]
        return np.array(m.shown_rgb) + m.rgbw[3] / 255 * np.array(from_kelvin(m.white_kelvin).to_rgb(rounded=True))

    def test_noon_to_midnight(self):
        set_sun = sun.sun_times()[1]
        self.hour = 12.0
        self.start("living", "white-sun")
        d = self.desk
        whites = flames = 0
        jumps = []
        prev = {}
        while self.hour < 24.0:
            self.clock += FRAME
            self.hour = min(24.0, self.hour + self.HOURS_A_SECOND * FRAME)
            for light in self.bulbs:
                out = d.boss.output(light)
                self.drv[light.id].apply(out)
                self.hub.advance()
                m = self.hub.models[light.id]
                self.assertEqual(m.realtime, "e131", self.hour)                  # its stream never drops
                level = (out.exact if out.exact is not None else out.brightness) / 100
                if out.rgb is None:
                    whites += 1
                    self.assertEqual(m.rgbw[:3], (0, 0, 0), self.hour)
                    leds = light.driver.colour                                   # (to one step of
                    step = abs(leds.kelvin(leds.share(out.kelvin) + 1 / 255) - out.kelvin)   # its CCT)
                    self.assertAlmostEqual(m.white_kelvin, out.kelvin, delta=1.1 * step + 1, msg=self.hour)
                    self.assertAlmostEqual(m.rgbw[3], 255 * level, delta=max(1.5, 0.02 * 255 * level))
                elif out.flame:
                    flames += 1
                    r, g, b, w = m.rgbw
                    t = self.drv[light.id].translator
                    mix = t.leds(t.desk(out.rgb, out.kelvin), level, out.under, out.fade_white)   # (its translator's mix)
                    self.assertAlmostEqual(r, mix[0] * level, delta=max(1.5, 0.03 * r), msg=self.hour)
                    self.assertAlmostEqual(w, (mix[3] + mix[4]) * level, delta=max(1.5, 0.03 * w), msg=self.hour)
                    if out.under is None:
                        self.assertEqual(w, 0, self.hour)                        # a flame alone: no white
                if out.under is not None:                # handing over: the output stage's own mix is the desk's
                    t = self.drv[light.id].translator
                    mix = np.array(t.leds(t.desk(out.rgb, out.kelvin), level, out.under, out.fade_white)) * level   # (as shows())
                    k = max(out.under[0], light.driver.colour.warm)
                    want = np.array(light.driver.colour.shown(mix[:3])) + (mix[3] + mix[4]) / 255 * np.array(
                        from_kelvin(k).to_rgb(rounded=True))
                else:
                    want = (np.array(out.rgb, float) if out.rgb is not None else np.array(from_kelvin(out.kelvin).to_rgb(rounded=True))
                            ) * level
                now = (want, self.seen(light.id))
                if light.id in prev:
                    (w0, s0), (w1, s1) = prev[light.id], now
                    jumps.append(np.abs(s1 - s0).max() - np.abs(w1 - w0).max())
                prev[light.id] = now
        self.assertGreater(whites, 100)
        self.assertGreater(flames, 100)
        self.assertGreater(set_sun, 12.0)
        self.assertLess(max(jumps), 6.0)      # a frame's change on the bulb beyond the desk's own: no seams added


class SmoothnessReadsTheStream(unittest.TestCase):
    """Audit, 25 Nov: tools/bulb_smoothness.py reads the E1.31 rows the desk records; the DDP "rgbw" rows went with
    the DDP bulbs (nothing writes them, and the desk keeps one old night of recordings at most)."""

    def test_e131_rows_are_frames_and_anything_else_a_post(self):
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "lights.json").write_text(json.dumps({"lights": [{"id": "lamp", "ip": IP}]}), encoding="utf-8")
            rows = [{"t": n / 20, "ip": IP, "cmd": {"e131": [200, n, 0, 0, 0]}} for n in range(5)]
            rows.append({"t": 0.3, "ip": IP, "cmd": {"rgbw": [1, 2, 3, 4]}})
            Path(tmp, "rec.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            out = subprocess.run([sys.executable, str(root / "tools" / "bulb_smoothness.py"), "rec.jsonl"], cwd=tmp,
                                 capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("{'frame': 5, 'post': 1}", out.stdout)


if __name__ == "__main__":
    unittest.main()
