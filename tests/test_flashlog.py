"""The flash log (lightdesk/flashlog.py): one line for each sudden colour change a light is sent (the bulbs, the bar
and the lamps, through the one detector), with its run-up and
the desk's situation, so a flash Peter sees can be named. A line for a jump of JUMP or more on an LED or the dimmer,
a white-to-colour swap or a blink of dark (against the bulb's last lit frame); nothing for firelight's flicker, a
glide, or a day of Follows the sun (the sunset handover included) through the real drivers. A jump the desk asked
while the music or the colour test drives the light is intended: counted once a minute, never a line or a use of the
caps; one it didn't ask (a hold, a fresh stream, dark though asked light, a swap of the same kind asked) is a line
whatever drives the light. At most PER_MINUTE lines
a minute and PER_HOUR an hour, said once; the file rolls over, is never more than 4 MB, and comes back after a failure; logs/flash_log.off turns it off. Only the house's desk arms it.

Nothing is written outside a temporary folder; no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_flashlog
"""
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from lightdesk import drivers, flashlog, sun
from lightdesk.colour import xyz_many
from lightdesk.drivers import Output, WispDriver, WledDriver, WledE131SunBulb, WledStrip
from lightdesk.flashlog import BLIP, GAP, JUMP, MAKE_EVERY, PER_HOUR, PER_MINUTE, FlashLog, many, scales
from lightdesk.recording import Capture
from tests.helpers import FRAME, OnAClock
from tests.test_e131 import Sock
from tests.test_e131_mode5 import CFG


class Lines:
    """Stands in for the log's Capture: always on, keeps the lines it's given."""
    def __init__(self):
        self.on, self.lines = True, []

    def write(self, data):
        self.lines.append(json.loads(data))

    def stop(self):
        self.on = False


def log_for_test() -> tuple[FlashLog, Lines]:
    cap = Lines()
    fl = FlashLog(cap)
    fl.arm()
    return fl, cap


BULB = types.SimpleNamespace(ip="192.0.2.20")
WARM = (0, 0, 0, 255, 40)            # the white LEDs alone
FLAME = (255, 90, 10, 0, 0)          # the colour LEDs alone


class Detects(unittest.TestCase):
    def setUp(self):
        self.fl, self.cap = log_for_test()
        self.t = 100.0

    def send(self, dim, leds, out=None, path="frame"):
        self.t += 0.025
        self.fl.sent(BULB, dim, leds, out, path, self.t)

    def test_a_jump_of_jump_on_one_led_is_a_line_and_one_less_is_not(self):
        self.send(200, (200, 80, 10, 30, 0))
        self.send(200, (200, 80, 10, 30 + JUMP - 1, 0))
        self.assertEqual(self.cap.lines, [])
        self.send(200, (200, 80 + JUMP, 10, 30 + JUMP - 1, 0))
        (line,) = self.cap.lines
        self.assertEqual(line["why"], f"leds {JUMP}")
        self.assertEqual((line["ip"], line["dim"], line["leds"], line["path"]),
                         (BULB.ip, 200, [200, 80 + JUMP, 10, 30 + JUMP - 1, 0], "frame"))

    def test_a_jump_on_the_dimmer_is_a_line(self):
        self.send(100, FLAME)
        self.send(100 + JUMP, FLAME)
        self.assertEqual([l["why"] for l in self.cap.lines], [f"dimmer {JUMP}"])

    def test_white_to_colour_in_one_frame_is_a_line_however_small_and_back_again(self):
        self.send(10, (0, 0, 0, 5, 0))
        self.send(10, (5, 0, 0, 0, 0))
        self.send(10, (0, 0, 0, 5, 0))
        self.assertEqual([l["why"] for l in self.cap.lines], ["swap white to colour", "swap colour to white"])

    def test_through_a_mix_of_white_and_colour_is_no_swap(self):
        for n in range(21):                           # a crossfade, a twentieth of the way each frame
            f = n / 20
            self.send(200, tuple(round(w * (1 - f) + c * f) for w, c in zip(WARM, FLAME)))
        self.assertEqual(self.cap.lines, [])

    def dark(self, seconds):
        for _ in range(round(seconds / 0.025)):
            self.send(0, (0, 0, 0, 0, 0))

    def test_off_and_on_again_as_it_was_is_no_line(self):
        self.dark(0.1)
        self.send(200, FLAME)
        self.dark(BLIP)
        self.send(1, (0, 0, 0, 0, 0))                     # (on at no level is dark too)
        self.send(200, FLAME)
        self.dark(0.1)
        self.assertEqual(self.cap.lines, [])

    def test_a_dark_blip_between_lit_frames_is_a_line(self):
        self.send(200, FLAME)
        self.dark(0.05)
        self.send(200, FLAME)
        self.assertEqual([l["why"] for l in self.cap.lines], ["dark 75 ms"])

    def test_a_driver_made_afresh_while_its_light_is_dark_still_sees_the_blip(self):
        self.send(200, FLAME)
        self.dark(0.05)
        self.t += 0.025
        self.fl.sent(types.SimpleNamespace(ip=BULB.ip), 200, FLAME, None, "frame", self.t)   # (a reload's new driver)
        self.assertEqual([l["why"] for l in self.cap.lines], ["dark 75 ms"])

    def test_a_swap_with_dark_between_is_still_a_swap(self):
        self.send(200, WARM)
        self.dark(0.5)
        self.send(200, FLAME)
        self.assertEqual([l["why"] for l in self.cap.lines], ["swap white to colour, leds 255"])

    def test_trouble_in_the_log_never_stops_a_send_and_is_said_once(self):
        self.fl._write = lambda *a, **k: 1 / 0
        with self.assertLogs("lightdesk", "ERROR") as said:
            for _ in range(3):
                self.send(200, WARM)
                self.send(200, FLAME)
        self.assertEqual(len(said.records), 1)

    def test_frames_further_apart_than_gap_arent_compared(self):
        self.send(200, WARM)
        self.t += GAP
        self.send(200, FLAME)
        self.assertEqual(self.cap.lines, [])

    def test_each_bulb_is_compared_with_its_own_last_frame(self):
        other = types.SimpleNamespace(ip="192.0.2.21")
        self.send(200, FLAME)
        self.fl.sent(other, 200, WARM, None, "frame", self.t)
        self.send(200, FLAME)
        self.assertEqual(self.cap.lines, [])

    def test_the_line_has_the_last_two_seconds_oldest_first_and_what_was_asked(self):
        for n in range(120):                         # 3 s of a slow flicker
            self.send(200, (200, 80 + n % 3, 10, 0, 0))
        out = Output(True, 80, rgb=(255.0, 100.0, 12.345), kelvin=2500, flame=0.5, under=(2700.4, 0.25))
        self.send(200, (200, 140, 10, 0, 0), out)
        (line,) = self.cap.lines
        ring = line["ring"]
        self.assertEqual(ring[-1], [0, 200, 200, 140, 10, 0, 0])
        self.assertTrue(1975 <= ring[0][0] <= 2000)
        self.assertIn(len(ring), (80, 81))
        self.assertEqual([r[0] for r in ring], sorted((r[0] for r in ring), reverse=True))
        self.assertEqual(line["out"], {"on": True, "brightness": 80, "rgb": [255.0, 100.0, 12.3], "kelvin": 2500,
                                       "flame": 0.5, "under": [2700, 0.25]})

    def test_the_desk_is_asked_only_for_a_line_and_its_trouble_never_stops_one(self):
        asked = []
        self.fl.desk = types.SimpleNamespace(flash_driver=lambda driver, now: None,
                                             flash_context=lambda driver, now: asked.append(driver) or {"mode": "living"})
        self.send(200, FLAME)
        self.send(200, (255, 91, 10, 0, 0))
        self.assertEqual(asked, [])
        self.send(200, WARM)
        self.assertEqual(asked, [BULB])
        self.assertEqual(self.cap.lines[-1]["desk"], {"mode": "living"})
        self.fl.desk.flash_context = lambda driver, now: 1 / 0
        with self.assertLogs("lightdesk", "ERROR") as said:
            self.send(200, FLAME)
            self.send(200, WARM)
        self.assertEqual(len(said.records), 1)                       # said once
        self.assertEqual(len(self.cap.lines), 3)
        self.assertNotIn("desk", self.cap.lines[-1])


