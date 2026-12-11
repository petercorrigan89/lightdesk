"""The vibes rescaled (16 Nov 2026), and the whites that came on mid-song.

Peter, 11 Nov: Hype "felt pretty similar all the time... a little slow and lacking"; movement and chases are welcome,
harsh strobing and random flashing are not. So with a steady beat the lively vibes' room patterns chase on the beat
grid (never on random loud hits, never more than 3 steps a second), Hype every beat at a peak, faster than Groove.

And one night in Music: "white light came on across the room" mid-song. With a white palette, Music runs over the
white look, and its music layer let go whenever the music was hard to hear (a beatless breakdown): the white look came
on for the length of the breakdown. Now it holds until the music stops.

The real desk in a temporary folder, no lights contacted, nothing heard. About 10 seconds.
"""
import math

from lightdesk.engine import MIN_TURN_GAP
from tests.helpers import DeskCase, hear
from lightdesk.engine import TM_HOLD_BARS
from tests.test_theatre_music import music, talk

STEP = 0.02
BEAT = 0.5


def big(t):
    f = music(t, BEAT)
    f.energy = f.phrase = f.section = 0.95
    f.drive, f.beat_confidence = 0.9, 0.9
    return f


def beatless(t):
    """A breakdown: pads and no drums, so the listener hears no steady beat and no clear key, but it isn't silent."""
    f = music(t, BEAT)
    f.beat_confidence, f.key_confidence, f.perc, f.bass, f.energy, f.phrase = 0.0, 0.2, 0.0, 0.05, 0.3, 0.35
    return f


def silence(t):
    f = beatless(t)
    f.silent, f.energy, f.phrase = True, 0.0, 0.0
    return f


class ChaseOnTheBeat(DeskCase):
    def steps(self, vibe: str, seconds: float = 40.0) -> list[float]:
        """When the room pattern stepped, once the song reads as a peak."""
        d = self.desk
        d.tune_mode("music", palette="neon-night", vibe=vibe, excitement=0.5, by="test")
        d.set_mode("music")
        eng = d.run.engine
        t, last, out = 0.0, None, []
        while t < seconds:
            eng.update(t, big(t))
            key = (eng.pattern, eng.pattern_step)
            if eng.song.section == "peak" and last is not None and key != last and key[0] == last[0]:
                out.append(t)
            last = key
            t += STEP
        return out

    def test_hype_chases_on_every_beat_at_a_peak(self):
        got = self.steps("hype")
        self.assertGreater(len(got), 20)
        for t in got:
            into = (t / BEAT) % 1
            self.assertLess(min(into, 1 - into) * BEAT, 3 * STEP, t)        # on the beat grid (within a frame or two)
        gaps = [b - a for a, b in zip(got, got[1:])]
        self.assertGreaterEqual(min(gaps), MIN_TURN_GAP - STEP)               # never more than 3 steps a second
        self.assertAlmostEqual(sorted(gaps)[len(gaps) // 2], BEAT, delta=1.5 * STEP)   # every beat

    def test_hype_moves_faster_than_groove(self):
        hype, groove = len(self.steps("hype")), len(self.steps("groove"))
        self.assertGreater(hype, 2 * groove)


class WhitesHoldThroughTheSong(DeskCase):
    def test_a_beatless_breakdown_keeps_the_music_on_the_look(self):
        d = self.desk
        d.tune_mode("music", palette="whites", vibe="hype", by="test")
        d.set_mode("music")
        eng = d.run.engine
        self.assertTrue(eng._over_look())
        t = 0.0
        while t < 30:
            hear(eng, t, music(t, BEAT))
            t += STEP
        before = eng.theatre_music
        self.assertGreater(before, 0.5)
        low = before
        while t < 45:                                   # 15 s of breakdown: hard to hear as music, not silence
            hear(eng, t, beatless(t))
            low = min(low, eng.theatre_music)
            t += STEP
        self.assertGreater(low, 0.5 * before)           # it eases with the quieter part, never drops to the look
        while t < 55:                                   # the music stops: back to the look
            hear(eng, t, silence(t))
            t += STEP
        self.assertLess(eng.theatre_music, 0.05)
        self.assertTrue(math.isfinite(low))

    def test_talk_after_the_song_lets_the_look_back(self):
        """Talk or a TV after the song is never silent, so the hold is counted in bars: the look comes back."""
        d = self.desk
        d.tune_mode("music", palette="whites", vibe="hype", by="test")
        d.set_mode("music")
        eng = d.run.engine
        t = 0.0
        while t < 30:
            hear(eng, t, music(t, BEAT))
            t += STEP
        self.assertGreater(eng.theatre_music, 0.5)
        while t < 30 + 4 * BEAT * TM_HOLD_BARS:        # still held within the hold (it eases a little, never lets go)
            hear(eng, t, talk(t))
            t += STEP
        self.assertTrue(eng.tm_music)
        while t < 30 + 4 * BEAT * TM_HOLD_BARS + 40:   # then back to the look
            hear(eng, t, talk(t))
            t += STEP
        self.assertFalse(eng.tm_music)
        self.assertLess(eng.theatre_music, 0.05)
