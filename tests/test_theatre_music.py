"""Theatre's music moment (Peter, 19 Oct): music in a show or a film moves the room in the look it's in (same
palette, same whites, no switch to Music), easing in over two phrases and back out the same way when the music
stops, counted in bars of the music. The real desk in a temporary folder, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
from lightdesk.audio import Features
from tests.helpers import DeskCase, hear

STEP = 0.02


def music(t, period=0.5):
    beat = (t % period) < 0.05
    return Features(active=True, t=t, source="line in", silent=False, bass=0.3 + 0.6 * beat, mids=0.4, highs=0.3,
                    energy=0.7, phrase=0.7, section=0.7, perc=0.5, harm=0.6, perc_share=0.4, lead=0.2,
                    bpm=60 / period, beat_confidence=0.8, key="A minor", key_confidence=0.7, beat_anchor=0.0,
                    beat_period=period, kick_t=t - t % period, kick=0.9)   # (the listener's kick on each beat)


def talk(t):
    f = music(t)
    f.beat_confidence, f.key_confidence, f.harm = 0.05, 0.15, 0.3
    return f


class TheatreMusic(DeskCase):
    def setUp(self):
        super().setUp()
        d = self.desk
        d.tune_mode("theatre", palette="whites")
        d.set_mode("theatre", "casual")
        self.skip_glide()
        self.eng = d.run.engine
        self.t = 0.0

    def run_for(self, seconds, fn, **kw):
        """The engine hearing this for so long: theatre_music at each step."""
        out = []
        end = self.t + seconds
        while self.t < end:
            hear(self.eng, self.t, fn(self.t, **kw))
            out.append(self.eng.theatre_music)
            self.t += STEP
        return out

    def test_eases_in_over_two_phrases(self):
        self.run_for(20, talk)
        tm = self.run_for(40, music)
        start = next(i for i, v in enumerate(tm) if v > 0.005)
        self.assertLess(tm[start + int(1 / STEP)], 0.2)          # half a bar after it starts: still only a little
        self.assertGreater(tm[start + int(8 / STEP)], 0.4)       # ... and well there after four bars
        self.assertGreater(tm[-1], 0.5)
        self.assertLess(max(abs(b - a) for a, b in zip(tm, tm[1:])), 0.01)   # no step: a smooth rise

    def test_a_slower_song_eases_in_more_slowly(self):
        self.run_for(20, talk)
        quick = self.run_for(8, music)[-1]                       # (8 s in: both well under way, neither there yet)
        self.setUp()
        self.run_for(20, talk)
        slow = self.run_for(8, music, period=1.0)[-1]            # 60 bpm: each bar twice as long
        self.assertLess(slow, quick - 0.1)

    def test_eases_out_quickly_when_the_music_stops(self):
        self.run_for(20, talk)
        self.run_for(40, music)
        after = self.run_for(40, talk)
        self.assertLess(after[int(8 / STEP)], 0.02)              # gone within four bars (a moment or two, not a phrase)
        self.assertLess(after[-1], 0.02)
        self.assertLess(max(abs(b - a) for a, b in zip(after, after[1:])), 0.08)   # ... but never a snap

    def test_a_moments_gap_in_the_music_doesnt_drop_it(self):
        self.run_for(20, talk)
        peak = self.run_for(40, music)[-1]
        self.run_for(1, talk)
        self.assertGreater(self.eng.theatre_music, 0.9 * peak)

    def test_stays_in_its_own_look(self):
        d = self.desk
        before = list(self.eng.colours)
        self.run_for(20, talk)
        self.run_for(40, music)
        self.assertGreater(self.eng.theatre_music, 0.5)
        self.assertEqual(d.mode, "theatre")
        self.assertEqual(list(self.eng.colours), before)          # the palette doesn't change
        outs = {i: d.boss.output(d.lights[i]) for i in d.run_lights}
        self.assertTrue(all(o.kelvin is not None for o in outs.values() if o.on), outs)   # whites stay true whites

    def test_dialogue_stays_calm(self):
        tm = self.run_for(60, talk)
        self.assertEqual(max(tm), 0.0)

    def test_intense_music_goes_further_up_the_scale_than_gentle_music(self):
        """Theatre-Music as a spectrum: an action score reacts nearly like Music, a gentle one stays near Theatre."""
        def scene(t, hard):
            f = music(t, 0.4 if hard else 0.8)
            if hard:
                f.phrase, f.drive, f.perc, f.energy = 1.0, 1.0, 0.95, 0.95
            else:
                f.phrase, f.drive, f.perc, f.energy = 0.2, 0.1, 0.1, 0.3
            return f
        results = []
        for hard in (False, True):
            self.setUp()
            self.run_for(20, talk)
            self.run_for(120, scene, hard=hard)
            results.append((self.eng.tm_intensity, self.eng.dials()))
        (low_i, low), (high_i, high) = results
        self.assertGreater(high_i, low_i + 0.3)
        for k in ("contrast", "pulse", "motion"):
            self.assertGreater(high[k], low[k], k)
        self.assertGreater(high["pulse"], 0.35)                   # beyond the old Theatre ceiling
