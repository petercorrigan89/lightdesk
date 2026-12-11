"""The desk's one clock (lightdesk/clock.py) and the Follows-the-sun test run: from the real time it speeds the hour
forward (never back, never a jump) through the rest of the day, sunset, firelight and late night, glides the whole
way, goes back to the real time by itself or when stopped, and leaves nothing behind. On the desk the run plays
Living with the house holding still, puts back what was on after, and reports what the lights are really sent."""
import asyncio
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from lightdesk import clock, fire, server, sun
from lightdesk import scenes
from lightdesk.clock import Clock
from lightdesk.colour import hue_name, rgb_to_hs
from lightdesk.engine import Engine
from lightdesk.files import wait_saved
from lightdesk.house import MODE_GLIDE_BARS
from tests.helpers import DeskCase, PLACE

SUNSET = 17.0
BACK = "Back to the real time"


def wrapped(a: float, b: float) -> float:
    """b - a the nearer way round the clock."""
    return (b - a + 12) % 24 - 12


class FakeTime:
    """A wall clock that starts at `start` and moves with the monotonic one (as real time does)."""

    def __init__(self, start: float):
        self.start, self.t = start, 0.0

    def wall(self) -> float:
        return (self.start + self.t / 3600) % 24

    def mono(self) -> float:
        return 1000.0 + self.t


def a_clock(start: float) -> tuple[Clock, FakeTime]:
    ft = FakeTime(start)
    return Clock(wall=ft.wall, monotonic=ft.mono), ft


def at(ft: FakeTime, c: Clock, t: float) -> float:
    ft.t = t
    return c.hour()


def ends(c: Clock) -> list[float]:
    """When each part of the run going ends (seconds in)."""
    out, t = [], 0.0
    for _, _, secs in c._run.parts:
        t += secs
        out.append(t)
    return out


