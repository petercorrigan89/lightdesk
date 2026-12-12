"""Rebuild step 1 (20 Nov 2026): one clock, one "is it music", one hit detector. No lights contacted, nothing heard.

  - Only the director counts phrases: nothing else in the desk defines a phrase length or counts bars into phrases
    (colour, movement and the bar strip all read MusicNow, so they turn on the same line).
  - The house and Music over a look read the same Hearing, so they agree on music / not music for the same sound
    (but for Music over a look's hold through a hard-to-hear part).

Run: .venv/Scripts/python.exe -m unittest tests.test_one_clock
"""
import re
import tempfile
import unittest
from pathlib import Path

from lightdesk.audio import Features
from lightdesk.engine import LOOK_HOLD_BARS
from tests.helpers import FRAME, MUSIC, QUIET, TALK, real_desk

DESK = Path(__file__).resolve().parent.parent / "lightdesk"
OWNERS = {"director.py", "musicnow.py"}       # the phrase count, and the one record that hands it out

# A phrase length of its own, or bars counted into phrases outside the director.
FORBIDDEN = [
    (re.compile(r"^\s*\w*PHRASE\w*\s*=\s*\d", re.M), "defines a phrase length"),
    (re.compile(r"\bphrase_from\b"), "counts phrases from its own anchor"),
    (re.compile(r"\baccent_every\b"), "counts accents on its own phrase count"),
    (re.compile(r"\bsong\.phrase_pos\b"), "reads the song reader's phrase count"),
    (re.compile(r"\bbar(_no)?\s*(%|//)\s*(4|8|16|32)\b"), "counts bars into phrases"),
]
ALLOWED_NAMES = {"MAX_PHRASES", "SITUATION_PHRASE"}   # not phrase lengths: a list's size, a sentence


class OnlyTheDirectorCounts(unittest.TestCase):
    def test_nothing_else_counts_phrases(self):
        found = []
        for path in sorted(DESK.glob("*.py")):
            if path.name in OWNERS:
                continue
            text = path.read_text(encoding="utf-8")
            for pattern, why in FORBIDDEN:
                for m in pattern.finditer(text):
                    name = m.group(0).split("=")[0].strip()
                    if name in ALLOWED_NAMES:
                        continue
                    line = text.count("\n", 0, m.start()) + 1
                    found.append(f"{path.name}:{line} {why}: {m.group(0).strip()}")
        self.assertEqual(found, [])


class TheHouseAndMusicOverALookAgree(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.desk = real_desk(self.addCleanup, folder.name)
        self.desk.tune_mode("music", palette="white-sun")
        self.desk.set_mode("music")
        self.assertTrue(self.desk.run.engine._over_look())
        self.engine = self.desk.run.engine
        self.hearing = self.desk.house.hearing
        self.t = 1000.0

    def play(self, kind: dict, seconds: float) -> list[tuple[bool, bool]]:
        """The desk's frame order: the house hears the frame, then the engine runs it. Returns (the house, Music over the look)."""
        f = Features(song=self.engine.song, **kind)
        out = []
        for _ in range(int(seconds / FRAME)):
            self.t += FRAME
            self.hearing.update(self.t, f)
            self.engine.update(self.t, f)
            out.append((self.hearing.is_music, self.engine.lm_music))
        return out

    def test_one_hearing(self):
        self.assertIs(self.engine.hearing, self.hearing)
        self.assertFalse(self.engine.owns_hearing)

    def test_they_agree_on_every_frame_but_the_hold(self):
        """Music over a look never hears music the house doesn't, and never misses music the house hears. The only
        difference allowed is its hold: still music for a while after the house has let go (test_hold_then_agree)."""
        for name, kind in (("music", MUSIC), ("talk", TALK), ("quiet", QUIET), ("music again", MUSIC)):
            frames = self.play(kind, 12.0)
            with self.subTest(clip=name):
                self.assertEqual([i for i, (a, b) in enumerate(frames) if a != b and not (b and not a)], [])
                if kind is MUSIC:
                    self.assertEqual(frames[-1], (True, True))
                else:
                    self.assertFalse(frames[-1][0])

    def test_hold_then_agree(self):
        """Music over a look holds through a hard-to-hear part (LOOK_HOLD_BARS) while the house lets go: the one place
        they may differ, and only for that hold. It still ends once the house has heard talk for the hold."""
        self.play(MUSIC, 12.0)
        self.assertTrue(self.engine.lm_music)
        frames = self.play(TALK, 4 * 0.5 * LOOK_HOLD_BARS + 10.0)
        self.assertEqual(frames[-1], (False, False))


if __name__ == "__main__":
    unittest.main()
