"""Slow spells caught in the act (slowtick.py, the plan of 7 Dec): when the tick's work stays slow for SLOW_WINDOWS
windows in a row, a sampler records what every thread's code is doing for a while and writes the commonest stacks
through the recordings' writer. Once a spell, an hour apart at least, and never holding up the tick."""
from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import recording, slowtick


def window(p50: float) -> dict:
    return {"tickMs": {"p50": p50, "p95": p50 * 2, "max": p50 * 3},
            "stageMs": {"decide": {"p50": p50 - 1, "mean": p50 - 1}, "other": {"p50": 1.0, "mean": 1.0}},
            "context": {"mode": "living", "musicShare": 0.0, "lightsLive": 11}}


class Trigger(unittest.TestCase):

    def setUp(self):
        self.started = []
        self.watch = slowtick.SlowWatch(sampler=self.started.append)
        self.watch.arm()
        self.now = 0.0

    def windows(self, *p50s):
        for p in p50s:
            self.now += 10.0
            if p > slowtick.SLOW_MS:
                with self.assertLogs("lightdesk", "WARNING") if len(self.watch.slow) + 1 >= slowtick.SLOW_WINDOWS \
                        and not self.watch.fired and self.now - self.watch.last_at >= slowtick.GAP else _quiet():
                    self.watch.window(window(p), self.now)
            else:
                self.watch.window(window(p), self.now)

    def test_three_slow_windows_start_a_capture_two_dont(self):
        self.windows(9.6, 13.1)
        self.assertEqual(self.started, [])
        self.windows(21.0)
        self.assertEqual(len(self.started), 1)
        self.assertEqual([w["tickMs"]["p50"] for w in self.started[0]], [9.6, 13.1, 21.0])

    def test_a_hiccup_is_not_a_spell(self):
        self.windows(12.0, 12.0, 4.0, 12.0, 12.0, 3.5)
        self.assertEqual(self.started, [])

    def test_one_capture_a_spell(self):
        self.windows(*[12.0] * 400)                         # over an hour of one spell
        self.assertEqual(len(self.started), 1)

    def test_a_new_spell_waits_out_the_hour(self):
        self.windows(12.0, 12.0, 12.0, 4.0)                 # a spell, captured, then over
        self.windows(12.0, 12.0, 12.0)                      # a second spell within the hour: not captured
        self.assertEqual(len(self.started), 1)
        self.windows(4.0)
        self.now += slowtick.GAP
        self.windows(12.0, 12.0, 12.0)                      # an hour on: captured
        self.assertEqual(len(self.started), 2)

    def test_exactly_the_threshold_is_not_slow(self):
        self.windows(slowtick.SLOW_MS, slowtick.SLOW_MS, slowtick.SLOW_MS)
        self.assertEqual(self.started, [])

    def test_unarmed_it_never_captures(self):
        self.watch.armed = False
        self.windows(12.0, 12.0, 12.0)
        self.assertEqual(self.started, [])

    def test_a_capture_that_cant_start_is_logged_and_nothing_stops(self):
        def broken(windows):
            raise OSError("no thread")
        self.watch.sampler = broken
        with self.assertLogs("lightdesk", "ERROR"):
            for _ in range(3):
                self.now += 10.0
                self.watch.window(window(12.0), self.now)

    def test_it_never_holds_up_the_tick(self):
        """The capture runs on its own thread: a sampler stuck writing doesn't hold up the window that started it."""
        release = threading.Event()
        self.addCleanup(release.set)
        stuck = mock.patch.object(slowtick.Sampler, "run", lambda sampler: release.wait(5))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with stuck, mock.patch.object(slowtick, "LOGS", Path(tmp.name)):
            self.watch.sampler = slowtick.start_sampler
            began = time.perf_counter()
            with self.assertLogs("lightdesk", "WARNING"):
                for _ in range(3):
                    self.now += 10.0
                    self.watch.window(window(12.0), self.now)
            self.assertLess(time.perf_counter() - began, 0.1)
            self.assertTrue(any(t.name == "slow tick sampler" and t.is_alive() for t in threading.enumerate()))
        release.set()


