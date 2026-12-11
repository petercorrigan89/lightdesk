"""The director (music plan step 1): the per-bar summary, the phrase counter that puts itself right, one lead and at
most one support per phrase, the vibe's budget, Peter's pick, and the bar's new shapes reading by brightness alone."""
import unittest
from types import SimpleNamespace as NS

import numpy as np

from lightdesk.director import Director, PhraseCounter
from lightdesk.pixels import Kit

BAR = 2.0          # seconds a bar (120 bpm)
FPS = 20


class Song:
    """Just what the director reads off the SongReader."""
    def __init__(self):
        self.bar_no, self.section, self.drops, self.song_no, self.tension, self.build_bars = 0, "groove", 0, 1, 0.3, 0


def run(d: Director, song: Song, bars: int, hits: dict, t0: float, budget=1.0, section="groove", wobble=0.0,
        drop_at=None, low=0.6, start_bar=None, drop_i=0, probe=None):
    """Plays `bars` bars; hits = {kind: hits a bar}. The reader calls a drop on frame `drop_i` of bar `drop_at`;
    probe(b, i, now) sees each frame after the director. Returns (t, leads seen at each bar start)."""
    t = t0
    seen = {k: 0.0 for k in ("kick", "snare", "hat", "stab")}
    leads = []
    first = song.bar_no if start_bar is None else start_bar
    for b in range(bars):
        song.bar_no, song.section = first + b, section
        for i in range(int(BAR * FPS)):
            now = t + i / FPS
            if drop_at is not None and b == drop_at and i == drop_i:
                song.drops += 1
            for k, n in hits.items():
                if n and int(i * n / (BAR * FPS)) != int((i - 1) * n / (BAR * FPS)) or (n and i == 0):
                    seen[k] = now
            f = NS(bass=low, highs=0.4, air_db=-30, loud_db=-12, wobble_on=wobble,
                   **{f"{k}_t": v for k, v in seen.items()}, **{k: 0.8 for k in seen})
            d.update(now, f, song, budget)
            if probe:
                probe(b, i, now)
        leads.append((song.bar_no, d.lead, d.support))
        t += BAR
    song.bar_no += 1
    return t, leads


class PhraseCount(unittest.TestCase):
    def test_first_change_sets_and_a_drop_puts_it_right(self):
        c = PhraseCounter()
        self.assertTrue(c.hear(3, ["hats in"]))
        self.assertEqual(c.pos(3), 0)
        self.assertEqual(c.pos(11), 0)
        self.assertFalse(c.hear(19, []))
        self.assertTrue(c.hear(22, [], drop=True))        # the drop is bar 1, whatever the count said
        self.assertEqual(c.pos(22), 0)
        self.assertEqual(c.pos(30), 0)
        self.assertEqual(c.size(22) in (8, 16, 32), True)

    def test_a_stronger_change_outvotes_a_weak_first_guess(self):
        c = PhraseCounter()
        c.hear(5, ["hats in"])
        c.hear(8, ["kick in"])
        self.assertEqual(c.pos(8), 0, "the kick coming in outvotes the hats")
        c.hear(13, ["hats in"])                            # one weak vote back doesn't flip it again
        self.assertEqual(c.pos(16), 0)

    def test_the_counter_follows_the_music_in_a_song(self):
        d, s = Director(seed=1), Song()
        t, _ = run(d, s, 3, {"kick": 0, "hat": 8}, 0.0)                 # an intro with no kick
        run(d, s, 12, {"kick": 4, "hat": 8, "snare": 2}, t)              # the kick comes in at bar 3
        self.assertEqual(d.counter.pos(3), 0)
        self.assertTrue(any(b == 11 for _, b, _, _ in d.lines), d.lines)


