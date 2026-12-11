"""Step 5's quicker paths through the output stage give the same answers as the longer ones they stand in for:
the flash limit's bound on plain numbers and on arrays, the guard's colour compare against numpy's, the room's
look worked out once for every light, and a light of one colour keeping no frame."""
import itertools
import random
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from unittest import mock

import numpy as np

from lightdesk import output_stage, safety
from lightdesk.scenes import WHITE_LOOKS, Target, home_targets
from tests.helpers import real_desk


class MostScaleOnNumbersAndArrays(unittest.TestCase):
    def test_one_light_matches_the_array_answer(self):
        values = [0.0, 1e-12, 0.01, 0.5, 1.0, 3.0, safety.DARK, 10.0, 50.0, 99.9, 100.0, 140.0]
        for level, trough in itertools.product(values, values):
            one = safety._most_scale(level, trough)
            many = safety._most_scale(np.array([level]), np.array([trough]))[0]
            self.assertIsInstance(one, float)
            self.assertAlmostEqual(one, float(many), places=12, msg=(level, trough))

    def test_never_under_one(self):
        self.assertEqual(safety._most_scale(500.0, 500.0), 1.0)


class CloseMatchesNumpy(unittest.TestCase):
    def test_same_answer_as_allclose(self):
        rng = random.Random(5)
        for _ in range(2000):
            a = tuple(rng.choice([0.0, rng.random(), rng.random() * 100]) for _ in range(3))
            nudge = rng.choice([0.0, 1e-9, 1e-7, 1e-6, 1e-5, 1e-4, 1e-2])
            b = tuple(x + nudge * rng.choice([-1, 1]) * max(abs(x), 1.0) for x in a)
            self.assertEqual(output_stage._close(a, b), bool(np.allclose(a, b)), (a, b))


class TheRoomsLookIsOneLook(unittest.TestCase):
    """Engine.home_base works the look out for every light at once: each light's answer must not depend on which
    other lights were asked with it."""

    MOUNTS = {"a": "ceiling", "b": "wall", "c": "floor", "d": "table", "e": "lamp", "f": "ceiling"}

    def test_each_light_the_same_alone_or_with_the_room(self):
        looks = [None, *WHITE_LOOKS]
        for mode, look, hour in itertools.product(("living", "music", "theatre"), looks, (3.0, 9.5, 15.0, 19.25, 22.75)):
            for scene, bias in (("casual", None), ("movie", "b"), ("bright", None)):
                together = home_targets(mode, self.MOUNTS, hour, None, look, scene, bias)
                for lid, mount in self.MOUNTS.items():
                    alone = home_targets(mode, {lid: mount}, hour, None, look, scene, bias)[lid]
                    self.assertEqual(together[lid], alone, (mode, look, hour, scene, lid))

    def test_a_target_shared_by_lights_cannot_be_changed(self):
        with self.assertRaises(FrozenInstanceError):
            Target(True, 50, 2700).brightness = 10


class OneColourLightsKeepNoFrame(unittest.TestCase):
    def test_only_lights_of_many_keep_a_frame(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        desk = real_desk(self.addCleanup, tmp.name)
        ones = [l for l in desk.lights.values() if not (l.profile.frame or l.profile.palette)]
        self.assertTrue(ones)
        for light in ones:
            with mock.patch.object(light.driver, "apply") as apply:
                desk.outputs.send(light, 1.0)
            apply.assert_called_once()
            self.assertIsNone(light.frame, light.name)
            self.assertIs(light.last_sent, apply.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
