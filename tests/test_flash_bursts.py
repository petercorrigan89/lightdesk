"""Flashing in bursts (Peter, 21 Nov): rapid flashing lasts at most about a bar, then rests about two bars; steady
beat pulses and double hits are never held. The guard is the backstop in seconds; FlashLimit.retrigger plans it in bars."""
import random
import unittest

import numpy as np

from lightdesk.colour import xyz_many
from lightdesk.safety import (
    BURST_S, COINCIDE, MAX_FLASHES, QUICK, REST_S, STEP, WINDOW, FlashLimit, is_saturated_red,
    saturated_red_many,
)
from tests.helpers import DeskCase

FPS = 40
GREY = tuple(xyz_many((200, 200, 200))[0])          # (desk colour, XYZ: what the limit is handed)


def xyz(rgb):
    """Bar RGB (as light) as the desk colour the limit is handed: one colour, or rows of them."""
    rows = xyz_many(rgb)
    return rows if np.ndim(rgb) == 2 else tuple(rows[0])


def drive(flash_at, until, guard=None):
    """A light flashing (0 -> 60 brightness for 0.1 s) at each time in flash_at, 40 frames a second: the times at
    which a flash actually showed."""
    guard = guard or FlashLimit()
    shown, was = [], 0.0
    for k in range(int(until * FPS)):
        t = k / FPS
        on = any(a <= t < a + 0.1 for a in flash_at)
        _, level = guard("a", t, GREY, 60.0 if on else 0.0)
        if level > 30 and was <= 30:
            shown.append(t)
        was = level
    return shown


class GuardBursts(unittest.TestCase):
    def test_steady_beat_pulses_never_held(self):
        beat = 60 / 128
        times = [1 + k * beat for k in range(60)]
        self.assertEqual(len(drive(times, 31)), 60)

    def test_double_hits_never_held(self):
        times = [1 + bar * 1.875 + d for bar in range(12) for d in (0.0, 0.25)]   # a pair every bar
        self.assertEqual(len(drive(times, 25)), 24)

    def test_rapid_flashing_bursts_then_rests(self):
        times = [1 + k * 0.35 for k in range(60)]                             # 0.35 s apart for 21 s
        shown = drive(times, 23)
        bursts, run = [], [shown[0]]
        for a, b in zip(shown, shown[1:]):
            if b - a < 1.5:                       # (a gap of 0.7 inside a burst is the 3-a-second cap at work)
                run.append(b)
            else:
                bursts.append(run)
                run = [b]
        bursts.append(run)
        self.assertGreater(len(bursts), 2)
        for run in bursts:
            self.assertLessEqual(run[-1] - run[0], BURST_S + 1 / FPS)
        for a, b in zip(bursts, bursts[1:]):
            self.assertGreaterEqual(b[0] - a[-1], REST_S - 1 / FPS)

    def test_held_rise_is_the_same_flash_tried_again(self):
        """A light held just under its rise isn't a fresh flash each frame: once the rest is over it shows."""
        g = FlashLimit()
        drive([1 + k * 0.35 for k in range(12)], 6, g)
        t, level = 6.0, 0.0
        while level < 30 and t < 15:
            _, level = g("a", t, GREY, 60.0)
            t += 1 / FPS
        self.assertLess(t, 6.0 + REST_S + 0.1)

    def test_rise_and_red_together_count_once(self):
        """A double hit whose flashes also turn red is still a double hit: the next quick flash isn't rested."""
        g = FlashLimit()
        for t, lv, rgb in ((1.0, 0, (200, 200, 200)), (1.05, 60, (220, 10, 10)), (1.15, 0, (200, 200, 200)),
                           (1.3, 60, (220, 10, 10))):
            g("a", t, xyz(rgb), lv)
        self.assertEqual(g.state["a"]["n"], 1)
        self.assertLess(g.state["a"]["rest"], 1.3)

    def test_many_matches_one_light_with_bursts(self):
        rng = random.Random(3)
        n = 6
        many, ones = FlashLimit(), [FlashLimit() for _ in range(n)]
        for k in range(FPS * 30):
            t = k / FPS
            levels = np.array([rng.choice((0.0, 60.0)) if rng.random() < 0.2 else 0.0 for _ in range(n)])
            rgb = np.array([(220, 10, 10) if rng.random() < 0.1 else (200, 200, 200) for _ in range(n)], float)
            colour = xyz(rgb)
            out_colour, out_level = many("bar", t, colour, levels)
            for i in range(n):
                r, lv = ones[i]("x", t, tuple(colour[i]), float(levels[i]))
                self.assertAlmostEqual(out_level[i], lv)
                self.assertEqual(tuple(out_colour[i]), tuple(r))