class Leads(unittest.TestCase):
    def test_plain_four_to_the_floor_hands_the_lead_to_the_backbeat(self):
        d, s = Director(seed=2), Song()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        _, leads = run(d, s, 14, {"kick": 4, "snare": 2, "hat": 8}, t)
        self.assertEqual(leads[-1][1], "snare", leads)

    def test_a_busy_kick_leads(self):
        d, s = Director(seed=2), Song()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        _, leads = run(d, s, 14, {"kick": 7, "snare": 2, "hat": 8}, t)
        self.assertEqual(leads[-1][1], "kick", leads)

    def test_a_long_groove_moves_the_lead_on_and_never_straight_back(self):
        for seed in range(6):
            d, s = Director(seed=seed), Song()
            t, _ = run(d, s, 3, {"hat": 8}, 0.0)
            _, leads = run(d, s, 96, {"kick": 7, "snare": 3, "hat": 8, "stab": 2}, t)
            seq = [lead for _, lead, _ in leads]
            changes = [seq[0]] + [b for a, b in zip(seq, seq[1:]) if a != b]
            self.assertGreaterEqual(len(changes), 4, seq)
            for a, b in zip(changes, changes[2:]):
                self.assertNotEqual(a, b, f"seed {seed}: went straight back to {a}: {changes}")
            changed_at = [bar for (bar, a, _), (_, b, _) in zip(leads, leads[1:]) if a != b]
            for x, y in zip(changed_at, changed_at[1:]):
                self.assertGreaterEqual(y - x, 8, changed_at)

    def test_chill_has_one_lead_and_hype_a_support(self):
        for budget, want in ((0.0, False), (1.0, True)):
            d, s = Director(seed=3), Song()
            t, _ = run(d, s, 3, {"hat": 8}, 0.0, budget=budget)
            _, leads = run(d, s, 24, {"kick": 7, "snare": 3, "hat": 8}, t, budget=budget)
            self.assertEqual(any(sup for _, _, sup in leads[8:]), want, leads)

    def test_sections_breakdown_glows_build_fills_drop_kicks(self):
        d, s = Director(seed=4), Song()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        t, _ = run(d, s, 16, {"kick": 7, "snare": 2, "hat": 8}, t)
        t, leads = run(d, s, 4, {"hat": 2}, t, section="breakdown", low=0.1)
        self.assertEqual(leads[-1][1], "pad")
        self.assertEqual(max(d.gains().values()), 0.0, "a breakdown plays no hits")
        t, leads = run(d, s, 8, {"snare": 8}, t, section="build", low=0.1)
        self.assertEqual(leads[-1][1], "fill")
        self.assertEqual(leads[-1][2], "snare", "the snare roll supports the build")
        self.assertEqual(d.gains()["kick"], 0.0, "sparse before the drop")
        t, leads = run(d, s, 8, {"kick": 4, "snare": 2, "hat": 8}, t, section="peak", drop_at=0)
        self.assertEqual(leads[1][1], "kick", "once the drop's first bar has held kick and sub, the kick leads")
        self.assertEqual(d.lift(d.drop_bar), 1.0)
        self.assertEqual(d.lift(d.drop_bar + 8), 0.0, "the lift eases off over 8 bars")
        t, _ = run(d, s, 4, {"hat": 2}, t, section="breakdown", low=0.1)
        t, leads = run(d, s, 2, {"kick": 4, "snare": 2, "hat": 8}, t, section="peak", drop_at=0)
        self.assertEqual(leads[-1][1], "kick", "the second drop keeps the lead")
        self.assertTrue(d.second)
        self.assertEqual(d.way() - d.counter.index(s.bar_no - 1), 1, "a second drop shifts the shape")

    def test_a_section_change_on_the_bar_line_is_picked_at_once(self):
        d, s = Director(seed=4), Song()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        t, _ = run(d, s, 16, {"kick": 7, "snare": 2, "hat": 8}, t)
        t, leads = run(d, s, 1, {"hat": 2}, t, section="breakdown", low=0.1)
        self.assertEqual(leads[0][1], "pad", "the breakdown glows from its first bar")
        t, _ = run(d, s, 2, {"snare": 8}, t, section="build", low=0.1)
        self.assertEqual(d.lead, "fill")
        _, leads = run(d, s, 1, {"kick": 4, "snare": 2, "hat": 8}, t, section="groove")
        self.assertNotEqual(leads[0][1], "fill", "a build that falls back without a drop lets go of the fill")
        self.assertGreater(max(d.gains().values()), 0.0, "and the bar plays again")

    def test_second_drop_counts_per_track_and_a_new_track_starts_clean(self):
        d, s = Director(seed=4), Song()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        t, _ = run(d, s, 8, {"kick": 7, "snare": 2, "hat": 8}, t)
        t, _ = run(d, s, 2, {"snare": 8}, t, section="build", low=0.1)
        t, _ = run(d, s, 2, {"kick": 4, "snare": 2, "hat": 8}, t, section="peak", drop_at=0)
        self.assertEqual(d.track_drops, 1)
        d.pick_lead("stab", t)
        s.song_no, s.bar_no = 2, 0                       # the next track
        t, _ = run(d, s, 1, {"hat": 8}, t)
        self.assertEqual((d.track_drops, d.second, d.manual, d.fill_bar, d.rotated), (0, False, None, None, False))
        self.assertNotEqual(d.lead, "stab")
        t, _ = run(d, s, 2, {"snare": 8}, t, section="build", low=0.1)
        run(d, s, 2, {"kick": 4, "snare": 2, "hat": 8}, t, section="peak", drop_at=0)
        self.assertEqual(d.track_drops, 1)
        self.assertFalse(d.second, "the first drop of a new track is not its second")

    def test_lines_come_without_a_strong_change(self):
        d, s = Director(seed=6), Song()
        run(d, s, 20, {"kick": 4, "snare": 2, "hat": 8}, 0.0, start_bar=5)
        self.assertTrue(d.lines, "a fallback count gives phrase lines before any strong change")
        self.assertTrue(all(b % 8 == 0 for _, b, _, _ in d.lines), d.lines)

    def test_a_drop_with_no_kick_and_sub_contrast_is_not_trusted(self):
        d, s = Director(seed=7), Song()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        t, _ = run(d, s, 8, {"kick": 4, "snare": 2, "hat": 8}, t)
        anchor = d.counter.anchor
        run(d, s, 4, {"kick": 4, "snare": 2, "hat": 8}, t, drop_at=1)     # the reader calls a drop mid-groove
        self.assertEqual(d.track_drops, 0)
        self.assertEqual(d.counter.anchor, anchor, "an unconfirmed drop doesn't move the count")
        self.assertFalse(any(why == "drop" for *_, why in d.lines), d.lines)
        self.assertIsNone(d.pending)

    def test_a_drop_that_falls_into_a_breakdown_is_not_trusted(self):
        """Promise at 2:29: the reader calls a drop, then the music falls straight away into a breakdown."""
        d, s = Director(seed=7), Song()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0, low=0.1)
        t, _ = run(d, s, 1, {"hat": 8}, t, section="breakdown", low=0.1, drop_at=0)
        run(d, s, 3, {"kick": 4, "hat": 8}, t)
        self.assertEqual(d.track_drops, 0)
        self.assertFalse(any(why == "drop" for *_, why in d.lines), d.lines)

    def test_his_pick_wins_until_the_next_phrase_line(self):
        d, s = Director(seed=5), Song()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        t, _ = run(d, s, 6, {"kick": 7, "snare": 2, "hat": 8}, t)
        d.pick_lead("stab", t)
        self.assertEqual(d.lead, "stab")
        self.assertEqual(d.gains()["stab"], 1.0)
        line = next(b for b in range(s.bar_no, s.bar_no + 9) if d.counter.pos(b) == 0)
        _, leads = run(d, s, line - s.bar_no + 1, {"kick": 7, "snare": 2, "hat": 8}, t)
        self.assertTrue(all(lead == "stab" for _, lead, _ in leads[:-1]), leads)
        self.assertNotEqual(leads[-1][1], "stab", "the director carries on at the phrase line")
        self.assertIsNone(d.manual)

    def test_handing_back_is_immediate(self):
        d, s = Director(seed=5), Song()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        t, _ = run(d, s, 6, {"kick": 7, "snare": 2, "hat": 8}, t)
        before = d.lead
        d.pick_lead("stab", t)
        d.pick_lead(None, t + 0.1)
        self.assertIsNone(d.manual)
        self.assertNotEqual(d.lead, "stab")
        self.assertEqual(d.lead, before, "the director's own lead comes straight back")


