"""Follows the sun, by day and by firelight (Peter, 19 Oct 2026): brightness and warmth follow the sun by day; after
sunset the room is firelit and burns down to embers, in Living and in Theatre, with a gentle flicker. No lights
contacted.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import time
import zlib
import unittest
from datetime import date
from unittest import mock

import numpy as np

from lightdesk import fire, sun
from lightdesk.colour import rgb_many, xyz_many
from lightdesk.engine import Engine
from lightdesk.zones import fixture_zones
from lightdesk.scenes import DAY_DEFAULTS, describe_living, describe_theatre, living_targets, theatre_targets
from tests.helpers import DeskCase, PLACE

DAY = date(2026, 10, 19)            # the day firelight was asked for: sunset 18:13 at the tests' PLACE
MOUNTS = {"c": "ceiling", "w": "wall", "f": "floor", "t": "table"}


class AtPlace(unittest.TestCase):
    def setUp(self):
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        self.rise, self.set = sun.sun_times(DAY)

    def at(self, hour, mount="wall", day=None):
        return fire.living(hour, mount, day or DAY_DEFAULTS, when=DAY)


class ByDay(AtPlace):
    def test_brightest_round_midday_at_his_day_level(self):
        noon = max(self.at(h / 4)[0] for h in range(40, 60))
        self.assertAlmostEqual(noon, 100 * DAY_DEFAULTS["day"] * 0.8, delta=1.0)      # the lamps' day share
        self.assertAlmostEqual(self.at(13.2, "ceiling")[0], 100 * DAY_DEFAULTS["day"], delta=1.0)

    def test_easing_down_through_the_afternoon_with_the_sun(self):
        levels = [self.at(h)[0] for h in (13.5, 14.5, 15.5, 16.5, 17.5)]
        self.assertEqual(levels, sorted(levels, reverse=True))
        self.assertGreater(levels[0] - levels[-1], 10)
        # His day level is the top: half of it gives half the light at midday.
        half = dict(DAY_DEFAULTS, day=0.45, evening=0.3)
        self.assertAlmostEqual(self.at(13.2, "wall", half)[0], 0.5 * self.at(13.2)[0], delta=0.5)

    def test_warmth_as_before_by_day(self):
        for h in (10, 13, 16):
            self.assertAlmostEqual(self.at(h)[1], sun.sun_kelvin(h, DAY), delta=1)

    def test_follows_the_sun_not_the_clock(self):
        # At 19:30 in midsummer the sun is still up: daylight white. In October it's firelight by then.
        june = fire.living(19.5, "wall", DAY_DEFAULTS, when=date(2026, 6, 21))
        self.assertGreater(june[1], 3000)
        self.assertLess(self.at(19.5)[1], 2000)


class Sunset(AtPlace):
    def test_the_glide_follows_the_sun_over_about_an_hour(self):
        starts = next(h for h in np.arange(15, 21, 1 / 60) if fire.state(h, DAY)[1] > 0.001)
        full = next(h for h in np.arange(15, 21, 1 / 60) if fire.state(h, DAY)[1] > 0.999)
        self.assertLess(starts, self.set)
        self.assertGreater(full, self.set + 0.5)
        self.assertTrue(0.75 <= full - starts <= 1.25, (starts, full))

    def test_into_firelight_lit_from_low_down(self):
        lv, k = self.at(self.set + 1.0)
        self.assertTrue(1700 <= k <= 1950, k)                         # firelight, ~1850 K: deep amber-orange
        r, g, b = fire.fire_rgb(k)
        self.assertEqual((r, b), (255, 0))
        self.assertAlmostEqual(lv, 100 * DAY_DEFAULTS["evening"], delta=2)
        ceiling = self.at(self.set + 1.0, "ceiling")[0]
        self.assertTrue(0.2 * lv < ceiling < 0.45 * lv, ceiling)      # the ceilings low, about a third, still on
        self.assertGreater(self.at(self.set + 1.0, "floor")[0], 0.8 * lv)

    def test_no_steps_anywhere_in_the_day(self):
        for day in (DAY, date(2026, 6, 21), date(2026, 12, 21)):
            prev = None
            for i in range(24 * 120 + 1):
                h = i / 120                                            # every 30 s
                cur = [fire.living(h, m, DAY_DEFAULTS, when=day) for m in MOUNTS.values()]
                if prev:
                    for (l0, k0), (l1, k1) in zip(prev, cur):
                        self.assertLess(abs(l1 - l0), 1.0, (day, h))
                        self.assertLess(abs(k1 - k0), 40, (day, h))
                prev = cur

    def test_ceilings_stay_when_he_turned_the_layering_off(self):
        flat = dict(DAY_DEFAULTS, overhead=False)
        lv = fire.living(self.set + 1.5, "ceiling", flat, overhead=False, when=DAY)[0]
        self.assertGreater(lv, 30)


class Embers(AtPlace):
    def test_burns_down_through_the_evening(self):
        hours = [self.set + 1.0, 20.0, 21.0, 22.0, 23.0]
        levels = [self.at(h)[0] for h in hours]
        kelvins = [self.at(h)[1] for h in hours]
        self.assertEqual(levels, sorted(levels, reverse=True))
        self.assertEqual(kelvins, sorted(kelvins, reverse=True))      # dimmer and redder
        self.assertAlmostEqual(levels[-1], 100 * DAY_DEFAULTS["night"], delta=0.5)   # his night level

    def test_every_light_is_given_the_same_fire(self):
        """The bar and the bulbs get one fire colour whatever their mount; each light's own profile then makes it
        look that colour (calibration 20261125: at 23:30 the bar was asked for 255,36,0 and the bulbs 255,49,0)."""
        for h in (self.set + 0.5, self.set + 1.0, 21.0, 23.5):
            kelvins = {m: fire.living(h, m, DAY_DEFAULTS)[1] for m in ("wall", "floor", "ceiling", "table")}
            self.assertEqual(len(set(kelvins.values())), 1, (h, kelvins))
        bar, sconce = (living_targets({"bar": "floor", "sconce": "wall"}, 23.5)[k] for k in ("bar", "sconce"))
        self.assertEqual(bar.kelvin, sconce.kelvin)

    def test_embers_are_deep_red_orange(self):
        r, g, b = fire.fire_rgb(self.at(23.5)[1])
        self.assertEqual((r, b), (255, 0))
        self.assertLess(g, 55)
        c = living_targets({"c": "ceiling"}, 23.5, look="white-sun")["c"]
        self.assertTrue(c.on)                                            # the ceilings stay on, low, as embers
        self.assertAlmostEqual(c.exact, 100 * DAY_DEFAULTS["night"] * 0.33, delta=0.5)
        self.assertLess(c.kelvin, 1000)

    def test_a_low_morning_fire_before_sunrise(self):
        self.assertLess(self.at(5.0)[0], self.at(7.0)[0])
        self.assertLess(self.at(7.0)[1], 2000)                        # still firelight before sunrise
        self.assertGreater(self.at(self.rise + 1.5)[1], 3500)          # daylight after it


class BurnFollowsTheSun(AtPlace):
    """The fire burns down from full firelight (the end of dusk), over about 4.5 hours, embers by 01:00 at the latest."""

    def lit(self, day):
        p = sun.place()
        return fire._fully_lit(day, p["lat"], p["lon"])

    def burn(self, hour, day):
        return fire.state(hour, day)[2]

    def test_june_still_gets_a_fresh_fire(self):
        june = date(2026, 6, 21)
        lit = self.lit(june)
        self.assertGreater(lit, 21.5)                                   # sunset 21:19, firelit by about 22:10
        self.assertGreater(fire.state(lit + 0.1, june)[1], 0.99)
        self.assertLess(self.burn(lit + 0.25, june), 0.05)              # fresh
        self.assertGreater(self.burn(1.0, june), 0.999)                # embers by 01:00

    def test_december_doesnt_sit_fresh_for_hours(self):
        dec = date(2026, 12, 21)
        lit = self.lit(dec)
        self.assertLess(lit, 18.5)                                      # sunset 17:21 (BC on UTC-7 all year from 2026)
        self.assertGreater(self.burn(lit + 2.0, dec), 0.3)
        self.assertGreater(self.burn(lit + 4.6, dec), 0.999)            # embers about 4.5 hours on
        self.assertLess(self.burn(lit + 0.1, dec), 0.01)

    def test_nothing_burns_before_the_room_is_firelit(self):
        for day in (DAY, date(2026, 6, 21), date(2026, 12, 21)):
            _, set_ = sun.sun_times(day)
            self.assertEqual(self.burn(set_, day), 0.0)

    def test_the_morning_is_the_cycle_backwards_by_the_sun(self):
        p = sun.place()
        dawns = {}
        for day in (DAY, date(2026, 6, 21), date(2026, 12, 21)):
            dawn = dawns[day] = fire._dawn(day, p["lat"], p["lon"])
            rise, _ = sun.sun_times(day)
            self.assertEqual(self.burn(3.0, day), 1.0)                  # embers through the night
            if dawn - fire.REKINDLE_HOURS >= fire.EARLIEST_REKINDLE:
                self.assertAlmostEqual(self.burn(dawn, day), fire.MORNING_BURN, delta=0.02)   # a morning fire by dawn
            self.assertLess(fire.state(rise + 0.75, day)[1], 0.05)       # daylight soon after sunrise
            levels = [fire.living(h, "wall", DAY_DEFAULTS, when=day)[0] for h in np.arange(3.0, rise + 1.0, 0.25)]
            self.assertEqual(levels, sorted(levels))                    # embers -> morning fire -> daylight
        # Built up by the sun, not the clock: December's later dawn rekindles later than October's.
        self.assertGreater(dawns[date(2026, 12, 21)], dawns[DAY])
        self.assertGreater(self.burn(6.0, date(2026, 12, 21)), self.burn(6.0, DAY))
        self.assertEqual(self.burn(4.4, date(2026, 6, 21)), 1.0)         # never before 4:30, even in June


class CeilingsStayOn(AtPlace):
    """Peter, 19 Oct: the ceilings (the kitchen pendants too) don't go away; low but clearly on, firelit."""

    def test_on_all_evening_and_night(self):
        for day in (DAY, date(2026, 6, 21), date(2026, 12, 21)):
            _, set_ = sun.sun_times(day)
            for h in np.arange(set_, 24 + 4.0, 0.25):
                lv, k = fire.living(h % 24, "ceiling", DAY_DEFAULTS, when=day)
                self.assertGreater(lv, 3.5, (day, h))                  # clearly on, even as embers
            lit = [fire.living(h, "ceiling", DAY_DEFAULTS, when=day)[0] for h in np.arange(set_ + 1.2, 23.9, 0.25)]
            self.assertLess(max(lit), 0.45 * fire.living(set_ + 1.2, "wall", DAY_DEFAULTS, when=day)[0])   # lamps lead


