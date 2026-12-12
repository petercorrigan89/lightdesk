"""What the test files share, so that no test file has to import from another one. unittest only collects files named
test_*.py, so nothing here runs by itself."""
import dataclasses
import json
import random
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta, timezone
from pathlib import Path
from unittest import mock

import numpy as np

from lightdesk import clock, desk as desk_mod, fire, housefiles, sun
from tests import in_zone
from lightdesk.files import wait_saved, wait_saved_to_memory
from lightdesk.audio import Features
from lightdesk.colour import from_kelvin, rgb_many
from lightdesk.drivers import WispDriver, WledStrip
from lightdesk.house import House
from lightdesk.safety import FlashLimit

ROOT = Path(__file__).resolve().parent.parent

# Where the tests' sun rises and sets, wherever they run: a made-up house needs a real place for real sun times.
PLACE = {"lat": 47.61, "lon": -122.33, "name": "Seattle"}

# Made-up sound for the house to hear
MUSIC = dict(active=True, silent=False, beat_confidence=0.8, beat_period=0.5, key_confidence=0.7, harm=0.6,
             source="line in")
TALK = dict(active=True, silent=False, beat_confidence=0.1, key_confidence=0.1, harm=0.3, source="line in")
QUIET = dict(active=True, silent=True, source="line in")


# Output.rgb is unrounded (each light's driver rounds once, at its wire), so two ways to the same colour can differ by
# float noise (the hall lights' drift goes through Oklab and back). A hundredth of a wire step is far below anything
# a light can show, and stricter than the old check that both rounded to the same whole number.
COLOUR_DELTA = 0.01


def assert_same_colour(tc: unittest.TestCase, a, b, msg=None) -> None:
    """Two Output.rgb colours alike: both None, or every channel within COLOUR_DELTA."""
    if a is None or b is None:
        tc.assertEqual(a, b, msg)
        return
    tc.assertEqual(len(a), len(b), msg)
    for x, y in zip(a, b):
        tc.assertAlmostEqual(x, y, delta=COLOUR_DELTA, msg=f"{a} vs {b}" if msg is None else f"{msg}: {a} vs {b}")


def assert_same_output(tc: unittest.TestCase, a, b, msg=None) -> None:
    """Two Outputs alike: every field exactly, except the unrounded colour (assert_same_colour) and the unrounded
    level (exact: a path light's drift to its night floor settles by float noise from one frame to the next)."""
    assert_same_colour(tc, a.rgb, b.rgb, msg)
    if a.exact is not None and b.exact is not None:
        tc.assertAlmostEqual(a.exact, b.exact, delta=1e-9, msg=msg)
        a, b = dataclasses.replace(a, exact=None), dataclasses.replace(b, exact=None)
    tc.assertEqual(dataclasses.replace(a, rgb=None), dataclasses.replace(b, rgb=None), msg)


