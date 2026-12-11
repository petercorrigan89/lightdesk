"""A beat you can see (17 Nov 2026): the downbeat finder, the beat layer, the movement modes and the quantiser.

The listening check found the bulbs pulsed by 1-5% on the beat, the desk's beat 1 was the real one about 1 time in
10, every light moved on its own and looks changed at random moments. These check the parts that answer it, on
their own and on the real desk's engine. No lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_beat_you_can_see
"""
import math
import random
import tempfile
import unittest

import numpy as np

from lightdesk.audio import Features
from lightdesk.beats import DownbeatFinder
from lightdesk.motion import MODES, Motion
from lightdesk.moves import Moves
from lightdesk.zones import Zones
from tests.helpers import pin_chance, real_desk

STEP = 1024 / 48000


def feed(finder, beats: int, period: float, anchor: float, jump_at: int, loud_kick_at: int | None = None):
    """Steady music with a new layer coming in every 8 bars on beat `jump_at` of the bar (0 = beat 1)."""
    t = anchor
    level = 1.0
    rng = random.Random(3)                                # (real kicks vary from beat to beat)
    end = anchor + beats * period
    while t < end:
        k = math.floor((t - anchor) / period + 1e-9)
        place = k % 4
        if (k - jump_at) % 32 == 0 and (t - anchor) / period - k < STEP / period:
            level *= 4.0                                  # a new layer: everything steps up from here
        if level > 50:
            level = 1.0
        kick = 1.3 if loud_kick_at is not None and place == loud_kick_at and (t - anchor) / period - k < 0.05 else 1.0
        finder.update(t, period, anchor, np.array([kick * rng.uniform(0.5, 1.5), level, level, level, level]))
        t += STEP
    return finder


class Downbeat(unittest.TestCase):
    def test_new_layers_find_beat_one(self):
        """The jumps land on beat 3 of the tracker's grid, under an even kick: that becomes beat 1."""
        f = feed(DownbeatFinder(), 400, 0.43, 0.2, jump_at=2)
        self.assertEqual(f.slot(0.2 + 400 * 0.43, 0.43, 0.2), 2)

    def test_kick_and_jumps_together(self):
        """The kick lands hardest on beat 2 and the jumps on beat 3: the two count alike, so beat 1 is one of
        those two, never a place neither points at."""
        f = feed(DownbeatFinder(), 400, 0.43, 0.2, jump_at=2, loud_kick_at=1)
        self.assertIn(f.slot(0.2 + 400 * 0.43, 0.43, 0.2), (1, 2))

    def test_hardest_kick_alone_finds_beat_one(self):
        """No changes at all, but the kick lands hardest on beat 4 of the grid: that becomes beat 1."""
        f2 = DownbeatFinder()
        t = 0.2
        rng = random.Random(5)
        while t < 0.2 + 400 * 0.43:
            k = math.floor((t - 0.2) / 0.43 + 1e-9)
            on = (t - 0.2) / 0.43 - k < 0.05
            kick = (1.5 if k % 4 == 3 else 1.0) * rng.uniform(0.8, 1.2) if on else 0.1
            f2.update(t, 0.43, 0.2, np.array([kick, 1.0, 1.0, 1.0, 1.0]))
            t += STEP
        self.assertEqual(f2.slot(t, 0.43, 0.2), 3)

    def test_a_new_anchor_keeps_beat_one(self):
        """The tracker re-finds its phase (a new anchor, whole beats away): beat 1 stays on the same beat in time."""
        f = feed(DownbeatFinder(), 400, 0.5, 0.0, jump_at=1)
        t = 400 * 0.5
        a = f.slot(t, 0.5, 0.0)
        b = f.slot(t, 0.5, 0.0 + 7 * 0.5)                # the same grid, numbered from 7 beats later
        self.assertEqual((a - 0) % 4, (b + 7) % 4)

    def test_a_tempo_switch_starts_the_evidence_again(self):
        """The tracker switches tempo (as after a stretch at a wrong tempo): what the places held was counted on the
        old grid, so beat 1 follows the new grid's evidence within 8 bars, not minutes later."""
        f = feed(DownbeatFinder(), 400, 0.43, 0.2, jump_at=2)
        start = 0.2 + 400 * 0.43
        feed(f, 32, 0.5, start, jump_at=3)
        self.assertEqual(f.slot(start + 32 * 0.5, 0.5, start), 3)

    def test_drift_keeps_the_evidence(self):
        """Small tempo drift (the tracker follows it in steps of 1.5% at most) is the same grid: nothing is
        forgotten."""
        f = feed(DownbeatFinder(), 200, 0.43, 0.2, jump_at=2)
        weight = f.weight.sum()
        start = 0.2 + 200 * 0.43
        feed(f, 16, 0.43 * 1.015, start, jump_at=2)        # (the same bar, 1.5% slower, for 4 bars)
        self.assertGreater(f.weight.sum(), weight)         # (forgetting would leave about 16 beats' worth)
        self.assertEqual(f.slot(start + 16 * 0.43 * 1.015, 0.43 * 1.015, start), 2)

    def test_new_song_starts_afresh(self):
        f = feed(DownbeatFinder(), 400, 0.5, 0.0, jump_at=3)
        self.assertEqual(f.slot(200.0, 0.5, 0.0), 3)
        f.new_song()
        self.assertEqual(f.place, 0)
        self.assertFalse(np.any(f.weight))


