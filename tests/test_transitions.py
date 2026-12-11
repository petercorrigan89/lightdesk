"""The smoothness pass (18 Oct 2026): transitions that jumped now glide, with the same looks at either end.
The real desk in a temporary folder, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import asyncio
import time
import unittest
from unittest import mock

import numpy as np

from lightdesk import desk as desk_mod
from lightdesk.audio import Features
from lightdesk.colour import rgb_many, xyz_many
from lightdesk.engine import Engine
from lightdesk.house import House
from lightdesk.translate import dark_behind_art
from tests.helpers import DeskCase, close_sockets, pin_monotonic


def shown(desk, light):
    """What the boss gives this light now, as the bar's red, green and blue (its frames are desk colour)."""
    return rgb_many(desk.boss.frame(light, time.monotonic())[1])


class LivingAndTheatreGlide(DeskCase):
    """Living and Theatre used to jump to a new palette, white or scene: the colours are worked out from the palette
    as it is now, and a scene's levels too. Now they glide there from what's on show (1.5 s), as Music's colours do."""

    def test_a_new_palette_glides_in(self):
        d = self.desk
        red = d.save_palette("Reds", ["Primary Red (L106)", "Primary Red (L106)"])
        blue = d.save_palette("Blues", ["Deep Blue (L120)", "Deep Blue (L120)"])
        d.tune_mode("living", palette=red)
        d.set_mode("living")
        self.skip_glide()
        before = self.out("sconceL")
        d.tune_mode("living", palette=blue)
        self.assertTrue(self.close(self.out("sconceL"), before), (before, self.out("sconceL")))   # no jump
        self.skip_glide()
        after = self.out("sconceL")
        self.assertGreater(after.rgb[2], after.rgb[0])                                            # ... to blue

    def test_editing_the_palette_on_show_glides(self):
        d = self.desk
        pid = d.save_palette("Mine", ["Primary Red (L106)", "Primary Red (L106)"])
        d.tune_mode("living", palette=pid)
        d.set_mode("living")
        self.skip_glide()
        before = self.out("sconceL")
        d.save_palette("Mine", ["Primary Green (L139)", "Primary Green (L139)"], pid)
        self.assertTrue(self.close(self.out("sconceL"), before))
        self.skip_glide()
        self.assertGreater(self.out("sconceL").rgb[1], self.out("sconceL").rgb[0])

    def test_a_scene_change_glides(self):
        d = self.desk
        d.set_mode("theatre", scene="casual")
        self.skip_glide()
        lit = {i: self.out(i) for i in d.run_lights if self.out(i).on}
        d.tune_mode("theatre", scene="movie")
        now = {i: self.out(i) for i in lit}
        self.assertTrue(all(o.on for o in now.values()), now)          # nothing snaps off
        self.skip_glide()
        self.assertTrue(any(not self.out(i).on for i in lit))          # ... Movie's dark room, after the glide

    def test_music_keeps_its_own_glides(self):
        d = self.desk
        d.set_mode("music")
        self.skip_glide()
        start = d.run.start
        d.tune_mode("music", palette=d.save_palette("Reds", ["Primary Red (L106)", "Primary Red (L106)"]))
        self.assertEqual(d.run.start, start)                           # the engine glides Music's colours itself


class AllOnGlides(DeskCase):
    def test_all_on_after_the_brightness_went_to_zero(self):
        """The show kept running in the dark (brightness at 0): All on used to snap the room straight back on."""
        d = self.desk
        d.tune_mode("living", palette="white-sun", by="house")   # (the look All on comes back to: house.home)
        d.set_mode("living")
        self.skip_glide()
        lit = self.out("ceiling1").brightness
        d.set_master(0)
        d.all_on()
        self.assertLessEqual(self.out("ceiling1").brightness, 2)
        self.skip_glide()
        self.assertEqual(self.out("ceiling1").brightness, lit)

    def test_all_on_leaves_the_rooms_outside_all_alone(self):
        """All on is every light in All: a bedroom or office light (rooms kept out of All) was switched on too."""
        d = self.desk
        d.lights["island"].room = "Bedroom"
        d.set(["island"], on=False)
        d.set(d._all_ids(), on=False)
        d.all_on()
        self.assertFalse(d.lights["island"].state.on)
        self.assertFalse(self.out("island", settled=True).on)


