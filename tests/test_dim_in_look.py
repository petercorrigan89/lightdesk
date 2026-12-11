"""A light dimmed by hand keeps following the look (Peter, 5 Nov 2026): he turned the living room ceiling down, and "it
just stayed like that. As everything else moved with the sun and turned to fire, it just stayed white, even when
changing palettes." A brightness alone now sets the light's level in the look: the level it really shows, below or
above its place in the look up to 100% (Peter, 8 Nov 2026: the island light up for writing; test_lift_above_the_look
has more), at that many times the look's level (its trim). A colour or white of his own still holds the light until he
changes it back. Reset all brings every light back in step.
The real desk in a temporary folder, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_dim_in_look
"""
import time
import unittest

from lightdesk import dimmer

from tests.helpers import DeskCase, pin_monotonic


class Case(DeskCase):
    def setUp(self):
        super().setUp()
        # 19:00, whenever the tests run: the ceiling well below 90% in Living's look (at midday it is 90%, so 90 would
        # be no lift), and before the firelight late at night lifts what a light shows above its level in the look
        # (_look_levels is before the flicker), past the trim's tolerance here
        self.at_hour(19.0)
        pin_monotonic(self.addCleanup)                # a stopped fade clock: level() reads where a glide is, not how long a step took

    def living(self):
        d = self.desk
        d.set_mode("living")
        d.run.start -= 100                            # (past the glide in)
        return d

    def level(self, lid):
        d = self.desk
        out = d.boss.show_output(d.run, d.lights[lid], time.monotonic())
        return out.exact


class Dimming(Case):
    def test_it_stays_in_the_look_at_the_level_he_set(self):
        d = self.living()
        full = self.level("ceiling1")
        want = max(1, round(full * 0.4))
        d.set(["ceiling1"], brightness=want)
        self.assertIn("ceiling1", d.run_lights)
        self.assertLessEqual(abs(self.level("ceiling1") - want), 1)
        self.assertAlmostEqual(d.lights["ceiling1"].trim, want / full, delta=0.6 / full)

    def test_it_glides_there(self):
        d = self.living()
        light = d.lights["ceiling1"]
        was = d.boss.output(light).exact
        self.assertGreater(abs(was - 40), 5)                          # (a real step down from where it was)
        d.set(["ceiling1"], brightness=40)
        fade = light.fade
        self.assertIsNotNone(fade)
        self.assertLessEqual(abs(d.boss.output(light).exact - was), 1)    # it starts from the level it was showing ...
        fade.start -= fade.duration / 2
        half = d.boss.output(light).exact
        self.assertLess(min(was, 40) + 1, half)                       # ... is on its way half way through ...
        self.assertLess(half, max(was, 40) - 1)
        fade.start -= fade.duration
        self.assertLessEqual(abs(self.level("ceiling1") - 40), 1)     # ... and ends at the level he set

    def test_a_new_palette_or_the_house_keeps_it_in_the_look_and_dimmed(self):
        d = self.living()
        d.set(["ceiling1"], brightness=max(1, round(self.level("ceiling1") * 0.4)))
        trim = d.lights["ceiling1"].trim
        self.assertLess(trim, 1)
        d.set_mode("theatre", by="house")
        self.assertIn("ceiling1", d.run_lights)
        self.assertEqual(d.lights["ceiling1"].trim, trim)

    def test_the_other_lights_are_untouched(self):
        d = self.living()
        d.set(["ceiling1"], brightness=40)
        self.assertEqual(d.lights["ceiling2"].trim, 1.0)

    def test_the_app_shows_its_real_level(self):
        d = self.living()
        other = dimmer.shown(self.level("ceiling2"))
        d.set(["ceiling1"], brightness=90)
        lights = {l["id"]: l for l in d.snapshot(include_palettes=False)["lights"]}
        self.assertEqual(lights["ceiling1"]["brightness"], dimmer.shown(90))
        self.assertGreater(lights["ceiling1"]["share"], 100)              # above its place in the look
        self.assertEqual(lights["ceiling2"]["brightness"], other)          # the level it shows, not 100
        self.assertEqual(lights["ceiling2"]["share"], 100)

    def test_dragged_to_the_bottom_it_is_off_but_in_the_look(self):
        d = self.living()
        d.set(["ceiling1"], on=False, brightness=1)
        self.assertFalse(d.lights["ceiling1"].state.on)
        self.assertIn("ceiling1", d.run_lights)

    def test_a_restart_keeps_it(self):
        d = self.living()
        d.set(["ceiling1"], brightness=90)
        trim = d.lights["ceiling1"].trim
        self.assertEqual(d._state_dict()["trims"], {"ceiling1": trim})


class HisOwnColour(Case):
    def test_a_white_of_his_own_holds_the_light(self):
        d = self.living()
        d.set(["island"], brightness=90, kelvin=4000)
        self.assertNotIn("island", d.run_lights)
        self.assertEqual(d.lights["island"].state.brightness, 90)

    def test_brightness_on_a_light_held_that_way_stays_its_own(self):
        d = self.living()
        d.set(["island"], kelvin=4000)
        d.set(["island"], brightness=30)
        self.assertNotIn("island", d.run_lights)
        self.assertEqual(d.lights["island"].state.brightness, 30)


class ResetAll(Case):
    def test_every_light_comes_back_in_step(self):
        d = self.living()
        d.set(["ceiling1"], brightness=40)
        d.set(["island"], kelvin=4000)
        d.set(["ceiling2"], on=False)
        d.reset_all()
        for i in d._all_ids():
            self.assertIn(i, d.run_lights, i)
            self.assertTrue(d.lights[i].state.on, i)
            self.assertEqual(d.lights[i].trim, 1.0, i)
        self.assertEqual(d.mode, "living")

    def test_it_leaves_the_mode_master_and_palette_alone(self):
        d = self.living()
        d.set_master(55)
        palette = d.palette
        d.reset_all()
        self.assertEqual((d.mode, d.master, d.palette), ("living", 55, palette))

    def test_with_everything_off_it_does_nothing(self):
        d = self.living()
        d.set(d._all_ids(), on=False)
        d.reset_all()
        self.assertFalse(any(d.lights[i].state.on for i in d._all_ids()))


if __name__ == "__main__":
    unittest.main()
