"""One hand-set rule (Phase 3, step 3). A light he set by hand, to a colour or white of his own (out of the show) or to a
brightness of his own in it (its trim), stays that way when a mode is chosen, by him or by the house: choosing a mode
used to wipe both. Desk.give_back is the one way back and the only thing that clears a hand setting: the phone's
"Give back to the show", Reset all, All on, a light switched back on that the show doesn't have, and the house taking
the room back all go through it. Off is one path too: the bar dragged to the bottom is a switch-off (D-11).
The real desk in a temporary folder, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_hand_set
"""
import ast
import asyncio
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import server
from tests.helpers import DeskCase, pin_monotonic

ROOT = Path(__file__).resolve().parent.parent


class Case(DeskCase):
    def setUp(self):
        self.at_hour(19.0)                            # (the ceiling below full in Living's look: a trim shows)
        super().setUp()
        pin_monotonic(self.addCleanup)

    def hand_set(self):
        """Living, with the island at a white of his own and the first ceiling light dimmed by hand in the show."""
        d = self.desk
        d.set_mode("living")
        d.run.start -= 100
        d.set(["island"], kelvin=3000)
        d.set(["ceiling1"], brightness=40)
        trim = d.lights["ceiling1"].trim
        self.assertNotAlmostEqual(trim, 1.0)
        return d, trim

    def assert_kept(self, d, trim):
        self.assertNotIn("island", d.run_lights)
        s = d.lights["island"].state
        self.assertEqual((s.on, s.mode, s.kelvin), (True, "white", 3000))
        self.assertIn("ceiling1", d.run_lights)
        self.assertAlmostEqual(d.lights["ceiling1"].trim, trim)


class ChoosingAModeKeepsThem(Case):
    def test_his_mode_pick(self):
        d, trim = self.hand_set()
        d.set_mode("music")
        self.assertEqual(d.mode, "music")
        self.assert_kept(d, trim)
        d.set_mode("living")                          # and the same again
        self.assert_kept(d, trim)

    def test_the_house_changing_the_mode(self):
        d, trim = self.hand_set()
        d.house.held.clear()                          # (as when what's on changes)
        d.house.hearing.situation = "music"
        d.house.decide(d)
        self.assertEqual(d.mode, "music")
        self.assert_kept(d, trim)

    def test_the_phone_is_told_how_many(self):
        d, _ = self.hand_set()
        self.assertEqual(sorted(d.snapshot()["mode"]["held"]), ["ceiling1", "island"])


class GiveBack(Case):
    def test_some_then_every_light(self):
        d, trim = self.hand_set()
        d.give_back(["island"])
        self.assertIn("island", d.run_lights)
        self.assertAlmostEqual(d.lights["ceiling1"].trim, trim)    # (only the one given back)
        self.assertEqual(d.snapshot()["mode"]["held"], ["ceiling1"])
        d.give_back()
        self.assertEqual(d.snapshot()["mode"]["held"], [])
        for i in d._all_ids():
            self.assertIn(i, d.run_lights, i)
            self.assertEqual(d.lights[i].trim, 1.0, i)
        self.assertEqual(d.mode, "living")

    def test_from_the_phone(self):
        d, _ = self.hand_set()
        with mock.patch.object(server, "desk", d):
            asyncio.run(server.handle(None, {"type": "give_back", "ids": ["island"]}))
            self.assertEqual(d.snapshot()["mode"]["held"], ["ceiling1"])
            asyncio.run(server.handle(None, {"type": "give_back"}))
        self.assertEqual(d.snapshot()["mode"]["held"], [])


class EveryWayBackGoesThroughIt(Case):
    """Each way back calls give_back: none clears a hand setting by itself."""

    def check(self, act, house_on=True):
        d, _ = self.hand_set()
        d.house.hearing.situation = "quiet"           # (the house decides only once it knows what's on: Living)
        d.house_auto(house_on)                        # (switching the house on takes the room back: set them again)
        d.set(["island"], kelvin=3000)
        d.set(["ceiling1"], brightness=40)
        self.assertEqual(d.snapshot()["mode"]["held"], ["ceiling1", "island"])
        with mock.patch.object(d, "give_back", wraps=d.give_back) as gb:
            act(d)
        self.assertTrue(gb.called)
        self.assertEqual(d.snapshot()["mode"]["held"], [], "a hand setting left after the way back")

    def test_reset_all(self):
        self.check(lambda d: d.reset_all())

    def test_all_on_with_the_house_on(self):
        self.check(lambda d: d.all_on())

    def test_all_on_with_the_house_off(self):
        self.check(lambda d: d.all_on(), house_on=False)

    def test_letting_the_house_decide_again(self):
        self.check(lambda d: d.house_release())

    def test_switching_the_house_back_on(self):
        def act(d):
            d.house_auto(True)
        self.check(act, house_on=False)

    def test_a_light_off_then_on(self):
        d, trim = self.hand_set()
        d.set(["island"], on=False)
        with mock.patch.object(d, "give_back", wraps=d.give_back) as gb:
            d.set(["island"], on=True)
        gb.assert_called_once()
        self.assertIn("island", d.run_lights)
        self.assertAlmostEqual(d.lights["ceiling1"].trim, trim)   # (the others are left as they are)

    def test_nothing_else_clears_a_trim(self):
        """In the desk's code a trim goes back to 1 in one place, Desk.give_back."""
        tree = ast.parse((ROOT / "lightdesk" / "desk.py").read_text(encoding="utf-8"))
        where = []
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef):
                for node in ast.walk(fn):
                    if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value == 1.0
                            and any(isinstance(t, ast.Attribute) and t.attr == "trim" for t in node.targets)):
                        where.append(fn.name)
        self.assertEqual(where, ["give_back"])


class OffIsOnePath(Case):
    def test_the_bar_to_the_bottom_on_his_own_colour_is_a_switch_off(self):
        d, _ = self.hand_set()
        d.set(["island"], brightness=60)
        d.set(["island"], on=False, brightness=1)     # (what the bar sends at the bottom)
        s = d.lights["island"].state
        self.assertFalse(s.on)
        self.assertEqual(s.brightness, 60)            # his own level, for when it comes back on
        self.assertIsNotNone(d.lights["island"].fade)  # (fading off, as every switch-off does)


if __name__ == "__main__":
    unittest.main()
