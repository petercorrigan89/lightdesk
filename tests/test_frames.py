"""The frame clock (frames.py): one steady beat for the whole desk. Step 3, 4 Dec: before it, the output tick slept
until whichever light was due first, the house ran on its own 0.1 s loop, and the world model moved on inside whichever
light happened to be drawn first after 20 ms. Now every frame reads the world once, moves the shows on once, gives the
house its turn every HOUSE_SECONDS, and sends each light whose slot falls in it.

Run: .venv/Scripts/python.exe -m unittest tests.test_frames
"""
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from lightdesk import desk as desk_mod
from lightdesk import outputs as outputs_mod
from lightdesk.engine import Engine
from lightdesk.frames import EARLY, HOUSE_SECONDS, FrameClock
from tests.helpers import real_desk

START = 1000.0


def run(clock: FrameClock, rate: float, seconds: float, lights: dict[str, float] | None = None, house=False):
    """Every frame for seconds from START, on its boundary: {light: frames it was due in}, and the house's turns."""
    sent = {i: [] for i in (lights or {})}
    turns = []
    now = START
    while now < START + seconds - 1e-9:
        if clock.advance(now, rate) is not None:
            for i, r in (lights or {}).items():
                if clock.due(i, r):
                    sent[i].append(clock.n)
            if house and clock.house_due():
                turns.append(clock.n)
        now = clock.next_at(now)
    return sent, turns


class Boundaries(unittest.TestCase):
    def test_frames_sit_on_fixed_boundaries_from_the_start(self):
        c = FrameClock()
        self.assertEqual(c.advance(START, 40), (0, 0.0))
        self.assertAlmostEqual(c.next_at(START), START + 0.025)
        self.assertIsNone(c.advance(START + 0.01, 40))           # still inside frame 0
        self.assertEqual(c.advance(START + 0.025, 40), (0, 0.0))
        self.assertEqual(c.n, 1)

    def test_a_wake_a_hair_early_takes_the_frame(self):
        c = FrameClock()
        c.advance(START, 40)
        moved = c.advance(START + 0.025 - EARLY / 2, 40)
        self.assertIsNotNone(moved)
        self.assertEqual(c.n, 1)

    def test_an_overrun_skips_to_the_next_boundary_and_counts_what_it_passed(self):
        c = FrameClock()
        c.advance(START, 40)
        skipped, late = c.advance(START + 0.110, 40)              # frames 1-3 passed by; frame 4 began 10 ms ago
        self.assertEqual((skipped, c.n), (3, 4))
        self.assertAlmostEqual(late, 0.010)
        self.assertAlmostEqual(c.next_at(START + 0.110), START + 0.125)   # no burst to catch up: the next boundary

    def test_the_boundaries_never_drift(self):
        """A hundred thousand frames on: still exactly on start + n / rate (each frame's time worked out from the
        start, never added up frame by frame)."""
        c = FrameClock()
        c.advance(START, 40)
        now = START
        for _ in range(100_000):
            now = c.next_at(now)
            c.advance(now, 40)
        self.assertEqual(c.n, 100_000)
        self.assertAlmostEqual(now, START + 2500.0, places=6)

    def test_a_changed_rate_starts_the_boundaries_again(self):
        c = FrameClock()
        c.advance(START, 40)
        c.advance(START + 0.025, 40)
        self.assertEqual(c.advance(START + 0.030, 60), (0, 0.0))  # a strip's fps raised: frame 0 of the new rate
        self.assertEqual((c.start, c.n, c.rate), (START + 0.030, 0, 60))
        self.assertAlmostEqual(c.next_at(START + 0.030), START + 0.030 + 1 / 60)


