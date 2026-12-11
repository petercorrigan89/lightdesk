"""The beat tracker's count holds through a new tempo (beats.py BeatTracker._set_period): the last beat keeps its time
and its number, so the count never jumps back on a tempo step late in a song (which would re-book the club's lit
pulse and drop it to sparks), and beat 1 stays on the same beats."""
import math
import unittest

import numpy as np

from lightdesk.audio import Features
from lightdesk.beats import HISTORY, STEP, BeatTracker
from lightdesk.club import Club
from lightdesk.song import SongReader
from tests.test_club import director


def train(period: float) -> list[float]:
    """~8 s of onset strength: a hit every period."""
    return [1.0 if (i * STEP) % period < STEP else 0.0 for i in range(HISTORY)]


def tracker(t_end: float = 120.0, period: float = 0.5) -> BeatTracker:
    """A tracker locked at 120 BPM since 0 s, its downbeat finder fed up to t_end with beat 1 on count 1 mod 4."""
    tr = BeatTracker()
    tr.anchor, tr.period, tr.locked = 0.0, period, True
    t = 0.0
    while t < t_end:
        k = math.floor(t / period)
        loud = 4.0 if k % 4 == 1 else 1.0
        tr.downbeat.update(t, tr.period, tr.anchor, np.array([0.0, loud, loud, loud, loud]))
        t += STEP
    tr.downbeat_slot = tr.downbeat.slot(t_end, tr.period, tr.anchor)
    return tr


def last_beat_one(tr: BeatTracker, t: float) -> int:
    """The count of the last beat 1 at or before t, by the tracker's grid and its downbeat."""
    k = math.floor((t - tr.anchor) / tr.period)
    return k - (k - tr.downbeat.slot(t, tr.period, tr.anchor)) % 4


class ACountThroughANewTempo(unittest.TestCase):
    def test_a_smoothing_step_keeps_the_count(self):
        tr = tracker()
        tr.onsets = train(0.495)                     # a 1% faster estimate: a smoothing step
        t = 120.25
        before = tr.beat_index(t)
        tr._update_tempo(t)
        self.assertNotEqual(tr.period, 0.5)
        self.assertEqual(math.floor(tr.beat_index(t)), math.floor(before))
        self.assertAlmostEqual(tr.beat_index(t), before, delta=0.01)

    def test_a_confirmed_tempo_switch_keeps_the_count(self):
        tr = tracker()
        tr.onsets = train(0.43)                      # 140 BPM, seen three times before the grid switches
        for i in range(3):
            t = 120.25 + 0.1 * i
            before = tr.beat_index(t)
            tr._update_tempo(t)
            self.assertGreaterEqual(tr.beat_index(t), before)               # never back
            self.assertLess(tr.beat_index(t) - before, 1.0)                  # and never a whole beat on
        self.assertLess(tr.period, 0.45)

    def test_beat_one_stays_on_the_same_beats(self):
        """The downbeat finder and the reader's drop fix both count from the anchor: through a re-base they still
        agree, and beat 1 is still the same beat of the count."""
        tr = tracker()
        t = 120.25
        one = last_beat_one(tr, t)
        reader = SongReader()
        drop = tr.anchor + (one - 8) * tr.period      # a drop two bars back, on a beat 1
        k = round((drop - tr.anchor) / tr.period)
        reader.f = Features(beat_anchor=tr.anchor, beat_period=tr.period, beat_confidence=1.0,
                            downbeat_slot=tr.downbeat_slot)
        reader.slot_fix = (k, (k - tr.downbeat_slot) % 4)
        self.assertEqual(reader.slot(), tr.downbeat_slot)
        tr._set_period(t, 0.495)
        self.assertEqual(last_beat_one(tr, t), one)
        reader.f = Features(beat_anchor=tr.anchor, beat_period=tr.period, beat_confidence=1.0,
                            downbeat_slot=tr.downbeat.slot(t, tr.period, tr.anchor))
        self.assertEqual(reader.slot(), reader.f.downbeat_slot)
        self.assertIsNotNone(reader.slot_fix)         # the drop's fix still agrees with the listener