class BarCrossfades(DeskCase):
    """The light bar used to drop to one flat colour when a show started or stopped, then fade: its pattern now
    crossfades into what comes next."""

    def setUp(self):
        super().setUp()
        pin_monotonic(self.addCleanup)          # the fades move only when a test moves them, however busy the computer

    def pattern(self):
        n = self.desk.lights["bar"].driver.pixels
        return xyz_many([(200.0, 0.0, 80.0) if i % 2 else (0.0, 0.0, 0.0) for i in range(n)])   # (desk colour)

    def test_a_new_mode_starts_from_the_pattern_on_the_bar(self):
        d = self.desk
        d.set_mode("living")
        self.skip_glide()
        bar = d.lights["bar"]
        bar.frame = self.pattern()
        d.set_mode("music")
        self.assertLess(np.abs(shown(d, bar) - rgb_many(bar.frame)).max(), 3)   # the pattern that was there, not one colour
        self.skip_glide()
        own = np.full((bar.driver.pixels, 3), 7.0)
        with mock.patch.object(d.boss, "_pattern", return_value=own):
            np.testing.assert_array_equal(d.boss.frame(bar, time.monotonic())[1], dark_behind_art(bar.profile, own))   # then the show's own

    def test_leaving_the_show_starts_from_the_pattern(self):
        d = self.desk
        d.set_mode("living")
        self.skip_glide()
        bar = d.lights["bar"]
        bar.frame = self.pattern()
        d.set(["bar"], on=False)                                       # switched off by hand: a 0.6 s fade, in the look
        self.assertLess(np.abs(shown(d, bar) - rgb_many(bar.frame)).max(), 3)
        bar.fade.start -= 0.6 * 0.98
        self.assertLess(np.abs(shown(d, bar)).max(), 1)                # ... to dark
        bar.fade.start -= 100
        self.assertFalse(self.out("bar").on)
        self.assertIsNone(bar.fade)                                    # (the fade ends)
        self.assertFalse(shown(d, bar).any())                          # (dark in the look: the bar is sent off)

    def test_the_lamps_fade_their_palette_not_one_colour(self):
        d = self.desk
        d.set_mode("living")
        self.skip_glide()
        lamps = d.lights["lamps"]
        lamps.frame = xyz_many([(180.0, 0, 60), (40, 0, 160), (120, 20, 0)])   # (desk colour, as the sender keeps it)
        d.set(["lamps"], on=False)
        self.assertLess(np.abs(rgb_many(d.boss.faded_frame(lamps)) - rgb_many(lamps.frame)).max(), 3)


class Restart(DeskCase):
    """A restart (a deploy) picks the show up where it was: on the lights that were in it, gliding on from what the
    bulbs say they show."""

    def restart(self):
        d = self.desk
        d._save_state_now()
        d2 = desk_mod.Desk(d.config_path)
        self.addCleanup(close_sockets, d2)
        self.addCleanup(d2._let_go)         # (only its start is tested: never stopped, so its hold on live.py is let go)
        for light in d2.lights.values():
            light.driver.start = mock.AsyncMock()
        d2.tv.run = mock.AsyncMock()

        async def run():
            with mock.patch.object(desk_mod.Desk, "_relocate", mock.AsyncMock()), \
                    mock.patch.object(desk_mod.Desk, "_read_initial_states", mock.AsyncMock()), \
                    mock.patch.object(desk_mod.Desk, "_keep_finding", mock.AsyncMock()), \
                    mock.patch.object(d2.outputs, "start"):
                await d2.start()
                await asyncio.sleep(0)
        asyncio.run(run())
        return d2

    def test_all_off_by_hand_stays_off_after_a_restart(self):
        d = self.desk
        d.set_mode("living")
        d.set(d._all_ids(), on=False)
        d2 = self.restart()
        self.assertIsNone(d2.run)
        self.assertFalse(any(d2.boss.output(d2.lights[i]).on for i in d2._all_ids()))
        self.assertEqual(d2.mode, "living")
        self.assertTrue(d2.house.off)

    def test_a_light_set_aside_stays_aside(self):
        d = self.desk
        d.set_mode("living")
        d.set(["island"], on=False)
        d2 = self.restart()
        self.assertFalse(d2.lights["island"].state.on)      # still off (in the look, dark)
        self.assertFalse(d2.boss.output(d2.lights["island"]).on)
        self.assertIn("ceiling1", d2.run_lights)

    def test_the_show_comes_back(self):
        self.desk.set_mode("music")
        d2 = self.restart()
        self.assertEqual(d2.mode, "music")
        self.assertEqual(d2.run_lights, set(d2._all_ids()))


