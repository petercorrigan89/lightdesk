"""A light switched back on joins the look (Peter, 29 Oct 2026): "Yesterday, I turned the living room ceiling light off
because I was watching a show and it reflects in the TV. Later that night I turned the living room ceiling light back
on and it just went to an abrasive bright colour. Whenever a light is turned on, it should automatically be set the
same as whatever the rest of the lights are doing." Switched off from the app, a light used to leave the look and come
back at its own setting from long ago (100%, 4000 K). Now it stays in the look, dark, and fades up into it as it is
then. A bulb whose power was cut gets the look sent whole again within a couple of seconds.
The real desk in a temporary folder, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_switch_on_joins
"""
import time
import unittest

import numpy as np

from lightdesk.colour import rgb_many
from lightdesk.drivers import Driver, Output, WledDriver
from lightdesk.looks import blend
from tests.helpers import DeskCase, assert_same_output, pin_monotonic


def shown(desk, light):
    """What the boss gives this light now, as the bar's red, green and blue (its frames are desk colour)."""
    return rgb_many(desk.boss.frame(light, time.monotonic())[1])


class Case(DeskCase):
    def setUp(self):
        # That night (as on 29 Oct), on a stopped wall clock from before the desk is built: Living's day curve moves the
        # lights with the time of day while they're on, so on the real clock the other lights' levels creep between two
        # looks a moment apart.
        self.at_hour(21.0)
        super().setUp()
        pin_monotonic(self.addCleanup)                # (and a stopped fade clock: at() and show() read the same moment)

    def living(self):
        d = self.desk
        d.set_mode("living")
        d.run.start -= 100                            # (past the glide in)
        for i in d.run_lights:                        # his old hand setting, as on the Pi on 29 Oct: full, cool white
            s = d.lights[i].state
            s.brightness, s.mode, s.kelvin = 100, "white", 4000
        return d

    def at(self, lid, k):
        """The light's output k of the way (0-1) through its own fade; at 1, a moment past its end (on the stopped
        clock, now - (now - duration) can round to a hair short of the whole duration)."""
        light = self.desk.lights[lid]
        if light.fade is not None:
            light.fade.start = time.monotonic() - k * light.fade.duration - (0.01 if k >= 1 else 0.0)
        return self.desk.boss.output(light)

    def show(self, lid):
        """What the look gives this light now, switched on."""
        d = self.desk
        return d.boss.show_output(d.run, d.lights[lid], time.monotonic())


