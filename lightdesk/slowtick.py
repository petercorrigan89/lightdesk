"""Slow spells caught in the act. The output tick sometimes jumps from its usual ~3.5 ms of work a frame to 10-45 ms
and stays there for hours, and restarts don't always clear it (the plan of 7 Dec). The tick's stages (outputs.TickStats,
"stageMs") say which part of the frame got slow; this says which code: when the tick's work stays slow (SlowWatch, shown
each finished window of the tick stats), a Sampler thread records every thread's Python stack for a while and writes
the commonest ones, with the windows that started it, to logs/slow_tick_<time>.txt through the recordings' writer
(recording.Capture).

Only the house's desk arms it (__main__, as the flash log), so tests and benches never write one. Nothing runs between
spells: the sampler exists only while a capture runs. While it runs it takes Python's lock (the GIL) for a moment each
sample, so it adds a little to the tick it is watching (estimated at ~2% of one core, the plan's).
"""
from __future__ import annotations

import collections
import datetime
import logging
import os
import sys
import threading
import time
from pathlib import Path

from .recording import LOGS, Capture, flush

log = logging.getLogger("lightdesk")

SLOW_MS = 8.0            # a window is slow when its tick p50 is over this (Claude's pick: the normal p50 on 5-7 Dec was
                         # 3.2-4.5 ms and the lowest slow level seen 9.6 ms, so 8 leaves room on both sides)
SLOW_WINDOWS = 3         # windows in a row (30 s at outputs.WINDOW) before a capture (Claude's pick: one or two slow
                         # windows are a one-off hiccup, not a spell)
GAP = 3600.0             # seconds at least between captures (Claude's pick, the plan's: one an hour at most)
SECONDS = 10.0           # how long a capture samples (the plan's)
EVERY = 0.01             # seconds between samples (the plan's: 1000 samples over SECONDS, twice the GIL's 5 ms switch)
TOP = 30                 # the commonest stacks written (the plan's)
DEPTH = 30               # frames kept of each stack, innermost first (Claude's pick: past the desk's deepest call path)
OFF_FLAG = LOGS / "slow_tick.off"   # this file there turns the captures off


def thread_cpu(native_id: int | None) -> float | None:
    """A thread's own processor time so far, in seconds, by its system id (Thread.native_id): user plus system time
    from Linux's /proc (the Pi's), in the kernel's ticks (10 ms there, 1% of a capture). None where it can't be read:
    not Linux, no id, or the thread has ended (the file is gone, so asking about an ended thread is always safe,
    unlike pthread_getcpuclockid on a detached thread's freed handle). A thread's stack can't say whether it's busy:
    one waiting inside C code (a pool's queue, a socket) shows the Python line that called it, so the busy share
    comes from the processor time instead."""
    if native_id is None:
        return None
    try:
        with open(f"/proc/self/task/{native_id}/stat", encoding="ascii") as f:
            fields = f.read().rsplit(")", 1)[1].split()      # after the name, which may hold spaces: state first
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")    # utime, stime (fields 14, 15)
    except (OSError, ValueError, IndexError, AttributeError):
        return None


class SlowWatch:
    """Sees each finished window of the tick stats (window) and starts a capture (sampler) when SLOW_WINDOWS in a row
    were slow: once a spell (a window under SLOW_MS ends it), and GAP apart at least. Does nothing until armed."""

    def __init__(self, sampler=None):
        self.sampler = sampler if sampler is not None else start_sampler
        self.armed = False
        self.slow: list[dict] = []           # this spell's slow windows so far (the latest SLOW_WINDOWS)
        self.fired = False                   # this spell has had its capture
        self.last_at = float("-inf")         # the tick's clock at the last capture

    def arm(self) -> None:
        self.armed = True

    def window(self, w: dict, now: float) -> None:
        """A window of the tick stats ended at now (the tick's clock): a capture starts if the spell is long enough.
        Never waits: the capture runs on its own thread."""
        if not self.armed:
            return
        if w["tickMs"]["p50"] <= SLOW_MS:
            self.slow, self.fired = [], False
            return
        self.slow = [*self.slow, w][-SLOW_WINDOWS:]
        if len(self.slow) < SLOW_WINDOWS or self.fired or now - self.last_at < GAP:
            return
        self.fired, self.last_at = True, now
        log.warning("Output tick slow (%.2f ms p50 for %d windows): capturing what the code is doing for %.0f s",
                    w["tickMs"]["p50"], SLOW_WINDOWS, SECONDS)
        try:
            self.sampler(list(self.slow))
        except Exception:  # noqa: BLE001 — a capture that can't start must never stop the tick
            log.exception("The slow tick capture couldn't start")