class TheRun(unittest.TestCase):
    def test_no_run_is_the_real_time(self):
        c, ft = a_clock(9.25)
        self.assertAlmostEqual(c.hour(), 9.25)
        self.assertTrue(c.describe()["real"])
        self.assertFalse(c.running())
        self.assertFalse(c.stop_run())                  # (nothing to stop)

    def test_from_the_morning_it_passes_sunset_firelight_and_late_night_on_time(self):
        c, ft = a_clock(9.0)
        self.assertTrue(c.start_run(SUNSET))
        e = ends(c)
        self.assertEqual([p[0] for p in c._run.parts][-2:], ["Late night: the embers", BACK])
        self.assertAlmostEqual(at(ft, c, 0), 9.0, places=3)
        self.assertAlmostEqual(e[0], clock.DAY_MOST_S)                                     # 7 hours: capped
        self.assertAlmostEqual(at(ft, c, e[0]), SUNSET - 1, places=3)
        self.assertAlmostEqual(at(ft, c, e[0] + clock.SUNSET_S / 2), SUNSET, places=3)     # sunset mid-part
        self.assertAlmostEqual(at(ft, c, e[1]), SUNSET + 1, places=3)
        self.assertAlmostEqual(at(ft, c, e[2]), 1.0, places=3)                             # 01:00
        self.assertAlmostEqual(at(ft, c, e[3] - 1), 1.0, places=3)                         # the embers held
        self.assertEqual(c.describe()["part"], "Late night: the embers")
        self.assertLessEqual(c._run.total / 60, 5.0)                                       # up to about 5 minutes

    def test_it_starts_where_the_lights_are_and_only_goes_forward(self):
        """Peter, 25 Nov (10:15, Theatre): the run's lead-in to midday read as a jump to cold white. Now the first
        thing is the next bit of the day: the same hour at the start, a gentle move, never backwards until the
        glide back to the real time."""
        for start in (10.25, 9.0, 1.5, 5.0, 15.5, 16.5, 17.5, 21.0, 23.5, 0.5):
            c, ft = a_clock(start)
            c.start_run(SUNSET)
            self.assertAlmostEqual(c.hour(), start, places=6, msg=start)
            total, prev, t, dt = c._run.total, c.hour(), 0.0, 0.05
            while t < total + 1:
                back = c.describe()["part"] == BACK                    # (the part this step starts in)
                t += dt
                h = at(ft, c, t)
                back = back or c.describe()["part"] == BACK            # (or ends in)
                step = wrapped(prev, h)
                most = 12 / clock.BACK_S if back else 0.25             # hours a second: the way back, or on
                self.assertLess(abs(step), most * dt + 1e-6, f"start {start}, {t:.2f} s in")
                if not back:
                    self.assertGreaterEqual(step, -1e-9, f"start {start}, {t:.2f} s in")       # forward only
                prev = h
            self.assertAlmostEqual(c.hour(), ft.wall())

    def test_a_run_started_in_the_evening_starts_in_the_firelight(self):
        c, ft = a_clock(21.0)
        c.start_run(SUNSET)
        self.assertEqual(c.describe()["part"], "Firelight burning down to late night")
        # the rest of the burn-down at the full run's pace (4 of its 7 hours), then the embers and the way back
        self.assertAlmostEqual(c._run.total, clock.EVENING_S * 4 / 7 + clock.EMBERS_S + clock.BACK_S)
        self.assertAlmostEqual(at(ft, c, clock.EVENING_S * 4 / 7), 1.0, places=3)

    def test_a_run_started_round_sunset_does_the_rest_of_it(self):
        c, ft = a_clock(16.5)
        c.start_run(SUNSET)
        self.assertEqual(c.describe()["part"], "Sunset: warming, then into firelight")
        self.assertAlmostEqual(ends(c)[0], clock.SUNSET_S * 0.75)
        self.assertAlmostEqual(at(ft, c, ends(c)[0]), SUNSET + 1, places=3)

    def test_a_run_started_in_the_small_hours_is_already_late_night(self):
        c, ft = a_clock(0.5)
        c.start_run(SUNSET)
        self.assertLess(c._run.total, clock.EMBERS_S + clock.BACK_S + 10)
        self.assertAlmostEqual(at(ft, c, ends(c)[0]), 1.0, places=3)

    def test_it_ends_back_on_the_real_time_by_itself(self):
        c, ft = a_clock(9.0)
        c.start_run(SUNSET)
        total = c._run.total
        self.assertTrue(c.describe()["running"])
        h = at(ft, c, total - 0.01)
        self.assertAlmostEqual(h, ft.wall(), places=2)
        at(ft, c, total + 0.01)
        st = c.describe()
        self.assertFalse(st["running"])
        self.assertTrue(st["real"])
        self.assertIsNone(c._run)                       # nothing left of it
        self.assertAlmostEqual(c.hour(), ft.wall())
        self.assertTrue(c.start_run(SUNSET))            # and another can start

    def test_it_goes_back_the_nearer_way(self):
        c, ft = a_clock(23.0)                           # 23:00: late night (01:00) is two hours ahead
        c.start_run(SUNSET)
        back = c._run.total - clock.BACK_S
        mid = at(ft, c, back + clock.BACK_S / 2)
        self.assertAlmostEqual(mid, (1.0 + wrapped(1.0, ft.wall()) / 2) % 24, places=2)
        self.assertLess(mid, 1.0)                       # back from 01:00 towards 23:00, not on round the day

    def test_one_run_at_a_time(self):
        c, ft = a_clock(9.0)
        self.assertTrue(c.start_run(SUNSET))
        at(ft, c, 30)
        self.assertFalse(c.start_run(SUNSET))

    def test_no_sunset_still_runs(self):
        c, ft = a_clock(9.0)
        self.assertTrue(c.start_run(None))
        self.assertAlmostEqual(at(ft, c, ends(c)[0]), clock.SUNSET_FALLBACK - 1, places=3)

    def test_pace_is_how_fast_the_clock_goes(self):
        c, ft = a_clock(9.0)
        self.assertEqual(c.pace(), 1.0)                                   # the real time
        c.start_run(SUNSET)
        at(ft, c, 10)
        self.assertAlmostEqual(c.pace(), 7 * 3600 / clock.DAY_MOST_S)     # 7 hours in a minute
        at(ft, c, ends(c)[2] + 1)
        self.assertEqual(c.pace(), 1.0)                                   # the embers' hold: never below real time
        at(ft, c, c._run.total + 1)
        self.assertEqual(c.pace(), 1.0)