class TheatreFirelit(AtPlace):
    LIGHTS = {"tv": "floor", "w": "wall", "c": "ceiling", "f": "floor"}

    def scene(self, name, hour):
        with mock.patch.object(fire, "state", lambda h, when=None, real=fire.state: real(h, DAY)):
            return theatre_targets(self.LIGHTS, name, "tv", look="white-sun", hour=hour)

    def test_bright_is_a_brighter_fire_not_bright_white(self):
        day, night = self.scene("bright", 13), self.scene("bright", self.set + 1.2)
        self.assertGreater(day["w"].kelvin, 4000)
        self.assertLess(night["w"].kelvin, 2000)                      # firelit
        self.assertAlmostEqual(night["w"].exact, day["w"].brightness, delta=1)   # the scene's level
        self.assertTrue(0.3 * day["c"].brightness < night["c"].exact < 0.5 * day["c"].brightness)  # ceilings low
        casual = self.scene("casual", self.set + 1.2)
        self.assertGreater(night["w"].exact, casual["w"].exact)       # Bright: the brighter fire
        late = self.scene("bright", 23.2)
        self.assertLess(late["w"].exact, 0.6 * night["w"].exact)      # burning down
        self.assertLess(late["w"].kelvin, night["w"].kelvin)
        self.assertTrue(late["c"].on)                                   # ceilings stay on as embers

    def test_the_bias_light_is_the_hearth_after_sunset(self):
        # Peter, 19 Oct: the bar is on the floor well below the TV, washing the wall: it follows the fire.
        for sc in ("movie", "casual", "bright"):
            plain = theatre_targets(self.LIGHTS, sc, "tv")["tv"]
            day = self.scene(sc, 13)["tv"]
            self.assertEqual((day.on, day.brightness, day.kelvin), (plain.on, plain.brightness, plain.kelvin))
            night, late = self.scene(sc, self.set + 1.2)["tv"], self.scene(sc, 23.2)["tv"]
            self.assertLess(night.kelvin, 2000)                         # firelit, deep amber-orange
            self.assertAlmostEqual(night.exact, plain.brightness, delta=1)    # at the scene's bias level
            self.assertLess(late.exact, 0.6 * night.exact)              # burning down with the room
            self.assertLess(late.kelvin, 1000)
        self.assertFalse(self.scene("movie", self.set + 1.2)["w"].on)   # Movie: the rest of the room stays off


