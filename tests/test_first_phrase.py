"""A section's first phrase is phrase_len bars on the one clock, however the section started (review of db92adc):
the reader counts the bar a section starts on as 1 when a bar line brings the change (_set then _remember in the
same frame) and 0 when a drop or silence does (they return before _remember), and MusicNow reads both as 0."""

import unittest
from types import SimpleNamespace

from lightdesk.audio import Features
from lightdesk.director import PhraseCounter
from lightdesk.musicnow import MusicNow


class FirstPhrase(unittest.TestCase):
    def setUp(self):
        counter = PhraseCounter()
        counter.anchor = 0
        self.director = SimpleNamespace(bar_no=10, counter=counter)
        self.song = SimpleNamespace(section="groove", section_bars=11)
        self.f = Features()
        self.now = 0.0
        self.mn = MusicNow.read(self.now, self.director, self.song, self.f)

    def frame(self, bar=None, section=None, section_bars=None) -> MusicNow:
        """One frame: the director's bar and the reader's section and count as this frame leaves them."""
        self.now += 1 / 30
        if bar is not None:
            self.director.bar_no = bar
        if section is not None:
            self.song.section = section
        if section_bars is not None:
            self.song.section_bars = section_bars
        self.mn = MusicNow.read(self.now, self.director, self.song, self.f, self.mn)
        return self.mn

    def first_phrase_bars(self, start: MusicNow) -> int:
        """The director's bars the section's first phrase lasts, from the frame the section started on."""
        bars, mn, bar = 0, start, self.director.bar_no
        while mn.first_phrase and bars < 40:
            bars += 1
            bar += 1
            mn = self.frame(bar=bar, section_bars=self.song.section_bars + 1)
            mn = self.frame()                                   # (a frame inside the bar)
        return bars

    def test_a_bar_line_change_gets_a_whole_first_phrase(self):
        start = self.frame(bar=11, section="build", section_bars=1)       # _set zeroes it, _remember counts the bar
        self.assertEqual(start.section_bars, 0)
        self.assertEqual(self.first_phrase_bars(start), start.phrase_len)

    def test_a_drop_gets_a_whole_first_phrase(self):
        start = self.frame(bar=11, section="peak", section_bars=0)        # _drop: back before _remember
        self.assertEqual(start.section_bars, 0)
        self.assertEqual(self.first_phrase_bars(start), start.phrase_len)

    def test_a_drop_whose_director_bar_lands_a_frame_late(self):
        start = self.frame(section="peak", section_bars=0)                # the drop, the director still on bar 10
        self.frame(bar=11)                                                 # its bar, the reader's count still 0
        self.assertEqual(self.mn.section_bars, 0)
        self.assertEqual(self.first_phrase_bars(self.mn), start.phrase_len)

    def test_joining_a_section_under_way(self):
        self.assertEqual(self.mn.section_bars, 10)                         # the reader's 11th bar: 10 gone by
        self.assertEqual(self.mn.section_phrase, 1)


if __name__ == "__main__":
    unittest.main()
