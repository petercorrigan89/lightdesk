"""The output tick: the one thing that sends to the lights. On the frame clock (frames.py), each frame reads the
world once (Desk.begin_frame), then each light whose slot falls in it asks the boss (boss.py) what it shows now
(every layer's suggestion decided, through the one flash limit) and sends that to its driver. The tick decides
nothing itself.

Each light has its own slots, at its profile's rate (profiles.py). A light that isn't answering (a WLED
off the network, the wisp unplugged) is skipped, never queued, and an error sending to one light is logged once for
that light and never costs another light its frame: every WLED light has its own UDP socket, so a light that's gone
(its packets stuck waiting for the network to find it, or EAGAIN from a full send buffer) fills only its own.

A frame that runs long doesn't make the next ones rush to catch up (a burst of frames would look worse than a dropped
one), so lag would be invisible from the lights' rates alone. TickStats keeps it visible: frames actually sent a
second against the profiles' rates, the tick's own work time, and frames that began late or were skipped. They are
in /api/health ("output") and in the log every LOG_EVERY seconds.

The work time is split by stage (STAGES), so a slow spell says which part of the frame got slow: the marks are laps on
TickStats (begin, lap), the one thing that times the tick, and "other" is whatever no stage covers, so the stages
always add up to the work. On the house desk, a slow spell also starts a capture of what the code is doing
(slowtick.py, TickStats.watch).
"""
from __future__ import annotations

import asyncio
import logging
import sys
import math
import time
from .frames import FrameClock
from .translate import wire_rows
from .systemd import Watchdog
from . import slowtick

log = logging.getLogger("lightdesk")

IDLE_RATE = 10.0         # frames a second at least, lights or none (the house looks at what's on every frame at this)
WINDOW = 10.0            # seconds the tick stats cover (Claude's pick: ~300-400 ticks at the desk's rates, enough
                         # for a steady p95, and a burst of lag still shows within 10 s)
LATE = 0.5               # a frame that begins this many frames after its boundary counts late (Claude's pick, kept
                         # from the old per-light rule: past half a frame it's visibly out of step)
STAGES = ("house", "music", "decide", "wire", "send")   # the timed parts of a frame (laps); "other" is the rest
LOG_EVERY = 300.0        # seconds between tick stats lines in the log (Claude's pick: ~290 lines a day in the
                         # journal, enough to see when lag began without filling it)

_timer_set = False


def _fine_timer() -> None:
    """Windows wakes sleeping programs only every 15.6 ms by default, so frames meant for every 25 ms came out at 31
    or 47 ms: uneven motion. Ask for 1 ms timing while the desk runs (once)."""
    global _timer_set
    if sys.platform == "win32" and not _timer_set:
        import ctypes
        ctypes.windll.winmm.timeBeginPeriod(1)
        _timer_set = True


def _percentile(sorted_values: list[float], q: float) -> float:
    """The q-th fraction of sorted values, nearest rank (0.0 for none)."""
    if not sorted_values:
        return 0.0
    return sorted_values[min(len(sorted_values) - 1, max(0, math.ceil(q * len(sorted_values)) - 1))]


