"""The light bar's frame rate is a setting (lights.json "fps" on the bar), 40 unless set: higher rates are smoother
but cost the Pi (see profiles.FPS_RANGE). Every pattern runs on time, not frames, so only smoothness changes.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import unittest

from lightdesk import housefiles
from lightdesk.profiles import WLED_RATE, build


def bar(**cfg):
    return build({"name": "Bar", "colour_profile": "ws2812-bar", "driver": "wled", "ip": "0.0.0.0", "pixels": 108, **cfg})


class BarFrameRate(unittest.TestCase):
    def test_forty_unless_set(self):
        self.assertEqual(bar().rate, 40)
        self.assertEqual(WLED_RATE, 40)

    def test_set_in_lights_json(self):
        self.assertEqual(bar(fps=60).rate, 60)
        self.assertEqual(bar(fps="90").rate, 90)
        self.assertEqual(bar().rate, 40, "one bar's setting doesn't change the others")

    def test_kept_in_range(self):
        self.assertEqual(bar(fps=1000).rate, 120)
        self.assertEqual(bar(fps=2).rate, 20)
        for bad in ("fast", None, float("nan"), float("inf")):
            self.assertEqual(bar(fps=bad).rate, 40, bad)

    def test_peters_bar_stays_at_forty(self):
        import json
        cfg = json.loads(housefiles.path("lights.json").read_text(encoding="utf-8"))
        lc = next(lc for lc in cfg["lights"] if lc["driver"] == "wled" and "pixels" in lc)
        self.assertEqual(build(lc).rate, 40)


if __name__ == "__main__":
    unittest.main()