class Words(AtPlace):
    def test_what_and_why(self):
        with mock.patch.object(fire, "state", lambda h, when=None, real=fire.state: real(h, DAY)), \
                mock.patch.object(sun, "sun_times", lambda day=None, real=sun.sun_times: real(DAY)):
            self.assertIn("daylight", describe_living(12.5, look="white-sun"))
            self.assertIn("firelight since sunset at 18:13", describe_living(19.3, look="white-sun"))
            self.assertIn("burning down", describe_living(21, look="white-sun"))
            self.assertIn("embers (deep red-orange)", describe_living(23.5, look="white-sun"))
            self.assertIn("screen", describe_theatre(19.3, "white-sun"))
            self.assertEqual(describe_theatre(19.3, "white-warm"), "")
            self.assertTrue(describe_living(19.3, look="white-sun").startswith("Follows the sun: "))


class Flicker(unittest.TestCase):
    """The engine's flicker: bounded, smooth, related but independent, only where it should be."""

    def setUp(self):
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        rise, set_ = sun.sun_times()
        self.hour = set_ + 1.3                                       # full firelight today, early in the burn
        ids = ["w1", "w2", "c", "bar", "tv", "hall", "lamps"]
        mounts = {"w1": "wall", "w2": "wall", "c": "ceiling", "bar": "floor", "tv": "floor", "hall": "wall",
                  "lamps": "wall"}
        layout = {i: (k / 6, 0.5) for k, i in enumerate(ids)}
        self.e = Engine({i: k for k, i in enumerate(ids)}, layout, mounts, None, lambda: self.hour, 0.0)
        self.e.configure(mode="living", whites=True, white_look="white-sun", echo={"hall": 0.6},
                         fine=["bar"], deep=["bar"], slow=["lamps"], now=0.0)
        self.clock = 1000.0

    def series(self, lid, seconds=120.0, rate=15, settle=10.0):
        """The light's output for a while, 15 frames a second, after settling (a change of scene glides in)."""
        out = []
        for i in range(int((seconds + settle) * rate)):
            self.clock += 1 / rate
            rgb, lv = self.e.output(lid, self.clock)
            if i >= settle * rate:
                out.append((rgb, lv))
        return out

    def test_firelight_comes_from_the_colour_leds(self):
        self.assertIsNone(self.e.white("w1"))
        rgb, _ = self.e.output("w1", 0.0)
        self.assertEqual((rgb[0], rgb[2]), (255, 0))
        self.hour = 13.0
        self.assertGreater(self.e.white("w1"), 4000)                   # by day: the white LEDs

    def test_a_torch_on_the_wall(self):
        """Peter: "lit torches on the wall". v4: deep slow swells and dips from continuous noise (v2's +/-5% wasn't
        visible, v3's scheduled licks read as events), a small fast shimmer; within the flame's bounds, and never
        more than the flash guard allows."""
        from lightdesk.safety import FlashLimit
        base = self.e.home_base("w1")[0]
        out = self.series("w1", 300)
        lv = np.array([x[1] for x in out])
        self.assertTrue(0.45 * base - 1e-6 <= lv.min() and lv.max() <= 1.35 * base + 1e-6, (lv.min() / base, lv.max() / base))
        self.assertLess(lv.min(), 0.75 * base)                          # deep dips ...
        self.assertGreater(lv.max(), 1.2 * base)                        # ... and licks well above
        self.assertGreater(lv.std() / base, 0.08)                       # clearly moving (v2 was about 0.03)
        self.assertLess(np.percentile(np.abs(np.diff(lv)), 99) / base, 0.25)   # lively (the dips come and go quickly), no jumps
        guard, t = FlashLimit(), 0.0
        for (rgb, x) in out:                                         # the flash guard never has to step in
            t += 1 / 15
            self.assertEqual(guard("w1", t, tuple(xyz_many(rgb)[0]), x)[1], x)
        spec = np.abs(np.fft.rfft(lv - lv.mean())) ** 2
        freqs = np.fft.rfftfreq(len(lv), 1 / 15)
        self.assertGreater(spec[freqs < 1.2].sum(), 0.6 * spec.sum())    # the big swings are slow (WCAG) ...
        self.assertLess(spec[freqs > 3.0].sum(), 0.1 * spec.sum())      # ... and the fast shimmer small
        rises = np.sum((lv[3:] - lv[:-3]) > 0.06 * base)                # licks: quick rises of 6%+ in 0.2 s
        self.assertGreater(rises, 5)
        rgb = np.array([x[0] for x in out], dtype=float)
        self.assertGreater(np.corrcoef(lv, rgb[:, 1])[0, 1], 0.5)      # dips are redder (less green) ...
        top = rgb[lv >= base, 1]
        self.assertLessEqual(top.max() - top.min(), 1)                  # ... rises keep the base colour ...
        self.assertLessEqual(rgb[:, 1].max(), top.max())                # ... never yellower than the base

    def test_a_firelit_swell_still_glides_at_the_usual_speed(self):
        """Only the flame moves quickly: the room's level (a music swell in Living) keeps the usual slew."""
        for _ in self.series("w1", 2):
            pass
        rate = 60.0 + (160.0 - 60.0) * self.e.dials()["pulse"]
        with mock.patch.object(type(self.e), "_flicker", lambda *a, **k: 0.0):
            before = self.series("w1", 1, settle=0)[-1][1]
            self.e.excitement, self.e.swell, self.e.mean = 1.0, 1.0, 0.3       # a big swell all at once
            lv = np.array([before] + [x[1] for x in self.series("w1", 2, settle=0)])
        self.assertGreater(lv[-1] - lv[0], 10)                          # it does swell ...
        self.assertLessEqual(np.diff(lv).max(), rate / 15 + 1e-6)       # ... at the usual speed, not Music's
        # The real flame gets through on top, frame by frame: the output is the settled level times (1 + flame),
        # not the flame held back by the slew.
        real, seen = type(self.e)._flicker, []
        def record(eng, light_id, now, *a, **k):
            fl = real(eng, light_id, now, *a, **k)
            if light_id == "w1":
                seen.append(fl)
            return fl
        with mock.patch.object(type(self.e), "_flicker", record):
            out = np.array([x[1] for x in self.series("w1", 4, settle=0)])
        fl = np.array(seen[-len(out):])
        self.assertEqual(len(seen), len(out))                           # one flame value per frame
        base = out / (1 + fl)
        self.assertLess(base.std() / base.mean(), 0.01)                  # level x (1 + flame), frame by frame
        self.assertGreater(np.ptp(out) / out.mean(), 0.15)               # and the flame is really moving it

    def test_the_sofa_light_is_one_flame(self):
        e = self.ring_engine()
        lv = np.array([[e.output(i, 1000 + f / 15)[1] for i in ("r1", "r2", "r3")] for f in range(15 * 300)])
        total = lv.sum(axis=1)
        self.assertLess(total.std() / total.mean(), 0.4 * lv[:, 0].std() / lv[:, 0].mean())   # the heat moves round
        lead = np.bincount(lv.argmax(axis=1), minlength=3) / len(lv)
        self.assertTrue((lead > 0.15).all(), lead)                      # every bulb takes the flame in turn
        r = np.corrcoef(lv.T)
        self.assertTrue(all(r[a, b] < 0.5 for a, b in ((0, 1), (1, 2), (0, 2))), r)   # not three in step

    def test_the_kitchen_pair_swings_slowly(self):
        e = self.ring_engine()
        lv = np.array([[e.output(i, 1000 + f / 15)[1] for i in ("k1", "k2")] for f in range(15 * 300)])
        total = lv.sum(axis=1)
        self.assertLess(total.std() / total.mean(), 0.5 * lv[:, 0].std() / lv[:, 0].mean())
        spec = np.abs(np.fft.rfft(lv[:, 0] - lv[:, 0].mean())) ** 2
        freqs = np.fft.rfftfreq(len(lv), 1 / 15)
        self.assertLess(spec[freqs > 1.5].sum(), 0.05 * spec.sum())     # slow: the lights keep together

    def ring_engine(self):
        ids = ["r1", "r2", "r3", "k1", "k2"]
        e = Engine({i: k for k, i in enumerate(ids)}, {i: (k / 4, 0.5) for k, i in enumerate(ids)},
                   {i: "ceiling" for i in ids}, None, lambda: self.hour, 0.0)
        e.configure(mode="living", whites=True, white_look="white-sun", now=0.0,
                    fixtures=fixture_zones([{"bulbs": ["r1", "r2", "r3"], "shape": "ring"},
                                           {"bulbs": ["k1", "k2"], "shape": "line"}], ids))
        for f in range(150):
            for i in ids:
                e.output(i, 900 + f / 15)
        return e

    def test_related_but_independent(self):
        a, b = [], []
        for _ in range(300 * 15):                                    # the two lights at the same moments
            self.clock += 1 / 15
            a.append(self.e.output("w1", self.clock)[1])
            b.append(self.e.output("w2", self.clock)[1])
        r = np.corrcoef(a, b)[0, 1]
        self.assertLess(abs(r), 0.3, r)                                 # v4: nothing in sync (Peter, 19 Oct)

    def test_ceilings_barely_hallway_steady_bias_burns(self):
        lv = np.array([x[1] for x in self.series("c", 120)])
        self.assertLess(lv.max() - lv.min(), 0.06 * lv.mean())          # the bounce: a small slow breath
        self.assertGreater(lv.max() - lv.min(), 0.0)
        lv = np.array([x[1] for x in self.series("hall", 120)])
        self.assertGreater(lv.std() / lv.mean(), 0.08)                  # v4: the hall sconces burn as torches too
        self.e.configure(mode="theatre", scene="bright", now=0.0)
        self.e.bias = "tv"
        self.assertIsNone(self.e.white("tv"))                           # firelit: the hearth, on colour LEDs
        lv = np.array([x[1] for x in self.series("tv", 60)])
        self.assertGreater(lv.max() - lv.min(), 0.01 * lv.mean())
        self.assertLess(lv.max() - lv.min(), 0.1 * lv.mean())           # half the flicker in Theatre
        self.hour = 13.0
        self.assertEqual(self.e.white("tv"), 6500)                      # by day the bias light as ever
        lv = np.array([x[1] for x in self.series("tv", 20)])
        self.assertEqual(lv.max(), lv.min())

    def test_the_fire_clock_never_races(self):
        # The desk's clock is seconds since the computer started (days of them): the flicker must run at the
        # fire's speed, not jump as the speed eases with the burn.
        self.clock = 3e6
        a = np.array([x[1] for x in self.series("w1", 60)])
        self.hour += 0.5                                               # further burned down: slower
        b = np.array([x[1] for x in self.series("w1", 60)])
        for lv in (a, b):
            self.assertLess(np.percentile(np.abs(np.diff(lv)), 99) / lv.mean(), 0.25)

    def test_softer_in_theatre_and_in_the_embers(self):
        def spread(lid):
            lv = np.array([x[1] for x in self.series(lid, 300)])
            return (lv.max() - lv.min()) / lv.mean()
        living = spread("w1")
        self.e.configure(mode="theatre", scene="bright", now=0.0)
        theatre = spread("w1")
        self.assertTrue(0.5 * living < theatre < 0.9 * living, (theatre, living))   # gentler, not invisible
        self.e.configure(mode="living", now=0.0)
        self.hour = 23.5
        self.assertLess(spread("w1"), 0.8 * living)

    def test_subtle_at_dusk(self):
        _, set_ = sun.sun_times()
        full = fire.flicker_depth(1.0, 0.0, "wall")
        self.assertLess(fire.flicker_depth(fire.state(set_)[1], 0.0, "wall"), 0.15 * full)

    def test_the_lamps_flicker_slowly_and_hold_when_dim(self):
        kelvins, fl = self.e.lamp_fire("lamps", 0.0)
        cols = [fire.fire_rgb(k) for k in kelvins]
        self.assertEqual(len(cols), 3)                               # three related fire colours
        self.assertTrue(all(c[0] == 255 and c[2] < 10 for c in cols))     # amber to red-orange, no blue
        fls = np.array([self.e.lamp_fire("lamps", 1000 + i / 2)[1] for i in range(600)])
        self.assertLess(np.abs(np.diff(fls)).max(), 0.02)              # slow: two palettes a second
        self.assertGreater(fls.max() - fls.min(), 0.05)
        # The lamps' level itself doesn't flicker in the output: their flicker is in the palette.
        lv = np.array([x[1] for x in self.series("lamps", 20)])
        self.assertEqual(lv.max(), lv.min())

    def bar_run(self, seconds=60):
        frames = []
        for _ in range(int(seconds * 40)):
            self.clock += 1 / 40
            frames.append(self.e.pixel_shape("bar", 108, self.clock, (255, 120, 0)))
        return np.array([x[0] for x in frames]), np.array([x[1] for x in frames])

    def test_the_bar_is_a_pixel_fire(self):
        from lightdesk.safety import FlashLimit
        self.bar_run(10)                                              # (the fire takes hold)
        rgb, lit = self.bar_run(60)
        self.assertEqual(rgb.shape[1:], (108, 3))
        self.assertTrue((rgb[:, :, 0] == 255).all() and (rgb[:, :, 2] < 60).all())   # red, orange, amber-yellow
        self.assertTrue(0.6 < lit.mean() < 0.85 and lit.min() > 0.45)  # the wall stays lit: a bed under the flames
        self.assertGreater(lit.std(axis=1).mean(), 0.05)              # flames along it, not one flat glow
        hot = rgb[:, :, 1]                                            # tongues: brighter LEDs are yellower
        self.assertGreater(np.corrcoef(lit.ravel(), hot.ravel())[0, 1], 0.8)
        self.assertLess(np.percentile(np.abs(np.diff(lit, axis=0)), 99), 0.08)   # smooth at 40 frames a second
        guard = FlashLimit()
        for k in range(len(lit)):                                     # the flash guard never steps in
            level = lit[k] * 60
            self.assertTrue(np.allclose(guard("bar", k / 40, xyz_many(rgb[k]), level)[1], level))
        moving = np.abs(np.diff(lit, axis=0)).mean(axis=0)
        self.assertGreater((moving > 0.002).mean(), 0.9)               # the whole bar burns, not one spot

    def test_the_bar_burns_down_to_embers(self):
        self.bar_run(10)
        rgb, lit = self.bar_run(30)
        self.hour = 23.6
        self.bar_run(10)
        ember_rgb, ember_lit = self.bar_run(60)
        self.assertLess(ember_lit.mean(), lit.mean())
        self.assertLess(ember_rgb[:, :, 1].mean(), rgb[:, :, 1].mean() - 30)   # deep red-orange
        self.assertLess(np.abs(np.diff(ember_lit, axis=0)).mean(), np.abs(np.diff(lit, axis=0)).mean())
        self.assertGreater(ember_lit.max(axis=1).max() - ember_lit.mean(), 0.1)  # the odd flare

    def test_the_bar_is_gentler_in_theatre(self):
        self.bar_run(10)
        _, lit = self.bar_run(60)
        self.e.configure(mode="theatre", scene="bright", now=0.0)
        self.e.bias = "bar"
        self.bar_run(10)
        _, tv = self.bar_run(60)
        self.assertLess(np.abs(np.diff(tv, axis=0)).mean(), 0.8 * np.abs(np.diff(lit, axis=0)).mean())

    def test_other_whites_and_music_untouched(self):
        self.e.configure(white_look="whites", now=0.0)
        self.hour = 23.5                                             # Through the day goes to 2000 K late
        self.assertLess(self.e.white("w1"), 2200)                    # still a white, as before
        self.assertIsNone(self.e.lamp_fire("lamps", 0.0))
        self.e.configure(white_look="white-warm", now=0.0)
        self.assertIsNone(self.e.lamp_fire("lamps", 0.0))
        self.assertEqual(self.e.white("w1"), 2700)
        rgb, lit = self.e.pixel_shape("bar", 10, 0.0, (255, 167, 87))
        self.assertTrue((lit == 1).all())