def room_motion():
    """Peter's room as the plan has it: the dome (a ring of three) and the hallway wash; the rest carry the beat."""
    m = Motion()
    ids = ["ceiling1", "ceiling2", "ceiling3", "sconceL", "sconceR", "bar", "island", "island2", "hall1", "hall2"]
    layout = {"ceiling1": (0.75, 0.35), "ceiling2": (0.74, 0.38), "ceiling3": (0.76, 0.37), "sconceL": (0.02, 0.0),
              "sconceR": (0.45, 0.0), "bar": (0.77, 0.03), "island": (0.25, 0.67), "island2": (0.25, 0.64),
              "hall1": (0.5, 0.5), "hall2": (0.5, 0.5)}
    mounts = {"sconceL": "wall", "sconceR": "wall", "bar": "floor", "island": "ceiling", "island2": "ceiling",
              "ceiling1": "ceiling", "ceiling2": "ceiling", "ceiling3": "ceiling"}
    ring, line = ["ceiling1", "ceiling3", "ceiling2"], ["island", "island2"]
    fixtures = {**{b: Zones.of_fixture(ring) for b in ring}, **{b: Zones.of_fixture(line, "line") for b in line}}
    path = [["sconceL"], ["sconceR"], ["bar"], ["ceiling1"], ["ceiling3"], ["ceiling2"], ["island"], ["island2"]]
    m.set_groups(ids, layout, mounts, fixtures, {"hall1": 0.6, "hall2": 0.6}, path, 0.78, {"bar"})
    return m


def hits(m: Motion, lid: str, mode: str) -> list[float]:
    """The light's hit on each beat of two bars (its envelope just after the beat)."""
    return [m._env(mode, lid, b + 0.08 / 0.5, 0.5, 1.0) for b in range(8)]