class StartFrom(unittest.TestCase):
    """A run played from a chosen hour (Peter, 6 Dec 2026: the afternoon, sunset and evening at any time of day)."""

    def test_it_glides_to_that_hour_then_plays_the_run_started_then(self):
        c, ft = a_clock(20.0)                                    # this evening, from 13:00
        self.assertTrue(c.start_run(SUNSET, 13.0))
        self.assertAlmostEqual(c.hour(), 20.0, places=6)         # it starts where the lights are
        name, to, secs = c._run.parts[0]
        self.assertEqual((name, to % 24, secs), ("Going to 13:00", 13.0, clock.HOLD_GLIDE_MOST_S))
        self.assertEqual(c._run.parts[1:], clock._parts(13.0, SUNSET)[1])   # then the very run started at 13:00
        e = ends(c)
        self.assertAlmostEqual(at(ft, c, e[0]), 13.0, places=6)
        self.assertAlmostEqual(at(ft, c, e[1]), SUNSET - 1, places=3)       # the afternoon, then sunset ...
        self.assertAlmostEqual(at(ft, c, e[2]), SUNSET + 1, places=3)
        self.assertAlmostEqual(at(ft, c, e[3]), 1.0, places=3)             # ... the evening to late night
        at(ft, c, c._run.total + 0.01)
        self.assertFalse(c.running())                                       # and back on the real time by itself
        self.assertAlmostEqual(c.hour(), ft.wall())

    def test_the_whole_way_is_a_glide_and_after_the_glide_there_only_forward(self):
        for real, start in ((20.0, 13.0), (9.0, 15.0), (16.0, 13.0), (23.0, 0.5), (1.0, 23.5), (13.0, 13.0),
                            (2.0, 13.0), (14.0, 2.0)):
            c, ft = a_clock(real)
            c.start_run(SUNSET, start)
            lead = c._run.parts[0][2] if c._run.parts[0][0].startswith("Going to") else 0.0
            total, prev, t, dt = c._run.total, c.hour(), 0.0, 0.05
            self.assertAlmostEqual(prev, real, places=6)
            while t < total + 1:
                back = c.describe()["part"] == BACK
                t += dt
                h = at(ft, c, t)
                back = back or c.describe()["part"] == BACK
                step = wrapped(prev, h)
                self.assertLess(abs(step), 12 / clock.BACK_S * dt + 1e-6, f"{real} from {start}, {t:.2f} s")
                if t > lead + dt and not back:
                    self.assertGreaterEqual(step, -1e-9, f"{real} from {start}, {t:.2f} s")   # forward only
                prev = h
            self.assertAlmostEqual(c.hour(), ft.wall(), msg=f"{real} from {start}")

    def test_the_glide_there_goes_the_nearer_way_round(self):
        c, ft = a_clock(1.0)                                     # 01:00 to 23:30 is back 1.5 hours, not on 22.5
        c.start_run(SUNSET, 23.5)
        self.assertAlmostEqual(c._run.parts[0][2], 1.5 * clock.HOLD_GLIDE_S)
        ft.t = 0.75 * clock.HOLD_GLIDE_S
        self.assertAlmostEqual(wrapped(c.hour(), 0.25), 0.0, places=2)

    def test_from_the_real_hour_is_the_plain_run(self):
        c, ft = a_clock(13.0)
        c.start_run(SUNSET, 13.0)
        plain, _ = a_clock(13.0)
        plain.start_run(SUNSET)
        self.assertEqual(c._run.parts, plain._run.parts)                   # (no glide there: it is there)
        c, ft = a_clock(13.0 + 40 / 3600)                                   # 13:00:40, from 13:00: the same
        c.start_run(SUNSET, 13.0)
        self.assertNotIn("Going to", c._run.parts[0][0])
        self.assertAlmostEqual(c.hour(), ft.wall(), places=6)

    def test_one_run_at_a_time_and_a_stop_glides_back(self):
        c, ft = a_clock(20.0)
        c.start_run(SUNSET, 13.0)
        self.assertFalse(c.start_run(SUNSET, 15.0))
        self.assertFalse(c.hold(20.0))
        ft.t = 60
        self.assertTrue(c.stop_run())
        ft.t += clock.CANCEL_BACK_S + 0.01
        self.assertFalse(c.running())
        self.assertAlmostEqual(c.hour(), ft.wall())

    def test_reading_the_hours_he_types(self):
        self.assertEqual([clock.parse_clock(t) for t in ("13:00", "00:00", "23:59", "7:30", "16:15")],
                         [13.0, 0.0, 23 + 59 / 60, 7.5, 16.25])
        for bad in ("24:00", "13", "13:60", "-1:00", "-0:30", "+1:00", "1_3:00", " 13:00", "13:0", "1:2:3", "",
                    "noon", "١٣:00", 13, 13.0, None, True):
            self.assertIsNone(clock.parse_clock(bad), bad)


class Stopping(unittest.TestCase):
    def test_stop_glides_back_to_the_real_time(self):
        c, ft = a_clock(9.0)
        c.start_run(SUNSET)
        at(ft, c, ends(c)[0] + 50)                                             # sunset
        before = c.hour()
        self.assertTrue(c.stop_run())
        self.assertAlmostEqual(c.hour(), before, places=6)                     # no jump on stopping
        st = c.describe()
        self.assertTrue(st["running"] and st["stopped"])
        self.assertEqual(st["part"], BACK)
        self.assertAlmostEqual(st["secondsLeft"], clock.CANCEL_BACK_S, delta=0.1)
        self.assertTrue(c.stop_run())                   # (already on its way back: no change)
        self.assertAlmostEqual(c.describe()["secondsLeft"], clock.CANCEL_BACK_S, delta=0.1)
        prev, t0 = c.hour(), ft.t
        while ft.t < t0 + clock.CANCEL_BACK_S + 1:
            h = at(ft, c, ft.t + 0.05)
            self.assertLess(abs(wrapped(prev, h)), 12 / clock.CANCEL_BACK_S * 0.05 + 1e-6)
            prev = h
        self.assertFalse(c.describe()["running"])
        self.assertAlmostEqual(c.hour(), ft.wall())
        self.assertIsNone(c._run)