class TickStats:
    """How the output tick is keeping up, a WINDOW of the tick's own clock at a time: frames sent a second (all
    lights, and each light against its profile's rate), the tick's work time (p50, p95, max, on timer, the real
    clock even when the tick's clock is a fake), frames that began LATE, frames skipped after a slow one, and sends
    that failed. A window counts what happened after the tick that began it, up to and with the tick that ends it. Totals
    run from the start. Kept by Outputs, the one thing that times the lights. A measured run of set length (the Pi
    bench) passes window=math.inf and ends its one window with end_window.

    Each tick's work is also split into STAGES by laps (begin, then lap at each stage's end) and "other", the work no
    stage covers; a window gives each stage's p50 and mean ("stageMs": house runs on only some frames, so its p50 is
    often 0 and its mean shows it), and what the desk was doing ("context": context(), a callable the desk gives, and
    the share of frames the music moved on, the lights served). watch, if set (slowtick.SlowWatch, the house desk
    only), is shown each window as it ends."""

    def __init__(self, timer=time.perf_counter, window: float = WINDOW):
        self.timer = timer
        self.window = window
        self.totals = {"ticks": 0, "sends": 0, "late": 0, "skipped": 0, "failed": 0}
        self.last: dict | None = None          # the latest finished window (None until the first one ends)
        self.context = None                     # () -> dict: what the desk is doing, for each window (Outputs sets it)
        self.watch = None                       # shown each finished window (slowtick.SlowWatch: armed on the house's)
        self._mark = 0.0                        # the timer at the last lap
        self._tick: dict[str, float] = {}       # this tick's seconds per stage, so far
        self._start: float | None = None
        self._logged_at: float | None = None
        self._logged = dict(self.totals)
        self._clear()

    def _clear(self) -> None:
        """Start a new window's counts."""
        self._sends: dict[str, int] = {}
        self._rates: dict[str, float] = {}
        self._work: list[float] = []
        self._stages: dict[str, list[float]] = {s: [] for s in (*STAGES, "other")}   # each tick's, per stage
        self._music = 0                         # ticks in which the music moved on
        self._late = self._skipped = self._failed = 0

    def begin(self, started: float) -> None:
        """A tick's work begins at started (the timer): its stages start empty."""
        self._mark = started
        self._tick = {}

    def lap(self, stage: str | None) -> None:
        """The time since the last lap (or begin) was stage's (one of STAGES), or no stage's (None: the start of a
        stage, the gap before it going to "other")."""
        t = self.timer()
        if stage is not None:
            self._tick[stage] = self._tick.get(stage, 0.0) + t - self._mark
        self._mark = t

    def served(self, light_id: str, rate: float) -> None:
        """A light's slot taken in this frame. The light's rate counts toward the target whether its send works or not."""
        self._rates[light_id] = rate

    def sent(self, light_id: str) -> None:
        self._sends[light_id] = self._sends.get(light_id, 0) + 1
        self.totals["sends"] += 1

    def failed(self, light_id: str) -> None:
        """A served slot whose send raised: nothing reached the light."""
        self._failed += 1
        self.totals["failed"] += 1

    def ticked(self, now: float, work: float, skipped: int = 0, late: bool = False) -> None:
        """A frame done at now (the tick's clock), its work taking work seconds, after skipped whole frames the clock
        passed by (a slow frame before it), late if it began LATE of a frame or more after its boundary: ends the
        window when it's full."""
        self.totals["ticks"] += 1
        self.totals["skipped"] += skipped
        self.totals["late"] += late
        if self._start is None:              # the first tick begins the first window: its own sends aren't in it
            self._start = now
            self._logged_at = now
            self._clear()
            return
        self._skipped += skipped
        self._late += late
        self._work.append(work)
        staged = 0.0
        for s in STAGES:
            v = self._tick.get(s, 0.0)
            self._stages[s].append(v)
            staged += v
        self._stages["other"].append(max(0.0, work - staged))
        self._music += "music" in self._tick
        span = now - self._start
        if span >= self.window:
            self._finish(span)
            self._start = now
            if self.watch is not None:
                try:
                    self.watch.window(self.last, now)
                except Exception:  # noqa: BLE001 — the slow tick watch must never stop the tick
                    log.exception("The slow tick watch failed")
        if now - self._logged_at >= LOG_EVERY:
            self._log()
            self._logged_at = now

    def end_window(self, now: float) -> dict | None:
        """End the current window at now (the tick's clock) and return it, or None if no tick has run since it began."""
        if self._start is None or now <= self._start:
            return None
        self._finish(now - self._start)
        self._start = now
        return self.last

    def _finish(self, span: float) -> None:
        work = sorted(self._work)
        sends = sum(self._sends.values())
        n = len(work)
        context = {}
        if self.context is not None:
            try:
                context = dict(self.context())
            except Exception:  # noqa: BLE001 — what the desk was doing is a note: it may never stop the tick
                log.exception("The tick's context couldn't be read")
        self.last = {
            "seconds": round(span, 2),
            "sendsPerSecond": round(sends / span, 1),
            "targetPerSecond": round(sum(self._rates.values()), 1),
            "tickMs": {"p50": round(_percentile(work, 0.5) * 1000, 2), "p95": round(_percentile(work, 0.95) * 1000, 2),
                       "max": round(work[-1] * 1000, 2) if work else 0.0},
            "stageMs": {s: {"p50": round(_percentile(sorted(v), 0.5) * 1000, 2),
                            "mean": round(sum(v) / n * 1000, 2) if n else 0.0} for s, v in self._stages.items()},
            "context": {**context, "musicShare": round(self._music / n, 2) if n else 0.0,
                        "lightsLive": len(self._rates)},
            "ticks": n,
            "late": self._late,
            "skipped": self._skipped,
            "failed": self._failed,
            "lights": {i: {"fps": round(self._sends.get(i, 0) / span, 1), "rate": r} for i, r in sorted(self._rates.items())},
        }
        self._clear()

    def _log(self) -> None:
        """One line: the latest window, and late sends, dropped slots and failed sends since the last line (a warning
        if any slots were dropped or sends failed: the lights fell behind, or missed frames)."""
        if self.last is None:
            return
        late, skipped, failed = (self.totals[k] - self._logged[k] for k in ("late", "skipped", "failed"))
        self._logged = dict(self.totals)
        w = self.last
        (log.warning if skipped or failed else log.info)(
            "Output tick: %.1f of %.1f frames/s, tick %.2f ms p50, %.2f ms p95 (%s); since last: %d late, %d dropped, "
            "%d failed", w["sendsPerSecond"], w["targetPerSecond"], w["tickMs"]["p50"], w["tickMs"]["p95"],
            top_stages(w), late, skipped, failed)

    def report(self) -> dict:
        """For /api/health: the latest window (null until one has ended) and the totals."""
        return {"window": self.last, "totals": dict(self.totals)}


