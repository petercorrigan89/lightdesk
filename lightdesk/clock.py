"""The desk's one clock for the time of day, and the Follows-the-sun test run that speeds it up.

Everything that follows the time of day on the lights (the sun's white and brightness, the firelight and its burn-down,
late night: fire.py, scenes.py, the engine through Desk._hour, the palettes) reads hour() here. Normally that is the
local wall clock. A test run (start_run, Peter 25 Nov 2026: "watch the evening shift on the real bulbs in a few
minutes") makes it run fast for a few minutes: on from the real time to an hour before sunset, slowly through sunset into
firelight, on to late night, a short hold on the embers, then back to the real time, where it ends by itself. It starts
where the lights already are (the real time) and only ever goes forward from there, so the first thing he sees is the
next part of the day, never a sweep somewhere else first (25 Nov: a lead-in to midday read as a jump to cold white).
The clock glides the whole way (it never jumps), so the lights glide with it; the desk's own logic is untouched, it
just sees a different hour. pace() is how fast it runs, for the few smoothers that would lag a fast clock.

A run can also start from a chosen hour instead (start_run's start, Peter 6 Dec 2026: watch the afternoon, sunset and
evening at any time of day). The clock first glides there the nearer way round, the same glide as a held hour, then
plays on from that hour exactly as a run started then would (the same parts, today's sunset), and ends the same way,
gliding back to the real time.

A held hour (hold, Peter 25 Nov 2026: photos of the bulbs beside the bar without timing them in the run) is the same
clock stopped at one hour instead: it glides there, holds still until the next hold or a stop, and if nothing comes for
HOLD_S it glides back to the real time by itself (the laptop gone). photo_hours are the hours the photo run holds.

The run lives only in memory: no setting, schedule or saved file changes, and a restart is back on real time.
The house's habits and its switch-on decisions (house.py) keep the real clock (real_hour): a test run must not teach
it a habit at a made-up hour, or wake the room up because the fast clock passed 5 am.
"""
import re
import threading
import time
from datetime import datetime

# The run (seconds of real time for each part). Up to about 5 minutes, most of it round sunset, which is what he
# judges. A run started part-way through a part does the rest of it at the same pace (a run started at 21:00 starts
# in the firelight).
DAY_PER_HOUR_S = 9.0      # on to an hour before sunset: this many seconds an hour ...
DAY_MOST_S = 60.0         # ... at most (from early morning: a quicker sweep, not a longer wait)
SUNSET_S = 100.0          # an hour before sunset to an hour after it: warming, then into firelight
EVENING_S = 70.0          # on to 01:00, the fire burning down to embers (fire.EMBERS_BY)
EMBERS_S = 15.0           # a hold on the late-night embers
BACK_S = 30.0             # back to the real time
CANCEL_BACK_S = 20.0      # a stopped run glides back to the real time this quickly
LATE_NIGHT = 25.0         # 01:00 tonight (hours from this morning's midnight)
SUNSET_FALLBACK = 16.5    # (no sunset: polar day or night)

# A held hour: gliding there takes HOLD_GLIDE_S an hour of the clock (as quick as the run's evening), at most
# HOLD_GLIDE_MOST_S; it holds HOLD_S, then glides back (BACK_S) unless held again or stopped.
HOLD_GLIDE_S = 6.0
HOLD_GLIDE_MOST_S = 30.0
HOLD_S = 600.0
# The photo run's hours: the evening from the firelight to late night, plus the handover from white to firelight
# (sunset) and full firelight (an hour after) where one of those falls between them, PHOTO_GAP from every other.
PHOTO_HOURS = (17.0, 20.0, 22.0, 23.5)
PHOTO_GAP = 0.75
PHOTO_MOST = 6

REAL = None               # a part that ends at the real time


def _wall_hour() -> float:
    """The local wall clock as an hour of the day (0-24)."""
    now = datetime.now()
    return now.hour + now.minute / 60 + now.second / 3600 + now.microsecond / 3.6e9


def _wrap(h: float) -> float:
    """An hour difference brought into (-12, 12]: the nearer way round the clock."""
    h = (h + 12) % 24 - 12
    return 12.0 if h == -12 else h