class HisChoicesOnly(DeskCase):
    """Peter, 18 Oct: "when going to and making personal choices in the app, nothing should change without the person
    changing it ... If a human is controlling it, let the human control it ... And then have the house take back over
    when and how are appropriate." All on is the way to switch everything back on."""

    def test_choosing_a_mode_leaves_lights_he_switched_off_off(self):
        d = self.desk
        d.set_mode("living")
        d.set(["island"], on=False)
        d.set(["sconceL"], hue=200, sat=80)                  # a colour of his own: still on
        d.set_mode("music")
        self.skip_glide()
        self.assertIn("island", d.run_lights)                # (in the look, dark: switched on, it joins it)
        self.assertFalse(self.out("island", settled=True).on)
        self.assertIn("sconceL", d.run_lights)               # choosing the mode takes his coloured light back in

    def test_choosing_a_mode_with_everything_off_lights_nothing(self):
        d = self.desk
        d.set_mode("living")
        d.set(d._all_ids(), on=False)                        # All off
        d.set_mode("music")
        self.assertIsNone(d.run)
        self.assertEqual(d.mode, "music")                    # his choice, kept for when he switches on
        self.assertFalse(any(self.out(i, settled=True).on for i in d._all_ids()))
        self.assertTrue(d.house.off)

    def test_the_house_leaves_his_lights_alone_when_the_situation_changes(self):
        d = self.desk
        d.set_mode("living", by="house", whole=True)
        d.set(["island"], on=False)
        d.set(["sconceL"], hue=200, sat=80)
        d.house.held.clear()                                 # (as when what's on changes)
        d.house.hearing.situation = "music"
        d.house.decide(d)
        self.assertEqual(d.mode, "music")
        d.run_bars, d._glide_done = None, 1.0                # (past the house's glide)
        self.skip_glide()
        self.assertNotIn("sconceL", d.run_lights)            # his colour stays his ...
        self.assertFalse(self.out("island", settled=True).on)   # (the island in the look, dark)
        d.house_release()                                    # ... until he lets the house decide again
        self.assertIn("sconceL", d.run_lights)
        self.assertFalse(self.out("island", settled=True).on)   # (which never switches a light on)
        d.all_on()                                           # All on: everything
        self.assertTrue(d.mode_whole())
        self.assertIn("island", d.run_lights)

    def test_the_house_doesnt_take_over_his_own_lights(self):
        d = self.desk
        d.set(d._all_ids(), hue=30, sat=60)                  # every light set by hand, no mode
        d.house.held.clear()
        d.house.hearing.situation = "music"
        d.house.decide(d)
        self.assertIsNone(d.run)

    def _night(self):
        d = self.desk
        d.tune_mode("living", palette="velvet-bloom")
        clock = {"t": 23 * 3600.0}
        d.house.clock = lambda: clock["t"]
        d.house.hour_fn = lambda: (clock["t"] / 3600) % 24
        d.house.hearing.situation = "quiet"
        d.set_mode("living")
        return clock

    def test_choosing_a_mode_in_the_morning_isnt_waking_up(self):
        d = self.desk
        clock = self._night()
        d.set_master(0)                                      # off with the brightness overnight
        clock["t"] = (24 + 7) * 3600.0
        d.set_mode("music")
        self.assertIsNone(d.house.waking)
        self.assertEqual(d.palette, "velvet-bloom")
        self.assertEqual(d.master, 0)                        # still off: he hasn't switched on

    def test_the_brightness_up_in_the_morning_isnt_waking_up(self):
        d = self.desk
        clock = self._night()
        d.set_master(0)
        clock["t"] = (24 + 7) * 3600.0
        d.set_master(55)
        self.assertIsNone(d.house.waking)
        self.assertEqual(d.palette, "velvet-bloom")
        self.assertEqual(d.master, 55)

    def test_all_on_in_the_morning_is_waking_up(self):
        d = self.desk
        clock = self._night()
        d.set_master(0)
        clock["t"] = (24 + 7) * 3600.0
        d.all_on()
        self.assertIsNotNone(d.house.waking)
        self.assertEqual(d.palette, "white-sun")


class WakingUpRise(unittest.TestCase):
    """The house's brightness glides (2 bars; waking up 16, from 15% to 80%) set off and settle gently, in whole
    steps of 1% at most, instead of starting and stopping at full speed."""

    def test_eased(self):
        house = House(None, lambda: 7.0)
        desk = mock.Mock(master=15, full_master=15)

        def set_master(v, by=None):
            desk.master = desk.full_master = v
        desk.set_master = set_master
        house.master_goal, house.master_from, house.master_now, house.glide_bars = 80.0, 15.0, None, 16
        levels = []
        for _ in range(400):                        # 40 s of ticks; 16 bars at 120 bpm is 32 s
            house._glide(0.1, desk)
            levels.append(desk.master)
        self.assertEqual(levels[-1], 80)
        self.assertTrue(all(0 <= b - a <= 1 for a, b in zip([15] + levels, levels)))
        self.assertLess(levels[29] - 15, 0.1 * 65)       # the first 3 s: well under a straight line's share
        self.assertGreater(levels[159] - 15, 0.5 * 65 - 1)   # half way by half time
        self.assertEqual(levels[319], 80)                # there after 16 bars


class ChordLean(unittest.TestCase):
    """In Living and Theatre a chord change leans the colours on a touch: spread over about a beat now, not one jump."""

    def test_spread_over_a_beat(self):
        e = Engine({"a": 0}, {"a": (0.5, 0.5)}, {"a": "wall"}, None, lambda: 20.0, 0.0)
        e.configure(mode="living", colours=[(255, 0, 0), (0, 0, 255)])
        e.excitement = 1.0
        f = Features()
        e.drift_push = 0.02
        steps = []
        for _ in range(40):
            was = e.phase
            e._drift(0.025, f)
            steps.append((e.phase - was) % 1.0)
        self.assertLess(max(steps), 0.003)                  # no frame takes the whole 0.02
        drifted = 40 * 0.025 * 0.02 * (0.6 + 0.8 * e.swell)            # the slow drift itself, over the second
        self.assertGreater(sum(steps) - drifted, 0.85 * 0.02)              # most of the lean spent within a second
        self.assertLess(sum(steps) - drifted, 0.02 + 1e-9)


if __name__ == "__main__":
    unittest.main()