RED, PINK = Output(True, 80, rgb=(255, 0, 0)), Output(True, 80, rgb=(255, 60, 120))
WHITE = Output(True, 80, kelvin=2700)


class Intended(unittest.TestCase):
    """The music (or the colour test) drives the light: the jumps it asks are counted, not lines."""
    def setUp(self):
        self.fl, self.cap = log_for_test()
        self.driver = "music"
        self.fl.desk = types.SimpleNamespace(flash_driver=lambda driver, now: self.driver,
                                             flash_context=lambda driver, now: {"mode": "music"})
        self.t = 100.0

    def send(self, dim, leds, out, path="frame"):
        self.t += 0.025
        self.fl.sent(BULB, dim, leds, out, path, self.t)

    def lines(self):
        return [l for l in self.cap.lines if "why" in l]

    def test_the_musics_jumps_are_counted_once_a_minute_and_never_use_the_caps(self):
        for n in range(2 * PER_MINUTE):
            self.send(200, WARM if n % 2 else FLAME, WHITE if n % 2 else RED)       # a swap asked, every frame
            self.send(200, (255, 200, 120, 0, 0) if n % 2 else FLAME, PINK if n % 2 else RED)
        self.assertEqual(self.lines(), [])
        self.driver = None                                    # the music stops: a jump now is a finding
        self.send(200, FLAME, RED)
        self.send(200, (255, 200, 120, 0, 0), PINK)
        self.assertEqual([(l["why"], l["asked"]) for l in self.lines()], [("leds 110", True)] * 2)
        self.fl.situation({"mode": "living"}, self.t + 61)      # the minute is up
        (counted,) = [l for l in self.cap.lines if l.get("event") == "intended"]
        self.assertEqual(counted["jumps"], {"music": 3 * PER_MINUTE - 1})      # (3 jumps every 2 rounds)
        self.fl.situation({"mode": "living"}, self.t + 122)
        self.assertEqual(sum(l.get("event") == "intended" for l in self.cap.lines), 1)   # (none in a quiet minute)

    def test_a_hold_or_a_fresh_stream_is_a_line_even_in_the_music(self):
        self.send(200, FLAME, RED)
        self.send(200, WARM, None, "hold")
        self.send(200, FLAME, RED, "frame, stream started afresh")
        self.assertEqual([(l["why"], l["asked"]) for l in self.lines()],
                         [("swap colour to white, leds 255", False), ("swap white to colour, leds 255", False)])

    def test_a_swap_the_music_didnt_ask_is_a_line(self):
        self.send(200, FLAME, RED)
        self.send(200, WARM, PINK)                            # a colour asked, the white LEDs sent
        self.assertEqual([l["why"] for l in self.lines()], ["swap colour to white, leds 255"])
        self.send(200, FLAME, RED)
        self.send(200, WARM, Output(True, 80, rgb=(255, 0, 0), under=(2700, 0.5)))   # a blend: not a swap asked
        self.assertEqual(len(self.lines()), 3)

    def test_dark_the_desk_didnt_ask_is_a_line_dark_it_asked_is_counted(self):
        self.send(200, FLAME, RED)
        self.send(1, (0, 0, 0, 0, 0), Output(True, 1, rgb=(255, 0, 0)))    # light asked, none sent
        self.send(200, FLAME, RED)
        self.assertEqual([l["why"] for l in self.lines()], ["dark 50 ms"])
        self.send(0, (0, 0, 0, 0, 0), Output(False, 0))                    # dark asked
        self.send(200, FLAME, RED)
        self.send(0, (0, 0, 0, 0, 0), Output(True, 50, rgb=(0, 0, 0)))     # on, but black asked: dark asked
        self.send(200, FLAME, RED)
        self.assertEqual(len(self.lines()), 1)
        self.fl.situation({}, self.t + 61)
        self.assertEqual([l["jumps"] for l in self.cap.lines if l.get("event") == "intended"], [{"music": 2}])

    def test_longer_dark_is_a_line_only_when_the_desk_asked_light_all_through(self):
        self.send(200, FLAME, RED)
        for _ in range(20):                                                 # half a second, light asked all through
            self.send(1, (0, 0, 0, 0, 0), Output(True, 1, rgb=(255, 0, 0)))
        self.send(200, FLAME, RED)
        self.assertEqual([l["why"] for l in self.lines()], ["dark 525 ms"])
        self.send(0, (0, 0, 0, 0, 0), Output(False, 0))                    # off asked, then a fade up from dark
        for _ in range(19):
            self.send(1, (0, 0, 0, 0, 0), Output(True, 1, rgb=(255, 0, 0)))
        self.send(200, FLAME, RED)
        self.assertEqual(len(self.lines()), 1)

    def test_a_hold_of_a_dark_frame_hides_no_unasked_dark(self):
        """Review, 7 Dec: a hold (out None) of the dark frame counted as dark asked, so the unasked dark before it
        was never a line."""
        self.send(200, FLAME, RED)
        for _ in range(10):                                                 # light asked, none sent
            self.send(1, (0, 0, 0, 0, 0), Output(True, 1, rgb=(255, 0, 0)))
        self.send(0, (0, 0, 0, 0, 0), None, "hold")                         # the same dark again
        self.send(200, FLAME, RED)
        self.assertEqual([l["why"] for l in self.lines()], ["dark 300 ms"])

    def test_a_light_with_no_id_and_no_address_is_still_noted(self):
        """Review, 7 Dec: the lamps' wisp has no ip; with no id in its settings, every send raised inside the guard."""
        wisp = types.SimpleNamespace(cfg={"port": "/dev/ttyACM0"})
        self.fl.sent(wisp, 255, FLAME, None, "frame", self.t)
        self.fl.sent(types.SimpleNamespace(cfg={}), 255, FLAME, None, "frame", self.t)
        self.assertFalse(self.fl._failed)
        self.assertIn("/dev/ttyACM0", self.fl.rings)
        self.assertIn("SimpleNamespace", self.fl.rings)

    def test_the_colour_tests_steps_are_counted(self):
        self.driver = "colour test"
        self.send(255, (255, 0, 0, 0, 0), Output(True, 100, raw=(255, 0, 0, 0, 0)), "colour test")
        self.send(255, (0, 0, 0, 255, 0), Output(True, 100, raw=(0, 0, 0, 255, 0)), "colour test")
        self.assertEqual(self.lines(), [])

    def test_the_desks_trouble_makes_it_a_line(self):
        self.fl.desk.flash_driver = lambda driver, now: 1 / 0
        with self.assertLogs("lightdesk", "ERROR"):
            self.send(200, FLAME, RED)
            self.send(200, (255, 200, 120, 0, 0), PINK)
        self.assertEqual(len(self.lines()), 1)