def start_sampler(windows: list[dict]) -> threading.Thread:
    """A Sampler of these windows on its own thread (a daemon: the desk stopping never waits for it)."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    sampler = Sampler(windows, Capture(OFF_FLAG, LOGS / f"slow_tick_{stamp}.txt", binary=False, off=True))
    thread = threading.Thread(target=sampler.run, name="slow tick sampler", daemon=True)
    thread.start()
    return thread


class Sampler:
    """Every EVERY seconds for SECONDS, every other thread's Python stack (sys._current_frames); then the commonest
    TOP, with each thread's processor time over the capture (a busy one competes with the tick for Python's lock, the
    GIL), and the windows that started it, written through capture. Threads are told apart by ident, not name (two
    can share one, as a thread restarted under the same name). clock, sleep, frames and cpu (given a native_id) can
    be swapped for tests."""

    def __init__(self, windows: list[dict], capture: Capture, seconds: float = SECONDS, every: float = EVERY,
                 clock=time.monotonic, sleep=time.sleep, frames=sys._current_frames, cpu=thread_cpu):
        self.windows, self.capture, self.seconds, self.every = windows, capture, seconds, every
        self.clock, self.sleep, self.frames, self.cpu = clock, sleep, frames, cpu
        self.stacks: collections.Counter = collections.Counter()   # (thread, stack): samples it was seen in
        self.seen: collections.Counter = collections.Counter()     # thread ident: samples
        self.names: dict[int, str] = {}                              # thread ident: its name
        self.cpu_at: dict[int, list[float]] = {}                    # thread ident: its processor time [first, last]
        self.began = self.ended = 0.0                                # the clock at the first and last sample
        self.samples = 0

    def run(self) -> None:
        try:
            self.capture.start()                         # handed to the writer now, so it has looked by the end
            self.began = self.clock()
            end = self.began + self.seconds
            while self.clock() < end:
                self.sample()
                self.sleep(self.every)
            self.write()
        except Exception:  # noqa: BLE001 — the sampler's own thread: say so, and stop
            log.exception("The slow tick capture failed")
        finally:
            flush()                                      # what's queued reaches the file before it's closed
            self.capture.stop()

    def sample(self) -> None:
        me = threading.get_ident()
        threads = {t.ident: t for t in threading.enumerate()}
        self.samples += 1
        self.ended = self.clock()
        for ident, frame in self.frames().items():
            if ident == me:
                continue
            thread = threads.get(ident)
            name = self.names[ident] = thread.name if thread is not None else f"thread {ident}"
            stack = []
            f = frame
            while f is not None and len(stack) < DEPTH:
                code = f.f_code
                stack.append((Path(code.co_filename).name, f.f_lineno, code.co_name))
                f = f.f_back
            stack = tuple(stack)
            self.stacks[(name, stack)] += 1
            self.seen[ident] += 1
            used = self.cpu(thread.native_id if thread is not None else None)
            if used is not None:
                self.cpu_at.setdefault(ident, [used, used])[1] = used

    def lines(self) -> list[str]:
        """The capture as text: the windows, each thread's working share, then the commonest stacks."""
        out = [f"Slow output tick capture, {datetime.datetime.now():%Y-%m-%d %H:%M:%S}: {self.samples} samples, "
               f"every {self.every * 1000:.0f} ms", "", "The windows that started it (outputs.TickStats):"]
        for w in self.windows:
            stages = ", ".join(f"{s} {v['p50']:.2f}/{v['mean']:.2f}" for s, v in w.get("stageMs", {}).items())
            out.append(f"  tick {w['tickMs']['p50']:.2f} ms p50, {w['tickMs']['p95']:.2f} p95; stages p50/mean ms: "
                       f"{stages}; {w.get('context', {})}")
        span = self.ended - self.began
        out += ["", "Threads, processor time over the capture (a busy one competes with the tick for Python's lock):"]
        busy = sorted(self.seen, key=lambda ident: -(lambda c: c[1] - c[0])(self.cpu_at.get(ident, [0.0, 0.0])))
        for ident in busy:
            c = self.cpu_at.get(ident)
            used = "not readable here" if c is None else (
                f"{(c[1] - c[0]) * 1000:.0f} ms, {(c[1] - c[0]) / span:.0%} of one core" if span > 0 else "no time")
            out.append(f"  {self.names[ident]}: {used} (in {self.seen[ident]} samples)")
        out += ["", f"The {TOP} commonest stacks (innermost first):"]
        for (name, stack), n in self.stacks.most_common(TOP):
            out.append(f"{n / max(1, self.samples):.0%} ({n}) {name}:")
            out += [f"    {file}:{line} {func}" for file, line, func in stack]
        return out

    def write(self) -> None:
        for line in self.lines():
            self.capture.write(line + "\n")


WATCH = SlowWatch()      # the desk's one (outputs.Outputs gives it to its TickStats; __main__ arms it on the house's)