class WallClock:
    """The time of day and date pin_wall_clock gives the desk. A test moves it by setting .hour (0-24, may run past
    24: the day moves on with it) or .day; every reading after that sees the new time."""

    def __init__(self, hour: float, day: date):
        self.day = day
        self.hour = hour

    @property
    def hour(self) -> float:
        return self._hour

    @hour.setter
    def hour(self, hour: float) -> None:
        days, hour = divmod(hour, 24)
        self.day += timedelta(days=int(days))
        self._hour = hour

    def when(self) -> tuple:
        h, m = divmod(round(self._hour * 3600), 3600)
        day = self.day + timedelta(days=h // 24)             # (an hour that rounds up to midnight is the next day's)
        return (day.year, day.month, day.day, h % 24, m // 60, m % 60)


def pin_wall_clock(add_cleanup, hour: float, day: date = date(2026, 11, 8)) -> WallClock:
    """Every reading of the time of day and the date in the desk gives `hour` on `day`, until add_cleanup runs: the
    desk's one clock (lightdesk/clock.py: Living through the day, the house's time of day, the show's), the Music
    palette's late night, the scenes, the sun and the fire. The monotonic clock the glides and fades run on is left
    alone. It stays put unless the test moves the WallClock it returns (a day fast-forwarded, say)."""
    wall = WallClock(hour, day)

    def pinned(base):                                       # (on top of whatever the module has, e.g. pin_time_zone's)
        class Pinned(base):
            @classmethod
            def now(cls, tz=None):
                t = cls(*wall.when())
                return t if tz is None else t.astimezone(tz)
        return Pinned

    class PinnedDate(date):
        @classmethod
        def today(cls):
            return cls(*wall.when()[:3])

    for module, name, fake in ((clock, "datetime", pinned(clock.datetime)), (sun, "datetime", pinned(sun.datetime)),
                               (sun, "date", PinnedDate),
                               (fire, "date", PinnedDate)):
        p = mock.patch.object(module, name, fake)
        p.start()
        add_cleanup(p.stop)
    return wall


def pin_time_zone(add_cleanup, utc_hours: float) -> None:
    """The desk's clock and the sun read local time as `utc_hours` from UTC (a fixed offset), whatever zone the computer
    is in, until add_cleanup runs, so the sun checks give the same answer on any computer. (The sun's guess at where the
    house is stays the house's own, from tests/__init__.py.) It and pin_wall_clock each build on the
    other's fake, so both can be used, in either order. The sun's and the fire's cached days are
    cleared on the way in and out, so nothing worked out in another zone is kept."""
    zone = timezone(timedelta(hours=utc_hours))

    def clear_caches():
        for module in (sun, fire):
            for f in vars(module).values():
                if callable(getattr(f, "cache_clear", None)):
                    f.cache_clear()

    clear_caches()
    add_cleanup(clear_caches)
    for module in (clock, sun):
        p = mock.patch.object(module, "datetime", in_zone(module.datetime, zone))
        p.start()
        add_cleanup(p.stop)


class SteppedClock:
    """A monotonic clock that moves only when the test moves it (set .t, or step())."""

    def __init__(self, t: float):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def step(self, seconds: float) -> float:
        self.t += seconds
        return self.t


def pin_monotonic(add_cleanup, start: float | None = None) -> SteppedClock:
    """time.monotonic stands still at `start` (by default where it is now, so no time the desk already noted runs
    backwards) for this test's thread until the test steps it, until add_cleanup runs:
    every glide, fade and hold in the desk reads it, so two reads a moment apart agree however long the code between
    them took (building an engine, a busy computer). Other threads (the saver's retries, a pool) keep real time, so
    nothing waiting on a deadline there can hang on the stopped clock; they drift from the test's clock only by how
    long the test has run (fine while no thread compares a time another thread noted). An asyncio
    loop on this thread reads the pinned clock too: its timers (asyncio.sleep, wait_for) come due only as the test
    steps it."""
    real, owner = time.monotonic, threading.current_thread()
    clock = SteppedClock(real() if start is None else start)
    p = mock.patch.object(time, "monotonic", lambda: clock.t if threading.current_thread() is owner else real())
    p.start()
    add_cleanup(p.stop)
    return clock


def pin_chance(add_cleanup, seed: int = 0) -> None:
    """The desk's random picks (a show's pattern, its colours) come out the same every run, until add_cleanup runs."""
    state = random.getstate()
    random.seed(seed)
    add_cleanup(random.setstate, state)


def close_sockets(desk) -> None:
    """Close the UDP socket each WLED light opened (each has its own)."""
    for light in desk.lights.values():
        sock = getattr(light.driver, "sock", None)
        if sock is not None:
            sock.close()


def desk_files(folder, names=("lights.json", "room.json", "looks.json")) -> Path:
    """Copies into `folder` the files a test's desk starts from: lights.json and room.json from the tests' house
    (tests/__init__.py: the examples), the rest from the project (housefiles.copy_to). Returns the folder."""
    return housefiles.copy_to(folder, names)


def real_desk(add_cleanup, folder, lights: dict | None = None):
    """The real desk on a copy of the tests' house and the project's looks in `folder` (desk_files), or on this
    lights.json instead of the house's: no lights contacted, nothing heard.
    add_cleanup is a test's addCleanup, or a class's addClassCleanup for one desk shared by its tests."""
    folder = desk_files(folder)
    if lights is not None:
        (folder / "lights.json").write_text(json.dumps(lights), encoding="utf-8")
    for p in (mock.patch.object(desk_mod.listener, "start"), mock.patch.object(desk_mod.listener, "stop")):
        p.start()
        add_cleanup(p.stop)
    sun.set_place(None)         # nothing an earlier test left behind: the desk's own saved place, or else...
    desk = desk_mod.Desk(folder / "lights.json")
    if sun._place is None:      # ...a known one, never the computer's time-zone guess
        sun.set_place(PLACE)
    add_cleanup(sun.set_place, None)
    add_cleanup(close_sockets, desk)
    add_cleanup(wait_saved, 10.0)       # (its saves land before its folder is cleared)
    add_cleanup(_clear_live, desk)      # (its record in memory, in the temp folder off the Pi, goes with it)
    desk.ALERTS_CLONE = folder / "no-alerts"   # (a backstop to tests/__init__.py: a file run on its own never emails)
    return desk


def _clear_live(desk) -> None:
    wait_saved_to_memory(10.0)
    for p in (desk.live_path, desk.live_path.with_suffix(".tmp")):
        p.unlink(missing_ok=True)


def hear(eng, t, f) -> None:
    """One frame in the desk's order: the house's Hearing hears it, then the engine runs it. (On the desk the engine
    shares the house's Hearing and house.tick updates it; a test that drives the engine directly does that here.)"""
    if not eng.owns_hearing:
        eng.hearing.update(t, f)
    eng.update(t, f)


def at_bar(eng, bar, now=0.0) -> None:
    """Put the desk's one clock on this bar: the director's bar count, read through MusicNow (the phrase counted from
    bar 0 unless something set it already), as a test that calls the engine's parts directly needs it."""
    from lightdesk.musicnow import MusicNow
    eng.song.bar_no = bar
    d = eng.director
    if d.counter.anchor is None:
        d.counter.anchor = 0
    d.bar_no = d.reader_bar = bar
    eng.music_now = MusicNow.read(now, d, eng.song, eng.f, eng.music_now)


class DeskCase(unittest.TestCase):
    """Each test gets its own real desk (self.desk) in a temporary folder (self.dir)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.desk = real_desk(self.addCleanup, self.dir.name)

    def at_hour(self, hour: float) -> None:
        """This test runs at this time of day (and the same date) whenever it is run: see pin_wall_clock."""
        pin_wall_clock(self.addCleanup, hour)

    def skip_glide(self):
        self.desk.run.start -= 100

    def out(self, lid, settled=False):
        light = self.desk.lights[lid]
        if settled and light.fade is not None:
            light.fade.start -= 100                     # (past any fade under way)
        return self.desk.boss.output(light)

    def close(self, a, b, tol=6):
        return a.on == b.on and abs(a.brightness - b.brightness) <= 2 and all(
            abs(x - y) <= tol for x, y in zip(a.rgb or (), b.rgb or ()))


FRAME = 1 / 30


def begin_frame(desk, now: float, features=None) -> None:
    """A frame begins on the desk at now (Desk.begin_frame, as Outputs.tick does it), hearing features (None: what
    the listener holds). Tests that drive the boss frame by frame call this first, so the world model moves on once a
    frame, as on the Pi."""
    if features is None:
        desk.begin_frame(now, False)
        return
    with mock.patch.object(desk_mod.listener, "features", features):
        desk.begin_frame(now, False)


class OnAClock(DeskCase):
    """The desk on a clock the test steps (every glide and fade reads it), in the evening at a real place, so Follows
    the sun is firelit."""

    def setUp(self):
        super().setUp()
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        self.hour = sun.sun_times()[1] + 3.0
        self._clock = pin_monotonic(self.addCleanup, 1000.0)
        self.desk._hour = lambda: self.hour
        self.desk.house.hour_fn = lambda: self.hour

    @property
    def clock(self) -> float:
        """The time on the desk's monotonic clock (pin_monotonic); a test moves it by setting it."""
        return self._clock.t

    @clock.setter
    def clock(self, t: float) -> None:
        self._clock.t = t

    def start(self, mode, palette, master=100):
        """This mode and palette running (the palette as the house's, so a hand-back leaves it: house.home)."""
        d = self.desk
        d.tune_mode(mode, palette=palette, by="house")
        d.set_mode(mode)
        d.run.engine.hour_fn = lambda: self.hour
        d.set_master(master, by="test")
        self.frames(6.0)

    def frames(self, seconds):
        """Frames go out as the desk sends them: every light in All, the bar's and lamps' frames kept as sent."""
        for _ in range(round(seconds / FRAME)):
            self.clock += FRAME
            begin_frame(self.desk, self.clock)
            self.sent()

    def sent(self) -> dict:
        """What each light in All shows this frame, as the light it is in red, green and blue (0-255, the light's
        level in it): a bulb's colour or white at its level, the bar's and the lamps' frames as sent."""
        d, out = self.desk, {}
        for i in d._all_ids():
            light = d.lights[i]
            o = d.boss.output(light)
            if isinstance(light.driver, WledStrip):
                f = d.boss.frame(light, self.clock)[1] if d.run is not None and i in d.run_lights else None
                light.frame = f                                       # (desk colour, as the boss keeps it)
                out[i] = np.zeros(3) if f is None else rgb_many(f).mean(axis=0)
            elif isinstance(light.driver, WispDriver):
                p = d.boss.lamp_palette(light, o)
                light.frame = p
                out[i] = np.zeros(3) if p is None else rgb_many(p).mean(axis=0)
            elif not o.on:
                out[i] = np.zeros(3)
            else:
                lv = o.exact if o.exact is not None else o.brightness
                out[i] = np.array(o.rgb if o.rgb is not None else from_kelvin(o.kelvin).to_rgb(rounded=True), dtype=float) * lv / 100
        return out


class FakeDesk:
    """A stand-in desk for the house to run: it only writes down what it was told."""

    def __init__(self):
        self.mode = "living"
        self.mode_settings = {"living": {"palette": "white-sun"},
                              "music": {"palette": "velvet-bloom", "vibe": "auto"}}
        self.palette = "white-sun"             # (the real desk has one palette for every mode)
        self.master = 80
        self.sun_test = None                   # (no Follows-the-sun test run has the room)
        self.calls = []

    def palette_exists(self, pid):
        return True

    def set_mode(self, mode, by="you", **kw):
        self.calls.append(("mode", mode, by))
        self.mode = mode
        self.bars = kw.get("bars")

    def give_back(self, ids=None, mode=None, by="house"):
        self.set_mode(mode or self.mode, by=by)   # (the real one also gives every light set by hand back to the show)

    def tune_mode(self, mode, by="you", **kw):
        self.calls.append(("tune", mode, kw, by))
        for k, v in kw.items():
            if k == "palette":
                self.palette = v
            self.mode_settings[mode][k] = v

    def set_master(self, value, by="you"):
        self.calls.append(("master", value, by))
        self.master = value

    @property
    def full_master(self):
        return self.master                    # (no lift above the look's own level here)

    def mode_whole(self):
        return self.mode is not None

    def shown_level(self):
        return self.master

    def master_for_level(self, level, mode=None):
        return round(level)

    def house_name(self, what, value):
        return f"{value}%" if what == "brightness" else str(value).replace("-", " ").title()


class HouseCase(unittest.TestCase):
    """The real house with a stand-in desk, and a way to play it made-up sound."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.hour = 20.0
        self.house = House(Path(self.dir.name) / "habits.json", lambda: self.hour)
        self.desk = FakeDesk()
        self.t = 0.0
        self.song = 0

    def tearDown(self):
        wait_saved(10.0)                    # (the house's saves land before its folder is cleared)
        self.dir.cleanup()

    def play(self, kind: dict, seconds: float, step: float = 0.1, tv: dict | None = None) -> None:
        f = Features(song=self.song, **kind)
        for _ in range(int(seconds / step)):
            self.t += step
            self.house.tick(self.t, f, self.desk, tv)

    def modes_set(self):
        return [c[1] for c in self.desk.calls if c[0] == "mode"]

    def settle_quiet(self):
        self.play(QUIET, 20)                  # just after a start, quiet is believed after 8 bars
        self.assertEqual(self.house.hearing.situation, "quiet")
        self.desk.calls.clear()


class FixedLimit(FlashLimit):
    """A flash limit whose decision a test sets: rule(light_id, now, colour, level) -> (colour, level). Everything
    else is the real limit, so what an output tells it it showed is kept as the real one keeps it."""

    def __init__(self, rule):
        super().__init__()
        self.rule = rule

    def decide(self, light_id, now, colour, level, lit=None):
        super().decide(light_id, now, colour, level, lit)
        g = self.state[light_id]
        g["ok"] = np.ones(len(level), bool) if isinstance(level, np.ndarray) else True   # (the rule decides)
        return self.rule(light_id, now, colour, level)


# A steady song, and talk over it, as the listener hears them (Music's moment over a look, the music gate).
def music(t, period=0.5):
    beat = (t % period) < 0.05
    return Features(active=True, t=t, source="line in", silent=False, bass=0.3 + 0.6 * beat, mids=0.4, highs=0.3,
                    energy=0.7, phrase=0.7, section=0.7, perc=0.5, harm=0.6, perc_share=0.4, lead=0.2,
                    bpm=60 / period, beat_confidence=0.8, key="A minor", key_confidence=0.7, beat_anchor=0.0,
                    beat_period=period, kick_t=t - t % period, kick=0.9)   # (the listener's kick on each beat)


def talk(t):
    f = music(t)
    f.beat_confidence, f.key_confidence, f.harm = 0.05, 0.15, 0.3
    return f