class TheHallwayKeepsUp(unittest.TestCase):
    """The hallway's slow follow (ECHO_DRIFT) is in seconds of the lights' clock: in a run it keeps up."""

    def moved(self, pace: float) -> float:
        hour = [sun.sun_times()[1] + 1.3]
        e = Engine({"w": 0, "hall": 1}, {"w": (0, 0.5), "hall": (1, 0.5)}, {"w": "wall", "hall": "wall"}, None,
                   lambda: hour[0], 0.0)
        e.configure(mode="living", whites=True, white_look="white-sun", echo={"hall": 0.6}, now=0.0)
        t = 0.0
        for _ in range(300):                            # settled in the firelight
            t += 0.05
            was = np.array(e.output("hall", t)[0], dtype=float)
        hour[0] = 13.0                                  # the day, all at once
        with mock.patch.object(clock, "pace", return_value=pace):
            for _ in range(4):
                t += 0.05
                now = np.array(e.output("hall", t)[0], dtype=float)
        return float(np.abs(now - was).sum())

    def test_a_fast_clock_drifts_faster_and_normal_is_unchanged(self):
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        slow, fast = self.moved(1.0), self.moved(100.0)
        self.assertGreater(fast, 3 * slow)
        self.assertAlmostEqual(self.moved(10000.0), fast)      # floored (ECHO_DRIFT_MIN): the fire's flicker smoothed


class HeldHours(unittest.TestCase):
    """The photo run (Peter, 25 Nov 2026): the same clock held still at one hour."""

    def test_it_glides_there_holds_then_goes_back_by_itself(self):
        c, ft = a_clock(14.0)
        self.assertTrue(c.hold(20.0))
        st = c.describe()
        self.assertEqual((st["running"], st["holding"], st["part"]), (True, False, "Going to 20:00"))
        ft.t = clock.HOLD_GLIDE_MOST_S + 1                        # (six hours away: the most the glide takes)
        st = c.describe()
        self.assertEqual((st["holding"], st["part"], st["clock"]), (True, "Holding 20:00", "20:00"))
        ft.t += clock.HOLD_S - 10
        self.assertAlmostEqual(c.hour(), 20.0, places=6)          # still, however long the photo takes
        ft.t += 10 + clock.BACK_S + 1                            # the laptop gone: back to the real time
        self.assertFalse(c.running())
        self.assertAlmostEqual(c.hour(), ft.wall(), places=3)

    def test_held_again_it_moves_on_from_where_it_is_and_holds_afresh(self):
        c, ft = a_clock(14.0)
        c.hold(20.0)
        ft.t = clock.HOLD_GLIDE_MOST_S + clock.HOLD_S - 5         # nearly timed out
        self.assertTrue(c.hold(22.0))
        self.assertEqual(c.describe()["part"], "Going to 22:00")
        ft.t += 2 * clock.HOLD_GLIDE_S + 1
        self.assertAlmostEqual(c.hour(), 22.0, places=6)
        ft.t += clock.HOLD_S - 30
        self.assertTrue(c.describe()["holding"])                  # the timeout started over
        self.assertTrue(c.hold(20.0))                             # and back (B)
        ft.t += 2 * clock.HOLD_GLIDE_S + 1
        self.assertAlmostEqual(c.hour(), 20.0, places=6)

    def test_late_holds_go_the_nearer_way_round(self):
        c, ft = a_clock(1.0)
        c.hold(23.5)
        ft.t = 0.75 * clock.HOLD_GLIDE_S                         # half way: 00:15, not mid-day
        self.assertAlmostEqual(wrapped(c.hour(), 0.25), 0.0, places=2)

    def test_no_hold_during_the_fast_run_or_a_stop(self):
        c, ft = a_clock(14.0)
        c.start_run(16.5)
        self.assertFalse(c.free(hold=True))
        self.assertFalse(c.hold(20.0))
        c, ft = a_clock(14.0)
        c.hold(20.0)
        self.assertFalse(c.free())                                # and no fast run during a hold
        self.assertFalse(c.start_run(16.5))
        c.stop_run()
        self.assertFalse(c.hold(22.0))                            # (gliding back: let it finish)
        self.assertFalse(c.describe()["holding"])
        ft.t += clock.CANCEL_BACK_S + 1
        self.assertTrue(c.free(hold=True))

    def test_clock_text_rounds_to_the_minute(self):
        self.assertEqual([clock.clock_text(h) for h in (19.999999999, 23.5, 23.9999999, 18.25, 0.0)],
                         ["20:00", "23:30", "00:00", "18:15", "00:00"])

    def test_the_photo_hours(self):
        self.assertEqual(clock.photo_hours(16.5), [17.0, 20.0, 22.0, 23.5])          # winter: firelit by 17:00
        self.assertEqual(clock.photo_hours(None), [17.0, 20.0, 22.0, 23.5])
        self.assertEqual(clock.photo_hours(18.25), [17.0, 18.25, 19.25, 20.0, 22.0, 23.5])  # handover, firelit
        self.assertEqual(clock.photo_hours(21.0), [17.0, 20.0, 21.0, 22.0, 23.5])    # midsummer: white at 20:00
        for sunset in np.arange(15.5, 22.5, 0.05):
            h = clock.photo_hours(sunset)
            self.assertLessEqual(len(h), clock.PHOTO_MOST)
            self.assertEqual(h, sorted(h))
            self.assertTrue(set(clock.PHOTO_HOURS) <= set(h))


