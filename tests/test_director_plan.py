"""Rebuild step 3, chunk A (24 Nov 2026): the director writes a plan for every light once a bar, on the music's count.

  - Every light has a plan every bar (one entry per zone; a light without zones has one, "all").
  - Roles change only on a phrase line or a fill, never mid-phrase.
  - The desk's arrangement is that plan, and it goes to the phone as JSON.
No lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_director_plan
"""
import json
import random
import tempfile
import unittest
from types import SimpleNamespace

from lightdesk.audio import Features
from lightdesk.director import ORCH_PARTS, ROLES, ZONE, Director, Room
from tests.helpers import FRAME, MUSIC, real_desk

LIGHTS = ["wall1", "wall2", "lamp", "ceiling1", "ceiling2", "strip", "island", "hall"]
MOUNTS = {"wall1": "wall", "wall2": "wall", "lamp": "table", "ceiling1": "ceiling", "ceiling2": "ceiling",
          "strip": "floor", "island": "ceiling", "hall": "ceiling"}


def room() -> Room:
    layout = {lid: ((i + 0.5) / len(LIGHTS), 0.1 + 0.8 * (i % 3) / 2) for i, lid in enumerate(LIGHTS)}
    layout["hall"] = (0.02, 1.2)                                      # off the plan: a far light
    return Room({lid: i for i, lid in enumerate(LIGHTS)}, layout, 0.6, MOUNTS, {}, frozenset({"lamp"}))