class RedLine(unittest.TestCase):
    """Into saturated red at 80% red, out below 78%: rounding jitter on a deep red-orange isn't red flashing."""
    ON_LINE = ((200, 30, 20), (200, 31, 20))          # red's share 0.80 and 0.797: one step of jitter apart

    def red_changes(self, colours, many=False):
        g, n = FlashLimit(hold=False), 0
        for k, rgb in enumerate(colours):
            if many:
                g("bar", k / FPS, xyz([rgb] * 4), np.full(4, 60.0))
                n += int(np.asarray(g.flashed).sum())
            else:
                g("a", k / FPS, xyz(rgb), 60.0)
                n += bool(g.flashed)
        return n

    def test_the_line_has_hysteresis(self):
        self.assertTrue(is_saturated_red(xyz((200, 30, 20))))
        self.assertFalse(is_saturated_red(xyz((200, 31, 20))))
        self.assertTrue(is_saturated_red(xyz((200, 31, 20)), was=True))
        self.assertTrue(is_saturated_red(xyz((200, 36, 20)), was=True))      # 0.781
        self.assertFalse(is_saturated_red(xyz((200, 37, 20)), was=True))     # 0.778
        rgb = np.array([(200, 31, 20), (200, 31, 20), (200, 70, 20)], float)
        self.assertEqual(saturated_red_many(xyz(rgb), np.array([False, True, True])).tolist(), [False, True, False])

    def test_jitter_on_the_line_never_toggles(self):
        jitter = [self.ON_LINE[k % 2] for k in range(FPS * 5)]
        self.assertEqual(self.red_changes(jitter), 0)
        self.assertEqual(self.red_changes(jitter, many=True), 0)

    def test_red_to_red_orange_flashing_still_counts(self):
        a, b = (240, 10, 0), (180, 60, 0)                                     # red's share 0.96 and 0.75
        flips = [a if int(k * 20 / FPS) % 2 == 0 else b for k in range(FPS * 5)]       # 10 Hz for 5 s
        crossings = sum(x != y for x, y in zip(flips, flips[1:]))
        self.assertGreater(crossings, 90)
        self.assertEqual(self.red_changes(flips), crossings)
        self.assertEqual(self.red_changes(flips, many=True), 4 * crossings)

    def test_a_real_rise_and_fall_still_count(self):
        white, red = (150, 120, 100), (220, 10, 10)
        moves = [white] * 10 + [red] * 10 + [white] * 10
        self.assertEqual(self.red_changes(moves), 2)
        self.assertEqual(self.red_changes(moves, many=True), 8)             # 4 LEDs, in and out


