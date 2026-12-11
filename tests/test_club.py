"""The director's club moves (club.py): every whole-bar flash is booked in the room's one flash limit (FlashLimit.retrigger),
a flash it refuses is drawn as sparks, the build ramp stops dead at the producer's gap, and phrase moves wait for the
director's phrase count."""
import math
import unittest
from types import MethodType, SimpleNamespace

from lightdesk.club import Club
from lightdesk.director import Director
from lightdesk.safety import MIN_GAP, FlashLimit

HYPE, NOON = 1.0, 13.0


def director(**kw):
    counter = SimpleNamespace(pos=kw.pop("pos_of", lambda bar: 0))       # the director's phrase count
    d = SimpleNamespace(beat=0.5, bar_no=10, bar_t=104.0, counter=counter, lift=lambda bar: 0.0, armed=None,
                        commit_t=None, cues=SimpleNamespace(flash=FlashLimit(), build_end=16))
    for k, v in kw.items():
        setattr(d, k, v)
    d.drop_since = MethodType(Director.drop_since, d)                    # the director's own answer
    return d


def song(section="peak", build_bars=0):
    return SimpleNamespace(song_no=1, section=section, build_bars=build_bars)


class FlashBudget(unittest.TestCase):
    def test_a_strobe_faster_than_the_budget_turns_its_refused_flashes_into_sparks(self):
        club, dr = Club(), director(beat=0.25)        # 240 bpm: eighths every 0.125 s, far quicker than 3 a second
        club.reset(1)
        club._strobe(0.0, 4 * dr.beat, deep=False)
        on_at, refused, sparks_when_refused, was = [], 0, 0, None
        t = 0.0
        while t < 1.0:
            moves, sparks = club.frame(t, t / dr.beat, dr.beat, dr)
            strobe = next(m for m in moves if m["kind"] == "strobe")
            if strobe["on"] and (was is None or strobe["pulse"] < was):     # a new flash
                on_at.append(t)
            was = strobe["pulse"]
            if not strobe["on"]:
                refused += 1
                sparks_when_refused += bool(sparks)
            t += 0.01
        self.assertGreater(refused, 0)
        self.assertGreater(sparks_when_refused, 0)                       # drawn as sparks, not as a flash
        gaps = [b - a for a, b in zip(on_at, on_at[1:])]
        self.assertTrue(all(g >= MIN_GAP - 0.011 for g in gaps), gaps)   # never quicker than the budget allows

    def test_a_drop_books_its_white_hit_once(self):
        club, dr = Club(), director(commit_t=100.0)
        club.reset(1)
        for k in range(30):                            # the dice: some seed gives the hit, every booked one is paid
            club.reset(k)
            dr.cues.flash = FlashLimit()
            club.update(100.0, dr, SimpleNamespace(song_no=k, section="peak", build_bars=16), HYPE, NOON, 0.0)
            kinds = [e["kind"] for e in club.fx]
            if "hit" in kinds:
                self.assertEqual(club.flash_t, 100.0)
                self.assertLess(club.white, 6.0)
                return
            self.assertIn("sparkle", kinds)            # held back: sparks instead
        self.fail("no seed gave a white hit at Hype at noon")


class OnlyALiveDrop(unittest.TestCase):
    def test_a_drop_missed_while_the_club_sat_out_never_fires_later(self):
        """The club sat the drop out (Ambient, say): minutes later, the vibe back up and no new drop in the music, it
        fires nothing, no white hit or blinder out of nowhere."""
        for k in range(10):
            club, dr = Club(), director(commit_t=100.0)
            s = SimpleNamespace(song_no=k, section="peak", build_bars=16)
            club.update(100.0, dr, s, 0.0, NOON, 0.0)       # Ambient: the club sits the drop out
            club.update(300.0, dr, s, HYPE, NOON, 0.0)      # Hype again, minutes on
            self.assertEqual(club.drops, 0)
            self.assertEqual([e for e in club.fx if e["kind"] in ("hit", "blinder", "sparkle")], [])

    def test_a_live_drop_fires_once(self):
        club, dr = Club(), director(commit_t=100.0)
        s = SimpleNamespace(song_no=1, section="peak", build_bars=16)
        for t in (100.0, 100.1, 100.5, 101.0):              # its first beats, frame after frame
            club.update(t, dr, s, HYPE, NOON, 0.0)
        self.assertEqual(club.drops, 1)
        dr.commit_t = 140.0                                 # the next drop
        club.update(140.2, dr, s, HYPE, NOON, 0.0)
        self.assertEqual(club.drops, 2)