class Slots(unittest.TestCase):
    def test_a_light_at_the_frame_rate_goes_every_frame(self):
        sent, _ = run(FrameClock(), 40, 1.0, {"bar": 40})
        self.assertEqual(sent["bar"], list(range(40)))

    def test_a_divider_goes_every_nth_frame(self):
        sent, _ = run(FrameClock(), 40, 1.0, {"half": 20, "wisp": 2})
        self.assertEqual(sent["half"], list(range(0, 40, 2)))
        self.assertEqual(sent["wisp"], [0, 20])

    def test_a_rate_that_does_not_divide_comes_out_exact_over_time(self):
        """3 a second at 40 frames a second: slots 13 or 14 frames apart, exactly 3 a second over a minute."""
        sent, _ = run(FrameClock(), 40, 60.0, {"odd": 3})
        self.assertEqual(len(sent["odd"]), 180)
        gaps = {b - a for a, b in zip(sent["odd"], sent["odd"][1:])}
        self.assertEqual(gaps, {13, 14})

    def test_a_light_new_to_the_clock_goes_at_once(self):
        c = FrameClock()
        run(c, 40, 0.5, {"bar": 40})
        c.advance(START + 0.5, 40)
        self.assertTrue(c.due("new", 2))
        self.assertFalse(c.due("new", 2))                         # then on its own slots, from the frame it was first seen

    def test_slots_a_slow_frame_passed_by_are_not_made_up(self):
        c = FrameClock()
        c.advance(START, 40)
        self.assertTrue(c.due("bar", 40))
        c.advance(START + 0.2, 40)                                # 7 frames passed by
        self.assertTrue(c.due("bar", 40))
        self.assertFalse(c.due("bar", 40))                        # one send, not eight


class House(unittest.TestCase):
    """The house's turn: every HOUSE_SECONDS (0.1 s, as the old HOUSE_TICK loop slept), so every 4th frame at 40."""

    def test_every_4th_frame_at_40(self):
        _, turns = run(FrameClock(), 40, 10.0, house=True)
        self.assertEqual(turns, list(range(0, 400, 4)))

    def test_10_a_second_whatever_the_frame_rate(self):
        """No slower than the old loop: it slept 0.1 s and then did its work, so it came round at most 10 a second
        (less by its own work time and the sleep's lateness). The frame's turn is exactly 10 a second."""
        for rate in (20, 40, 60, 120, 10):
            _, turns = run(FrameClock(), rate, 10.0, house=True)
            self.assertEqual(len(turns), round(10.0 / HOUSE_SECONDS), rate)

    def test_a_turn_a_slow_frame_passed_by_comes_on_the_next_frame(self):
        c = FrameClock()
        c.advance(START, 40)
        self.assertTrue(c.house_due())
        c.advance(START + 0.025, 40)
        self.assertFalse(c.house_due())
        c.advance(START + 0.130, 40)                              # frame 5: frame 4 (the house's) passed by
        self.assertTrue(c.house_due())
        c.advance(START + 0.150, 40)
        self.assertFalse(c.house_due())


