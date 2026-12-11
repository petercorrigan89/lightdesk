"""The hit round's colours: lightdesk/hitround.py is the source, scripts/hit-round.json the copy the capture script
reads; every colour is one of deep favez's or of the two palettes it is checked against, every paler one is what
colour.paler gives, and each is a request the colour test accepts."""
import json
import unittest

from lightdesk import colourtest, hitround
from lightdesk.colour import paler
from tests.test_vibe_any_palette import DEEP_FAVEZ


class HitRoundTest(unittest.TestCase):
    def setUp(self):
        self.copy = json.loads(hitround.COPY.read_text(encoding="utf-8"))

    def test_copy_matches_source(self):
        self.assertEqual(hitround.COPY.read_text(encoding="utf-8"), hitround.as_json(),
                         "run `python -m lightdesk.hitround` to rewrite scripts/hit-round.json")

    def test_deep_colours_are_deep_favez_and_paler_is_the_hit_lift(self):
        for cid, rgb in hitround.DEEP:
            self.assertIn(rgb, DEEP_FAVEZ, cid)
        for c in self.copy["colours"]:
            want = [round(v) for v in paler(c["from"], c["pale"])]
            self.assertEqual(c["rgb"], want, c["id"])

    def test_ids_are_distinct_and_every_colour_is_a_valid_colour_test(self):
        ids = [c["id"] for c in self.copy["colours"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), len(hitround.DEEP) * (1 + len(hitround.HIT_SHARES)) + 6)
        for c in self.copy["colours"]:
            with self.subTest(colour=c["id"]):
                out = colourtest._output("bar", {"rgb": c["rgb"], "brightness": self.copy["level"]}, None, {})
                self.assertEqual(out.brightness, self.copy["level"])


if __name__ == "__main__":
    unittest.main()
