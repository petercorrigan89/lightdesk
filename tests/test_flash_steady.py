"""A light holding still costs the flash limit nothing (safety.FlashLimit.steady, output_stage.FlashGuard._again): over
random runs of repeated and changing inputs, the limit and the guard that reuse last frame's answer keep exactly the
state, and send exactly the output, of ones that measure, decide and commit every frame."""
import random
import unittest
from dataclasses import replace

import numpy as np

from lightdesk.colour import xyz_one
from lightdesk.drivers import Output
from lightdesk.output_stage import FlashGuard
from lightdesk.safety import WINDOW, FlashLimit
from tests.test_flash_guard import light

COLOURS = [xyz_one(*c) for c in ((255, 0, 0), (0, 0, 255), (255, 255, 255), (0, 255, 0), (255, 120, 0))]
LEVELS = [0.0, 2.0, 7.0, 30.0, 55.0, 100.0]
ROWS = 6


def same(a, b) -> bool:
    """Deep equality of the limit's state: dicts, lists, tuples, arrays, numbers (exactly)."""
    if isinstance(a, dict) or isinstance(b, dict):
        return isinstance(a, dict) and isinstance(b, dict) and a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        a, b = np.asarray(a), np.asarray(b)
        return a.shape == b.shape and a.dtype == b.dtype and np.array_equal(a, b)
    if isinstance(a, (list, tuple, set)) or isinstance(b, (list, tuple, set)):
        return type(a) is type(b) and len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def same_limit(a: FlashLimit, b: FlashLimit) -> bool:
    return same(a.state, b.state) and same(a.seen, b.seen) and same(a.flashed, b.flashed) \
        and same(a.moment, b.moment) and same(a.wholes, b.wholes) and a.whole_count == b.whole_count


def times(rng: random.Random, steps: int):
    now = 0.0
    for _ in range(steps):
        now += WINDOW + 0.3 if rng.random() < 0.03 else rng.choice((0.025, 0.025, 0.05, 0.1))
        yield round(now, 6)


class Limit(unittest.TestCase):
    """FlashLimit.steady against decide then commit, as the guard calls them (what it let out, committed)."""

    def full(self, limit, now, colour, level):
        colour2, level2 = limit.decide("a", now, colour, level.copy() if isinstance(level, np.ndarray) else level)
        limit.commit("a", now, colour2, level2)

    def run_case(self, seed: int, many: bool):
        rng = random.Random(seed)
        full, quick = FlashLimit(), FlashLimit()
        last, since, reused = None, None, 0
        for now in times(rng, 400):
            repeat = last is not None and rng.random() >= 0.35
            if not repeat:
                if many:
                    colour = np.array([rng.choice(COLOURS) for _ in range(ROWS)], dtype=float)
                    level = np.array([rng.choice(LEVELS) for _ in range(ROWS)], dtype=float)
                else:
                    colour, level = rng.choice(COLOURS), rng.choice(LEVELS)
                last = (colour, level)
            colour, level = last
            self.full(full, now, colour, level)
            if repeat and quick.steady("a", now, since):
                reused += 1
            else:
                self.full(quick, now, colour, level)
            since = now
            self.assertTrue(same_limit(full, quick), f"seed {seed} at {now}")
        return reused

    def test_one_light(self):
        self.assertGreater(sum(self.run_case(s, False) for s in range(40)), 1000)   # (it does reuse)

    def test_many_leds(self):
        self.assertGreater(sum(self.run_case(s, True) for s in range(40)), 1000)

    def test_not_after_another_decide(self):
        limit = FlashLimit()
        limit.decide("a", 1.0, COLOURS[2], 30.0)
        limit.commit("a", 1.0, COLOURS[2], 30.0)
        self.assertTrue(limit.steady("a", 1.025, 1.0))
        self.assertFalse(limit.steady("a", 1.05, 1.0))      # (decided at 1.025 since)
        self.assertFalse(limit.steady("b", 1.05, 1.025))    # never decided


class _Full(FlashGuard):
    def _again(self, light, now, out, frame, raw):
        return False


def outputs(rng: random.Random):
    rgb = rng.choice(((255, 0, 0), (0, 0, 255), (255, 255, 255), (0, 255, 0)))
    bright = rng.choice((0, 3, 40, 100))
    return Output(on=bright > 0, brightness=max(1, bright), rgb=rgb, exact=float(bright))


class Guard(unittest.TestCase):
    """The guard reusing its answer sends what it would have sent measuring, and keeps what it would have kept."""

    def run_case(self, kind: str, seed: int):
        rng = random.Random(seed)
        lt_full, lt_quick = light(kind), light(kind)
        full, quick = _Full(FlashLimit()), FlashGuard(FlashLimit())
        n = {"bulb": None, "bar": 108, "lamps": 4}[kind]
        hits, again = [], quick._again
        quick._again = lambda *a: hits.append(again(*a)) or hits[-1]
        inp = None
        for now in times(rng, 150):
            if inp is None or rng.random() < 0.35:
                out = outputs(rng)
                frame = None if n is None else np.array([np.multiply(rng.choice(COLOURS), rng.choice((0.0, 0.05, 0.4, 1.0)))
                                                          for _ in range(n)], dtype=float)
                inp = (out, frame)
            out, frame = inp
            a = full.apply(lt_full, now, out, None if frame is None else frame.copy(), False)
            b = quick.apply(lt_quick, now, out, None if frame is None else frame.copy(), False)
            self.assertEqual(a[0], b[0])
            self.assertTrue(same(a[1], b[1]) and a[2] == b[2], f"{kind} seed {seed} at {now}")
            self.assertTrue(same_limit(full.limit, quick.limit), f"{kind} seed {seed} at {now}")
            self.assertTrue(same(full._shown, quick._shown) and same(full._desk, quick._desk))
            self.assertEqual(full._out, quick._out)
        return sum(hits)

    def test_every_kind(self):
        for kind in ("bulb", "bar", "lamps"):
            self.assertGreater(sum(self.run_case(kind, seed) for seed in range(6)), 100, kind)   # (it does reuse)

    def test_reused_only_on_the_same_input(self):
        lt, guard = light("bulb"), FlashGuard(FlashLimit())
        on = Output(on=True, brightness=40, rgb=(0, 0, 255), exact=40.0)
        guard.apply(lt, 1.0, on, None, False)
        self.assertTrue(guard._again(lt, 1.025, on, None, False))
        self.assertFalse(guard._again(lt, 1.05, replace(on, exact=41.0), None, False))


class BulbFrame(unittest.TestCase):
    """The bulb keeps its last frame (WledE131SunBulb.frame): the same as working it out, for every output, and
    worked out again for a new output or a new translator."""

    def test_same_as_working_it_out(self):
        drv = light("bulb").driver
        rng = random.Random(3)
        for _ in range(300):
            out = outputs(rng) if rng.random() < 0.5 else replace(outputs(rng), rgb=(rng.uniform(0, 255), 80.0, 9.5))
            for _ in range(2):
                self.assertEqual(drv.frame(out), drv._frame_of(out))

    def test_new_translator(self):
        from lightdesk.translate import for_light
        drv = light("bulb").driver
        on = Output(on=True, brightness=40, rgb=(255, 80, 0), exact=40.0)
        drv.frame(on)
        drv.translator = for_light(type(drv), drv.colour)
        calls = []
        real = drv._frame_of
        drv._frame_of = lambda o: calls.append(o) or real(o)
        drv.frame(on)
        self.assertEqual(calls, [on])


if __name__ == "__main__":
    unittest.main()