class Firelight(unittest.TestCase):
    def test_a_flicker_bigger_than_the_pis_own_isnt_a_line(self):
        """The Pi's firelight (25 Nov capture, 9 bulbs): LED steps of 7 at most and the dimmer's 14. Twice that
        every frame is still no line."""
        fl, cap = log_for_test()
        for n in range(4000):
            s = 1 if n % 2 else -1
            fl.sent(BULB, 120 + 14 * s, (255, 70 + 7 * s, 5, 30 - 7 * s, 0), None, "frame", 100 + n * 0.025)
        self.assertEqual(cap.lines, [])


class Paced(unittest.TestCase):
    """Bulbs that flash together are all logged, but their lines are made one a MAKE_EVERY, so no tick makes many."""

    def test_a_burst_is_made_one_a_frame_in_order_with_its_own_moment(self):
        fl, cap = log_for_test()
        bulbs = [types.SimpleNamespace(ip=f"10.0.0.{n}") for n in range(11)]
        for b in bulbs:
            fl.sent(b, 200, WARM, None, "frame", 100.0)
        for b in bulbs:                                 # all swap in the same tick, unasked
            fl.sent(b, 200, FLAME, None, "frame", 100.025)
        self.assertEqual(len(cap.lines), 1)             # the first at once; the rest wait their turn
        t = 100.025
        for _ in range(10):
            t += MAKE_EVERY + 0.001
            fl.sent(bulbs[0], 200, FLAME, None, "frame", t)   # (no jump: only makes what's waiting)
        self.assertEqual([l["ip"] for l in cap.lines], [b.ip for b in bulbs])
        self.assertTrue(all(l["ring"][-1][0] == 0 and len(l["ring"]) == 2 for l in cap.lines))  # its own moment

    def test_the_house_frame_writes_what_waits_and_keeps_the_order(self):
        fl, cap = log_for_test()
        bulbs = [types.SimpleNamespace(ip=f"10.0.0.{n}") for n in range(3)]
        for b in bulbs:
            fl.sent(b, 200, WARM, None, "frame", 100.0)
        for b in bulbs:
            fl.sent(b, 200, FLAME, None, "frame", 100.025)
        fl.situation({"power": False}, 100.03)          # the lights go off: no more sends
        self.assertEqual([l.get("ip", l.get("event")) for l in cap.lines], ["10.0.0.0"])
        fl.situation({"power": False}, 100.031 + MAKE_EVERY)
        fl.situation({"power": False}, 100.032 + 2 * MAKE_EVERY)
        self.assertEqual([l.get("ip", l.get("event")) for l in cap.lines],
                         ["10.0.0.0", "10.0.0.1", "10.0.0.2", "started"])


