"""The engine keeps its last dials until something they're worked out from changes (they're asked for many times a
frame). After every kind of change, the kept answer must be exactly what working them out afresh gives."""
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import desk as desk_mod
from lightdesk.files import wait_saved
from tests.helpers import close_sockets, desk_files



class DialsMemo(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.addCleanup(wait_saved, 10.0)   # (saves land before the folder is cleared)
        path = Path(self.dir.name)
        desk_files(path)
        for p in (mock.patch.object(desk_mod.listener, "start"), mock.patch.object(desk_mod.listener, "stop")):
            p.start()
            self.addCleanup(p.stop)
        self.desk = desk_mod.Desk(path / "lights.json")
        self.addCleanup(close_sockets, self.desk)

    def test_kept_dials_are_always_fresh(self):
        d, rng = self.desk, random.Random(4)
        mine = None
        for step in range(400):
            what = rng.randrange(9)
            if what == 0:
                d.set_mode(rng.choice(["music", "living", "theatre"]))
            elif what == 1:
                d.tune_mode("music", vibe=rng.choice(["auto", "ambient", "chill", "groove", "party", "hype"]))
            elif what == 2:
                d.tune_mode("music", excitement=rng.random())
            elif what == 3:
                d.try_vibe(rng.choice(["groove", None]), {"dials": {"pulse": rng.random(), "motion": rng.random()}},
                           start="party")
            elif what == 4:
                d.try_vibe(None, None)
            elif what == 5:
                d.save_vibe("groove", {"dials": {"pulse": rng.random(), "contrast": rng.random()}})
            elif what == 6:
                mine = d.save_vibe(mine, {"dials": {"pulse": rng.random()}}, name="Test", start="chill")
                d.tune_mode("music", vibe=mine or "auto")
            eng = d.run.engine if d.run is not None else None
            if eng is None:
                continue
            if what == 7:
                eng.auto.score, eng.fatigue = rng.random(), rng.random()
            elif what == 8:
                eng.background, eng.theatre_music, eng.auto.lean = rng.random(), rng.random(), -0.1 * rng.random()
            self.assertEqual(eng.dials(), eng._dials(), f"step {step}")
            eng.dials()["pulse"] = 99                               # a caller changing its copy changes nothing
            self.assertEqual(eng.dials(), eng._dials())


if __name__ == "__main__":
    unittest.main()