class OffAndOnFromTheApp(Case):
    def test_off_stays_in_the_look_dark_and_changes_nothing_else(self):
        d = self.living()
        others = {i: d.boss.output(d.lights[i]) for i in d.run_lights if i != "ceiling1"}
        mode_by = d.snapshot()["house"]["choices"]["mode"]["by"]
        held = set(d.house.held)
        d.set(["ceiling1"], on=False)
        self.assertIn("ceiling1", d.run_lights)
        self.assertNotIn("ceiling1", d.snapshot()["mode"]["held"])
        self.assertTrue(self.at("ceiling1", 0.0).on)            # fades out ...
        self.assertFalse(self.at("ceiling1", 1.0).on)           # ... to dark
        now = {i: d.boss.output(d.lights[i]) for i in others}
        self.assertEqual(now.keys(), others.keys())
        for i in others:
            assert_same_output(self, now[i], others[i], i)       # the others don't move
        self.assertEqual(d.snapshot()["house"]["choices"]["mode"]["by"], mode_by)   # nor the mode
        self.assertEqual(d.house.held, held)

    def test_on_fades_up_to_the_look_not_its_old_setting(self):
        d = self.living()
        d.set(["ceiling1"], on=False)
        self.at("ceiling1", 1.0)
        d.set(["ceiling1"], on=True)
        self.assertIn("ceiling1", d.run_lights)
        self.assertNotIn("ceiling1", d.snapshot()["mode"]["held"])
        first = self.at("ceiling1", 0.0)
        self.assertLessEqual(first.brightness, 2)               # from dark ...
        end = self.at("ceiling1", 1.0)
        self.assertEqual(end, self.show("ceiling1"))            # ... to the look
        self.assertIsNone(d.lights["ceiling1"].fade)
        self.assertNotEqual((end.brightness, end.kelvin), (100, 4000))   # never his old 100%, 4000 K

    def test_the_fade_up_is_smooth(self):
        d = self.living()
        d.set(["ceiling1"], on=False)
        self.at("ceiling1", 1.0)
        d.set(["ceiling1"], on=True)
        target = self.show("ceiling1")
        levels, kelvins = [], set()
        for k in np.linspace(0, 1, 41):
            out = self.at("ceiling1", k)
            self.assertTrue(out.on)
            levels.append(out.brightness)
            kelvins.add(out.kelvin)
        self.assertEqual(levels, sorted(levels))                # only up
        self.assertLessEqual(max(np.diff(levels)), max(3, target.brightness // 10))   # in small steps
        if target.kelvin is not None:
            self.assertEqual(kelvins, {target.kelvin})          # the same true white all the way up

    def test_on_again_joins_the_look_of_now(self):
        d = self.living()
        d.set(["ceiling1"], on=False)
        self.at("ceiling1", 1.0)
        d.tune_mode("living", palette="white-fire")             # the look moves on while it's off
        d.run.start -= 100
        self.assertFalse(d.boss.output(d.lights["ceiling1"]).on)    # (still off)
        d.set(["ceiling1"], on=True)
        end, look = self.at("ceiling1", 1.0), self.show("ceiling1")   # (a fire: it flickers between the two)
        self.assertTrue(end.on)
        self.assertLessEqual(abs(end.brightness - look.brightness), 1)
        self.assertEqual(d.run.engine.white_look, "white-fire")

    def test_the_house_changing_mode_while_its_off(self):
        d = self.living()
        d.set(["ceiling1"], on=False)
        d.house.held.clear()
        d.house.hearing.situation = "music"
        d.house.decide(d)
        self.assertEqual(d.mode, "music")
        self.assertFalse(d.lights["ceiling1"].state.on)         # the house never switches it on
        d.run.start -= 100
        d.run_bars, d._glide_done = None, 1.0
        self.assertFalse(d.boss.output(d.lights["ceiling1"]).on)
        d.set(["ceiling1"], on=True)
        self.assertIn("ceiling1", d.run_lights)
        end = self.at("ceiling1", 1.0)
        self.assertTrue(end.on)
        self.assertNotEqual((end.brightness, end.kelvin), (100, 4000))

    def test_on_when_already_on_changes_nothing(self):
        d = self.living()
        before = d.boss.output(d.lights["ceiling1"])
        d.set(["ceiling1"], on=True)
        self.assertIn("ceiling1", d.run_lights)
        self.assertIsNone(d.lights["ceiling1"].fade)
        self.assertEqual(d.boss.output(d.lights["ceiling1"]), before)

    def test_a_group_or_the_scope_on_off(self):
        d = self.living()
        ceiling = ["ceiling1", "ceiling2", "ceiling3"]
        d.set(ceiling, on=False)
        self.assertTrue(set(ceiling) <= d.run_lights)
        for i in ceiling:
            self.assertFalse(self.at(i, 1.0).on)
        d.set(ceiling, on=True)
        for i in ceiling:
            self.assertEqual(self.at(i, 1.0), self.show(i))

    def test_a_light_he_set_then_switched_off_rejoins(self):
        d = self.living()
        d.set(["sconceL"], hue=200, sat=80)                     # his own colour: out of the look
        self.assertNotIn("sconceL", d.run_lights)
        d.set(["sconceL"], on=False)
        self.at("sconceL", 1.0)
        d.set(["sconceL"], on=True)                             # on again: back in the look, from dark
        self.assertIn("sconceL", d.run_lights)
        self.assertLessEqual(d.boss.output(d.lights["sconceL"]).brightness, 2)
        d.run.start -= 100
        self.assertEqual(d.boss.output(d.lights["sconceL"]), self.show("sconceL"))

    def test_a_colour_or_white_is_still_his_own(self):
        d = self.living()
        d.set(["ceiling1"], kelvin=3000)
        self.assertNotIn("ceiling1", d.run_lights)
        self.assertIn("ceiling1", d.snapshot()["mode"]["held"])

    def test_the_brightness_bar_to_the_bottom_is_off(self):
        d = self.living()
        d.set(["ceiling1"], on=False, brightness=1)             # (what the scope bar sends at 0)
        self.assertFalse(d.lights["ceiling1"].state.on)

    def test_every_light_off_then_one_on_starts_the_look_on_it(self):
        d = self.living()
        d.set(d._all_ids(), on=False)                           # All off: the look stops, as before
        self.assertIsNone(d.run)
        self.assertTrue(d.house.off)
        d.set(["ceiling1"], on=True)
        self.assertIsNotNone(d.run)
        self.assertIn("ceiling1", d.run_lights)
        self.assertFalse(d.house.off)
        self.assertLessEqual(d.boss.output(d.lights["ceiling1"]).brightness, 2)   # from dark
        d.run.start -= 100
        self.assertEqual(d.boss.output(d.lights["ceiling1"]), self.show("ceiling1"))
        self.assertFalse(d.boss.output(d.lights["ceiling2"]).on)    # the rest stay off

    def test_all_on_fades_the_dark_ones_up(self):
        d = self.living()
        d.set(["ceiling1"], on=False)
        self.at("ceiling1", 1.0)
        d.all_on()
        self.assertTrue(d.lights["ceiling1"].state.on)
        self.assertLessEqual(d.boss.output(d.lights["ceiling1"]).brightness, 2)

    def test_the_room_level_leaves_out_lights_switched_off(self):
        d = self.desk
        d.tune_mode("living", palette="white-sun")
        self.living()
        d.set(["ceiling1"], on=False)
        bases = d._room_bases()
        self.assertEqual(bases["ceiling1"], 0.0)

    def test_the_bar_fades_up_from_dark(self):
        d = self.living()
        bar = d.lights["bar"]
        d.set(["bar"], on=False)
        bar.frame = np.zeros((bar.driver.pixels, 3))
        self.at("bar", 1.0)
        d.set(["bar"], on=True)
        self.at("bar", 0.0)
        start = shown(d, bar)
        self.assertLess(np.abs(start).max(), 0.5)
        self.at("bar", 0.5)
        mid = shown(d, bar)
        self.at("bar", 0.999)
        end = shown(d, bar)
        self.assertGreater(np.abs(end).max(), np.abs(mid).max())
        self.assertGreater(np.abs(mid).max(), 0)

    def test_the_lamps_fade_their_palette_up(self):
        d = self.living()
        lamps = d.lights["lamps"]
        d.set(["lamps"], on=False)
        self.at("lamps", 1.0)
        np.testing.assert_array_equal(d.boss.lamp_palette(lamps, d.boss.output(lamps)), np.zeros((1, 3)))
        lamps.frame = np.zeros((1, 3))
        d.set(["lamps"], on=True)
        start = rgb_many(d.boss.lamp_palette(lamps, self.at("lamps", 0.0)))
        self.assertLess(np.abs(start).max(), 0.5)
        lamps.fade.start -= 100
        end = rgb_many(d.boss.lamp_palette(lamps, d.boss.output(lamps)))
        self.assertGreater(end.max(), 0)


class Whites(unittest.TestCase):
    def test_fading_a_white_from_or_to_off_stays_white(self):
        white = Output(True, 40, kelvin=2700)
        up = blend(Output(False, 1, rgb=(0, 0, 0)), white, 0.5)
        self.assertEqual(up.kelvin, 2700)
        self.assertIsNone(up.rgb)
        down = blend(white, Output(False, 1, rgb=(0, 0, 0)), 0.5)
        self.assertEqual(down.kelvin, 2700)


class PowerCut(Case):
    """A wall switch or a power cut: the bulb comes back at its own power-on setting. When its check sees it answering
    again the desk forgets what it last sent, and the output tick sends every light its frame every tick anyway, so
    the bulb joins the look again at the next one."""

    def test_answering_again_sends_everything(self):
        d = self.desk
        light = d.lights["ceiling3"]
        light.last_sent = Output(True, 30, kelvin=2700)
        light.driver.on_reconnect()                # what its check calls when it answers again
        self.assertIsNone(light.last_sent)

    def test_the_bulbs_stay_on_the_stream(self):
        # WLED goes back to its own state 2.5 s after the stream stops; every tick sends it a frame, far inside that.
        d = self.desk
        for name in ("ceiling1", "island"):
            self.assertIsInstance(d.lights[name].driver, WledDriver)
            self.assertGreaterEqual(d.lights[name].profile.rate, 20)

    def test_a_steady_light_is_sent_every_tick(self):
        d = self.desk

        class Fake(Driver):
            def __init__(self):
                super().__init__({})
                self.sent = []

            def apply(self, out, lap=lambda stage: None):
                self.sent.append(out)

        light = d.lights["ceiling1"]
        light.driver.sock.close()                    # (the WLED driver it replaces had its own socket open)
        light.driver = Fake()
        light.state.on, light.state.brightness = True, 30
        others = [l for l in d.lights.values() if l is not light]
        for l in others:
            l.driver.online = False                  # (only this one is sent: no real light is contacted)
        rate = light.profile.rate
        for k in range(int(0.3 * rate) + 1):
            d.outputs.tick(1000.0 + k / rate)
        self.assertEqual(len(light.driver.sent), int(0.3 * rate) + 1)   # every tick, nothing changed
        self.assertEqual(len({(o.on, o.brightness) for o in light.driver.sent}), 1)


if __name__ == "__main__":
    unittest.main()