class Groups(unittest.TestCase):
    def test_who_carries(self):
        m = room_motion()
        self.assertEqual(set(m.carriers), {"sconceL", "sconceR", "bar", "island", "island2"})
        self.assertEqual(m.washers, {"ceiling1", "ceiling2", "ceiling3", "hall1", "hall2"})
        self.assertEqual(m.solo, "bar")

    def test_beat_one_hardest(self):
        m = room_motion()
        h = hits(m, "bar", "together")
        self.assertGreater(h[0], h[1])
        self.assertGreater(h[1], h[2])                    # the backbeat second, beat 3 last
        self.assertAlmostEqual(h[1], h[3])

    def test_mirror_pairs(self):
        m = room_motion()
        on = lambda lid: [x > 0 for x in hits(m, lid, "mirror")[:4]]
        self.assertEqual(on("sconceL"), [True, False, True, False])
        self.assertEqual(on("sconceL"), on("sconceR"))    # the pair identical
        self.assertEqual(on("island"), [False, True, False, True])
        self.assertEqual(on("bar"), [True] * 4)

    def test_chase_walks_one_stop_a_beat(self):
        m = room_motion()
        lit = [[lid for lid in m.carriers if hits(m, lid, "chase")[b] > 0] for b in range(4)]
        self.assertEqual(lit[0], ["sconceL"])
        self.assertEqual(lit[1], ["sconceR"])
        self.assertEqual(lit[2], ["bar"])
        self.assertEqual(sorted(lit[3]), ["island", "island2"])   # a fixture is one stop

    def test_call_and_response(self):
        m = room_motion()
        front = [x > 0 for x in hits(m, "sconceL", "call")]
        back = [x > 0 for x in hits(m, "island", "call")]
        self.assertEqual(front, [True] * 4 + [False] * 4)
        self.assertEqual(back, [False] * 4 + [True] * 4)


class Layer(unittest.TestCase):
    def level_over(self, m, lid, beats=64, period=0.5, pulse=1.0):
        out = []
        for i in range(int(beats * period / 0.02)):
            t = i * 0.02
            out.append(m.level(lid, t / period, period, pulse, 1.0, t))
        return np.array(out)

    def test_the_beat_shows_and_the_level_stays(self):
        m = room_motion()
        m.set_mode("together", "Peak", 0.0)
        m.prev_mode = "together"
        m.strength = 1.0
        x = self.level_over(m, "bar")[-800:]             # (once its average has settled)
        self.assertGreater(x.max() / x.min(), 1.5)        # a beat you can see
        self.assertAlmostEqual(x.mean(), 1.0, delta=0.12) # the room keeps its level: a lively vibe isn't darker

    def test_washers_wash_until_they_join(self):
        m = room_motion()
        m.set_mode("together", "Peak", 0.0)
        m.strength = 1.0
        self.assertTrue(np.allclose(self.level_over(m, "ceiling1", beats=8), 1.0))
        self.assertTrue(np.allclose(self.level_over(m, "hall1", beats=8), 1.0))
        m.join = 1.0
        self.assertGreater(np.ptp(self.level_over(m, "ceiling1", beats=8)), 0.2)

    def test_no_beat_when_unsure(self):
        m = room_motion()
        m.set_mode("together", "Peak", 0.0)
        for _ in range(200):
            m.step(0.02, "peak", 0.2, 1.0, 0.0, 2.0)      # the grid's confidence too low
        self.assertLess(m.strength, 0.01)
        self.assertEqual(m.level("bar", 0.05, 0.5, 1.0, 1.0, 0.0), 1.0)

    def test_breakdown_washes(self):
        m = room_motion()
        m.strength = 1.0
        for _ in range(400):
            m.step(0.02, "breakdown", 0.9, 1.0, 0.0, 2.0)
        self.assertLess(m.strength, 0.02)