class ADropSatOut(unittest.TestCase):
    """A drop the club sits out (Ambient, not Music, over a white look) is seen all the same: it never fires a few
    beats late, off the downbeat, when the club plays again, and its build is spent with it."""

    def test_the_vibe_back_within_the_drops_beats_fires_nothing(self):
        for k in range(10):
            club, dr = Club(), director(commit_t=100.0)
            s = SimpleNamespace(song_no=k, section="peak", build_bars=16)
            club.update(100.0, dr, s, 0.0, NOON, 0.0)       # Ambient on the downbeat
            club.update(100.5, dr, s, HYPE, NOON, 0.0)      # Hype a beat later, the drop still live
            self.assertEqual(club.drops, 0)

    def test_its_build_is_spent(self):
        club, dr = Club(), director()
        club.update(99.0, dr, SimpleNamespace(song_no=1, section="build", build_bars=12), 0.0, NOON, 0.0)
        self.assertEqual(club.build_long, 12)
        dr.commit_t = 100.0
        club.update(100.0, dr, SimpleNamespace(song_no=1, section="peak", build_bars=0), 0.0, NOON, 0.0)
        self.assertEqual(club.build_long, 0)

    def test_off_the_music_the_drop_is_seen(self):
        """Not Music, or over a white: the engine's club step doesn't play, but the drop still passes the club by."""
        from lightdesk.engine import Engine
        club, dr = Club(), director(commit_t=100.0, club=None)
        dr.club = club
        s = SimpleNamespace(song_no=1, section="peak", build_bars=16)
        for mode, over in (("theatre", False), ("music", True)):
            club.reset(1)
            club.song_no = 1
            eng = SimpleNamespace(director=dr, mode=mode, _over_look=lambda over=over: over)
            Engine._club(eng, 100.0, s, {"pulse": HYPE})
            club.update(100.5, dr, s, HYPE, NOON, 0.0)
            self.assertEqual(club.drops, 0, mode)


class StrobeCount(unittest.TestCase):
    def test_the_beat_count_going_back_never_loses_the_flash_now(self):
        """A long strobe's booked pulses are pruned; when the song's beat count goes back (a new count, a seek) the
        pulse playing now is still known: never a KeyError mid-frame."""
        club, dr = Club(), director(beat=0.5)
        club.reset(1)
        club._strobe(0.0, 1000.0, deep=False)
        step = next(e for e in club.fx if e["kind"] == "strobe")["step"]
        for i in range(100, 164):                          # 64 pulses booked, the most it keeps before pruning
            club.frame(0.0, i * step, dr.beat, dr)
        for beats in (0.0, 3.0, 2.0, 50.0):                # back, on, back, on
            moves, _ = club.frame(0.0, beats, dr.beat, dr)
            strobe = next(m for m in moves if m["kind"] == "strobe")
            self.assertTrue(math.isfinite(strobe["pulse"]))