class OnTheDesk(DeskCase):
    """The desk, the scenes and the palettes all read the one clock; the house keeps the real time."""

    def setUp(self):
        super().setUp()
        self.at_hour(10.0)
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        self.ft = FakeTime(0.0)
        c = Clock(monotonic=self.ft.mono)               # the real (pinned) wall clock, a stepped monotonic one
        p = mock.patch.object(clock, "CLOCK", c)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(server, "desk", self.desk)
        p.start()
        self.addCleanup(p.stop)

    def follow_the_sun(self, mode="living", scene=None):
        d = self.desk
        d.tune_mode(mode, palette="white-sun")
        d.set_mode(mode, scene=scene)
        if not server.power_on(d):
            server.set_power(d, True)
        self.assertTrue(server.power_on(d))

    def post(self, action):
        return asyncio.run(server.follow_sun_test_post({"action": action}))

    def post_body(self, body):
        return asyncio.run(server.follow_sun_test_post(body))

    def get(self):
        return asyncio.run(server.follow_sun_test_get())

    def files(self) -> dict:
        wait_saved()
        return {p.name: p.read_bytes() for p in Path(self.dir.name).iterdir() if p.is_file()}

    def run_to(self, t):
        """Seconds into the run, the desk's loop seeing it (its end puts back what was on)."""
        self.ft.t = t
        self.desk._sun_test_tick()

    def test_everything_follows_the_run_but_the_house(self):
        self.follow_the_sun()
        d = self.desk
        self.assertEqual(self.post("start")["running"], True)
        _, set_ = sun.sun_times()
        self.ft.t = ends(clock.CLOCK)[1]                                              # an hour after sunset
        fake = clock.hour()
        self.assertAlmostEqual(fake, set_ + 1, places=3)
        self.assertAlmostEqual(d._hour(), fake)
        self.assertAlmostEqual(d.run.engine.hour_fn(), fake)
        self.assertAlmostEqual(scenes._now_hour(), fake)
        self.assertAlmostEqual(d.house.hour_fn(), 10.0, places=3)                     # the house: the real time

    def test_the_lights_line_is_what_the_outputs_send(self):
        self.follow_the_sun()
        d = self.desk
        self.post("start")
        self.ft.t = ends(clock.CLOCK)[1]
        ids = [i for i in d._all_ids() if i in d.run_lights]
        for i in ids[1:]:
            d.lights[i].last_sent = d.boss.output(d.lights[i])           # (what the outputs do as they send)
        d.lights[ids[0]].last_sent = None
        with mock.patch.object(d.boss, "output", side_effect=AssertionError("works out a frame")):
            st = self.get()                                          # (reading it never moves the show on)
        self.assertEqual([x["id"] for x in st["lights"]], ids)
        self.assertEqual(st["lights"][0]["shows"], "nothing sent yet")
        for x in st["lights"][1:]:
            o = d.lights[x["id"]].last_sent
            if not o.on:
                self.assertEqual(x["shows"], "off")
            elif o.kelvin is not None:
                self.assertEqual(x["shows"], f"{o.kelvin} K {fire.colour_name(o.kelvin)}, {o.brightness}%")
            else:
                r, g, b = (round(c) for c in o.rgb)                  # (the line shows the whole numbers the wire sends)
                self.assertEqual(x["shows"], f"{hue_name(*rgb_to_hs(*o.rgb)).lower()} (RGB {r},{g},{b}), "
                                             f"{o.brightness}%")
        self.assertTrue(any(x["shows"] != "off" for x in st["lights"]))

    def test_one_sunset_for_the_words_and_the_run(self):
        self.follow_the_sun()
        _, set_ = sun.sun_times()
        with mock.patch.object(clock.CLOCK, "start_run", wraps=clock.CLOCK.start_run) as start:
            self.post("start")
        start.assert_called_once_with(set_, None)
        self.assertIn(f"sunset at {sun.clock(set_)}", fire.describe(set_ + 2))
        self.assertAlmostEqual(clock.hour(), 10.0, places=3)
        self.ft.t = ends(clock.CLOCK)[0] + clock.SUNSET_S / 2
        self.assertAlmostEqual(clock.hour(), set_, places=3)                          # the run's sunset is that one

    def test_start_needs_follows_the_sun_the_lights_on_and_no_music(self):
        d = self.desk
        d.tune_mode("living", palette="white-sun")
        d.set_mode("living")
        server.set_power(d, False)
        r = self.post("start")
        self.assertEqual(r.status_code, 409)
        self.assertFalse(clock.CLOCK.describe()["running"])
        self.follow_the_sun()
        d.tune_mode("living", palette=next(p for p, w in scenes.WHITE_LOOKS.items() if not w.get("sun")))
        self.assertEqual(self.post("start").status_code, 409)
        self.assertFalse(clock.CLOCK.describe()["running"])
        self.assertEqual(self.post("dance").status_code, 400)
        self.follow_the_sun("theatre", "bright")
        d.house.hearing.situation = "music"
        r = self.post("start")
        self.assertEqual(r.status_code, 409)
        self.assertIn(b"music is playing, stop it first", r.body)
        self.assertFalse(clock.CLOCK.describe()["running"])
        self.assertEqual((d.mode, d.theatre_scene, d.sun_test), ("theatre", "bright", None))

    def test_a_second_start_is_refused_and_stop_brings_it_back(self):
        self.follow_the_sun()
        self.post("start")
        self.assertEqual(self.post("start").status_code, 409)
        self.run_to(60)
        st = self.post("stop")
        self.assertTrue(st["stopped"])
        self.ft.t = 60 + clock.CANCEL_BACK_S + 0.1
        self.assertTrue(self.get()["running"])                # the clock is back, the mode not yet: not over
        self.run_to(self.ft.t)
        st = self.get()
        self.assertTrue(st["real"])
        self.assertFalse(st["running"])
        self.assertIsNone(self.desk.sun_test)
        self.assertAlmostEqual(self.desk._hour(), clock.real_hour())

    def test_nothing_is_saved_or_set(self):
        self.follow_the_sun()
        d = self.desk
        before = (self.files(), d.palette, d.mode, d.master, dict(d.day), d.house.on)
        self.post("start")
        self.run_to(100)
        self.post("stop")
        self.run_to(200)
        self.get()
        self.assertEqual((self.files(), d.palette, d.mode, d.master, dict(d.day), d.house.on), before)

    def test_from_a_chosen_hour_on_the_desk(self):
        """{"action": "start", "from": "13:00"} at 10:00: the lights glide on to 13:00, then the run from there."""
        self.follow_the_sun("theatre", "bright")
        d = self.desk
        before = (self.files(), d.palette, d.master, dict(d.day), d.house.on)
        st = self.post_body({"action": "start", "from": "13:00", "dry_run": True})
        self.assertEqual((st["dryRun"], st["fromClock"], st["running"]), (True, "13:00", False))
        st = self.post_body({"action": "start", "from": "13:00"})
        self.assertEqual((st["running"], st["part"]), (True, "Going to 13:00"))
        self.assertEqual(d.mode, "living")
        self.run_to(clock.HOLD_GLIDE_S * 3 + 0.01)
        self.assertAlmostEqual(clock.hour(), 13.0, places=2)
        self.assertEqual(self.get()["part"], "The day, on to an hour before sunset")
        self.run_to(clock.CLOCK._run.total + 0.01)
        st = self.get()
        self.assertEqual((st["running"], st["real"]), (False, True))
        self.assertEqual((d.mode, d.theatre_scene), ("theatre", "bright"))                # the mode it found back
        self.assertEqual((self.files(), d.palette, d.master, dict(d.day), d.house.on), before)  # nothing saved

    def test_from_keeps_every_refusal(self):
        d = self.desk
        self.follow_the_sun()
        for bad in ("25:00", "13", "1:60", True, None, 24, -1, float("nan"), [13]):
            r = self.post_body({"action": "start", "from": bad})
            self.assertEqual(r.status_code, 400, bad)
        for mixed in ({"action": "start", "hour": 13}, {"action": "hold", "hour": 20, "from": "13:00"}):
            self.assertEqual(self.post_body(mixed).status_code, 400, mixed)                # (not a different run)
        self.assertEqual(self.post_body({"action": "hold", "hour": "20:30", "dry_run": True})["holdClock"], "20:30")
        self.assertEqual(self.post_body({"action": "start", "from": 13.5, "dry_run": True})["fromClock"], "13:30")
        d.house.hearing.situation = "music"
        r = self.post_body({"action": "start", "from": "13:00"})
        self.assertEqual(r.status_code, 409)
        self.assertIn(b"music is playing, stop it first", r.body)
        d.house.hearing.situation = "quiet"
        with mock.patch.object(d.colour_test, "running", return_value=True):
            r = self.post_body({"action": "start", "from": "13:00"})
        self.assertEqual(r.status_code, 409)
        self.assertIn(b"the colour test is running", r.body)
        server.set_power(d, False)
        r = self.post_body({"action": "start", "from": "13:00"})
        self.assertEqual(r.status_code, 409)
        self.assertIn(b"the lights are off", r.body)
        self.assertFalse(clock.CLOCK.running())
        self.assertIsNone(d.sun_test)

    def test_from_theatre_it_plays_living_and_puts_theatre_back(self):
        """Peter, 25 Nov: run from Theatre ("bright"), the room kept the TV's daylight white. The run is judged in
        Living; after, Theatre "bright" is back (the house's slow glide) and nothing was learned. A restart part-way
        is back in Theatre too."""
        self.follow_the_sun("theatre", "bright")
        d = self.desk
        d.house.hearing.situation = "screen"
        habits = self.files().get("habits.json")
        self.post("start")
        self.assertEqual((d.mode, d.sun_test), ("living", ("theatre", "bright")))
        self.assertEqual((d._state_dict()["mode"], d._state_dict()["theatre_scene"]), ("theatre", "bright"))
        with mock.patch.object(d, "set_mode", wraps=d.set_mode) as set_mode:
            self.run_to(ends(clock.CLOCK)[-1] + 0.1)
        set_mode.assert_called_once_with("theatre", scene="bright", by="house", bars=MODE_GLIDE_BARS)
        self.assertEqual((d.mode, d.theatre_scene, d.sun_test), ("theatre", "bright", None))
        self.assertEqual(self.files().get("habits.json"), habits)             # nothing learned

    def test_a_change_heard_during_the_run_is_made_after_it(self):
        self.follow_the_sun("theatre", "bright")
        d = self.desk
        d.house.hearing.situation = "screen"
        d.house.held.add("palette")
        self.post("start")
        with mock.patch.object(d.house.hearing, "update", return_value="quiet"):
            d.house.tick(0.0, None, d)
        self.assertEqual(d.mode, "living")                                    # held off ...
        self.assertEqual((d.house.missed, d.house.held), (False, set()))      # (his earlier choices over now)
        with mock.patch.object(d.house, "decide") as decide, mock.patch.object(d, "set_mode") as set_mode:
            self.run_to(ends(clock.CLOCK)[-1] + 0.1)
        decide.assert_called_once_with(d, bars=MODE_GLIDE_BARS, take_back=False)   # ... and made, once, instead
        set_mode.assert_not_called()
        self.assertIsNone(d.house.missed)

    def test_letting_the_house_decide_again_during_the_run_counts(self):
        self.follow_the_sun("theatre", "bright")
        d = self.desk
        d.house.hearing.situation = "screen"
        self.post("start")
        d.house.release(d)
        self.assertEqual(d.mode, "living")
        self.assertIs(d.house.missed, True)
        with mock.patch.object(d.house, "decide") as decide:
            self.run_to(ends(clock.CLOCK)[-1] + 0.1)
        decide.assert_called_once_with(d, bars=MODE_GLIDE_BARS, take_back=True)

    def test_his_own_change_during_the_run_stays(self):
        for mode, scene in (("theatre", "casual"), ("living", None)):
            with self.subTest(mode):
                self.follow_the_sun("theatre", "bright")
                d = self.desk
                d.house.hearing.situation = "screen"
                t0 = self.ft.t
                self.post("start")
                with mock.patch.object(d.house.hearing, "update", return_value="quiet"):
                    d.house.tick(0.0, None, d)                            # a change heard, then his choice
                d.set_mode(mode, scene=scene)
                self.run_to(t0 + ends(clock.CLOCK)[-1] + 0.1)             # (the house decides: his choice held)
                self.assertEqual(d.mode, mode)
                if scene:
                    self.assertEqual(d.theatre_scene, scene)
                self.assertIsNone(d.sun_test)
                self.ft.t += 1000

    def test_the_bar_is_back_to_what_it_was_after_late_night(self):
        """Peter, 25 Nov: after the run the light bar was left red. The script said "back on real time" while the
        clock was still gliding back from late night; once the run is really over the bar is what it was before
        (Theatre "bright" by day: daylight white)."""
        p = mock.patch.object(time, "monotonic", self.ft.mono)                # the desk's glides on the same clock
        p.start()
        self.addCleanup(p.stop)
        self.follow_the_sun("theatre", "bright")
        d = self.desk
        bar = d.lights["bar"]
        self.run_to(30)                                                       # settled
        before = d.boss.output(bar)
        self.post("start")
        e = ends(clock.CLOCK)
        t0 = self.ft.t
        for t in np.arange(t0, t0 + e[3], 1.0):                               # on to the embers
            self.run_to(t)
            d.boss.output(bar)
        self.assertAlmostEqual(clock.hour(), 1.0, delta=0.05)                 # late night
        night = d.boss.output(bar)
        self.assertFalse(self.close(night, before) and night.kelvin == before.kelvin)
        self.post("stop")
        for t in np.arange(self.ft.t, self.ft.t + clock.CANCEL_BACK_S + 60, 1.0):   # (and Theatre's glide back)
            self.run_to(t)
            d.boss.output(bar)
        self.assertFalse(clock.CLOCK.running())
        after = d.boss.output(bar)
        self.assertEqual((d.mode, d.theatre_scene), ("theatre", "bright"))
        self.assertEqual((after.on, after.kelvin, after.rgb), (before.on, before.kelvin, before.rgb))
        self.assertLessEqual(abs(after.brightness - before.brightness), 1)


