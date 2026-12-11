"""Reactive polish (big step back R2-R5, 10 Nov 2026), on the real desk's engine. No lights contacted, nothing heard.

  R2 breakdowns: on a dark vibe the director picks a treatment per breakdown ("black, then one light", "one light",
     "glow") from how deep it goes, never the same twice running; one light (the bar) stays on instead of a whole
     breakdown of black. The held breath before a drop only comes when the drop is known or the riser has topped out.
  R3 spread: the gap between lights in a sweep closes through a build and opens on a hard peak, in beats.
  R4 builds: the lift climbs to BUILD_TOP on the expected last bar of the build, never steps down, and a build that
     runs on is given the next phrase.
  R5 colour clock: the lead colour moves on bar lines every 1-8 bars by vibe, gliding over beats.

Run: .venv/Scripts/python.exe -m unittest tests.test_reactive_polish
"""
import tempfile
import unittest

from lightdesk.musicnow import MusicNow
from lightdesk import engine as eng_mod
from lightdesk.audio import Features
from tests.helpers import at_bar, real_desk


def feat(phrase=0.5, period=0.5):
    return Features(active=True, silent=False, phrase=phrase, energy=phrase, beat_confidence=0.9, beat_period=period,
                    beat_anchor=0.0)


class Engine(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.desk = real_desk(self.addCleanup, folder.name)
        self.desk.set_mode("music")
        self.e = self.desk.run.engine
        self.e.f = self.e.song.f = feat()


class ColourClock(unittest.TestCase):
    def test_bars_by_vibe(self):
        order = ("ambient", "chill", "groove", "party", "hype")      # calmest to liveliest
        bars = [eng_mod.colour_bars(eng_mod.VIBES[v]["colour"]) for v in order]
        # Half a phrase at the least since 17 Nov 2026 (the listening check: colours moved 2-8 times a minute).
        self.assertGreaterEqual(min(bars), 4, dict(zip(order, bars)))
        self.assertEqual(bars, sorted(bars, reverse=True))           # a livelier vibe never changes colour slower
        self.assertGreater(bars[0], bars[-1])                        # ... and the calmest really is slower

    def test_glide_in_beats(self):
        beat = 0.5
        glides = [eng_mod.colour_glide(c / 10, beat) for c in range(11)]
        self.assertEqual(glides, sorted(glides, reverse=True))      # more colour, a quicker glide
        self.assertGreater(glides[0], glides[-1])
        for c in (0.0, 0.5, 1.0):                                   # counted in beats: twice the beat, twice the time
            self.assertAlmostEqual(eng_mod.colour_glide(c, 2 * beat), 2 * eng_mod.colour_glide(c, beat))


class BuildPace(Engine):
    def climb(self, bars, energies=None):
        song, lifts = self.e.song, []
        song.section = "build"
        for n in range(1, bars + 1):
            song.build_bars = n
            song.bars = [{"energy": x} for x in (energies or [0.3, 0.35, 0.4, 0.45])]
            self.e.director.cues.build_pace(song)
            lifts.append(self.e.director.cues.build_to)
        return lifts

    def test_known_build_tops_out_on_its_last_bar(self):
        for length in (8, 16, 32):
            self.e.song.build_known = length
            self.e.director.cues.build_at = None
            lifts = self.climb(length)
            self.assertAlmostEqual(lifts[-1], 1.0, msg=length)
            self.assertLess(lifts[length // 2 - 1], 0.6, msg=length)          # not full half way
            self.assertEqual(lifts, sorted(lifts))

    def test_a_long_build_is_given_the_next_phrase(self):
        self.e.song.build_known = None
        lifts = self.climb(20)
        self.assertGreaterEqual(self.e.director.cues.build_end, 20)
        self.assertEqual(lifts, sorted(lifts))
        self.assertLessEqual(max(lifts), 1.0)

    def test_steep_riser_guesses_eight_shallow_sixteen(self):
        self.e.song.build_known = None
        self.climb(2, [0.3, 0.4, 0.5, 0.6])
        self.assertEqual(self.e.director.cues.build_end, 8)
        self.e.director.cues.build_at = None
        self.climb(2, [0.30, 0.31, 0.32, 0.33])
        self.assertEqual(self.e.director.cues.build_end, 16)


class Spread(Engine):
    def test_build_closes_peak_opens(self):
        song, e = self.e.song, self.e
        song.section = "groove"
        groove = e._spread_aim()
        song.section, e.director.cues.build_now = "build", 1.0
        self.assertAlmostEqual(e._spread_aim(), 0.0)
        song.section = "peak"
        e.f = feat(0.95)
        hard = e._spread_aim()
        e.f = feat(0.5)
        soft = e._spread_aim()
        self.assertGreater(hard, soft)
        self.assertGreater(hard, groove)


class Breakdowns(Engine):
    def test_director_picks_by_depth_and_varies(self):
        e, cues = self.e, self.e.director.cues
        e.f = feat(0.1)
        self.assertEqual(cues.breakdown_pick(e.f), "accents")                   # black with gentle accents, most often
        self.assertEqual(cues.breakdown_pick(e.f), "black")                     # the next deep one: the whole thing black
        self.assertEqual(cues.breakdown_pick(e.f), "accents")
        e.f = feat(0.35)
        self.assertEqual(cues.breakdown_pick(e.f), "one light")
        e.f = feat(0.6)
        self.assertEqual(cues.breakdown_pick(e.f), "glow")
        cues.breakdown_force = "black"
        self.assertEqual(cues.breakdown_pick(e.f), "black")

    def test_accents_start_on_the_two_beat_grid_and_fade_to_black(self):
        e, song, cues = self.e, self.e.song, self.e.director.cues
        cues.breakdown, cues.black, cues.bd_phrase = "accents", 0.0, 0.2
        grid = []
        t = 100.0
        while t < 116.0:                                                    # 8 bars at 120 BPM
            k = 0.9 if abs(t % 0.5) < 0.02 else 0.0                       # a kick on every beat, heard fresh
            e.music_now = MusicNow(kick=k, new_hit=k)
            before = dict(cues.sparks)
            cues.accents(t, e.f, song, e.music_now, e.cue_geometry())
            new = [s[0] for lid, s in cues.sparks.items() if before.get(lid) != s]
            if new:
                grid.append(min(new))                                       # where this accent starts
            t += 0.02
        self.assertGreater(len(grid), 2)
        for x in grid:                                                      # exactly on an even beat of the grid
            pos = song.beat_position(x) - e.f.downbeat_slot
            self.assertAlmostEqual(pos, round(pos), places=6)
            self.assertEqual(round(pos) % 2, 0)
        for s in cues.sparks.values():                                      # a chase fits inside its two beats
            self.assertLess(s[0] - max(grid), 2 * song.beat_period())
        lid = next(iter(cues.sparks))
        self.assertLess(cues.spark(lid, t + 5.0), 0.01)                     # each one back to black

    def test_accents_that_start_mid_bar_wait_for_the_next_bar_line(self):
        """Review of db92adc: the first grid point after accents start mid-bar isn't a bar line, so no chase fires
        off the 4-bar line; the next bar line still gets its chase."""
        e, cues = self.e, self.e.director.cues
        geo = e.cue_geometry()
        cues.bd_phrase = 1.0                                                   # (no flash: only the chase is tested)
        line = MusicNow(bar=4, phrase_pos=4, half_line=True)               # a 4-bar line, already under way
        e.music_now = line
        cues.breakdown, cues.black = "black", 1.0
        cues.accents(100.9, e.f, e.song, e.music_now, geo)                                                   # the bar heard before accents start
        cues.breakdown, cues.black = "accents", 0.0
        cues.accents(101.0, e.f, e.song, e.music_now, geo)                                                   # beat 2: the first grid point, mid-bar
        self.assertEqual(cues.sparks, {})
        e.music_now = MusicNow(bar=5, phrase_pos=5, half_line=True)
        cues.accents(103.0, e.f, e.song, e.music_now, geo)                  # the next bar line: its chase
        self.assertTrue(cues.sparks)

    def test_an_accent_never_overwrites_a_spark_before_it_plays(self):
        e, cues = self.e, self.e.director.cues
        cues.breakdown, cues.black, cues.bd_phrase = "accents", 0.0, 0.2
        lights = [lid for lid in e.positions if lid not in e.echo]
        cues.sparks = {lid: (200.0, 0.6, 0.25) for lid in lights}           # all waiting on a chase, still to come
        e.music_now = MusicNow(kick=0.9, new_hit=0.9)
        before = dict(cues.sparks)
        cues.accents(101.0, e.f, e.song, e.music_now, e.cue_geometry())    # beat 2: a flicker's grid point
        self.assertEqual(cues.sparks, before)

    def test_accent_is_capped_at_its_share_of_the_room(self):
        e, cues = self.e, self.e.director.cues
        cues.keeper = None
        lid = next(lid for lid in e.positions if lid not in e.echo)
        cues.breakdown, cues.black, cues.keep = "accents", 0.0, 0.0
        cues.sparks = {lid: (100.0, 0.6, 0.25)}
        e._look = lambda section, d: 0.9                                    # a bright look under the black
        e._rhythm = lambda *a: 1.0
        e.loud = 1.0
        peak = cap = 0.0
        seen = e.perception()
        gains, real = [1.0], seen.even
        seen.even = lambda *a, **k: gains.append(real(*a, **k)) or gains[-1]   # (the evening out's lift)
        for k in range(4, 20):
            e.slew.clear()                                                  # (the level itself, not its slew limit)
            peak = max(peak, e.output(lid, 100.0 + k * 0.01)[1])
            cap = max(cap, e.level * eng_mod.ACCENT_LEVEL * e._headroom() * 0.6 * gains[-1])
        self.assertGreater(peak, 0.0)                                       # it shows
        self.assertLessEqual(peak, cap + 1e-6)                              # but gently: never the room's full look

    def test_keeper_stays_up_while_the_room_goes_black(self):
        e, cues = self.e, self.e.director.cues
        cues.keeper = cues.keeper_pick(e.cue_geometry())
        self.assertIsNotNone(cues.keeper)
        if e.fine:
            self.assertIn(cues.keeper, e.fine)                              # the bar takes over alone
        cues.black, cues.keep = 0.0, 1.0
        others = [lid for lid in e.positions if lid != cues.keeper]
        self.assertEqual(e.black_for(cues.keeper), 1.0)
        self.assertTrue(all(e.black_for(lid) == 0.0 for lid in others))


class ColourOnTheBarLine(Engine):
    def test_a_chord_change_mid_bar_waits_for_the_bar_line(self):
        """The chords no longer pick colours, but they keep the colour clock palette flow walks on: a clear chord
        change a third into a bar moves it on the first frame of the next bar, never in between."""
        e, song = self.e, self.e.song
        e.configure(vibe="hype")
        bar_len = 4 * song.beat_period()
        moves = []
        t = 100.0 + 0.3 * bar_len
        e.colour_bar, e.chord_since, e.harmony_bar = None, None, int(t // bar_len)   # (mid-bar, already counting)
        e.f = song.f = eng_mod.Features(**{**e.f.__dict__, "chroma": (1.0,) + (0.0,) * 11, "change": 0.9})
        while t < 100.0 + 3 * bar_len:
            at_bar(e, int(t // bar_len), t)
            before = e.colour_bar
            e._chords(t, e.f)
            if e.colour_bar != before:
                moves.append(t)
            e.f = song.f = eng_mod.Features(**{**e.f.__dict__, "change": 0.0})
            t += 0.02
        self.assertEqual(len(moves), 1)
        k = moves[0] / bar_len
        self.assertLess(k - int(k), 0.021 / bar_len)                        # on the first frame of a new bar
        self.assertTrue(e.chord_moved)


class BuildLevel(Engine):
    def setUp(self):
        super().setUp()
        self.e._look = lambda section, d: 0.4                               # the same look under every vibe
        self.e._rhythm = lambda *a: 1.0                                     # (no beat pulses in the readings)
        self.lid = next(lid for lid in self.e.positions if lid not in self.e.echo)

    def level_at(self, t, lift):
        e = self.e
        e.song.section = e.song.prev_section = "build"
        e.director.cues.build_now = lift
        return self.out(t)

    def out(self, t):
        self.e.slew.clear()                                                 # the level itself, before its slew limit
        return self.e.output(self.lid, t)[1]

    def test_a_calm_build_climbs_less_than_hype(self):
        rise = {}
        for vibe in ("chill", "hype"):
            self.e.configure(vibe=vibe)
            flat = self.level_at(100.0, 0.0)
            top = self.level_at(100.0, 1.0)
            self.assertGreater(flat, 0.0)
            rise[vibe] = top / flat
        self.assertGreater(rise["chill"], 1.0)                              # a calm build still rises a little
        self.assertLess(rise["chill"], rise["hype"])

    def test_a_known_build_climbs_in_the_output_to_its_last_bar(self):
        e, song = self.e, self.e.song
        e.configure(vibe="hype")
        song.section, song.prev_section, song.build_known = "build", "build", 8
        song.bars = [{"energy": x} for x in (0.3, 0.35, 0.4, 0.45)]
        bar_len = 4 * song.beat_period()
        levels = []
        for n in range(1, 9):
            song.build_bars = n
            t = 100.0 + n * bar_len
            e.director.cues.build_step(t, song)
            levels.append(self.out(t))
        self.assertEqual(levels, sorted(levels))                            # climbs, never back down
        self.assertGreater(levels[-1], levels[-2])                          # still climbing on the last bar
        self.assertLess(levels[3] - levels[0], 0.6 * (levels[-1] - levels[0]))   # not full half way

    def test_a_build_that_falls_back_to_the_groove_glides_down(self):
        e, song = self.e, self.e.song
        e.configure(vibe="hype")
        bar_len = 4 * song.beat_period()
        e.director.cues.build_now, e.director.cues.build_fall = 0.9, None
        t = 100.0
        song.section = song.prev_section = "groove"                         # the build's over, no drop
        levels = []
        while t < 100.0 + 2 * bar_len:
            e.director.cues.build_step(t, song)
            levels.append(self.out(t))
            t += 0.02
        steps = [abs(b - a) for a, b in zip(levels, levels[1:])]
        self.assertGreater(levels[0], levels[-1] * 1.2)                     # it was lifted ...
        self.assertLess(max(steps), 0.05 * levels[0])                       # ... and comes down without a step
        self.assertEqual(e.director.cues.build_now, 0.0)                                  # within the bar


class QuietBreakdown(Engine):
    def test_a_very_quiet_breakdown_still_gets_its_treatment(self):
        e, song = self.e, self.e.song
        e.configure(vibe="hype")
        song.section, song.bar_no = "breakdown", 10
        f = feat(0.03)                                                      # under the gap level the whole way
        e.f = song.f = f
        d = e.dials()
        self.assertGreaterEqual(d["darkness"], 0.55)
        cues = e.director.cues
        cues.gap_for = 2.0                                                  # it was already this quiet coming in
        for _ in range(100):
            cues.blackout(100.0, 0.02, f, d, song, e.music_now, e.cue_geometry())
        self.assertEqual(cues.breakdown, "accents")                         # black with accents, not the gap's black
        self.assertEqual(cues.breakdowns, ["accents"])                         # picked once, kept


class HypesDeepDipsLeaveAlone(unittest.TestCase):
    """Hype's deep dips (engine._dipped, DEEP_FILL) take a fill or shadow under the key further under, but only its
    job's own level: the breakdown's keeper (the only light: it must not dip), a spark, and the hallway (the room's
    level, not its moves) show in Hype as they would with no deep dips at all (main before PR 18). PR 18 review, 3 Dec:
    the keeper on a fill lost about 57%, the hallway on a fill job about two thirds."""

    def run_hype(self, dips: bool) -> tuple[dict, dict, str, str, list]:
        from unittest import mock
        with mock.patch.object(eng_mod, "deep_dips", eng_mod.deep_dips if dips else (lambda darkness: 0.0)):
            folder = tempfile.TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            desk = real_desk(self.addCleanup, folder.name)
            desk.set_mode("music")
            e = desk.run.engine
            e.f = e.song.f = feat()
            e.configure(vibe="hype", colours=[(200, 0, 60), (180, 0, 60), (255, 120, 40)])   # (fills under the key)
            e._rhythm = lambda *a: 1.0
            e.song.sections_in_song = 8                         # (the song has opened up: every job allowed)
            e._recolour(100.0, 0.0, first=True)
            under = [lid for lid in e.positions if lid not in e.echo and e._slot(lid) in ("fill", "shadow")]
            keeper, sparked = under[:2]
            for lid in e.echo:
                e.director.slots[lid] = "fill"                  # the hallway on a fill job
            cues = e.director.cues
            cues.keeper, cues.black, cues.keep, cues.breakdown = keeper, 0.0, 1.0, "accents"
            cues.sparks = {sparked: (100.1, 0.6, 0.25)}
            levels = {}
            for k in range(120):
                now = 100.0 + k * 0.02
                for lid in e.positions:
                    levels.setdefault(lid, []).append(e.output(lid, now)[1])
            return levels, dict(e._job_dip), keeper, sparked, list(e.echo)

    def test_the_keeper_spark_and_hallway_dont_dip(self):
        flat, _, keeper, sparked, echo = self.run_hype(dips=False)
        deep, dip, *_ = self.run_hype(dips=True)
        self.assertTrue(echo)
        self.assertGreater(dip[keeper], 0.0)                         # (on a job that dips: the dips are on)
        self.assertGreater(dip[sparked], 0.0)
        for lid in (keeper, *echo):
            for a, b in zip(flat[lid], deep[lid]):
                self.assertAlmostEqual(a, b, places=6, msg=lid)
        # 5%: Claude's choice (3 Dec), not Peter's. Basis: measured equal (spark peak 12.854 both runs), and the bug
        # this guards lost 53% (6.03 against 12.85); 5% leaves the spark's envelope room to be tuned without tripping.
        self.assertAlmostEqual(max(deep[sparked]), max(flat[sparked]), delta=0.05 * max(flat[sparked]))


if __name__ == "__main__":
    unittest.main()
