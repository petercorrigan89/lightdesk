"""Theatre mode is gone (phase 3, step 2): nothing in the code still names it, a save or a habit from before loads
cleanly without it, and TV sound still never starts Music (the one job the TV hint kept). No lights contacted."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import desk as desk_mod
from lightdesk.files import wait_saved
from lightdesk.house import Habits
from tests.helpers import MUSIC, TALK, HouseCase, close_sockets, desk_files

ROOT = Path(__file__).resolve().parent.parent
SEARCHED = ("lightdesk", "app/lib", "web", "tools", "tests")
TEXT = {".py", ".dart", ".js", ".html", ".css", ".json", ".md"}
OLD_WORD = "the" + "atre"          # (spelt in two so this file passes its own search too)


class NoTheatreLeft(unittest.TestCase):
    def test_no_file_names_it(self):
        found = []
        for top in SEARCHED:
            for p in sorted((ROOT / top).rglob("*")):
                if not p.is_file() or p.suffix not in TEXT or p == Path(__file__).resolve():
                    continue
                for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if re.search(OLD_WORD, line, re.IGNORECASE):
                        found.append(f"{p.relative_to(ROOT)}:{n}")
        self.assertEqual(found, [])


class OldSavesLoad(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name)
        desk_files(self.path)
        for p in (mock.patch.object(desk_mod.listener, "start"), mock.patch.object(desk_mod.listener, "stop")):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        wait_saved(10.0)                    # (saves land before the folder is cleared)
        self.dir.cleanup()

    def test_a_save_resting_in_the_old_mode_comes_back_as_living(self):
        old = {"mode": OLD_WORD, f"{OLD_WORD}_scene": "movie", f"{OLD_WORD}_levels": {"bias": 0.2, "bright": 0.6},
               "mode_settings": {"living": {"palette": "whites"}, OLD_WORD: {"palette": "whites", "scene": "movie"}}}
        (self.path / "state.json").write_text(json.dumps(old), encoding="utf-8")
        d = desk_mod.Desk(self.path / "lights.json")
        self.addCleanup(close_sockets, d)
        self.assertEqual(d._load_state(), "living")
        self.assertEqual(set(d.mode_settings), set(desk_mod.MODES))
        saved = json.dumps(d._state_dict())
        self.assertNotIn(OLD_WORD, saved.lower())

    def test_old_habits_are_dropped(self):
        rec = {"band": "evening", "t": 1.0}
        choices = [{**rec, "what": "mode", "ctx": "screen", "value": OLD_WORD},
                   {**rec, "what": "scene", "ctx": OLD_WORD, "value": "movie"},
                   {**rec, "what": "palette", "ctx": f"{OLD_WORD}-sun", "value": "whites"},
                   {**rec, "what": "palette", "ctx": "living-sun", "value": "whites"}]
        path = self.path / "habits.json"
        path.write_text(json.dumps({"choices": choices}), encoding="utf-8")
        kept = Habits(path).records
        self.assertEqual([(r["what"], r["ctx"]) for r in kept], [("palette", "living-sun")])


class TvSoundNeverStartsMusic(HouseCase):
    VIDEO = {"found": True, "on": True, "kind": "video", "app": "YouTube", "playing": True}

    def test_a_concert_on_the_tv_never_starts_music(self):
        """Music sound from a playing video, from the first moment and for 100 bars, never makes it Music."""
        seen = set()
        for kind, secs in ((MUSIC, 30), (TALK, 10), (MUSIC, 200)):
            for _ in range(int(secs / 0.1)):
                self.play(kind, 0.1, tv=self.VIDEO)
                seen.add(self.house.hearing.situation)
        self.assertNotIn("music", seen)
        self.assertNotIn("music", self.modes_set())


if __name__ == "__main__":
    unittest.main()