class Capped(unittest.TestCase):
    def test_past_per_minute_lines_are_dropped_said_once_and_counted_when_the_minute_is_up(self):
        fl, cap = log_for_test()
        t = 100.0
        with self.assertLogs("lightdesk", "INFO") as said:
            for n in range(PER_MINUTE + 51):
                t += 0.1
                fl.sent(BULB, 200, WARM if n % 2 else FLAME, None, "frame", t)
            fl.situation({"mode": "music"}, t)                    # (never dropped)
            fl.situation({"mode": "music"}, t + 61)              # the minute is up
        self.assertEqual(sum("why" in l for l in cap.lines), PER_MINUTE)
        self.assertEqual([l["event"] for l in cap.lines if "event" in l], ["started", "dropped"])
        self.assertEqual((cap.lines[-1]["lines"], cap.lines[-1]["limit"]), (50, "a minute"))
        self.assertEqual([r.levelname for r in said.records], ["WARNING", "INFO"])
        fl.sent(BULB, 200, FLAME, None, "frame", t + 61.1)
        fl.sent(BULB, 200, WARM, None, "frame", t + 61.2)
        self.assertIn("why", cap.lines[-1])                      # lines again in the new minute


class CappedByTheHour(unittest.TestCase):
    def test_past_per_hour_lines_are_dropped_said_once(self):
        fl, cap = log_for_test()
        t = 100.0
        with self.assertLogs("lightdesk", "INFO") as said:
            for _minute in range(PER_HOUR // PER_MINUTE + 2):
                for n in range(PER_MINUTE):
                    t += 0.1
                    fl.sent(BULB, 200, WARM if n % 2 else FLAME, None, "frame", t)
                t += 61 - PER_MINUTE * 0.1
        self.assertEqual(sum("why" in l for l in cap.lines), PER_HOUR)
        self.assertEqual([r.levelname for r in said.records], ["WARNING", "INFO"])
        fl.situation({}, t)
        self.assertEqual([l["limit"] for l in cap.lines if l.get("event") == "dropped"], ["an hour"] * 2)   # (two minutes past it)
        fl.sent(BULB, 200, FLAME, None, "frame", t + 3600)
        fl.sent(BULB, 200, WARM, None, "frame", t + 3600.1)
        self.assertIn("why", cap.lines[-1])                      # lines again in the next hour


class Situation(unittest.TestCase):
    def test_switched_off_it_forgets_and_comes_back_with_started(self):
        fl, cap = log_for_test()
        fl.situation({"power": True}, 1.0)
        fl.sent(BULB, 200, FLAME, None, "frame", 1.01)
        fl.sent(BULB, 200, WARM, None, "frame", 1.02)              # waiting its turn
        fl.forget()
        fl.situation({"power": True}, 2.0)
        self.assertEqual([l.get("event", "line") for l in cap.lines], ["started", "line", "started"])

    def test_a_line_when_it_changes_and_none_while_it_doesnt(self):
        fl, cap = log_for_test()
        fl.situation({"power": True, "mode": "living"}, 1.0)
        fl.situation({"power": True, "mode": "living"}, 1.1)
        fl.situation({"power": False, "mode": "living"}, 1.2)
        self.assertEqual([(l["event"], l["power"]) for l in cap.lines], [("started", True), ("situation", False)])


class TheBulbsSends(unittest.TestCase):
    """WledE131SunBulb shows the log each frame that went on the wire, with the way it went."""

    def setUp(self):
        self.fl, self.cap = log_for_test()
        for p in (mock.patch.object(drivers, "FLASH", self.fl), mock.patch.object(drivers, "record_bulb"),
                  mock.patch.object(WledE131SunBulb, "_want_state")):
            p.start()
            self.addCleanup(p.stop)
        self.drv = WledE131SunBulb(dict(CFG), sock=Sock())

    def test_the_path_each_frame_took(self):
        self.drv.apply(Output(True, 100, kelvin=2700))
        self.drv.apply(Output(True, 100, rgb=(255.0, 80.0, 0.0), flame=1.0))
        self.drv.apply(Output(True, 100, raw=(0, 0, 255, 0, 0)))
        self.drv.apply(Output(True, 100, kelvin=2700))
        self.drv._wire = None                                      # (as _resend leaves it)
        self.drv._resend_last()
        self.drv.apply(Output(True, 100, rgb=(255.0, 80.0, 0.0), flame=1.0))
        self.fl.write_waiting()                                    # (sent faster than lines are made)
        self.assertEqual([l["path"] for l in self.cap.lines],
                         ["frame", "colour test", "frame", "frame"])     # (the hold resent the same: no line)
        self.assertTrue(all(l["out"] is not None for l in self.cap.lines))

    def test_the_hold_and_a_restart_are_named(self):
        self.drv.apply(Output(True, 100, kelvin=2700))
        self.drv._frame = self.drv.frame(Output(True, 100, rgb=(255.0, 80.0, 0.0), flame=1.0))
        self.drv._resend_last()
        self.drv._wire = None
        self.drv.apply(Output(True, 100, kelvin=2700))
        self.fl.write_waiting()
        self.assertEqual([(l["path"], l["out"]) for l in self.cap.lines][0], ("hold", None))
        self.assertEqual(self.cap.lines[1]["path"], "frame, stream started afresh")

    def test_a_frame_that_didnt_go_isnt_shown_and_off_nothing_is(self):
        sent = []
        self.fl.sent = lambda *a, **k: sent.append(a)
        out = Output(True, 100, kelvin=2700)
        self.drv.apply(out)
        self.drv.apply(out)                                        # the same bytes inside keep_alive: not sent
        self.assertEqual(len(sent), 1)
        self.cap.on = False
        self.drv.apply(Output(True, 50, kelvin=2700))
        self.assertEqual(len(sent), 1)


class OnTheWallClock:
    """time.monotonic as these tests set it (the drivers and the log read the one clock)."""
    def __init__(self, case):
        self.t = 100.0
        p = mock.patch.object(flashlog.time, "monotonic", lambda: self.t)
        p.start()
        case.addCleanup(p.stop)


class ManyInOne(unittest.TestCase):
    """flashlog.many: a light of many LEDs or colours, in the log's one shape (dimmer, five LEDs)."""

    def test_the_mean_of_each_channel_rounded_up_in_its_place(self):
        rgb = scales(("red", "green", "blue"))
        self.assertEqual(many([(255, 0, 0), (0, 0, 0)], rgb), (255, (128, 0, 0, 0, 0)))
        self.assertEqual(many([(0, 0, 1)] + [(0, 0, 0)] * 107, rgb), (255, (0, 0, 1, 0, 0)))   # one lit LED keeps it lit
        self.assertEqual(many([(0, 0, 0, 9)], scales(("red", "green", "blue", "white"))), (255, (0, 0, 0, 9, 0)))
        self.assertEqual(many(np.zeros(108 * 3), rgb), (0, (0, 0, 0, 0, 0)))
        self.assertEqual(many([], rgb), (0, (0, 0, 0, 0, 0)))
        self.assertEqual(many([(67, 0, 0)], scales(("red", "green", "blue"), (134.0, 134.0, 134.0))),
                         (255, (128, 0, 0, 0, 0)))                # on the bulbs' scale: half its brightest

    def test_the_bars_frame_as_numpy_gives_what_the_same_rows_give_as_python(self):
        rows = np.random.default_rng(3).integers(0, 256, (108, 5)).astype(float)
        five = scales(drivers.LED_NAMES, (200.0, 180.0, 255.0, 120.0, 90.0))
        self.assertEqual(many(rows.ravel(), five), many(rows.tolist(), five))
        self.assertEqual(many(rows[:7].ravel(), five), many(rows[:7].tolist(), five))   # (another length: its own ones)


class TheBarsSends(unittest.TestCase):
    """WledStrip shows the log each frame that went on the wire, measured across its LEDs; whether the desk asked
    light comes from its frame, so music's black beat is dark asked, not a blip."""

    def setUp(self):
        self.fl, self.cap = log_for_test()
        self.clock = OnTheWallClock(self)
        for p in (mock.patch.object(drivers, "FLASH", self.fl), mock.patch.object(WledStrip, "_want_state")):
            p.start()
            self.addCleanup(p.stop)
        self.bar = WledStrip({"id": "bar", "name": "Light bar", "ip": "192.0.2.1", "pixels": 108}, mock.Mock())
        self.bar._record = mock.Mock()

        def push(data, dtype):
            self.bar._wire = data
            return True
        self.bar._push = push
        self.out = Output(True, 100)

    def show(self, rgb, n=108, after=0.025):
        self.clock.t += after
        frame = xyz_many([rgb] * n + [(0, 0, 0)] * (108 - n))
        self.bar.send_frame(frame, on=True, out=self.out)

    def test_a_jump_of_the_whole_bar_is_a_line_with_its_name(self):
        self.show((60, 20, 5))
        self.show((60, 20, 5))
        self.show((255, 255, 255))
        self.fl.write_waiting()
        self.assertEqual([l["path"] for l in self.cap.lines], ["frame"])
        line = self.cap.lines[0]
        self.assertEqual((line["light"], line["ip"]), ("bar", "192.0.2.1"))
        self.assertIn("leds", line["why"])
        self.assertEqual(line["leds"][3:], [0, 0])               # no white on the bar: it can't swap

    def test_a_stretch_jumping_is_seen_and_a_twinkle_isnt(self):
        self.show((0, 0, 0), n=0)
        self.show((40, 40, 40))
        self.show((40, 40, 40))
        frame = xyz_many([(255, 255, 255)] + [(40, 40, 40)] * 107)      # one LED: under JUMP on the mean
        self.clock.t += 0.025
        self.bar.send_frame(frame, on=True, out=self.out)
        self.fl.write_waiting()
        self.assertEqual(self.cap.lines, [])
        frame = xyz_many([(255, 255, 255)] * 30 + [(40, 40, 40)] * 78)
        self.clock.t += 0.025
        self.bar.send_frame(frame, on=True, out=self.out)
        self.fl.write_waiting()
        self.assertEqual(len(self.cap.lines), 1)

    def test_a_black_beat_the_desk_asked_is_no_blip_and_one_it_didnt_is(self):
        self.show((80, 30, 10))
        self.show((0, 0, 0), n=0)                                 # the desk's frame all black: dark asked
        self.show((80, 30, 10), after=BLIP + 0.1)
        self.fl.write_waiting()
        self.assertEqual(self.cap.lines, [])
        self.bar._send(np.zeros((108, 3)), "frame", self.out, True)   # dark though the desk asked light
        self.clock.t += BLIP + 0.1
        self.show((80, 30, 10))
        self.fl.write_waiting()
        self.assertEqual(len(self.cap.lines), 1)
        self.assertIn("dark", self.cap.lines[0]["why"])

    def test_trouble_working_out_its_scales_never_stops_the_frame(self):
        """Review, 7 Dec: the bar's scales were worked out outside the log's guard, after the frame went, so a fault
        there reached the frame tick."""
        self.bar._flash_scales = mock.Mock(side_effect=ValueError)
        with self.assertLogs("lightdesk", "ERROR"):
            self.show((60, 20, 5))
        self.assertIsNotNone(self.bar.last_frame)

    def test_trouble_measuring_its_frame_never_stops_the_send_and_is_said_once(self):
        with mock.patch.object(flashlog, "many", side_effect=ValueError),                 self.assertLogs("lightdesk", "ERROR") as said:
            for n in range(3):
                self.show((80, 30 + n, 10))
        self.assertEqual(self.bar._record.call_count, 3)
        self.assertEqual(len(said.records), 1)

    def test_the_hold_is_named(self):
        self.show((80, 30, 10))
        self.bar._hold = self.bar._bytes(np.tile((255, 255, 255), (108, 1)))
        self.clock.t += 0.025
        self.bar._resend_last()
        self.fl.write_waiting()
        self.assertEqual([(l["path"], l["out"]) for l in self.cap.lines], [("hold", None)])


class TheLampsSends(unittest.TestCase):
    """WispDriver shows the log each palette it hands the lamps: a new one is 'frame', the same one again 'hold'."""

    def setUp(self):
        self.fl, self.cap = log_for_test()
        self.clock = OnTheWallClock(self)
        p = mock.patch.object(drivers, "FLASH", self.fl)
        p.start()
        self.addCleanup(p.stop)
        self.lamps = WispDriver({"id": "lamps", "level": 1.0})
        self.lamps.ser = object()
        self.wrote = []

        def write(palette):
            self.wrote.append(palette)
            self.lamps.last_time = self.clock.t
        self.lamps._write = write
        self.out = Output(True, 100)

    def paint(self, *rgbs, after=0.025):
        self.clock.t += after
        self.lamps.send_frame(xyz_many(list(rgbs)), out=self.out)

    def test_a_palette_jump_is_a_line_and_its_resend_a_hold(self):
        self.paint((60, 20, 5), (40, 10, 0))
        self.paint((255, 255, 255), (255, 255, 255), after=5.0)   # still: compared across the lamps' own resend
        self.paint((255, 255, 255), (255, 255, 255), after=drivers.WispDriver.RESEND)
        self.fl.write_waiting()
        self.assertEqual(len(self.wrote), 3)
        self.assertEqual(len(self.cap.lines), 1)
        line = self.cap.lines[0]
        self.assertEqual((line["light"], line["path"]), ("lamps", "frame"))
        self.assertNotIn("ip", line)
        seen = [r[0] for r in self.fl.rings["lamps"]]
        self.assertEqual(len(seen), 3)

    def test_trouble_measuring_its_palette_never_stops_the_send_and_is_said_once(self):
        with mock.patch.object(flashlog, "many", side_effect=ValueError),                 self.assertLogs("lightdesk", "ERROR") as said:
            for n in range(3):
                self.paint((80, 30 + n, 10))
        self.assertEqual(len(self.wrote), 3)
        self.assertEqual(len(said.records), 1)

    def test_a_send_while_disconnected_leaves_the_next_one_new(self):
        self.paint((80, 30, 10))
        self.lamps.ser = None
        with self.assertRaises(ConnectionError):
            self.paint((255, 255, 255))
        self.lamps.ser = object()
        self.paint((255, 255, 255), after=5.0)
        self.fl.write_waiting()
        self.assertEqual(len(self.wrote), 2)
        self.assertEqual([l["path"] for l in self.cap.lines], ["frame"])

    def test_all_black_is_dark_asked(self):
        self.paint((80, 30, 10))
        self.paint((0, 0, 0))
        self.paint((80, 30, 10), after=BLIP + 0.1)
        self.fl.write_waiting()
        self.assertEqual(self.cap.lines, [])
        self.assertEqual(self.fl.dark_asked, set())               # (cleared by the lit palette after)


class OnlyLooks(unittest.TestCase):
    """The log only watches: its look at the colour test never lets the test go (that's the tick's), a strip's raw
    levels don't trip it, and its own trouble is said again a minute later if it's still there."""
    def test_the_colour_tests_look_lets_nothing_go(self):
        from lightdesk.colourtest import ColourTest
        ct = ColourTest(clock=lambda: 0.0)
        ct.show({"bar": Output(True, 50, rgb=(255, 0, 0))}, None, 1.0)
        late = 1000.0
        self.assertIsNone(ct.holds("bar", late))
        self.assertTrue(ct.held)                                   # still held: only output lets it go
        self.assertIsNone(ct.output("bar", late))
        self.assertFalse(ct.held)

    def test_a_strips_raw_levels_ask_no_kind(self):
        self.assertIsNone(flashlog._asks(Output(True, 50, raw=(255, 0, 0))))
        self.assertEqual(flashlog._asks(Output(True, 50, raw=(0, 0, 0, 255, 40))), "white")

    def test_trouble_is_said_again_next_minute(self):
        fl, cap = log_for_test()
        fl.desk = types.SimpleNamespace(flash_driver=mock.Mock(side_effect=RuntimeError("x")),
                                        flash_context=mock.Mock(side_effect=RuntimeError("x")))
        with self.assertLogs("lightdesk", "ERROR") as said:
            fl.desk_trouble()
            fl.desk_trouble()
            fl.situation({"mode": "living"}, 0.0)
            fl.desk_trouble()
            fl.situation({"mode": "living"}, 61.0)
            fl.desk_trouble()
        self.assertEqual(len(said.records), 3)                    # once, then once each new minute


class TheFile(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.flag, self.out = self.dir / "f.off", self.dir / "f.jsonl"

    def test_on_with_no_flag_and_off_with_it(self):
        cap = Capture(self.flag, self.out, binary=False, off=True)
        self.assertIsNotNone(cap.open_file(0.0))
        self.flag.touch()
        self.assertIsNone(cap.open_file(1.0))
        self.flag.write_text("5", encoding="utf-8")               # off until a time: past it, on again
        with mock.patch("lightdesk.recording.time.time", return_value=6.0), \
                self.assertLogs("lightdesk", "INFO") as said:
            self.assertIsNotNone(cap.open_file(2.0))
        self.assertIn("f.off: its time is up, so it is removed", said.output[0])
        self.assertFalse(self.flag.exists())
        cap.file.close()

    def test_it_rolls_over_keeping_three_and_never_grows_past_four_files(self):
        cap = Capture(self.flag, self.out, binary=False, limit=1000, off=True, keep=3)
        for n in range(40):
            f = cap.open_file(float(n))
            f.write(f"{n:03d}" + "x" * 296 + "\n")
            f.flush()
        cap.file.close()
        names = sorted(p.name for p in self.dir.iterdir())
        self.assertEqual(names, ["f.jsonl", "f.jsonl.1", "f.jsonl.2", "f.jsonl.3"])
        self.assertLess(sum(p.stat().st_size for p in self.dir.iterdir()), 4 * 1300)
        firsts = [int((self.dir / n).read_text(encoding="utf-8")[:3]) for n in reversed(names[1:])] + \
                 [int(self.out.read_text(encoding="utf-8")[:3])]
        self.assertEqual(firsts, sorted(firsts))                  # .3 the oldest, the live file the newest

    def test_after_a_failed_write_it_tries_again_a_minute_later(self):
        cap = Capture(self.flag, self.out, binary=False, limit=1000, off=True, keep=3)
        cap.open_file(0.0)
        with self.assertLogs("lightdesk", "WARNING"):
            cap.failed(OSError("card gone"))
        self.assertIsNone(cap.open_file(Capture.RETRY - 1))
        self.assertIsNotNone(cap.open_file(Capture.RETRY))
        cap.file.close()

    def test_a_roll_that_fails_is_said_and_it_stops_till_the_retry(self):
        self.out.write_text("x" * 2000, encoding="utf-8")
        cap = Capture(self.flag, self.out, binary=False, limit=1000, off=True, keep=3)
        with mock.patch.object(Path, "replace", side_effect=OSError("busy")), \
                self.assertLogs("lightdesk", "WARNING") as said:
            self.assertIsNone(cap.open_file(0.0))
            self.assertIsNone(cap.open_file(1.0))                 # no second try (and no second warning) this minute
        self.assertEqual(len(said.output), 2)                      # couldn't roll, then already full: once each
        self.assertIsNotNone(cap.open_file(Capture.RETRY))        # rolled once it could
        cap.file.close()

    def test_a_file_that_fills_and_cant_roll_is_tried_once(self):
        cap = Capture(self.flag, self.out, binary=False, limit=1000, off=True, keep=3)
        cap.open_file(0.0).write("x" * 1000)
        with mock.patch.object(Path, "replace", side_effect=OSError("busy")),                 self.assertLogs("lightdesk", "WARNING") as said:
            self.assertIsNone(cap.open_file(1.0))
        self.assertEqual(sum("Couldn't roll" in o for o in said.output), 1)

    def test_a_full_file_left_from_before_is_rolled_not_stopped(self):
        self.out.write_text("x" * 2000, encoding="utf-8")
        cap = Capture(self.flag, self.out, binary=False, limit=1000, off=True, keep=3)
        self.assertIsNotNone(cap.open_file(0.0))
        cap.file.close()
        self.assertEqual((self.dir / "f.jsonl.1").stat().st_size, 2000)

    def test_the_real_one_is_off_by_flag_rolls_at_1_mb_and_keeps_3(self):
        cap = flashlog.FLASH.capture
        self.assertEqual((cap.flag.name, cap.out.name, cap.off, cap.LIMIT, cap.keep),
                         ("flash_log.off", "flash_log.jsonl", True, 1024 ** 2, 3))


class OnlyTheHouse(unittest.TestCase):
    def test_nothing_here_arms_it(self):
        """Tests and benches never write the repo's logs/: only __main__ arms it, and only for the house's desk."""
        self.assertFalse(flashlog.FLASH.armed)
        self.assertFalse(flashlog.FLASH.on)
        src = (Path(flashlog.__file__).parent / "__main__.py").read_text(encoding="utf-8")
        self.assertIn("    if house:             # the house's desk alone keeps the flash log", src)


class TheDesksSide(OnAClock):
    def test_the_situation_and_a_lines_context(self):
        self.start("living", "white-sun")
        d = self.desk
        light = next(l for l in d.lights.values() if l.profile.kind == "bulb")
        s = d.flash_situation(self.clock)
        self.assertEqual(s, {"power": True, "mode": "living", "scene": d.theatre_scene, "palette": "white-sun",
                             "look": None, "colour_test": False, "sun_test": False,
                             "sound": d.house.hearing.situation, "music": d.house.hearing.is_music})
        c = d.flash_context(light.driver, self.clock)
        self.assertEqual((c["light"], c["layer"], c["mode"], c["master"]), (light.id, "default", "living", 100))
        self.assertIn("sun_hour", c)
        self.assertNotIn("glide", c)                               # (start() let the glide in finish)
        self.assertEqual(d.flash_context(object(), self.clock)["light"], None)

    def test_what_drives_a_light_in_jumps(self):
        self.start("living", "white-sun")
        d = self.desk
        light = next(l for l in d.lights.values() if l.profile.kind == "bulb")
        d.house.hearing.is_music = False
        self.assertIsNone(d.flash_driver(light.driver, self.clock))        # Living's day: smooth by design
        d.house.hearing.is_music = True
        self.assertIsNone(d.flash_driver(light.driver, self.clock))        # still Living's: music doesn't drive it
        with mock.patch.object(d.boss, "layer", return_value="scenes"):
            self.assertEqual(d.flash_driver(light.driver, self.clock), "music")
            d.house.hearing.is_music = False
            self.assertIsNone(d.flash_driver(light.driver, self.clock))
        self.assertIsNone(d.flash_driver(object(), self.clock))
        with mock.patch.object(d.colour_test, "holds", return_value=Output(True, 50, raw=(255, 0, 0, 0, 0))):
            self.assertEqual(d.flash_driver(light.driver, self.clock), "colour test")
        d.house.hearing.is_music = False

    def test_lines_waiting_their_turn_are_written_when_the_desk_stops(self):
        fl, cap = log_for_test()
        with mock.patch("lightdesk.desk.FLASH", fl):
            self.start("living", "white-sun")
            fl.desk = self.desk                                    # (as Desk.start does)
            fl._pending.append({"t": "x", "event": "waiting"})
            self.desk._let_go()
        self.assertIn({"t": "x", "event": "waiting"}, cap.lines)
        self.assertIsNone(fl.desk)

    def test_a_change_of_mode_or_power_is_a_line_from_the_house_frame(self):
        fl, cap = log_for_test()
        with mock.patch("lightdesk.desk.FLASH", fl):
            self.start("living", "white-sun")
            self.desk.house_frame(self.clock)
            self.desk.set_master(0, by="test")
            self.desk.house_frame(self.clock + 0.1)
        self.assertEqual([(l["event"], l["power"]) for l in cap.lines][-2:], [("started", True), ("situation", False)])


class ADay(OnAClock):
    """Follows the sun from noon to midnight (sunset's white-to-firelight handover included), every frame of every
    bulb through the real drivers: not one line. Run at 360 times real speed, so every change is far steeper than
    the house sees: no line here means none from the plan itself."""
    HOURS_A_SECOND = 0.1

    def test_noon_to_midnight_writes_nothing(self):
        fl, cap = log_for_test()
        for p in (mock.patch.object(drivers, "FLASH", fl), mock.patch.object(drivers, "record_bulb"),
                  mock.patch.object(WledE131SunBulb, "_want_state")):
            p.start()
            self.addCleanup(p.stop)
        bulbs = [l for l in self.desk.lights.values() if isinstance(l.driver, WledDriver) and l.profile.kind == "bulb"]
        drv = {l.id: WledE131SunBulb({**l.driver.cfg, "ip": f"192.0.2.{30 + n}"}, sock=Sock())
               for n, l in enumerate(bulbs)}
        self.assertGreater(sun.sun_times()[1], 12.0)
        self.hour = 12.0
        self.start("living", "white-sun")
        frames, handing_over = 0, 0
        while self.hour < 24.0:
            self.clock += FRAME
            self.hour = min(24.0, self.hour + self.HOURS_A_SECOND * FRAME)
            for light in bulbs:
                out = self.desk.boss.output(light)
                drv[light.id].apply(out)
                frames += 1
                handing_over += out.under is not None
        self.assertGreater(frames, 10000)
        self.assertGreater(handing_over, 100)                        # (the sunset handover was in it)
        self.assertEqual([(l["ip"], l["why"], round(self.hour, 2)) for l in cap.lines], [])


if __name__ == "__main__":
    unittest.main()