class EveryLightEveryBar(unittest.TestCase):
    """The director alone, fed a fixed-seed song: the lead, the parts playing and the section shift every bar."""

    def setUp(self):
        self.director, self.room, self.chance = Director(seed=7), room(), random.Random(11)
        self.plans, self.fills = [], set()
        sections = ["quiet", "groove", "build", "peak", "breakdown", "groove"]
        for bar in range(96):
            d = self.director
            d.lead = self.chance.choice(["kick", "snare", "hat", "pad", "wobble"])
            d.support = self.chance.choice([None, "kick", "hat", "snare"])
            d.fill_bar = bar if bar % 8 == 7 and self.chance.random() < 0.5 else None   # the bar before a line
            if d.fill_bar is not None:
                self.fills.add(bar)
            for part in ORCH_PARTS:
                d.presence[part] = self.chance.uniform(0.02, 1.0)
            section = sections[bar // 16]
            song = SimpleNamespace(section=section, prev_section=sections[max(0, bar // 16 - 1)])
            mn = SimpleNamespace(bar=bar, phrase_pos=bar % 8, phrase_index=bar // 8, first_phrase=bar < 8)
            self.assertTrue(d.due(mn, section, self.room.positions))
            self.plans.append(d.plan_bar(mn, song, self.room, pulse=0.6, motion=0.7))
            self.assertFalse(d.due(mn, section, self.room.positions))   # once a bar, not every frame

    def test_every_light_is_planned_every_bar(self):
        for p in self.plans:
            self.assertEqual(set(p.lights), set(LIGHTS), f"bar {p.bar}")
            for lp in p.lights.values():
                self.assertEqual(set(lp.zones), {ZONE})
                e = lp.of()
                self.assertIn(e.role, ROLES)
                self.assertAlmostEqual(sum(e.parts.values()), 1.0, places=6)
                self.assertIn(e.main, ORCH_PARTS)

    def test_roles_change_only_on_lines_and_fills(self):
        changes = 0
        for was, now in zip(self.plans, self.plans[1:]):
            line = now.bar % 8 == 0 or now.bar in self.fills
            self.assertEqual(now.line, line, f"bar {now.bar}")
            for lid in LIGHTS:
                a, b = was.of(lid), now.of(lid)
                if (a.role, a.part) != (b.role, b.part):
                    changes += 1
                    self.assertTrue(now.line, f"{lid} changed role mid-phrase at bar {now.bar}")
        self.assertGreater(changes, 10, "the test should see roles change")
        self.assertTrue(self.fills, "and a fill or two")

    def test_the_keeper_keeps(self):
        self.assertTrue(all(p.of("lamp").role == "keeper" for p in self.plans))

    def test_same_seed_same_plan(self):
        again = EveryLightEveryBar("test_every_light_is_planned_every_bar")
        again.setUp()
        self.assertEqual([p.to_dict() for p in again.plans], [p.to_dict() for p in self.plans])


class TheDeskPlays(unittest.TestCase):
    """The real desk playing music: the arrangement it shows is the director's plan, a new one each bar."""

    def test_the_arrangement_is_the_plan(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        desk = real_desk(self.addCleanup, folder.name)
        desk.set_mode("music")
        engine, t = desk.run.engine, 1000.0
        f = Features(song=engine.song, **MUSIC)
        bars = set()
        for _ in range(int(40 / FRAME)):
            t += FRAME
            engine.update(t, f)
            p = engine.director.bar_plan
            if p is not None:
                self.assertEqual(set(p.light_ids()), set(engine.positions))
                bars.add(p.bar)
        self.assertGreater(len(bars), 8, "a plan for every bar the music counted")
        shown = json.loads(json.dumps(engine.arrangement()))
        self.assertEqual(shown["_bar"]["bar"], engine.director.bar_plan.bar)
        for lid in engine.positions:
            self.assertIn("parts", shown[lid])
            fixture = engine.fixture_of.get(lid)        # (a fixture's bulb is its zone of the fixture)
            self.assertEqual(set(shown[lid]["zones"]), {lid} if fixture else {ZONE})
            self.assertEqual(shown[lid].get("fixture"), fixture)



class TheDomeJoinsAtPeaks(unittest.TestCase):
    """The director's dome rule (WLED retune): only at a peak; beats 1 and 3 at a lively peak, every beat at a big one."""

    def _beats(self, join: float) -> list[int]:
        from lightdesk.motion import Motion
        m = Motion()
        m.washers = {"dome"}
        m.join = join
        return [b for b in range(4) if m._gain("together", "dome", b, 0) > 0]

    def test_only_at_a_peak(self):
        for section in ("intro", "verse", "build", "breakdown", "outro"):
            self.assertEqual(Director.dome_join(section, 1.0, True), 0.0)
        self.assertEqual(self._beats(Director.dome_join("breakdown", 1.0, True)), [0])

    def test_lively_peak_beats_one_and_three(self):
        self.assertEqual(self._beats(Director.dome_join("peak", 0.9, False)), [0, 2])

    def test_big_peak_every_beat(self):
        self.assertEqual(self._beats(Director.dome_join("peak", 0.9, True)), [0, 1, 2, 3])

    def test_calm_peak_stays_out(self):
        self.assertEqual(Director.dome_join("peak", 0.5, True), 0.0)


class EachPixelLightHasItsOwnPattern(unittest.TestCase):
    """Step 3 chunk C finish: every pixel light gets its own pattern from the director, with its own history, the
    lights picking together taking different ones; the bar's plan carries each light's."""

    def test_own_patterns_coordinated_with_history(self):
        from lightdesk.moves import Moves, Scene
        from lightdesk.pixels import BY_SECTION, BY_VIBE
        moves = Moves(7, lambda options, kind: options)
        sc = Scene(music=True, mode="music", motion=0.8, pulse=0.8, energy=0.8, big=False, seed=1, room_set=(),
                   bar_set=(), patterns=(), by_vibe=BY_VIBE.get("club", {}), by_section=BY_SECTION,
                   key_confidence=0.0, mood=0.0, beat_confidence=0.9, colour=0.5, pixel_lights=("bar", "vine"))
        seen = {"bar": [], "vine": []}
        for n in range(12):                                # a new part each time, heard on the bar line
            song = SimpleNamespace(section=("peak", "groove")[n % 2], changed_at=float(n))
            mn = SimpleNamespace(bar=n, first_phrase=False, phrase_size=8)
            moves._bar(mn, song, sc, True, False, drop=True)
            a, b = moves.move.pattern("bar"), moves.move.pattern("vine")
            self.assertIsNotNone(a)
            self.assertNotEqual(a, b, "lights picking together take different patterns")
            for lid, name in (("bar", a), ("vine", b)):
                if seen[lid]:
                    self.assertNotEqual(name, seen[lid][-1], "never the one it just used")
                seen[lid].append(name)
        self.assertNotEqual(seen["bar"], seen["vine"])

    def test_the_plan_carries_each_lights_pattern(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        desk = real_desk(self.addCleanup, folder.name)
        desk.set_mode("music")
        engine, t = desk.run.engine, 1000.0
        strips = [lt for lt in desk.lights.values() if lt.profile.pixels > 1]
        self.assertTrue(strips, "the test room has a pixel light")
        f = Features(song=engine.song, **MUSIC)
        for _ in range(int(30 / FRAME)):
            t += FRAME
            engine.update(t, f)
            for lt in strips:
                engine.pixel_shape(lt.id, lt.profile.pixels, t, (200, 80, 40))
        plan = engine.director.bar_plan
        for lt in strips:
            self.assertIsNotNone(engine.director.move.pattern(lt.id))
            self.assertEqual(plan.of(lt.id).pattern, engine.director.move.pattern(lt.id))
            self.assertEqual(engine.arrangement()[lt.id]["zones"][ZONE]["pattern"], plan.of(lt.id).pattern)


if __name__ == "__main__":
    unittest.main()