class LampSteps(unittest.TestCase):
    """The lamps' flicker against their steps (the lamps show whole steps of their gamma table, after their translator):
    where it flickers, no palette-to-palette change is a coarse step; the embers flicker; very dim holds steady."""

    def shown(self, rgb):
        from lightdesk.colour import DeskColour
        from lightdesk.translate import LAMP_GAMMA_TABLE, LampTranslator
        sent = [int(round(c)) for c in LampTranslator().drive(DeskColour.from_rgb(rgb))]
        return max((LAMP_GAMMA_TABLE[v] * 216) >> 8 for v in sent)     # the lamp's own brightness, about 85%

    def run_lamps(self, top):
        """The light the lamps show over five minutes of flicker (two palettes a second), at this level (as light)."""
        from lightdesk import boss as boss_mod
        gate = max(0.0, min(1.0, (top - boss_mod.LAMP_STEADY) / (boss_mod.LAMP_FLICKER - boss_mod.LAMP_STEADY)))
        depth = fire.flicker_depth(1.0, 1.0, "wall")                     # embers: the softest, slowest flicker
        out = []
        for i in range(600):
            fl = depth * fire.flicker(i / 2 * fire.flicker_speed(1.0), 1234, slow=True)
            out.append(self.shown((255 * top / 255 * (1 + fl * gate), 49 * top / 255 * (1 + fl * gate), 0)))
        return np.array(out, dtype=float), gate

    def test_no_coarse_steps_where_it_flickers(self):
        for top in (12, 16, 20, 24, 30, 40, 60, 100):
            shown, gate = self.run_lamps(top)
            steps = np.abs(np.diff(shown))
            moved = steps[steps > 0]
            if gate >= 0.5 and len(moved):
                self.assertLessEqual((moved / shown[1:][steps > 0]).max(), 0.08, top)   # each step small

    def test_the_embers_flicker_on_the_lamps(self):
        # Embers: his night level (12%) at the master's 80%: about 24 as light.
        shown, gate = self.run_lamps(255 * 0.12 * 0.8)
        self.assertEqual(gate, 1.0)
        self.assertGreater(shown.max() - shown.min(), 0)

    def test_very_dim_holds_steady(self):
        shown, gate = self.run_lamps(8)
        self.assertEqual(gate, 0.0)
        self.assertEqual(shown.max(), shown.min())