class Choosing(unittest.TestCase):
    def pick(self, section, motion=0.8, pulse=0.9, drop=False, big=False, first_phrase=False, n=60):
        m, mv = room_motion(), Moves(None, lambda options, kind: options)    # (the director picks; motion plays)
        rng = random.Random(1)
        seen = []
        for _ in range(n):
            mode, why = mv.choose(section, 0.7, motion, pulse, drop, big, first_phrase, rng.random)
            mv._set_mode(mode, why, 0)
            m.set_mode(mode, why, 0.0)
            seen.append(mode)
        return seen, m

    def test_by_the_music(self):
        self.assertEqual(set(self.pick("peak", drop=True)[0]), {"together"})
        self.assertEqual(set(self.pick("breakdown")[0]), {"wash"})
        self.assertEqual(set(self.pick("build")[0]), {"together"})
        self.assertEqual(set(self.pick("quiet")[0]), {"solo"})
        _, m = self.pick("peak", drop=True, n=1)
        self.assertEqual(m.why, "Drop: all together")

    def test_yes_and(self):
        """A lively peak uses many ways to move, and the same move twice running is possible but rarer (soft
        weighting, never a ban: Peter, 17 Nov)."""
        seen, _ = self.pick("peak", n=300)
        self.assertGreaterEqual(len(set(seen)), 3)
        repeats = sum(a == b for a, b in zip(seen, seen[1:])) / (len(seen) - 1)
        self.assertGreater(repeats, 0.0)
        self.assertLess(repeats, 0.2)

    def test_same_song_same_moves(self):
        """The same seed (the same part of the same song) gives the same move; the details still vary."""
        pick = lambda mv: mv.choose("peak", 0.7, 0.9, 0.9, False, False, 10, random.Random(42).random)
        self.assertEqual(pick(Moves(None, lambda o, k: o)), pick(Moves(None, lambda o, k: o)))
        a = room_motion()
        details = set()
        for i in range(20):
            a.set_mode("chase", "Peak", 0.0, random.Random(i).random)
            details.add(tuple(sorted(a.detail.items())))
        self.assertGreater(len(details), 3)

    def test_details_change_the_look(self):
        m = room_motion()
        first = lambda: [lid for lid in m.carriers if hits(m, lid, "chase")[0] > 0]
        m.detail = {"reverse": False, "swap": False, "lead": 0}
        a = first()
        m.detail = {"reverse": True, "swap": False, "lead": 2}
        self.assertNotEqual(a, first())

    def test_vibe_scales_how_busy(self):
        chill, _ = self.pick("groove", motion=0.3, pulse=0.4)
        hype, _ = self.pick("peak", motion=1.0, pulse=1.0)
        self.assertNotIn("chase", chill)
        self.assertIn("chase", hype)
        self.assertEqual(set(self.pick("groove", motion=0.1, pulse=0.05)[0]), {"wash"})   # Ambient: no beat to show

    def test_every_mode_named_in_words(self):
        for name, dip, calm in MODES.values():
            self.assertTrue(name and name[0].islower())
            self.assertTrue(0 <= dip <= 1 and 0 <= calm <= 1)


def feat(phrase=0.6, period=0.5, anchor=0.0, ds=0, conf=0.9):
    return Features(active=True, silent=False, phrase=phrase, energy=phrase, bass=0.5, beat_confidence=conf,
                    beat_period=period, beat_anchor=anchor, downbeat_slot=ds)


