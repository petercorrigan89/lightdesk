"""The boss's layers, highest first (plan, Phase 1 section 1; boss.py): safety over manual, manual over scenes and
music, scenes over the default (Living). One case per step down, and which layer the boss says has each light."""
import time

import numpy as np

from lightdesk.drivers import Output
from tests.helpers import DeskCase, FixedLimit

RED = Output(on=True, brightness=60, rgb=(255.0, 0.0, 0.0), exact=60.0)


class Layers(DeskCase):
    def setUp(self):
        super().setUp()
        self.at_hour(20.0)
        self.lid = next(iter(self.desk.lights))
        self.light = self.desk.lights[self.lid]

    def layer(self):
        return self.desk.boss.layer(self.light, time.monotonic())

    def test_no_show_is_manual(self):
        self.assertIsNone(self.desk.run)
        self.assertEqual(self.layer(), "manual")

    def test_living_is_the_default(self):
        self.desk.set_mode("living")
        self.assertIn(self.lid, self.desk.run_lights)
        self.assertEqual(self.layer(), "default")

    def test_scenes_over_the_default(self):
        """Theatre (and Music) take the lights Living had: the layer is scenes, the engine the scene's."""
        self.desk.set_mode("living")
        self.desk.set_mode("theatre")
        self.assertIn(self.lid, self.desk.run_lights)
        self.assertEqual(self.layer(), "scenes")
        self.assertEqual(self.desk.run.engine.mode, "theatre")

    def test_manual_over_scenes_by_hand(self):
        """A light set by hand leaves the show: it's manual, and it shows its own setting."""
        self.desk.set_mode("theatre")
        self.desk._leave_effect([self.light], None)
        self.assertNotIn(self.lid, self.desk.run_lights)
        self.assertEqual(self.layer(), "manual")

    def test_manual_over_scenes_colour_test(self):
        """The colour-match test holding a light is over the show: once it has the room, the light shows the test."""
        self.desk.set_mode("theatre")
        self.skip_glide()
        now = [1000.0]
        self.desk.colour_test.clock = lambda: now[0]
        self.desk.colour_test.show({self.lid: RED}, None, 600)
        now[0] += 60                                                 # (well past its glide in)
        self.assertEqual(self.desk.boss.layer(self.light, now[0]), "manual")
        out, _, _ = self.desk.boss.frame(self.light, now[0])
        self.assertEqual((out.on, tuple(round(c) for c in out.rgb)), (True, (255, 0, 0)))

    def test_safety_over_every_layer(self):
        """Whatever layer has the light, what goes out has been through the one flash limit."""
        seen = []

        def limit(light_id, now, colour, level):
            seen.append(light_id)
            return colour, level * 0.0                               # (the limit holds it dark)

        self.desk.boss.guard.limit = FixedLimit(limit)                          # (the limit the guard measures through)
        for setup in (lambda: None, lambda: self.desk.set_mode("living"), lambda: self.desk.set_mode("theatre")):
            setup()
            seen.clear()
            out, frame, _ = self.desk.boss.decide(self.light, time.monotonic())
            self.assertIn(self.lid, seen, self.layer())
            if frame is None:
                self.assertEqual(out.exact, 0.0, self.layer())
            else:
                self.assertEqual(float(np.abs(np.asarray(frame, dtype=float)).max()), 0.0, self.layer())
