"""Firelight's burn-down switch (Peter, 9 Nov 2026): off, Firelight holds a steady fire as it is in the middle of the
night; on, it burns down with the evening as Follows the sun's fire does. Flipping it while Firelight is showing glides
(smoothness first): no bulb, no part of the bar's hearth and none of the lamps steps in one frame, both ways, in Living,
Music over Firelight and Theatre. And the phone says what the room is doing either way.

The real desk in a temporary folder on a stepped clock, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
from datetime import date
from unittest import mock

import numpy as np

from lightdesk import fire, sun
from lightdesk.engine import Engine
from lightdesk.scenes import describe_whites
from tests.helpers import FRAME, OnAClock


class Flip(OnAClock):
    STEP = 10          # the most any light may change in one frame (of 255, in its colour at its level), as in Glides

    def setUp(self):
        super().setUp()
        p = mock.patch.object(Engine, "_flicker", lambda *a, **k: 0.0)   # (a flame's licks are steps of their own)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(fire.set_burn_down, False)
        self.hour = sun.sun_times()[1] + 0.8          # just after sunset: the fresh fire, furthest from the steady one

    def flip(self, mode, on, palette="white-fire", the_old_way=False):
        """The biggest one-frame change of each light in All across flipping the switch, and how far each light
        moved in all (so the measure has a real change to see)."""
        fire.set_burn_down(not on)
        self.start(mode, palette)
        first = prev = self.sent()
        worst = {}
        for k in range(90):                            # three seconds: the flip, the glide and after
            self.clock += FRAME
            if k == 5:
                if the_old_way:                        # the burn changed before the glide took its starting picture
                    fire.set_burn_down(on)
                    self.desk._retune()
                else:
                    self.desk.set_firelight_burn(on)
            now = self.sent()
            for i in now:
                worst[i] = max(worst.get(i, 0.0), float(np.abs(now[i] - prev[i]).max()))
            prev = now
        moved = {i: float(np.abs(prev[i] - first[i]).max()) for i in prev}
        return worst, moved

    def test_glides_both_ways_in_living_music_and_theatre(self):
        for mode in ("living", "music", "theatre"):
            for on in (True, False):
                with self.subTest(mode=mode, on=on):
                    worst, moved = self.flip(mode, on)
                    self.assertLessEqual(max(worst.values()), self.STEP, worst)
                    self.assertGreater(max(moved.values()), 1.5 * self.STEP, moved)    # the room really changed
                    for i in ("bar", "lamps"):
                        if i in worst:
                            self.assertLessEqual(worst[i], self.STEP, (i, worst[i]))
                    self.assertIs(fire.burn_down(), on)

    def test_the_old_way_jumped(self):
        """Taking the glide's starting picture after the burn had changed (as the desk did) jumps: the measure sees it."""
        for mode in ("living", "music"):
            with self.subTest(mode=mode):
                worst, _ = self.flip(mode, False, the_old_way=True)
                self.assertGreater(max(worst.values()), 1.5 * self.STEP, worst)

    def test_follows_the_sun_is_left_alone(self):
        self.start("living", "white-sun")
        started = self.desk.run.start
        before = self.sent()
        self.desk.set_firelight_burn(True)
        self.clock += FRAME
        after = self.sent()
        self.assertEqual(self.desk.run.start, started)                   # no glide started for nothing
        self.assertLessEqual(max(float(np.abs(after[i] - before[i]).max()) for i in after), 1)

    def test_the_same_again_does_nothing(self):
        self.start("living", "white-fire")
        started = self.desk.run.start
        self.desk.set_firelight_burn(False)
        self.assertEqual(self.desk.run.start, started)


class SaysWhatItDoes(OnAClock):
    """fire.describe for Firelight, the phone's "what the room is doing", with the switch off and on."""

    DAY = date(2026, 11, 9)

    def setUp(self):
        super().setUp()
        self.addCleanup(fire.set_burn_down, False)
        self.rise, self.set = sun.sun_times(self.DAY)

    def say(self, hour, mode="living"):
        return fire.describe(hour, mode, self.DAY, look="fire")

    def test_off_steady_at_any_hour(self):
        fire.set_burn_down(False)
        for h in (3, 9, 13, self.set + 0.8, self.set + 4):
            self.assertIn("steady until you choose another look", self.say(h))
        self.assertIn("round the screen", self.say(21, "theatre"))

    def test_on_burns_down_and_rekindles(self):
        fire.set_burn_down(True)
        self.assertIn("a fresh fire", self.say(14))
        self.assertIn("a fresh fire", self.say(self.set + 0.8))
        self.assertIn("burning down", self.say(self.set + 3))
        self.assertIn("burned down to embers", self.say(self.set + 6))
        self.assertIn("rekindles in the morning", self.say(self.set + 6))
        self.assertIn("rekindling for the morning", self.say(self.rise + 0.5))
        for h in (14, self.set + 3, self.set + 6, self.rise + 0.5):
            self.assertNotIn("steady", self.say(h))
        self.assertIn("round the screen", self.say(self.set + 3, "theatre"))

    def test_the_looks_list_says_it_too(self):
        def about():
            return next(w["about"] for w in describe_whites("living") if w["id"] == "white-fire")
        fire.set_burn_down(False)
        self.assertIn("Steady", about())
        fire.set_burn_down(True)
        self.assertIn("burning down with the evening", about())
        self.assertNotIn("Steady", about())
        self.assertTrue(self.desk.snapshot()["mode"]["firelightBurn"])
