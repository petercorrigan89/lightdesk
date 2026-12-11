"""The reference day: what every light puts on the wire through a whole day with the house on, fast-forwarded, kept
in tests/data/reference_day.json. Phase 1 rebuilds the desk's insides (one boss, one colour pipeline, one day model);
this recording is how each step shows what it changed in the room and what it left alone.

A change to what the lights show fails this on purpose. When the change is meant (a rebuild that should look
different, or a new pull of the Pi's lights.json), write the reference again and say in the pull request what moved:
    set REFERENCE_DAY_WRITE=1, then run this file
What a snapshot keeps and how two days are compared is tests/reference.py's (summary, compare_day), shared with the
reference show.
"""
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

from lightdesk import sun
from lightdesk.audio import Features
from lightdesk.house import HOME_PALETTE
from lightdesk.outputs import Outputs
from tests.fakelights import FakeLights
from tests.helpers import PLACE, pin_chance, pin_monotonic, pin_time_zone, pin_wall_clock, real_desk
from tests.reference import compare_day, summary

REFERENCE = Path(__file__).parent / "data" / "reference_day.json"
ZONE = -8                   # the tests' PLACE in November (standard time), so the day is the same on any computer
DAY = date(2026, 11, 8)
START = 4.0                 # the day starts and ends at 04:00: the quiet hour, long after the fire, before the sun
STEP = 10.0                 # seconds of the day between ticks (the desk ticks 30 a second; glides land the same)
SAMPLE = 15 * 60            # a snapshot of every light every 15 minutes of the day


def clock_text(seconds: float) -> str:
    h = (START + seconds / 3600) % 24
    return f"{int(h):02d}:{round(h % 1 * 60):02d}"


def record_day(add_cleanup) -> dict:
    """The day as the lights get it: {time: {light: summary}}, every SAMPLE seconds from START round to START. The
    house is on, in its own look (Follows the sun), every light on, nothing playing: the day Peter lives with."""
    folder = tempfile.TemporaryDirectory()
    add_cleanup(folder.cleanup)
    desk = real_desk(add_cleanup, folder.name)
    sun.set_place(PLACE)
    add_cleanup(sun.set_place, None)
    pin_time_zone(add_cleanup, ZONE)
    wall = pin_wall_clock(add_cleanup, START, DAY)
    mono = pin_monotonic(add_cleanup, 1000.0)
    pin_chance(add_cleanup, 0)
    lights = FakeLights(desk)
    assert not lights.unknown, f"lights the recording can't see: {lights.unknown}"
    outputs = Outputs(desk, clock=lambda: mono.t)
    quiet = Features()

    desk.house_auto(True)
    desk.house.home(desk, "the reference day")     # the house's own look (a new desk starts on another palette)
    assert desk.palette == HOME_PALETTE, f"the reference day isn't in the house's own look: {desk.palette}"
    desk.all_on()
    day, seconds = {}, 0.0
    while seconds <= 24 * 3600:
        desk.house.tick(mono.t, quiet, desk, desk.tv.state)
        outputs.tick(mono.t)
        if seconds % SAMPLE == 0:
            day[clock_text(seconds) if seconds < 24 * 3600 else "end"] = {
                lid: summary(lights.last(lid)) for lid in sorted(lights.sends)}
        seconds += STEP
        mono.step(STEP)
        wall.hour = START + seconds / 3600
    return day


class ReferenceDay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.day = record_day(cls.addClassCleanup)       # once for both tests: a day takes a while to fast-forward

    def test_the_day_matches_the_reference(self):
        day = self.day
        if os.environ.get("REFERENCE_DAY_WRITE"):
            self.assertFalse(os.environ.get("CI"), "REFERENCE_DAY_WRITE is set in CI: the reference is only written "
                                                   "by hand, on purpose")
            REFERENCE.write_text(json.dumps(day, indent=1) + "\n", encoding="utf-8")
            self.skipTest(f"REFERENCE_DAY_WRITE is set: the reference was OVERWRITTEN, nothing was checked "
                          f"({REFERENCE.name}); unset it before the next run")
        self.assertTrue(REFERENCE.exists(), "no reference day yet: write it (see the top of this file)")
        moved = compare_day(json.loads(REFERENCE.read_text(encoding="utf-8")), day)
        self.assertFalse(moved, f"{len(moved)} snapshots differ from the reference day; first ones:\n"
                         + "\n".join(moved[:10]))

    def test_every_light_is_heard_through_the_day(self):
        """The reference covers every light: each one sent something, so a light dropped from the recording (or
        never reached by the tick) shows here, not as a quietly shorter reference."""
        last = self.day["end"]
        self.assertTrue(last, "no lights in the recording")
        self.assertEqual([lid for lid, v in last.items() if v is None], [], "lights that sent nothing all day")


if __name__ == "__main__":
    unittest.main()