def top_stages(window: dict, n: int = 2) -> str:
    """A window's n largest stages by mean ms, for a line: "decide 8.10, send 2.00"."""
    stages = sorted(window["stageMs"].items(), key=lambda kv: -kv[1]["mean"])[:n]
    return ", ".join(f"{s} {v['mean']:.2f}" for s, v in stages)


class Outputs:
    """The tick over a desk's lights. clock and sleep can be swapped for tests (a fake clock, no real waiting), and
    the watchdog (systemd's, which does nothing off the Pi's service), and the timer the tick's work is timed on."""

    def __init__(self, desk, clock=time.monotonic, sleep=asyncio.sleep,
                 watchdog: Watchdog | None = None, timer=time.perf_counter):
        self.desk = desk
        self.watchdog = watchdog if watchdog is not None else Watchdog()
        self.clock = clock
        self.sleep = sleep
        self.frames = FrameClock()
        self._failing: set[str] = set()             # lights whose sends are failing (logged once, when it starts)
        self._task: asyncio.Task | None = None
        self.stats = TickStats(timer)
        self.stats.context = getattr(desk, "tick_context", None)
        self.stats.watch = slowtick.WATCH       # (does nothing until __main__ arms it, on the house's desk)

    def start(self) -> None:
        _fine_timer()
        self._task = asyncio.create_task(self.run())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def run(self) -> None:
        while True:
            try:
                self.tick(self.clock())
            except Exception:  # noqa: BLE001 — nothing may end the tick: every light would freeze on its last frame
                log.exception("Output tick error (still running)")
            else:
                # Only a tick that went round tells systemd the desk is alive: one that fails every time, or an event
                # loop that's stuck, goes quiet, and the watchdog restarts the desk (lightdesk.service, WatchdogSec).
                self.watchdog.beat()
            now = self.clock()
            await self.sleep(max(0.0, self.frames.next_at(now) - now))

    def rate(self) -> float:
        """Frames a second: the fastest light's rate, never under IDLE_RATE (with only slow lights, the wisp lamps at
        2 a second, the house still looks every HOUSE_SECONDS and the world model still moves on in small steps)."""
        return max([IDLE_RATE, *(light.profile.rate for light in self.desk.lights.values())])

    def tick(self, now: float) -> None:
        """One frame (frames.py), if now has reached the next boundary: the world read and moved on once
        (Desk.begin_frame, the house on its turn), then every light whose slot falls in it sent."""
        started = self.stats.timer()
        moved = self.frames.advance(now, self.rate())
        if moved is None:
            return                              # still inside the frame last run
        skipped, behind = moved
        self.stats.begin(started)
        try:
            self.desk.begin_frame(now, self.frames.house_due(), self.stats.lap)
            for light in list(self.desk.lights.values()):
                rate = light.profile.rate
                if not self.frames.due(light.id, rate):
                    continue
                if not light.driver.online:
                    continue                    # not answering: nothing is sent (or queued) until it's back
                self.stats.served(light.id, rate)
                try:
                    self.send(light, now)
                    self.stats.sent(light.id)
                    if light.id in self._failing:
                        self._failing.discard(light.id)
                        log.info("%s: sending again", light.name)
                except Exception as e:  # noqa: BLE001 — one light's failure is that light's alone
                    self.stats.failed(light.id)
                    if light.id not in self._failing:
                        log.warning("%s: send failed (%s)", light.name, e)
                    self._failing.add(light.id)
        finally:
            self.desk.end_frame()
            self.stats.ticked(now, self.stats.timer() - started, skipped, behind * self.frames.rate > LATE)

    def send(self, light, now: float) -> None:
        """What the boss decides this light shows now (Boss.decide), to its driver. Each part is lapped (TickStats)."""
        lap = self.stats.lap
        lap(None)
        out, frame, raw = self.desk.boss.decide(light, now)
        lap("decide")
        if frame is None:                          # a light of one colour: its output is all it shows (no frame kept)
            light.driver.apply(out, lap)
        else:                                      # a light of many: the bar's LEDs, the lamps' palette
            # raw (a colour test's settled hold): its LED levels go out, dark behind the art; the frame stays desk
            # colour, kept as what the light shows (the limit's and the next fade's start)
            wire = wire_rows(light.profile, out, frame, raw)
            lap("wire")
            light.driver.send_frame(wire, raw, on=out.on, out=out)
        lap("send")
        light.frame = frame
        light.last_sent = out
