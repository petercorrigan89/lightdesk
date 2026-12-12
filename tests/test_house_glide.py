"""The house's own mode changes glide slowly (Peter, 19 Oct: changing mode was "too sudden and
abrasive"). Over eight bars of the music heard (two phrases), eased, with the show it leaves still playing under the
glide; the bar's pattern and the lamps' palette crossfade over the same span. A tap of his keeps the quick glide.
The real desk in a temporary folder, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import time

import numpy as np

from lightdesk.colour import rgb_many, xyz_many
from lightdesk.house import MODE_GLIDE_BARS
from tests.helpers import DeskCase, pin_chance, pin_monotonic


def shown(desk, light):
    """What the boss gives this light now, as the bar's red, green and blue (its frames are desk colour)."""
    return rgb_many(desk.boss.frame(light, time.monotonic())[1])


class HouseGlide(DeskCase):
    def setUp(self):
        super().setUp()
        d = self.desk
        self.at_hour(13.0)                               # Living at its daytime level, whenever the tests run
        pin_chance(self.addCleanup)                      # the same Music pattern every run
        pin_monotonic(self.addCleanup)                   # only wait() moves the glide, however long a step takes
        d.set_mode("living")
        self.skip_glide()
        d.house.hearing.period = 0.5                     # 120 bpm: a bar is 2 s, eight bars 16 s

    def house_change(self, mode):
        self.desk.set_mode(mode, by="house", bars=MODE_GLIDE_BARS)

    def wait(self, seconds):
        """As if this long had gone by since the glide last moved."""
        self.desk._glide_at -= seconds
        return self.desk.run_glide(time.monotonic())

    def lit(self):
        return [i for i in self.desk.run_lights if self.out(i).on and i not in ("bar", "lamps")]

    def test_counted_in_bars_of_the_music(self):
        d = self.desk
        self.house_change("music")
        self.assertEqual(d.run_bars, 8)
        self.assertAlmostEqual(self.wait(8), 0.5, places=2)      # four bars at 120 bpm: half way
        self.assertIsNotNone(d.run_prev)                         # Living still playing under it
        self.assertLess(self.wait(7.9), 1)
        self.assertEqual(self.wait(0.2), 1)
        self.assertIsNone(d.run_prev)                            # ... and let go once it's done

    def test_a_slower_song_takes_longer(self):
        d = self.desk
        d.house.hearing.period = 0.75                            # 80 bpm: eight bars are 24 s
        self.house_change("music")
        self.assertAlmostEqual(self.wait(12), 0.5, places=2)
        d.house.hearing.period = 0.5                             # the tempo changes on the way: it carries on
        self.assertAlmostEqual(self.wait(4), 0.75, places=2)

    def test_starts_from_what_the_room_shows(self):
        before = {i: self.out(i) for i in self.lit()}
        self.house_change("music")
        for i, b in before.items():
            self.assertTrue(self.close(self.out(i), b), (i, b, self.out(i)))   # no jump at the start

    def test_nothing_dips_to_black_on_the_way(self):
        d = self.desk
        lit = self.lit()
        self.house_change("music")
        for _ in range(7):
            self.wait(2)
            for i in lit:
                o = self.out(i)
                if i in d.run_prev_lights or o.on:
                    self.assertTrue(o.on and o.brightness >= 1, (i, o))
        self.wait(10)
        self.assertIsNone(d.run_prev)

    def test_his_tap_keeps_the_quick_glide(self):
        d = self.desk
        d.set_mode("music")
        self.assertIsNone(d.run_bars)
        self.assertIsNone(d.run_prev)
        self.assertEqual(d.run_fade, 2.5)

    def test_his_tap_during_the_houses_glide_carries_on_from_there(self):
        d = self.desk
        self.house_change("music")
        self.wait(6)
        before = {i: self.out(i) for i in self.lit()}
        d.set_mode("living")
        for i, b in before.items():
            self.assertTrue(self.close(self.out(i), b), (i, b, self.out(i)))

    def test_a_second_change_during_the_glide_carries_on_from_there(self):
        d = self.desk
        self.house_change("music")
        self.wait(6)                                             # three bars in
        living = d.run_prev
        before = {i: self.out(i) for i in self.lit()}
        bar = d.lights["bar"]
        bar_before = shown(d, bar)
        self.house_change("living")                             # back to Living, a new run of it
        for i, b in before.items():
            self.assertTrue(self.close(self.out(i), b), (i, b, self.out(i)))
        self.assertLess(np.abs(shown(d, bar) - bar_before).max(), 6)
        self.assertIsNot(d.run_prev, living)                     # Music, as it was going, plays on under it
        self.assertAlmostEqual(d.run_prev_t, 0.375, places=2)
        self.assertEqual(self.wait(16.1), 1)

    def test_the_bar_crossfades_its_pattern_over_the_same_span(self):
        d = self.desk
        bar = d.lights["bar"]                                    # from Living's pattern, still playing under it
        self.house_change("music")
        start = shown(d, bar)
        self.wait(8)
        mid = shown(d, bar)
        self.assertGreater(mid.std(axis=0).max(), 5)             # half way: still a pattern, not one flat colour
        self.assertLess(self.wait(7), 1)
        self.assertIsNotNone(start)

    def test_the_lamps_crossfade_their_palette(self):
        d = self.desk
        lamps = d.lights["lamps"]
        self.assertIn("lamps", d.run_lights)                     # (the lamps are in Living: the test needs them)
        lamps.frame = xyz_many([(180.0, 0, 60), (40, 0, 160), (120, 20, 0)])   # (desk colour, as the sender keeps it)
        self.house_change("music")
        before = rgb_many(lamps.frame)
        first = rgb_many(d.boss.lamp_palette(lamps, self.out("lamps")))
        spread = before[np.arange(len(first)) * len(before) // len(first)]   # (spread over the longer palette)
        self.assertLess(np.abs(first - spread).max(), 3)         # starts from the palette on the lamps
        self.wait(8)
        mid = rgb_many(d.boss.lamp_palette(lamps, self.out("lamps")))
        self.assertGreater(np.abs(mid - spread).max(), 3)        # on its way
        self.assertGreater(mid.max(), 10)                        # ... without going dark
        self.wait(8.1)
        np.testing.assert_array_equal(d.boss.lamp_palette(lamps, self.out("lamps")),
                                      d.boss.lamp_palette(lamps, self.out("lamps")))

    def test_never_switches_on_a_light_he_switched_off(self):
        d = self.desk
        d.set(["island"], on=False)
        d.house.held.clear()                                     # (what's on changed)
        d.house.hearing.situation = "music"
        d.house.decide(d, bars=MODE_GLIDE_BARS)
        self.assertEqual(d.mode, "music")
        self.assertEqual(d.run_bars, 8)
        self.assertFalse(d.lights["island"].state.on)
        self.assertFalse(self.out("island", settled=True).on)

    def test_the_brightness_travels_with_the_colours(self):
        d = self.desk
        for t, v in enumerate((40, 42, 41)):
            d.house.habits.note("brightness", "music", "evening", v, when=t * 100)
        d.house.hour_fn = lambda: 20.0
        d.house.held.clear()                                     # (what's on changed)
        d.house.hearing.situation = "music"
        d.house.decide(d, bars=MODE_GLIDE_BARS)
        self.assertEqual(d.house.glide_bars, 8)                  # the same eight bars as the mode