class OnTheDesk(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pin_chance(self.addCleanup)
        self.desk = real_desk(self.addCleanup, folder.name)
        self.desk.set_mode("music")
        self.e = self.desk.run.engine

    def test_groups_from_the_plan(self):
        m = self.e.motion
        self.assertIn("bar", m.carriers)
        for lid in m.carriers:
            self.assertFalse(lid.startswith("ceiling") or lid.startswith("hall"), lid)

    def test_mode_changes_land_on_bar_lines(self):
        """Over a minute of steady music the movement mode only changes as a bar starts."""
        e, changes = self.e, []
        last = None
        for i in range(3000):
            now = 100.0 + i * 0.02
            e.update(now, feat())
            for lid in e.positions:
                e.output(lid, now, 0.1)
            if e.motion.mode != last:
                pos = e.song.beat_position(now) - e.f.downbeat_slot
                changes.append(pos % 4)
                last = e.motion.mode
        self.assertTrue(changes)
        for p in changes[1:]:
            self.assertLess(min(p, 4 - p), 0.2, changes)   # (within a few frames of the bar line)
        self.assertIn(":", e.motion.why)
        self.assertIn(e.motion.why, e.describe())
        self.assertEqual(e.now_playing()["motion"]["why"], e.motion.why)

    def test_carriers_pulse_on_the_beat(self):
        """All together (held, as a demo cue holds it): each carrier's level folded onto the beat has real depth."""
        e = self.e
        levels = {"bar": [], "sconceR": []}
        for i in range(3000):
            now = 100.0 + i * 0.02
            e.update(now, feat())
            e.motion.mode = e.motion.prev_mode = "together"
            for lid in e.positions:
                lvl = e.output(lid, now, 0.0)[1]
                if lid in levels and i > 2000:
                    levels[lid].append((now, lvl))
        for lid, rows in levels.items():
            t, y = np.array(rows).T
            ph = (np.mod(t / 0.5, 1.0) * 8).astype(int)
            prof = np.bincount(ph, y, 8) / np.bincount(ph, None, 8)
            depth = (prof.max() - prof.min()) / prof.mean()
            self.assertGreater(depth, 0.15, f"{lid}: no beat to see ({np.round(prof, 1)})")
            self.assertLess(int(np.argmax(prof)), 4, f"{lid}: the top isn't just after the beat")

    def test_a_restarted_bar_count_keeps_modes_moving(self):
        """The beat grid found again mid-song restarts the bar count: the running mode and a demo's hold count from
        there, not from the old count (review, 17 Nov: the mode froze for hundreds of bars)."""
        e = self.e
        now = 100.0
        for i in range(300):
            now = 100.0 + i * 0.02
            e.update(now, feat())
        bar = e.song.bar_no
        self.assertIsNotNone(bar)
        mv = e.director.moves
        mv.q_bar, mv.mode_bar, mv.hold = bar + 200, bar + 198, bar + 210   # as if the count had been high
        while e.song.bar_no == bar:
            now += 0.02
            e.update(now, feat())
        self.assertLessEqual(mv.mode_bar, e.song.bar_no)
        self.assertEqual(mv.hold, e.song.bar_no + 10)

    def test_no_queued_mode_outside_music(self):
        e = self.e
        e.director.moves.waiting = ("mirror", "Groove")      # a returning section's mode, queued for a phrase start
        e.configure(mode="living")
        self.assertEqual(e.mode, "living")
        for i in range(5):
            e.update(100.0 + i * 0.02, feat())
        self.assertIsNone(e.director.moves.waiting)


class Demo(unittest.TestCase):
    """The virtual room's Demo reel (tools/virtual_room/demo.json, web/demo.js) and its cue on the desk."""

    def test_reels_are_well_formed(self):
        import json
        from pathlib import Path
        reels = json.loads((Path(__file__).parent.parent / "tools" / "virtual_room" / "demo.json").read_text(
            encoding="utf-8"))["reels"]
        self.assertTrue(reels)
        for reel in reels:
            self.assertLess(reel["to"] - reel["from"], 150)          # short: about 1-2 minutes
            ats = [s["at"] for s in reel["scenes"]]
            self.assertEqual(ats, sorted(ats))
            self.assertTrue(reel["from"] <= ats[0] and ats[-1] < reel["to"])
            for s in reel["scenes"]:
                self.assertGreater(len(s["caption"].split()), 4)    # a caption in words
                if "cue" in s and "mode" in s["cue"]:
                    self.assertIn(s["cue"]["mode"], MODES)

    def test_cue_lands_on_the_bar_and_holds(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pin_chance(self.addCleanup)
        desk = real_desk(self.addCleanup, folder.name)
        desk.set_mode("music")
        e = desk.run.engine
        now = 100.0
        for i in range(300):
            now = 100.0 + i * 0.02
            e.update(now, feat())
        # half a bar before a bar line
        while (e.song.beat_position(now) - e.f.downbeat_slot) % 4 < 2.0 or (e.song.beat_position(now) - e.f.downbeat_slot) % 4 > 2.05:
            now += 0.02
            e.update(now, feat())
        e.director.cue("chase", "Peak")
        landed = None
        for _ in range(400):
            now += 0.02
            e.update(now, feat())
            if e.motion.mode == "chase" and landed is None:
                landed = (e.song.beat_position(now) - e.f.downbeat_slot) % 4
        self.assertIsNotNone(landed)
        self.assertLess(min(landed, 4 - landed), 0.1)            # on the bar line
        self.assertEqual(e.motion.mode, "chase")                 # held: the desk doesn't choose over it
        self.assertEqual(e.motion.why, "Peak: chase round the room")


if __name__ == "__main__":
    unittest.main()