class GridSong(Song):
    """A reader with a beat grid it trusts: 120 bpm, beat 1 on every bar line (t a whole number of bars)."""
    def __init__(self):
        super().__init__()
        self.f = NS(beat_anchor=0.0, beat_confidence=0.9)

    def beat_period(self):
        return 0.5

    def beat_position(self, t):
        return t / 0.5

    def slot(self):
        return 0


class DropOnBeatOne(unittest.TestCase):
    """Step 1c, step 4: the show commits on the drop's own frame; the count still waits for the bar to confirm it."""
    DROP = {"kick": 4, "snare": 2, "hat": 8}

    def build_up(self, d, s):
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        t, _ = run(d, s, 8, {"kick": 7, "snare": 2, "hat": 8}, t)
        t, _ = run(d, s, 2, {"snare": 8}, t, section="build", low=0.1)
        return t

    def test_a_real_drop_hits_on_its_first_frame_and_counts_when_confirmed(self):
        d, s = Director(seed=4), Song()
        t = self.build_up(d, s)
        seen = {}

        def probe(b, i, now):
            if (b, i) == (0, 0):
                seen.update(lead=d.lead, why=d.why, since=d.drop_since(now), gain=d.drop_gain(now),
                            drops=d.track_drops, lift=d.lift(d.bar_no))
        t, _ = run(d, s, 3, self.DROP, t, section="peak", drop_at=0, probe=probe)
        self.assertEqual((seen["lead"], seen["since"], seen["gain"], seen["lift"]), ("kick", 0.0, 1.0, 1.0), seen)
        self.assertTrue(seen["why"].startswith("drop"), seen)
        self.assertEqual(seen["drops"], 0, "the count waits for the bar to confirm it")
        self.assertEqual(d.track_drops, 1, "and moves once it has")
        self.assertEqual(sum(why == "drop" for *_, why in d.lines), 1, d.lines)
        self.assertIsNone(d.commit)
        self.assertEqual(d.lead, "kick")

    def test_a_fake_drop_eases_back_into_the_groove_and_never_counts(self):
        d, s = Director(seed=7), Song()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        t, _ = run(d, s, 8, self.DROP, t)
        lifts, gains = [], []

        def probe(b, i, now):
            if b == 0 and i == 0:
                self.assertEqual(d.lead, "kick", "the show commits to the drop at once")
            if b == 1:                                     # the drop's bar has closed without kick and sub held
                lifts.append(d.lift(d.bar_no))
                gains.append(d.drop_gain(now))
        run(d, s, 3, self.DROP, t, drop_at=0, probe=probe)    # the reader calls a drop mid-groove: no contrast
        self.assertGreater(lifts[0], 0.5, "no snap: the lift starts where it was")
        self.assertTrue(all(a >= b for a, b in zip(lifts, lifts[1:])), lifts)
        self.assertEqual(lifts[int(0.5 * FPS)], 0.0, "and is gone within a beat")
        self.assertEqual(gains[int(0.5 * FPS)], 0.0, "the white hit fades out with it")
        self.assertNotEqual(d.lead, "kick", "back to a groove look")
        self.assertIsNone(d.commit)
        self.assertEqual(d.track_drops, 0)
        self.assertFalse(any(why == "drop" for *_, why in d.lines), d.lines)

    def test_a_late_start_on_a_drop_still_hits(self):
        d, s = Director(seed=4), Song()
        seen = {}

        def probe(b, i, now):
            if (b, i) == (0, 1):
                seen.update(lead=d.lead, since=d.drop_since(now))
        run(d, s, 2, self.DROP, 0.0, section="peak", drop_at=0, drop_i=1, probe=probe)
        self.assertEqual(seen["lead"], "kick", seen)
        self.assertEqual(seen["since"], 0.0, "nothing to judge the grid by: the drop sets it")

    def test_a_kick_back_off_the_grid_is_a_soft_bump_only(self):
        d, s = Director(seed=7), GridSong()
        t, _ = run(d, s, 3, {"hat": 8}, 0.0)
        t, _ = run(d, s, 8, self.DROP, t)
        seen = {}

        def probe(b, i, now):
            if (b, i) == (0, FPS - 1):
                seen["was"] = d.lead
            if (b, i) == (0, FPS):                         # two beats into the bar
                seen.update(lead=d.lead, since=d.drop_since(now), bump=d.bump_since(now), commit=d.commit)
        run(d, s, 1, self.DROP, t, drop_at=0, drop_i=FPS, probe=probe)
        self.assertEqual(seen, {"was": seen["was"], "lead": seen["was"], "since": None, "bump": 0.0, "commit": None})
        self.assertEqual(d.track_drops, 0)