class PlanInBars(unittest.TestCase):
    def test_quick_window_to_the_bar_line_then_two_bars_rest(self):
        plan, beat, bar_len = FlashLimit(), 60 / 128, 4 * 60 / 128
        last, fired, t = 0.0, [], 0.5
        while t < 20:
            bar = int(t // bar_len)
            if plan.retrigger(t, last, bar, beat):
                fired.append((t, bar))
                last = t
            t += 0.34
        quick = [b for (a, _), (b, _) in zip(fired, fired[1:]) if b - a < QUICK]
        bars = {}
        for b in quick:
            bars.setdefault(int(b // bar_len), []).append(b)
        opened = sorted(bars)
        self.assertGreater(len(opened), 1)
        for x, y in zip(opened, opened[1:]):
            self.assertGreaterEqual(y - x, 3)                     # two whole bars of rest between windows
            self.assertGreaterEqual(bars[y][0] - bars[x][-1], REST_S)

    def test_beat_pace_always_goes(self):
        plan = FlashLimit()
        self.assertTrue(all(plan.retrigger(1 + k * 0.5, 1 + (k - 1) * 0.5, k // 4, 0.5) for k in range(40)))


def room_flashes(levels: dict[str, list[float]]) -> list[float]:
    """When the room flashed as a whole, measured on its own (not by FlashLimit): a light flashes when it rises
    STEP from its last low point (and falls STEP from its high before it can again); flashes within COINCIDE of the
    first one are one moment, and a moment with half the lights or more in it is a whole-room flash."""
    rises = []
    for lid, row in levels.items():
        trough, crest, rising = row[0], row[0], False
        for k, level in enumerate(row):
            if not rising:
                trough = min(trough, level)
                if level - trough >= STEP:
                    rising, crest = True, level
                    rises.append((k / FPS, lid))
            else:
                crest = max(crest, level)
                if crest - level >= STEP:
                    rising, trough = False, level
    wholes, start, lights = [], None, set()
    for t, lid in sorted(rises) + [(float("inf"), None)]:
        if start is None or t - start >= COINCIDE - 1e-9:
            if start is not None and 2 * len(lights) >= len(levels):
                wholes.append(start)
            start, lights = t, set()
        lights.add(lid)
    return wholes


def most_in_a_second(times: list[float]) -> int:
    return max((sum(1 for u in times if t <= u < t + 1.0) for t in times), default=0)


def through(limit, want: dict[str, list[float]]) -> dict[str, list[float]]:
    """Every light's wanted level, frame by frame, through one flash limit together: the levels that showed."""
    shown = {lid: [] for lid in want}
    for k in range(len(next(iter(want.values())))):
        for lid, row in want.items():
            _, level = limit(lid, k / FPS, GREY, row[k])
            shown[lid].append(level)
    return shown


class RoomWide(unittest.TestCase):
    """The flash limit covers the room, not just each light on its own (Phase 1 PR 2): never more than 3
    whole-room flashes a second, while a chase (a few lights at a time) is never cut."""

    def test_halves_swapping_are_cut_to_three_a_second(self):
        # Two halves of the room swap bright and dark every 0.21 s: each light flashes only every 0.42 s (allowed on
        # its own), but the room flashes nearly 5 times a second.
        frames = 10 * FPS
        want = {lid: [60.0 if (int(k / FPS / 0.21) + half) % 2 else 0.0 for k in range(frames)]
                for lid, half in (("a", 0), ("b", 0), ("c", 1), ("d", 1))}
        self.assertGreater(most_in_a_second(room_flashes(want)), 3)         # (the test is a real one)
        shown = through(FlashLimit(), want)
        self.assertLessEqual(most_in_a_second(room_flashes(shown)), 3)
        self.assertGreaterEqual(len(room_flashes(shown)), 20)                # cut to the limit, not to nothing

    def test_a_light_of_many_leds_counts_in_the_room(self):
        # The bar (its LEDs as one array) swapping against a bulb: still the room's flashes, still cut to 3.
        frames = 10 * FPS
        want = [60.0 if int(k / FPS / 0.21) % 2 else 0.0 for k in range(frames)]
        limit, bar, bulb = FlashLimit(), [], []
        for k in range(frames):
            t = k / FPS
            _, leds = limit("bar", t, np.tile(GREY, (12, 1)), np.full(12, want[k]))
            bar.append(float(leds.mean()))
            bulb.append(limit("bulb", t, GREY, 60.0 - want[k])[1])
        self.assertLessEqual(most_in_a_second(room_flashes({"bar": bar, "bulb": bulb})), 3)
        self.assertGreaterEqual(len(room_flashes({"bar": bar, "bulb": bulb})), 20)

    def test_a_chase_is_never_cut(self):
        # Eight lights, one at a time, each lit for 0.1 s in turn: ten flashes a second, none of them the room's.
        frames = 10 * FPS
        want = {f"l{i}": [60.0 if int(k / FPS / 0.1 + 1e-9) % 8 == i else 0.0 for k in range(frames)]
                for i in range(8)}
        self.assertEqual(through(FlashLimit(), want), want)


class OneLimitForEverySource(DeskCase):
    """Every source reaches the lights through the boss, so one limit, the boss's own, holds them all: the
    show (its pale flashes and quick retriggers), scenes, the colour test."""

    def test_the_show_uses_the_boss_limit(self):
        self.desk.set_mode("music")
        self.skip_glide()
        run = self.desk.run
        limit = self.desk.boss.limit
        self.assertIsInstance(limit, FlashLimit)
        self.assertIs(self.desk.boss.guard.limit, limit)
        self.assertIs(run.engine.flash, limit)
        self.assertIs(run.engine.director.cues.flash, limit)


if __name__ == "__main__":
    unittest.main()


class Resize(unittest.TestCase):
    """A light of many rows whose row count changes (the lamps' palette follows the colour dial, engine._in_play):
    its flash history carries over, so turning the dial mid-burst never wipes the count (round 5 of the PR #23
    audit)."""

    def test_a_new_row_follows_the_row_busiest_now_not_long_ago(self):
        """Step 3 audit: the busiest row is counted on flashes still in the window. Row 0 flashed three times long
        ago (all forgotten), row 1 once just now: a row added now carries row 1's history, not row 0's stale one."""
        guard = FlashLimit()
        grey = xyz([(200, 200, 200)] * 2)
        guard("lamps", 0.0, grey, np.zeros(2))
        times = guard.state["lamps"]["times"]
        times[0, :3] = (0.1, 0.2, 0.3)                             # row 0: three flashes, long over by 5 s
        times[1, 0] = 4.9                                          # row 1: one flash 0.1 s ago
        guard("lamps", 5.0, xyz([(200, 200, 200)] * 3), np.zeros(3))
        self.assertIn(4.9, guard.state["lamps"]["times"][2])

    def test_changing_the_row_count_mid_burst_keeps_the_limit(self):
        guard = FlashLimit()
        rows = {0.0: 3, 0.62: 2, 0.93: 4, 1.42: 1, 1.71: 5}      # the dial turned four times inside two windows
        shown = {}                                                 # row -> when it flashed (a rise of STEP)
        was = None
        for k in range(int(3 * FPS)):
            t = k / FPS
            n = rows[max(a for a in rows if a <= t + 1e-9)]
            on = (k // 2) % 2 == 0                                 # every row on and off, 10 times a second
            _, level = guard("lamps", t, xyz([(200, 200, 200)] * n), np.full(n, 60.0 if on else 0.0))
            for r in range(n if was is not None else 0):           # (the first frame is where it starts)
                if level[r] - (was[r] if r < len(was) else was[0]) >= STEP:   # (a new row: from where row 0 was)
                    shown.setdefault(r, []).append(t)
            was = level.copy()
        # Every row flashes alike, so a row added later carries row 0's history: it's held as row 0 is, and every
        # row's flashes, with row 0's before it existed, stay within the limit in any window.
        first = {r: ts[0] for r, ts in shown.items()}
        for r, ts in shown.items():
            history = sorted(set([a for a in shown[0] if a < first[r]] + ts)) if r else ts
            for a in history:
                self.assertLessEqual(sum(a <= b < a + WINDOW for b in history), MAX_FLASHES, (r, a, history))