class ContinuousFlame(unittest.TestCase):
    """v4 flame (25 Nov): continuous, uneven noise. No scheduled licks, gusts or gutters, so there is nothing to
    count as an event; dips only ever redder; several voices in one bulb; no frame-to-frame jumps."""

    SEEDS = [zlib.crc32(i.encode()) & 0xFFFF for i in ('sconceL', 'sconceR', 'hall1', 'hall2')]

    @classmethod
    def setUpClass(cls):
        """Each seed's torch over ten minutes at 80 fps, worked out once for the class (the slow part: one scalar call
        a frame). Every other frame of it is exactly the bulbs' 40 fps: 1/40 is twice 1/80 in floating point too
        (doubling is exact), so arange's times match bit for bit (a test below checks it)."""
        cls.fine = {s: np.array([fire.torch(x, s) for x in np.arange(0, 600, 1 / 80)]) for s in cls.SEEDS}
        cls.at_40 = {s: f[::2] for s, f in cls.fine.items()}

    def test_every_other_fine_frame_is_a_bulb_frame(self):
        self.assertTrue(np.array_equal(np.arange(0, 600, 1 / 80)[::2], np.arange(0, 600, 1 / 40)))

    def test_no_scheduled_events(self):
        for gone in ('gust', '_licks', 'GUST_EVERY', 'LICK_EVERY', 'GUTTER_EVERY', 'LICK', 'GUTTER', 'GUSTED'):
            self.assertFalse(hasattr(fire, gone), gone)

    def test_no_frame_to_frame_jumps(self):
        """At the bulbs' 40 fps no frame moves a torch more than 4% of its level (v3's licks jumped about 15%)."""
        t = np.arange(0, 300, 1 / 40)
        for s in self.SEEDS:
            f = self.at_40[s][:len(t)]                                  # (the first five minutes)
            self.assertLess(np.abs(np.diff(f)).max(), 0.04, s)
        for s in self.SEEDS:                                            # every bulb of the ring, hot or cool
            for k in range(3):
                ring = np.array([fire.fixture_flame(x, s, k / 3, 3, True, s + k) for x in t])
                self.assertLess(np.abs(np.diff(ring)).max(), 0.04, (s, k))
        fl = np.array([fire.flicker(x, 7) for x in t])
        self.assertLess(np.abs(np.diff(fl)).max(), 0.04)

    def test_continuous_and_uneven(self):
        """A numbers check that the flicker is continuous: steps scale with the frame time (halving the frame halves
        the step, as for a smooth curve; an event switching on would not), and the spread is heavy-tailed (mostly
        calm, now and then deep: kurtosis well above smooth noise's ~2), with dips deeper than rises."""
        for s in self.SEEDS:
            f, fine = self.at_40[s], self.fine[s]
            self.assertLess(np.abs(np.diff(fine)).max(), 0.6 * np.abs(np.diff(f)).max(), s)
            kurt = ((f - f.mean()) ** 4).mean() / f.var() ** 2
            self.assertGreater(kurt, 3.0, s)
            self.assertGreater(-np.percentile(f, 1), 0.3, s)                 # deep dips now and then
            self.assertLess(np.mean(np.abs(f) < 0.1), 0.75, s)              # but always alive
            self.assertGreater(np.mean(np.abs(f) < 0.1), 0.35, s)           # and mostly near the level

    def test_several_voices_in_one_bulb(self):
        """One bulb's flame is several voices blended, and which leads wanders: the bulb's own flame correlates only
        partly with any single voice."""
        self.assertGreaterEqual(len(fire.VOICE_RATES), 3)
        t = np.arange(0, 600, 1 / 10)
        s = self.SEEDS[0]
        whole = np.array([fire._voices(x, s, fire.TORCH_SWELL) for x in t])
        for k in range(len(fire.VOICE_RATES)):
            one = np.array([fire._voice(x, s, k, fire.TORCH_SWELL) for x in t])
            r = np.corrcoef(whole, one)[0, 1]
            self.assertTrue(0.2 < r < 0.85, (k, r))

    def test_skew_always_rises(self):
        """_skew deepens dips and softens rises but never folds back: a stronger push always moves further."""
        x = np.linspace(-50, 50, 200001)
        for k in (fire.SKEW, fire.QUICK_SKEW, 0.83):                     # (0.83: the docstring bound)
            y = np.array([fire._skew(v, k) for v in x])
            self.assertTrue((np.diff(y) > 0).all(), k)
            self.assertLess(fire._skew(-0.5, k), -0.5)                  # dips deeper ...
            self.assertLess(fire._skew(0.5, k), 0.5)                    # ... rises softer

    def test_quick_lights_dip_deep_and_sit_as_low_as_before(self):
        """flicker() for the quick lights keeps v3's look (dips nearly to black, mean about -0.11, flares to about
        0.52) but eases into the floor instead of sitting flat on -1 for seconds."""
        t = np.arange(0, 1200, 1 / 10)
        v = np.array([[fire.flicker(x, s) for x in t] for s in self.SEEDS])
        self.assertLess(v.min(), -0.95)
        self.assertLess(np.percentile(v, 1), -0.94)
        self.assertTrue(-0.13 < v.mean() < -0.09, v.mean())
        self.assertTrue(0.49 < v.max() < 0.56, v.max())                # v3's flare height
        self.assertEqual(np.mean(v <= -0.999), 0.0)                     # never pinned on the floor
        for row in v:                                                   # nor nearly so for long
            d = np.diff(np.concatenate(([0], (row <= -0.99).astype(int), [0])))
            runs = np.where(d == -1)[0] - np.where(d == 1)[0]
            self.assertLessEqual(runs.max(initial=0) / 10, 2.0)
            held = np.ptp(np.lib.stride_tricks.sliding_window_view(row, 36), axis=1) <= 0.004
            self.assertFalse(held.any())                                # never held within +/-0.002 for 3.5 s

    def test_the_ring_is_centred_and_holds_its_total(self):
        t = np.arange(0, 600, 1 / 10)
        r = np.array([[fire.fixture_flame(x, 99, p, 3, True, 5 + k) for x in t] for k, p in enumerate((0, 1 / 3, 2 / 3))])
        self.assertLess(abs(r.mean()), 0.02)
        self.assertLess(r.sum(0).std() / 3, 0.4 * r[0].std())          # the heat moves, the total holds
        self.assertTrue((r > fire.FLAME_LOW - 1).all() and (r < fire.FLAME_TOP - 1).all())

    def test_the_ring_hot_spot_goes_as_far_as_its_room_allows(self):
        """The hot spot swings the full calm * SWING while there is room, and eases into the edges (no bulb pinned
        to one) rather than being cut short by whichever edge is nearer. Bounds sit within ~2% of fc6cff6 (the last
        version with full reach, before its jumps were fixed), measured on this same window: hot spot +0.554/-0.566,
        p1 -0.528, full swing on 74% of frames, mean reach 1.52."""
        t = np.arange(0, 600, 1 / 10)
        with mock.patch.object(fire, "SHIMMER", 0.0):
            r = np.array([[fire.fixture_flame(x, 99, p, 3, True, 5 + k) for x in t] for k, p in enumerate((0, 1 / 3, 2 / 3))])
        calm = np.array([fire._unrest(x, 99) for x in t])
        hot = r - r.mean(0)                                             # each bulb's swing away from the flame
        self.assertGreater(hot.max(), 0.98 * 0.554)
        self.assertLess(hot.min(), 0.98 * -0.566)
        self.assertLess(np.percentile(r, 1), -0.52)
        reach = (r.max(0) - r.min(0)) / (calm * fire.SWING)              # three cosines spread 1.5-1.73 at full swing
        self.assertGreater(np.mean(reach >= 1.5 * 0.98), 0.70)          # the full swing most of the time
        self.assertGreater(np.mean(reach), 1.48)
        # never past an edge (with no shimmer a bulb asked for ~3x its room can sit on it: tanh rounds to 1 in floats)
        self.assertTrue((r <= fire.FLAME_TOP - 1).all() and (r >= fire.FLAME_LOW - 1).all())

    def test_colour_only_ever_redder(self):
        for share in np.linspace(-0.6, 0.4, 101):
            self.assertLessEqual(fire.flame_kelvin(share), 0.0)
        self.assertEqual(fire.flame_kelvin(0.3), 0.0)
        self.assertLess(fire.flame_kelvin(-0.3), -100)