class Shapes(unittest.TestCase):
    """The new bar shapes read by brightness and movement, never colour."""
    N = 120

    def ctx(self, **kw):
        c = {"kit": 1.0, "beat": 0.5, "beat_pos": 0.0, "accent": 0.99, "wobble": 0.0, "wobble_on": 0.0,
             "wobble_hz": 0.0, "build": None, "drop_since": None}
        c.update(kw)
        return c

    def test_pad_breathes_and_drifts_with_no_hits(self):
        k = Kit(self.N)
        under = np.full(self.N, 0.5)
        tops, peaks = [], []
        for i in range(160):                               # 8 s = two breaths at 120 bpm
            _, lit = k.play(i * 0.05, np.zeros(self.N), under, self.ctx(pad=1.0))
            tops.append(lit.max())
            peaks.append(int(np.argmax(lit)))
        self.assertLess(min(tops), 0.32, "the pattern under the pad sinks back")
        self.assertGreater(max(tops) - min(tops), 0.15, "it breathes")
        self.assertGreater(max(peaks) - min(peaks), 10, "and drifts along the bar")

    def test_fill_runs_end_to_end(self):
        k = Kit(self.N)
        heads = []
        for p in (0.1, 0.5, 0.9):
            _, lit = k.play(p, np.zeros(self.N), np.zeros(self.N), self.ctx(fill=p, fill_way=1))
            heads.append(int(np.argmax(lit)))
        self.assertTrue(heads[0] < heads[1] < heads[2], heads)

    def test_breath_sinks_to_an_ember_not_black(self):
        k = Kit(self.N)
        k.heard("snare", 0.95, 1.0, 0.95, 0)
        _, lit = k.play(1.0, np.zeros(self.N), np.full(self.N, 0.8), self.ctx(breath=1.0, fill=0.5, fill_way=1))
        self.assertLess(lit.max(), 0.1, "hits and fills sink with the breath too")
        self.assertGreater(lit.max(), 0.0)

    def test_fill_sparks_hold_still_through_a_fill(self):
        k = Kit(self.N)
        k.play(0.0, np.zeros(self.N), np.zeros(self.N), self.ctx(fill=0.1, fill_way=1))
        g = k.grain.copy()
        k.play(0.05, np.zeros(self.N), np.zeros(self.N), self.ctx(fill=0.2, fill_way=1))
        self.assertTrue((k.grain == g).all(), "the same sparks the whole fill")
        k.play(2.0, np.zeros(self.N), np.zeros(self.N), self.ctx(fill=0.05, fill_way=1))
        self.assertFalse((k.grain == g).all(), "a new fill picks new ones")

    def test_carve_glides_with_the_lead(self):
        k = Kit(self.N)
        under = np.full(self.N, 0.8)
        lows = []
        for cl in (0.0, 0.5, 1.0):
            k.wave, k.last = 0.0, 0.0
            _, lit = k.play(1.0, np.zeros(self.N), under, self.ctx(wobble_on=1.0, carve_lead=cl))
            lows.append(lit.min())
        self.assertTrue(lows[0] > lows[1] > lows[2], lows)

    def test_a_hit_the_director_mutes_is_not_shown(self):
        k = Kit(self.N)
        k.heard("kick", 0.9, 1.0, 1.0, 0, gain=0.0)
        _, lit = k.play(1.05, np.zeros(self.N), np.zeros(self.N), self.ctx())
        self.assertEqual(lit.max(), 0.0)
        k.heard("kick", 1.1, 1.0, 1.1, 0, gain=1.0)
        _, lit = k.play(1.15, np.zeros(self.N), np.zeros(self.N), self.ctx())
        self.assertGreater(lit.max(), 0.5)


if __name__ == "__main__":
    unittest.main()