def clock_text(h: float) -> str:
    """The hour as HH:MM, to the nearest minute (19.99999 is 20:00, not 19:00 or 19:59)."""
    m = round(h * 60) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def parse_clock(text) -> float | None:
    """An hour of the day from "HH:MM" (00:00 to 23:59), else None. The one reader for the times Peter types (the
    colour test's sun_step, the run's start, a hold)."""
    m = re.fullmatch(r"([01]?[0-9]|2[0-3]):([0-5][0-9])", text) if isinstance(text, str) else None
    return None if m is None else int(m[1]) + int(m[2]) / 60


def _glide_s(hours: float) -> float:
    """Seconds the clock takes to glide this many hours to a chosen hour (a hold, a run's start)."""
    return min(HOLD_GLIDE_MOST_S, HOLD_GLIDE_S * abs(hours))


def photo_hours(sunset: float | None) -> list[float]:
    """The hours the photo run holds, in order (PHOTO_HOURS, plus the handover where it falls between them)."""
    sunset = SUNSET_FALLBACK if sunset is None else sunset
    hours = list(PHOTO_HOURS)
    for h in (sunset, sunset + 1.0):                    # into firelight, then fully firelit (_parts: the sunset part)
        h = round(h * 12) / 12                          # (to 5 minutes)
        if len(hours) < PHOTO_MOST and PHOTO_HOURS[0] < h < PHOTO_HOURS[-1] and \
                all(abs(h - x) >= PHOTO_GAP for x in hours):
            hours.append(h)
    return sorted(hours)


class _Run:
    def __init__(self, start_hour: float, parts: list[tuple[str, float | None, float]], began: float,
                 held: bool = False):
        self.start_hour, self.parts, self.began = start_hour, parts, began
        self.held = held                                     # a held hour (Clock.hold): parts[1] is the hold
        self.total = sum(p[2] for p in parts)
        self.back_from: tuple[float, float] | None = None    # (its own hour, the real hour) when the last part began

    def at(self, elapsed: float, real: float) -> tuple[float, str, float]:
        """The run's hour (not wrapped to 24), which part it is in, and how fast it is going there (hours of the
        run's clock a second), this many seconds in."""
        h, t = self.start_hour, elapsed
        for name, to, secs in self.parts:
            if to is REAL:
                if self.back_from is None or self.back_from[0] != h:
                    self.back_from = (h, real)               # aim at the real time the nearer way round, fixed once
                frm, real0 = self.back_from
                to = frm + _wrap(real0 - frm) + _wrap(real - real0)
            if t < secs:
                return h + (to - h) * max(0.0, t) / secs, name, (to - h) / secs
            h, t = to, t - secs
        return h, "", 0.0


def _parts(now: float, sunset: float) -> tuple[float, list[tuple[str, float | None, float]]]:
    """(the hour the run starts at, its parts) for a run started at the real hour `now`: from there, forward only.
    The small hours (before 01:00) count as tonight's (24-25), so a run started then is already in late night."""
    h = now + 24 if now < LATE_NIGHT - 24 else now
    s0, s1 = sunset - 1.0, sunset + 1.0
    parts: list[tuple[str, float | None, float]] = []
    if h < s0:
        parts.append(("The day, on to an hour before sunset", s0, min(DAY_MOST_S, DAY_PER_HOUR_S * (s0 - h))))
    if h < s1:
        parts.append(("Sunset: warming, then into firelight", s1, SUNSET_S * (s1 - max(h, s0)) / (s1 - s0)))
    parts += [("Firelight burning down to late night", LATE_NIGHT,             # (h is always before LATE_NIGHT)
               EVENING_S * max(0.0, LATE_NIGHT - max(h, s1)) / max(0.5, LATE_NIGHT - s1)),
              ("Late night: the embers", LATE_NIGHT, EMBERS_S),
              ("Back to the real time", REAL, BACK_S)]
    return h, parts