class OneReadingAFrame(unittest.TestCase):
    """The real desk: each frame reads the hour and the music once, moves each running show's world model on once,
    and every light drawn in it reads that one reading."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.desk = real_desk(self.addCleanup, tmp.name)
        for light in self.desk.lights.values():
            light.driver.online = False                           # nothing sent: the frame's own work is under test

    def test_the_frame_reads_the_hour_once(self):
        d = self.desk
        hours = iter(range(100))
        with mock.patch.object(desk_mod.clock, "hour", side_effect=lambda: float(next(hours))):
            frame = d.begin_frame(START, False)
            self.assertEqual(frame.hour, 0.0)
            self.assertEqual((d._hour(), d._hour()), (0.0, 0.0))  # every reader in the frame: the one reading
            d.begin_frame(START + 0.025, False)
            self.assertEqual(d._hour(), 1.0)

    def test_the_world_model_moves_on_once_a_frame_for_each_running_show(self):
        d = self.desk
        features = SimpleNamespace(active=True)
        run_, prev = mock.Mock(), mock.Mock()
        d.run, d.run_prev = run_, prev
        with mock.patch.object(desk_mod, "listener", SimpleNamespace(features=features)):
            frame = d.begin_frame(START, False)
        self.assertIs(frame.features, features)
        run_.engine.update.assert_called_once_with(START, features)
        prev.engine.update.assert_called_once_with(START, features)

    def test_nothing_heard_moves_nothing(self):
        d = self.desk
        run_ = mock.Mock()
        d.run, d.run_prev = run_, None
        with mock.patch.object(desk_mod, "listener", SimpleNamespace(features=SimpleNamespace(active=False))):
            d.begin_frame(START, False)
        run_.engine.update.assert_not_called()

    def test_the_tick_begins_one_frame_and_gives_the_house_its_turn(self):
        d = self.desk
        o = outputs_mod.Outputs(d)
        o.frames = FrameClock()
        with mock.patch.object(d, "begin_frame", wraps=d.begin_frame) as begun, \
                mock.patch.object(d, "house_frame") as house:
            now = START
            for _ in range(8):
                o.tick(now)
                o.tick(now + 0.001)                               # a second pass inside the same frame: nothing
                now = o.frames.next_at(now)
        self.assertEqual(begun.call_count, 8)
        self.assertEqual([c.args[1] for c in begun.call_args_list], [True, False, False, False] * 2)
        self.assertEqual(house.call_count, 2)

    def test_the_house_turn_counts_the_palette_by_the_time_between_turns(self):
        d = self.desk
        d.begin_frame(START, False)
        with mock.patch.object(d.palette_use, "tick", return_value=False) as used, \
                mock.patch.object(d.house, "tick", return_value=False):
            d.house_frame(START)
            d.house_frame(START + 0.1)
            d.house_frame(START + 5.0)                            # a long gap counts at most a second
        self.assertEqual([round(c.args[1], 3) for c in used.call_args_list], [0.0, 0.1, 1.0])

    def test_the_shows_colour_choices_read_the_frames_hour(self):
        """The palette picker (late at night it goes deeper) and the colour plan read the show's hour, which is the
        frame's (Desk._hour): they used to read the clock themselves, so one frame could hold two hours."""
        e = Engine({"a": 0}, {"a": (0.5, 0.5)}, {"a": "floor"}, None, lambda: 23.0, 0.0)
        self.assertEqual((e.flow.hour_fn(), e.plan.hour_fn()), (23.0, 23.0))
        e.hour_fn = lambda: 4.0                                   # (a sun test, or a test's own clock)
        self.assertEqual((e.flow.hour_fn(), e.plan.hour_fn()), (4.0, 4.0))

    def test_the_first_music_light_in_a_frame_reads_this_frames_colour(self):
        """Music's colours are worked out once a frame (Engine._music_colour, shared with the room's anchor): the first
        light drawn in a new frame starts the memo again, never reading the last frame's colour."""
        d = self.desk
        d.set_mode("music")
        e = d.run.engine
        lid = next(x for x in e.positions if x not in e.echo)
        e.light_colour[lid] = SimpleNamespace(at=lambda t: (255.0, 0.0, 0.0) if t < START + 1 else (0.0, 0.0, 255.0))
        dials = e.dials()
        with mock.patch.object(desk_mod.clock, "hour", return_value=12.0):
            e._frame = START
            was = e._music_colour(lid, START, dials)[0]       # the last frame's colour, remembered
            e._frame = START + 3.0
            got = e._music_colour(lid, START + 3.0, dials)[0]
            e._music_colours.clear()
            self.assertEqual(got, e._music_colour(lid, START + 3.0, dials)[0])
        self.assertNotEqual(got, was)

    def test_a_show_whose_world_model_fails_never_stops_the_frame(self):
        """An engine that throws in update (begin_frame) is that show's trouble alone: the frame goes on, the house
        gets its turn, the lights are still sent, the tick returns (so the watchdog gets its beat), and it's said once."""
        d = self.desk
        o = outputs_mod.Outputs(d)
        o.frames = FrameClock()
        run_ = mock.Mock()
        run_.engine.update.side_effect = RuntimeError("no")
        d.run, d.run_prev = run_, None
        light = next(iter(d.lights.values()))
        light.driver.online = True
        features = SimpleNamespace(active=True)
        with mock.patch.object(desk_mod, "listener", SimpleNamespace(features=features)),                 mock.patch.object(d, "house_frame") as house, mock.patch.object(o, "send") as send,                 self.assertLogs("lightdesk", "ERROR") as logs:
            now = START
            for _ in range(8):
                o.tick(now)                                       # never raises
                now = o.frames.next_at(now)
        self.assertEqual(run_.engine.update.call_count, 8)
        self.assertEqual(house.call_count, 2)
        self.assertGreater(send.call_count, 0)
        self.assertEqual(len(logs.output), 1)                     # said once, not every frame
        self.assertIsNone(d.frame)                                # and the frame ended with the tick

    def test_the_house_failing_never_stops_the_frame(self):
        d = self.desk
        d.begin_frame(START, False)
        with mock.patch.object(d.house, "tick", side_effect=RuntimeError("no")), \
                mock.patch.object(d.palette_use, "tick", side_effect=RuntimeError("no")), \
                self.assertLogs("lightdesk", "ERROR") as logs:
            d.house_frame(START)
        self.assertEqual(len(logs.output), 2)


if __name__ == "__main__":
    unittest.main()