class ALitPulseThroughANewTempo(unittest.TestCase):
    def test_a_small_tempo_change_late_in_a_song_keeps_a_lit_pulse_lit(self):
        """120 s in, a 1% tempo step: the strobe pulse playing now stays booked and lit."""
        tr = tracker()
        tr.onsets = train(0.495)
        club, dr = Club(), director(beat=0.5)
        club.reset(1)
        club._strobe(0.0, 1000.0, deep=False)
        next(e for e in club.fx if e["kind"] == "strobe")["step"] = 0.5
        for i, t in enumerate((120.02, 120.05, 120.08, 120.11)):
            if i == 2:
                tr._update_tempo(t)
            moves, _ = club.frame(t, tr.beat_index(t), dr.beat, dr)
            self.assertTrue(next(m for m in moves if m["kind"] == "strobe")["on"], t)



class ConfidenceThroughANewTempo(unittest.TestCase):
    def test_a_confirmed_tempo_switch_keeps_its_confidence(self):
        """120 BPM clicks, then 140 from 40 s: once the grid takes the new tempo it is scored on the hits it already
        heard, so confidence never drops under the line where the reader falls back to its 120 BPM guess (it used
        to sit at 0 for ~3.6 s after the switch: a burst of half-time)."""
        rng = np.random.default_rng(1)
        tr, t, low, switched = BeatTracker(), 0.0, 0, False
        while t < 70.0:
            ph = t % 0.5 if t < 40.0 else (t - 40.0) % 0.43
            tr.update(t, (1.0 if ph < STEP else 0.0) + 0.05 * rng.random(), 0.0)
            switched = switched or (tr.locked and abs(tr.period - 0.43) < 0.01)
            low += t > 40.0 and tr.confidence < 0.25
            t += STEP
        self.assertTrue(switched)
        self.assertEqual(low, 0)

    def test_a_moved_grid_gets_its_8_beats_before_another_search(self):
        """The re-score fills the score at once, so the phase search waits 8 beats from the move itself (searching
        every second moved the grid back and forth on syncopated music)."""
        tr, searches = BeatTracker(), []
        tr._find_phase = lambda t: searches.append(t)
        tr.locked, tr.anchor, tr.matches = True, 0.0, [0] * 8     # (no hits: confidence low)
        tr.onsets, tr.hits = [0.0] * HISTORY, [False] * HISTORY
        tr._update_tempo = lambda t: None
        tr.moved_at = 100.0
        tr.last_tempo_check = 0.0
        tr.update(101.0, 0.0, 0.0)              # 2 beats after the move: no search
        self.assertEqual(searches, [])
        tr.update(104.5, 0.0, 0.0)              # 9 beats after: searched
        self.assertEqual(len(searches), 1)

if __name__ == "__main__":
    unittest.main()


class ADottedRhythmAtItsOwnTempo(unittest.TestCase):
    """A 3-3-2 kick (beats 1, 2.5 and 4) over a light hat on 2 and 3, at 145-155 BPM: the beat is not a whole number
    of steps, so the tempo comb must read its 2-, 3- and 4-beat peaks near (not exactly at) whole multiples of the
    lag, or the dotted 1.5 beats (which line up) win and the tracker sits at two thirds of the tempo (round 3)."""

    def test_the_tempo_is_the_beat_not_the_dotted_beat(self):
        for bpm in (145.0, 150.0, 155.0):
            beat = 60 / bpm
            onsets = []
            for i in range(HISTORY):
                pos = (i * STEP / beat) % 4
                near = [w for p, w in ((0, 1.0), (1.5, 1.0), (3, 1.0), (1, 0.3), (2, 0.3), (4, 1.0))
                        if abs(pos - p) < STEP / beat / 2]
                onsets.append(max(near, default=0.0))
            tr = BeatTracker()
            tr.onsets = onsets
            tr._update_tempo(10.0)
            self.assertAlmostEqual(60 / tr.period, bpm, delta=0.03 * bpm, msg=f"{bpm} BPM")