class Clock:
    """hour() for the lights, with an optional test run. Thread-safe: the desk's loop and the server both use it."""

    def __init__(self, wall=_wall_hour, monotonic=time.monotonic):
        self.wall, self.monotonic = wall, monotonic
        self._lock = threading.Lock()
        self._run: _Run | None = None
        self._stopped = False

    def _now(self) -> tuple[_Run | None, float, str, float, float]:
        """(the run or None, its hour unwrapped, its part, seconds left, hours a second), ending a finished run."""
        real = self.wall()
        run = self._run
        if run is None:
            return None, real, "", 0.0, 0.0
        elapsed = self.monotonic() - run.began
        if elapsed >= run.total:
            self._run = None
            return None, real, "", 0.0, 0.0
        h, part, rate = run.at(elapsed, real)
        return run, h, part, run.total - elapsed, rate

    def hour(self) -> float:
        with self._lock:
            return self._now()[1] % 24

    def running(self) -> bool:
        """Whether a test run (or its glide back after a stop) is going."""
        with self._lock:
            return self._now()[0] is not None

    def pace(self) -> float:
        """How many times faster than real time the lights' clock is going: 1 normally, and never less (a run's
        hold on the embers is not a frozen clock for the smoothers that use this)."""
        with self._lock:
            return max(1.0, abs(self._now()[4]) * 3600)

    def _busy(self, run: _Run | None, hold: bool) -> bool:
        """Whether the run going keeps a new one from starting: any does, but a held hour can be held again."""
        return run is not None and not (hold and run.held and not self._stopped)

    def free(self, hold: bool = False) -> bool:
        """Whether a run (hold: a held hour) can start now."""
        with self._lock:
            return not self._busy(self._now()[0], hold)

    def start_run(self, sunset: float | None, start: float | None = None) -> bool:
        """Start a test run (sunset: today's, as a local hour). start: play it from this hour (0-24) instead of the
        real time: the clock glides there first, the nearer way round, then the run is the one started at that hour.
        False if one is already going."""
        with self._lock:
            if self._busy(self._now()[0], False):
                return False
            real = self.wall()
            h, parts = _parts(real if start is None else start, SUNSET_FALLBACK if sunset is None else sunset)
            if start is not None:
                d = _wrap(h - real)                          # (from the real time, the nearer way round)
                if abs(d) >= 1 / 60:                         # (within the minute he typed: it's already there)
                    parts.insert(0, (f"Going to {clock_text(h)}", h, _glide_s(d)))
                h -= d                                       # (it starts at the real time: the same hour, unwrapped)
            self._run, self._stopped = _Run(h, parts, self.monotonic()), False
            return True

    def hold(self, hour: float, seconds: float = HOLD_S) -> bool:
        """Hold the clock at this hour: it glides there from where it is (the real time, or the hour held now) the
        nearer way round, holds `seconds`, then glides back to the real time by itself. Held again, it moves on from
        where it is and the hold starts over. False if the fast run (or a stop's glide back) is going."""
        with self._lock:
            run, h, *_ = self._now()
            if self._busy(run, True):
                return False
            frm = self.wall() if run is None else h
            to = frm + _wrap(hour - frm)
            parts = [(f"Going to {clock_text(to)}", to, _glide_s(to - frm)), (f"Holding {clock_text(to)}", to, seconds),
                     ("Back to the real time", REAL, BACK_S)]
            self._run, self._stopped = _Run(frm, parts, self.monotonic(), held=True), False
            return True

    def stop_run(self) -> bool:
        """Stop the run: the clock glides back to the real time (CANCEL_BACK_S). False if none is going."""
        with self._lock:
            run, h, *_ = self._now()
            if run is None:
                return False
            if self._stopped:
                return True                                   # (already on its way back)
            self._run, self._stopped = _Run(h, [("Back to the real time", REAL, CANCEL_BACK_S)], self.monotonic()), True
            return True

    def describe(self) -> dict:
        """For the run's script: whether it is going, the clock the lights see, which part, seconds left."""
        with self._lock:
            run, h, part, left, _ = self._now()
            hh = h % 24
            holding = run is not None and run.held and not self._stopped and part == run.parts[1][0]
            return {"running": run is not None, "stopped": run is not None and self._stopped, "part": part,
                    "hour": round(hh, 4), "clock": clock_text(hh),
                    "secondsLeft": round(left, 1), "real": run is None, "holding": holding}


CLOCK = Clock()


def real_hour() -> float:
    """The real time of day (0-24), whatever a test run is doing (the virtual room's chosen hour sets CLOCK.wall)."""
    return CLOCK.wall()


def hour() -> float:
    """The hour of the day the lights follow (0-24): the real one, or a test run's."""
    return CLOCK.hour()


def pace() -> float:
    """How many times faster than real time the lights' clock is going (1 normally): Clock.pace."""
    return CLOCK.pace()