class _quiet:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Sampler(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.out = self.dir / "slow_tick_test.txt"
        self.capture = recording.Capture(self.dir / "slow_tick.off", self.out, binary=False, off=True)
        self.addCleanup(self.capture.stop)
        self.t = 0.0

    def sleep(self, seconds):
        """The fake clock moves on; the first time, the recordings' writer is given its look at the capture (the
        real run's 10 s always gives it one)."""
        if self.t == 0.0:
            deadline = time.monotonic() + 2.0
            while not self.capture.on and time.monotonic() < deadline:
                time.sleep(0.01)
        self.t += seconds

    def test_it_samples_for_its_seconds_and_writes_through_the_capture(self):
        waiting = threading.Event()
        idle = threading.Thread(target=waiting.wait, name="idle helper", daemon=True)
        idle.start()
        self.addCleanup(waiting.set)
        busy = {idle.native_id: 0.0}

        def cpu(native_id):
            """The idle helper never uses the processor; every other thread uses all of it."""
            return busy.get(native_id, self.t)
        s = slowtick.Sampler([window(12.0)] * 3, self.capture, clock=lambda: self.t, sleep=self.sleep, cpu=cpu)
        s.run()
        self.assertAlmostEqual(s.samples, slowtick.SECONDS / slowtick.EVERY, delta=1)   # stopped after SECONDS
        self.assertFalse(self.capture._live)                                     # and handed back
        text = self.out.read_text(encoding="utf-8")
        self.assertIn("tick 12.00 ms p50", text)
        self.assertIn("decide 11.00/11.00", text)
        self.assertIn("'lightsLive': 11", text)
        self.assertIn("idle helper: 0 ms, 0% of one core", text)
        self.assertIn("recordings: 10000 ms, 100% of one core", text)
        self.assertIn(f"The {slowtick.TOP} commonest stacks", text)
        self.assertIn("threading.py:", text)

    def test_a_thread_whose_time_cant_be_read_says_so(self):
        waiting = threading.Event()
        threading.Thread(target=waiting.wait, name="idle helper", daemon=True).start()
        self.addCleanup(waiting.set)
        s = slowtick.Sampler([], self.capture, cpu=lambda native_id: None)
        s.sample()
        self.assertTrue(any(line.endswith("not readable here (in 1 samples)") for line in s.lines()))

    def test_it_reads_a_threads_processor_time_where_it_can(self):
        used = slowtick.thread_cpu(threading.get_native_id())
        if Path("/proc/self/task").is_dir():
            self.assertGreater(used, 0.0)
        else:
            self.assertIsNone(used)
        self.assertIsNone(slowtick.thread_cpu(None))

    def test_two_threads_of_one_name_are_kept_apart(self):
        waiting = threading.Event()
        twins = [threading.Thread(target=waiting.wait, name="twin", daemon=True) for _ in range(2)]
        for t in twins:
            t.start()
        self.addCleanup(waiting.set)
        used = {twins[0].native_id: [1.0, 1.5], twins[1].native_id: [50.0, 50.0]}
        s = slowtick.Sampler([], self.capture, clock=lambda: self.t, cpu=lambda native_id: used.get(native_id, [0.0])[0])
        self.t = 0.0
        s.began = 0.0
        s.sample()
        for v in used.values():
            v.pop(0)
        self.t = 1.0
        s.sample()
        twin_lines = [line for line in s.lines() if line.startswith("  twin:")]
        self.assertEqual(twin_lines, ["  twin: 500 ms, 50% of one core (in 2 samples)",
                                      "  twin: 0 ms, 0% of one core (in 2 samples)"])

    def test_the_commonest_stacks_come_first_and_at_most_top(self):
        s = slowtick.Sampler([], self.capture)
        for i in range(slowtick.TOP + 5):
            s.stacks[("t", (("a.py", i, "f"),))] = i + 1
        s.samples = 100
        lines = [l for l in s.lines() if l.endswith(" t:")]
        self.assertEqual(len(lines), slowtick.TOP)
        self.assertTrue(lines[0].startswith(f"{slowtick.TOP + 5}% ("))

    def test_the_off_flag_turns_it_off(self):
        (self.dir / "slow_tick.off").write_text("")
        s = slowtick.Sampler([window(12.0)], self.capture, seconds=0.05, every=0.01)
        s.run()
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