class TheRampsBook(unittest.TestCase):
    def test_a_step_flickering_at_its_threshold_books_each_pulse_once(self):
        """The ramp's step is re-read every frame from its end, which tempo jitter moves: a step that flickers between
        eighths and quarters at a threshold is still the same pulses, each booked (and spent) once."""
        club, dr = Club(), director(beat=0.5)
        club.reset(1)
        club._start("ramp", 0.0, 12.0, end=10.0, top=4, ok={}, plan=4)
        booked = []
        club.book = lambda now, dr: booked.append(now) or True
        for now, beats in ((4.9, 10.95), (5.01, 11.02), (4.99, 11.04), (5.02, 11.06)):   # quarters, eighths, ...
            club.frame(now, beats, dr.beat, dr)
        self.assertEqual(len(booked), 2)                   # the pulses on beats 10 and 11

    def test_a_small_nudge_back_keeps_the_pulse_lit(self):
        """The beat tracker's phase lock nudges the count back a few hundredths of a beat on a late onset: the pulse
        playing now stays booked and lit, never re-booked (the budget would refuse it, under MIN_GAP) into sparks."""
        club, dr = Club(), director(beat=0.5)
        club.reset(1)
        club._strobe(0.0, 1000.0, deep=False)
        next(e for e in club.fx if e["kind"] == "strobe")["step"] = 0.5
        for now, beats in ((10.0, 2.00), (10.03, 2.06), (10.06, 2.05), (10.09, 2.08)):
            moves, _ = club.frame(now, beats, dr.beat, dr)
            self.assertTrue(next(m for m in moves if m["kind"] == "strobe")["on"], beats)

    def test_a_real_reversal_still_starts_the_book_over(self):
        """A new count or a seek takes the count back by more than a nudge: the pulses are booked afresh."""
        club, dr = Club(), director(beat=0.5)
        club.reset(1)
        club._strobe(0.0, 1000.0, deep=False)
        next(e for e in club.fx if e["kind"] == "strobe")["step"] = 0.5
        booked = []
        club.book = lambda now, dr: booked.append(now) or True
        for now, beats in ((10.0, 2.00), (10.03, 2.06), (10.06, 2.05)):
            club.frame(now, beats, dr.beat, dr)
        self.assertEqual(len(booked), 1)                   # the nudge kept the one pulse
        club.frame(10.1, 0.0, dr.beat, dr)                 # the count starts again
        club.frame(10.2, 2.02, dr.beat, dr)                # beat 2's pulse again, booked again
        self.assertEqual(len(booked), 3)


class TheRamp(unittest.TestCase):
    def test_the_ramp_stops_dead_at_the_breath(self):
        for k in range(30):
            club, dr = Club(), director(armed=110.0)
            b = song("build", 12)
            b.song_no = k
            club.update(105.0, dr, b, HYPE, NOON, 0.0)
            if club.ramp is None:
                continue                               # this track's dice gave no ramp
            self.assertIn("ramp", [e["kind"] for e in club.fx])
            club.update(106.0, dr, b, HYPE, NOON, 0.5)  # the producer's gap: the breath
            self.assertIsNone(club.ramp)
            self.assertNotIn("ramp", [e["kind"] for e in club.fx])
            return
        self.fail("no seed gave a build ramp at Hype")

    def test_a_long_build_ramps_only_in_its_last_bars(self):
        """The armed downbeat rolls to each next bar line once a build runs long; the ramp still waits for the last
        bars by the build's own count, so the build's runners play the bars before it."""
        for k in range(30):
            club, dr = Club(), director()
            b = song("build", 0)
            b.song_no = k
            for bar in range(1, 33):
                b.build_bars, dr.bar_no, dr.bar_t = bar, bar, 100.0 + 2 * bar
                dr.cues.build_end = 32
                dr.armed = dr.bar_t + 2.0                 # the drop always due on the next bar line
                club.update(dr.bar_t + 0.1, dr, b, HYPE, NOON, 0.0)
                if bar <= 32 - 8:
                    self.assertIsNone(club.ramp, bar)
            if club.ramp is not None:
                self.assertAlmostEqual(club.ramp["end"], dr.bar_t + 2.0)   # it ends on the build's last downbeat
                return
        self.fail("no seed gave a build ramp at Hype")

    def test_no_ramp_without_a_drop_armed(self):
        club, dr = Club(), director(armed=None)
        for k in range(10):
            club.reset(None)
            b = song("build", 12)
            club.update(105.0 + k, dr, b, HYPE, NOON, 0.0)
            self.assertIsNone(club.ramp)


class PhraseLines(unittest.TestCase):
    def test_phrase_moves_wait_for_the_directors_phrase_count(self):
        dr = director(pos_of=lambda bar: None)         # no phrase count yet
        club = Club()
        for bar in range(10, 60):
            dr.bar_no = bar
            club.update(100.0 + bar * 2, dr, song("peak"), HYPE, NOON, 0.0)
        self.assertEqual(club.fx, [])

    def test_a_phrase_line_in_a_peak_can_start_a_move(self):
        started = False
        for k in range(20):
            dr = director(pos_of=lambda bar: bar % 8)
            club = Club()
            p = song("peak")
            p.song_no = k
            for bar in range(8, 41):
                dr.bar_no = bar
                club.update(100.0 + bar * 2, dr, p, HYPE, NOON, 0.0)
                started = started or bool(club.fx)
        self.assertTrue(started)


if __name__ == "__main__":
    unittest.main()
