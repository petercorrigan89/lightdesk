"""The attack and fade dials: 0.5 leaves every vibe exactly as it was; turning them moves rise and die-away times."""
import json
import unittest

from lightdesk import engine as engine_mod
from lightdesk.audio import Features
from lightdesk.engine import Engine, attack_times, fade_times, rise_time
from lightdesk.vibes import BUILT_IN, DIALS, VibeBook, clean


def make_engine(book=None):
    return Engine({"a": 0}, {"a": (0.5, 0.5)}, {"a": "floor"}, None, lambda: 20.0, 0.0, vibes=book)


def dials(pulse=0.55, **kw):
    return {"contrast": 0.65, "pulse": pulse, "motion": 0.35, "colour": 0.6, "darkness": 0.4, **kw}


class Multipliers(unittest.TestCase):
    def test_middle_is_unchanged(self):
        self.assertEqual(attack_times({"attack": 0.5}), 1.0)
        self.assertEqual(fade_times({"fade": 0.5}), 1.0)
        self.assertEqual(attack_times({}), 1.0)                       # a vibe from before the dials
        self.assertEqual(fade_times({}), 1.0)
        for t in (0.06, 0.07, 0.08, 0.2, 0.3, 0.5, 1.5):
            self.assertEqual(rise_time(t, {"attack": 0.5}), t)

    def test_turning_up_means_slower(self):
        steps = [k / 10 for k in range(11)]
        for times, dial in ((attack_times, "attack"), (fade_times, "fade")):
            got = [times({dial: v}) for v in steps]
            self.assertEqual(got, sorted(got), dial)                  # every step up is slower, all the way
            self.assertEqual(len(set(got)), len(got), dial)
            self.assertLess(got[0], 1.0)                              # 0 quicker than always, 1 slower
            self.assertGreater(got[-1], 1.0)

    def test_a_rise_scales_but_never_under_the_floor(self):
        quick = {"attack": 0.0}
        self.assertAlmostEqual(rise_time(0.3, quick), 0.3 * attack_times(quick))
        self.assertLess(0.06 * attack_times(quick), engine_mod.MIN_RISE)          # (scaled, it would be under it)
        self.assertEqual(rise_time(0.06, quick), engine_mod.MIN_RISE)            # never quicker than the floor
        self.assertEqual(rise_time(0.02, quick), 0.02)                           # ... unless it always was


class Envelopes(unittest.TestCase):
    def setUp(self):
        self.eng = make_engine()
        self.eng.f = Features(beat_anchor=0.0, beat_period=0.5, beat_confidence=1.0, downbeat_slot=0)

    def env(self, part, since, d):
        # kick_bass fires on every beat (period 0.5); snare on slots 1 and 3 (beat 1 starts at 0.5)
        start = 0.0 if part == "kick_bass" else 0.5
        return self.eng._predicted(part, start + since, 0.0, d)

    def test_half_is_today(self):
        for pulse in (0.3, 0.55, 0.85):
            for part in ("kick_bass", "snare_hats"):
                for since in (0.0, 0.02, 0.05, 0.08, 0.15, 0.3, 0.45):
                    self.assertEqual(self.env(part, since, dials(pulse, attack=0.5, fade=0.5)),
                                     self.env(part, since, dials(pulse)))   # 0.5 is a vibe from before the dials

    def test_attack_moves_the_rise(self):
        at = 0.04                                                     # half way up today's rise
        mid = self.env("kick_bass", at, dials())
        self.assertGreater(self.env("kick_bass", at, dials(attack=0.0)), mid)
        self.assertLess(self.env("kick_bass", at, dials(attack=1.0)), mid)

    def test_fade_moves_the_die_away(self):
        at = 0.35
        for part in ("kick_bass", "snare_hats"):
            mid = self.env(part, at, dials())
            self.assertLess(self.env(part, at, dials(fade=0.0)), mid)
            self.assertGreater(self.env(part, at, dials(fade=1.0)), mid)

    def test_parts_follow_the_dials(self):
        hit = Features(active=True, silent=False, bass=1.0, mids=0.0, highs=0.0, energy=0.5)
        quiet = Features(active=True, silent=False, energy=0.0)

        def run(d):
            e = make_engine()
            e._listen(0.02, hit, d)
            up = e.parts["kick_bass"]
            for _ in range(10):
                e._listen(0.02, quiet, d)
            return up, e.parts["kick_bass"]

        up_mid, down_mid = run(dials())
        up_fast, _ = run(dials(attack=0.0))
        up_slow, _ = run(dials(attack=1.0))
        _, down_short = run(dials(fade=0.0))
        _, down_long = run(dials(fade=1.0))
        self.assertGreater(up_fast, up_mid)
        self.assertLess(up_slow, up_mid)
        self.assertLess(down_short, down_mid)
        self.assertGreater(down_long, down_mid)
        self.assertEqual(run(dials(attack=0.5, fade=0.5)), run(dials()))     # 0.5 is a vibe from before


class HomeStaysCalm(unittest.TestCase):
    def test_theatre_and_living_never_snappier(self):
        book = VibeBook()
        for vid in BUILT_IN:
            book.save(vid, {"dials": {"attack": 0.0, "fade": 0.0}})
        e = make_engine(book)
        e.mode = "theatre"
        e.theatre_music = 1.0
        d = e.dials()
        self.assertGreaterEqual(d["attack"], 0.5)
        self.assertGreaterEqual(d["fade"], 0.5)
        e.mode = "music"
        e.vibe = "groove"
        self.assertEqual(e.dials()["attack"], 0.0)                  # Music plays it as shaped


class Saving(unittest.TestCase):
    def test_new_dials_carried(self):
        self.assertIn("attack", DIALS)
        self.assertIn("fade", DIALS)
        for b in BUILT_IN.values():                       # (rescaled 16 Nov: the lively vibes snappier)
            self.assertTrue(0.3 <= b["dials"]["attack"] <= 0.5 and 0.3 <= b["dials"]["fade"] <= 0.6)
        self.assertLess(BUILT_IN["hype"]["dials"]["attack"], BUILT_IN["chill"]["dials"]["attack"])
        s = clean({"dials": {"attack": 0.2, "fade": 1.4}}, BUILT_IN["party"])
        self.assertEqual((s["dials"]["attack"], s["dials"]["fade"]), (0.2, 1.0))

    def test_old_saves_load_at_half(self):
        old_dials = {"contrast": 0.3, "pulse": 0.2, "motion": 0.1, "colour": 0.5, "darkness": 0.2}
        saved = {"edits": {"hype": {"dials": dict(old_dials), "bar": ["meter"], "room": [], "colours": 2}},
                 "mine": {"my-late": {"name": "Late", "from": "chill", "dials": dict(old_dials), "bar": ["field"],
                                      "room": [], "colours": 2}}}
        book = VibeBook()
        book.load(json.loads(json.dumps(saved)))
        for vid in ("hype", "my-late"):
            d = book.dials(vid)
            self.assertEqual((d["attack"], d["fade"]), (0.5, 0.5))
            self.assertEqual(d["pulse"], 0.2)
        listed = {v["id"]: v for v in book.describe()}
        self.assertEqual(listed["my-late"]["dials"]["fade"], 0.5)


if __name__ == "__main__":
    unittest.main()