class NothingInSync(unittest.TestCase):
    """v4 (Peter, 19 Oct: "Nothing should be synced exactly... all 4 sconces would be different torches")."""

    def test_four_torches_each_their_own(self):
        import zlib
        t = np.arange(0, 600, 1 / 15)
        torches = [[fire.torch(x, zlib.crc32(i.encode()) & 0xFFFF) for x in t] for i in ('sconceL', 'sconceR', 'hall1', 'hall2')]
        r = np.corrcoef(torches)
        self.assertLess(np.abs(r[np.triu_indices(4, 1)]).max(), 0.25)
        for f in torches:
            f = np.array(f)
            self.assertLess(f.min(), -0.35)                             # deep dips ...
            self.assertGreater(f.max(), 0.3)                            # ... licks well above

    def test_the_kitchen_pair_is_calmer(self):
        t = np.arange(0, 600, 1 / 15)
        for k in (0, 1):
            f = np.array([fire.fixture_flame(x, 4242, float(k), 2, False, 4300 + k) for x in t])
            self.assertLessEqual(np.abs(f).max(), fire.LINE_LIMIT + 1e-9)
            self.assertLess(np.abs(np.diff(f)).max(), 0.02)             # its peaks rounded, no sudden moves


class OnTheDesk(DeskCase):
    def test_lamps_get_the_fire_at_their_level(self):
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        _, set_ = sun.sun_times()
        d = self.desk
        with mock.patch.object(type(d), "_hour", staticmethod(lambda: set_ + 1.3)):
            d.tune_mode("living", palette="white-sun")
            d.set_mode("living")
            d.run.engine.hour_fn = lambda: set_ + 1.3
            d.run.start -= 100
            lamps = d.lights["lamps"]
            out = d.boss.output(lamps)
            pal = rgb_many(d.boss.lamp_palette(lamps, out))           # (desk colour, as the bar's RGB)
            self.assertEqual(len(pal), 3)
            top = max(max(c) for c in pal)
            self.assertAlmostEqual(top, 255 * out.exact / 100, delta=0.15 * 255 * out.exact / 100)
            self.assertTrue(all(c[2] < 0.05 * top for c in pal))
            # Very dim (the master low): the palette holds steady.
            d.master = 3
            out = d.boss.output(lamps)
            a = d.boss.lamp_palette(lamps, out)
            time.sleep(0.6)
            np.testing.assert_array_equal(a, d.boss.lamp_palette(lamps, d.boss.output(lamps)))
            snap = d.snapshot()
            self.assertTrue(snap["mode"]["living"].startswith("Follows the sun: firelight"))
            self.assertIn("theatreWhite", snap["mode"])

    def test_lamps_glide_when_the_house_changes_mode(self):
        from lightdesk.house import MODE_GLIDE_BARS
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        _, set_ = sun.sun_times()
        d = self.desk
        with mock.patch.object(type(d), "_hour", staticmethod(lambda: set_ + 1.3)):
            d.tune_mode("living", palette="white-sun")
            d.set_mode("living")
            d.run.engine.hour_fn = lambda: set_ + 1.3
            d.run.start -= 100
            lamps = d.lights["lamps"]
            lamps.frame = d.boss.lamp_palette(lamps, d.boss.output(lamps))   # (as the sender keeps what it sent)
            before = rgb_many(lamps.frame)
            d.house.hearing.period = 0.5
            d.set_mode("theatre", by="house", bars=MODE_GLIDE_BARS)   # firelit both sides, Theatre lower
            start = rgb_many(d.boss.lamp_palette(lamps, d.boss.output(lamps)))
            n = max(len(start), len(before))
            a, b = (x[np.arange(n) * len(x) // n] for x in (before.reshape(-1, 3), start))
            self.assertLess(np.abs(a - b).max(), 0.15 * before.max() + 2)   # no jump as the glide starts
            d._glide_at -= 100
            d.run_glide(time.monotonic())
            end = rgb_many(d.boss.lamp_palette(lamps, d.boss.output(lamps)))
            self.assertNotEqual([tuple(round(c) for c in x) for x in end], [tuple(round(c) for c in x) for x in start])


class FixtureFlameShared(unittest.TestCase):
    """Step 3: a fixture's shared flame (a ring's turn and body, a line's slow wander) is worked out once a frame for
    the whole fixture, not again for each bulb. The flame comes out bit for bit as it did when each bulb redid it (on
    one machine); the pinned values hold to 1e-12, because Linux's maths library (CI, the Pi) can round the last bit of
    sin/cos differently from Windows' (seen 5 Dec: -0.05812188950535085 on CI against ...084 pinned on Windows)."""

    PINNED = {   # fixture_flame before the change, on Windows (200,000 more samples checked bit-exact while it was made)
        (12.5, 77, 3, True): [0.32397629434438824, 0.013391913567536416, -0.34570460802517494],
        (40.25, 78, 2, False): [-0.05812188950535084, 0.17314459593862722],
        (7.0, 79, 1, True): [-0.0809891942041197],
    }

    def test_each_bulb_comes_out_exactly_as_before(self):
        for (t, seed, count, loop), want in self.PINNED.items():
            got = [fire.fixture_flame(t, seed, j / count, count, loop, 500 + j) for j in range(count)]
            self.assertEqual(len(got), len(want))
            for g, w in zip(got, want):
                self.assertAlmostEqual(g, w, places=12, msg=(t, seed, count, loop))

    def test_the_shared_flame_is_worked_out_once_per_fixture_per_frame(self):
        fire._fixture_flame.cache_clear()
        for t in (1.0, 1.025):
            for j in range(5):
                fire.fixture_flame(t, 90, j / 5, 5, True, 600 + j)
        info = fire._fixture_flame.cache_info()
        self.assertEqual((info.misses, info.hits), (2, 8))


if __name__ == "__main__":
    unittest.main()