class PhotoHolds(OnTheDesk):
    """The photo run on the desk: /api/follow-sun-test {"action": "hold", "hour": h} (scripts/sun-photo-test.ps1)."""

    def hold(self, hour, **more):
        return asyncio.run(server.follow_sun_test_post({"action": "hold", "hour": hour, **more}))

    def test_a_hold_plays_living_at_that_hour_and_ends_with_the_mode_back(self):
        self.follow_the_sun("theatre", "bright")
        d = self.desk
        st = self.hold(20.0)
        self.assertTrue(st["running"])
        self.assertEqual((d.mode, d.sun_test), ("living", ("theatre", "bright")))
        self.ft.t = clock.HOLD_GLIDE_MOST_S + 1
        st = self.get()
        self.assertEqual((st["holding"], st["clock"]), (True, "20:00"))
        self.assertAlmostEqual(d._hour(), 20.0, places=6)
        self.assertAlmostEqual(d.run.engine.hour_fn(), 20.0, places=6)
        self.assertAlmostEqual(d.house.hour_fn(), 10.0, places=2)                     # the house: the real time
        self.hold(22.0)                                                               # the next step
        self.assertEqual(d.sun_test, ("theatre", "bright"))                           # (still what it found)
        self.run_to(self.ft.t + 2 * clock.HOLD_GLIDE_S + 1)
        self.assertAlmostEqual(d._hour(), 22.0, places=6)
        self.run_to(self.ft.t + clock.HOLD_S + clock.BACK_S + 1)                    # no word: back by itself
        st = self.get()
        self.assertEqual((st["running"], st["real"]), (False, True))
        self.assertEqual((d.mode, d.theatre_scene, d.sun_test), ("theatre", "bright", None))

    def test_stop_brings_it_back(self):
        self.follow_the_sun()
        self.hold(23.5)
        self.run_to(60)
        self.assertTrue(self.post("stop")["stopped"])
        self.run_to(60 + clock.CANCEL_BACK_S + 0.1)
        self.assertFalse(self.get()["running"])
        self.assertAlmostEqual(self.desk._hour(), clock.real_hour())

    def test_refusals(self):
        d = self.desk
        self.follow_the_sun()
        for bad in (None, "20", True, 24, -1, float("nan"), float("inf")):
            r = self.hold(bad)
            self.assertEqual(r.status_code, 400, bad)
        d.house.hearing.situation = "music"
        r = self.hold(20.0)
        self.assertEqual(r.status_code, 409)
        self.assertIn(b"music is playing, stop it first", r.body)
        r = self.hold(20.0, dry_run=True)
        self.assertEqual(r.status_code, 409)                                          # (a dry run says so too)
        d.house.hearing.situation = "quiet"
        self.post("start")                                                            # the fast run going
        r = self.hold(20.0)
        self.assertEqual(r.status_code, 409)
        self.assertIn(b"a test run is already going", r.body)
        self.assertFalse(self.get()["holding"])
        self.assertFalse(clock.CLOCK._run.held)

    def test_a_dry_run_changes_nothing(self):
        self.follow_the_sun("theatre", "bright")
        d = self.desk
        before = (self.files(), d.palette, d.mode, d.theatre_scene, d.master, d.house.on)
        st = self.hold(20.0, dry_run=True)
        self.assertEqual((st["dryRun"], st["holdClock"], st["running"]), (True, "20:00", False))
        st = self.post_body({"action": "stop", "dry_run": True})
        self.assertEqual((st["dryRun"], st["running"]), (True, False))
        self.assertIsNone(d.sun_test)
        self.assertEqual((self.files(), d.palette, d.mode, d.theatre_scene, d.master, d.house.on), before)
        st = self.post_body({"action": "start", "dry_run": True})                    # (a dry start too)
        self.assertEqual((st["dryRun"], st["running"]), (True, False))
        self.assertFalse(clock.CLOCK.running())
        self.hold(20.0)
        st = self.post_body({"action": "stop", "dry_run": True})
        self.assertFalse(st["stopped"])                                               # (a dry stop: still held)

    def test_the_status_lists_the_photo_steps(self):
        st = self.get()
        hours = clock.photo_hours(sun.sun_times()[1])
        self.assertEqual([s["hour"] for s in st["photoSteps"]], [round(h, 4) for h in hours])
        self.assertEqual(st["photoSteps"][0]["clock"], "17:00")
        self.assertEqual(st["photoSteps"][-1]["clock"], "23:30")


if __name__ == "__main__":
    unittest.main()
