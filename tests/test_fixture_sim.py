"""tools/fixture_sim runs the show the way the desk does (the engine hears each frame, then each light asks the show
for its output). A few seconds of it must run: a caller left on an old call path fails here, not when someone runs it.
It runs on a small made-up room of its own, so a change to the real room.json or lights.json can't move it."""
import json
import tempfile
import unittest
from pathlib import Path

from tools.fixture_sim import run

ROOM = {"width": 4.0, "depth": 3.0, "items": [],
        "lights": {"wallA": {"x": 0.2, "y": 1.5, "mount": "wall", "z": 1.6},
                   "ringA": {"x": 2.0, "y": 1.2, "mount": "ceiling", "z": 2.4},
                   "ringB": {"x": 2.4, "y": 1.8, "mount": "ceiling", "z": 2.4}}}
LIGHTS = {"lights": [{"id": k, "name": k} for k in ROOM["lights"]], "groups": [], "rooms": [],
          "order": [["wallA"], ["ringA"], ["ringB"]],
          "fixtures": [{"id": "ring", "name": "Ring", "bulbs": ["ringA", "ringB"], "shape": "line"}]}


class FixtureSimRuns(unittest.TestCase):
    def test_a_few_seconds_run_on_the_desks_call_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "room.json").write_text(json.dumps(ROOM), "utf-8")
            (root / "lights.json").write_text(json.dumps(LIGHTS), "utf-8")
            r = run("groove", end=3.0, root=root, palettes=root / "palettes.json")
            again = run("groove", end=3.0, root=root, palettes=root / "palettes.json")
        self.assertGreater(r["frames"], 0)
        self.assertEqual(set(r["maxstep"]), set(ROOM["lights"]))  # every light gave an output, frame after frame
        self.assertEqual(r["maxstep"], again["maxstep"])          # and the same set heard twice gives the same show


if __name__ == "__main__":
    unittest.main()
