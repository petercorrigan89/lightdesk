"""The desk ready for the vine (27 Nov): a planned light left out on the Pi, a long strip's fire as dense as the
bar's, and two pixel lights each keeping their own level."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from lightdesk import fire, housefiles, space
from lightdesk.audio import Features
from lightdesk.drivers import WledStrip
from tests.helpers import hear, real_desk

# lights.json with the planned lights added (the vine, from planned-lights.json), its pixels from its map
LIGHTS = space.apply_maps(space.with_planned(json.loads((housefiles.path("lights.json")).read_text(encoding="utf-8"))))
VINE = next((l for l in LIGHTS["lights"] if l["id"] == "vine"), None)


@unittest.skipIf(VINE is None, "no vine in lights.json or planned-lights.json")
class PlannedVineTest(unittest.TestCase):
    def folder(self) -> Path:
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return Path(d.name)

    def test_the_desk_leaves_a_planned_light_out(self):
        self.assertTrue(VINE.get("planned"))
        desk = self.desk_from(LIGHTS)
        self.assertNotIn("vine", desk.lights)
        self.assertIn("bar", desk.lights)

    def desk_from(self, data: dict):
        """A real desk run from this lights.json, with the tests' room and the repository's looks."""
        return real_desk(self.addCleanup, self.folder(), lights=data)

    def installed_desk(self):
        """The desk as it will be once the vine is in: the flag off, an address that goes nowhere."""
        data = json.loads(json.dumps(LIGHTS))
        for l in data["lights"]:
            if l["id"] == "vine":
                l.pop("planned")
                l["ip"] = "192.0.2.77"
        desk = self.desk_from(data)
        desk.set_mode("music")               # (the show, and its engine, start with a mode)
        return desk

    def test_once_installed_its_a_ddp_strip_playing_its_zones(self):
        desk = self.installed_desk()
        vine = desk.lights["vine"]
        self.assertIsInstance(vine.driver, WledStrip)
        self.assertEqual(vine.driver.pixels, VINE["pixels"])
        rgb, lit = desk.run.engine.pixel_shape("vine", VINE["pixels"], 1.0, (255, 120, 40))
        self.assertEqual(len(rgb), VINE["pixels"])

    def test_two_strips_keep_their_own_level(self):
        desk = self.installed_desk()
        eng = desk.run.engine
        eng.whites = False
        for t, lid in ((1.0, "bar"), (1.0, "vine"), (1.02, "bar")):
            hear(eng, t, Features(active=True, t=t, silent=False, bass=0.7, mids=0.5, highs=0.4, energy=0.7, phrase=0.6,
                                  section=0.6, perc=0.5, harm=0.6, perc_share=0.4, lead=0.2, bpm=124,
                                  beat_confidence=0.8, key="A minor", key_confidence=0.7, beat_anchor=0.0,
                                  beat_period=60 / 124, mood=-0.3, pan_mids=0.0, spectrum=(0.5,) * 12))
            n = desk.lights[lid].driver.pixels
            eng.pixel_shape(lid, n, t, (255, 120, 40))
        self.assertEqual(eng.pix_follow["bar"][1], 1.02)
        self.assertEqual(eng.pix_follow["vine"][1], 1.0)


class LongFireTest(unittest.TestCase):
    def mean_heat(self, n: int, seed: int) -> float:
        h, total = fire.Hearth(n, seed), 0.0
        for k in range(4000):
            h.step(k * 0.025, 0.4)
            if k >= 400:
                total += float(np.mean(h.heat))
        return total / 3600

    def test_a_long_strip_burns_as_densely_as_the_bar(self):
        bar = np.mean([self.mean_heat(fire.HEARTH_LEDS, s) for s in range(4)])
        long = np.mean([self.mean_heat(1610, s) for s in range(2)])
        self.assertAlmostEqual(long / bar, 1.0, delta=0.2)


if __name__ == "__main__":
    unittest.main()
