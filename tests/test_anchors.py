"""The pair round's anchor colours: lightdesk/anchors.py is the source, scripts/pair-anchors.json the copy the
capture script reads, and every anchor at every level of the pair round is a request the colour test accepts."""
import json
import re
import unittest
from pathlib import Path

from lightdesk import anchors, colourtest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "calibration-capture.ps1"


def _pair_levels() -> list[int]:
    line = re.search(r"^\$PAIR_LEVELS = \[ordered\]@\{(.*)\}$", SCRIPT.read_text(encoding="utf-8"), re.M)
    return [int(v) for v in re.findall(r"=\s*(\d+)", line.group(1))]


class AnchorsTest(unittest.TestCase):
    def test_copy_matches_source(self):
        self.assertEqual(anchors.COPY.read_text(encoding="utf-8"), anchors.as_json(),
                         "run `python -m lightdesk.anchors` to rewrite scripts/pair-anchors.json")

    def test_twelve_distinct_anchors(self):
        got = anchors.anchors()
        self.assertEqual(len(got), 12)
        self.assertEqual(len({a["id"] for a in got}), 12)

    def test_every_anchor_and_level_is_a_valid_colour_test(self):
        levels = _pair_levels()
        self.assertEqual(levels, [100, 50, 10])
        for a in json.loads(anchors.COPY.read_text(encoding="utf-8")):
            for level in levels:
                ask = {"brightness": level, **({"kelvin": a["kelvin"]} if "kelvin" in a else {"rgb": a["rgb"]})}
                with self.subTest(anchor=a["id"], level=level):
                    out = colourtest._output("bar", ask, None, {})
                    self.assertEqual(out.brightness, level)


if __name__ == "__main__":
    unittest.main()
