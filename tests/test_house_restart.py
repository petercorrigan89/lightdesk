"""A desk restart is invisible to the room, and tools never teach habits.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import json
import unittest
from pathlib import Path

from lightdesk.house import House
from tests.helpers import MUSIC, QUIET, HouseCase


class Restart(HouseCase):
    def restarted(self):
        """What a restart does: a new House loaded from what the old one saved (through JSON, as state.json)."""
        saved = json.loads(json.dumps(self.house.to_dict()))
        self.house = House(Path(self.dir.name) / "habits.json", lambda: self.hour)
        self.house.load(saved)
        self.desk.calls.clear()

    def test_first_situation_heard_after_a_start_changes_nothing(self):
        self.house.held.add("brightness")
        self.play(QUIET, 20)
        self.assertEqual(self.house.hearing.situation, "quiet")
        self.assertEqual(self.desk.calls, [])
        self.assertIn("brightness", self.house.held)

    def test_restart_mid_glide_resumes_with_the_same_master(self):
        self.settle_quiet()
        self.house.habits.note("brightness", "music", "evening", 1)
        self.house.habits.records *= 3
        self.play(MUSIC, 22)                          # music: glide from 80 down towards 1 starts
        self.play(MUSIC, 1)
        master, goal = self.desk.master, self.house.master_goal
        self.assertIsNotNone(goal)
        self.assertLess(master, 80)
        self.restarted()
        self.play(MUSIC, 1)                           # the first thing heard: quiet, not a fresh decide
        self.assertEqual(self.house.master_goal, goal)
        self.assertLessEqual(self.desk.master, master)           # carries on from where it was,
        self.assertGreaterEqual(self.desk.master, master - 8)   # a second of the glide, no jump
        self.assertEqual([c for c in self.desk.calls if c[0] == "mode"], [])

    def test_restart_keeps_holds_choices_and_waking(self):
        self.settle_quiet()
        self.house.chose("brightness", 50, "living")
        self.house.waking, self.house.wake_why = "morning", "Morning: soft"
        before = (set(self.house.held), json.loads(json.dumps(self.house.choices)))
        self.restarted()
        self.assertEqual((self.house.held, self.house.choices), before)
        self.assertEqual((self.house.waking, self.house.wake_why), ("morning", "Morning: soft"))
        self.play(QUIET, 20)
        self.assertEqual(self.desk.calls, [])
        self.assertEqual(self.desk.master, 80)

    def test_a_real_change_after_the_start_works_as_before(self):
        self.restarted()
        self.play(QUIET, 20)
        self.desk.calls.clear()
        self.play(MUSIC, 22)
        self.assertEqual(self.modes_set(), ["music"])


class ToolsDontTeach(unittest.TestCase):
    def test_tool_master_change_leaves_habits_alone(self):
        from lightdesk.desk import Desk
        desk = Desk.__new__(Desk)
        calls = []

        class H:
            def chose(self, *a, look=None): calls.append(a)
            def switched_on(self): pass
            def switched_off(self): pass
        desk.house = H()
        desk.lights = {}
        desk._changed = lambda lights: None
        desk.mode = "living"
        desk.run = None                       # (no show: the number he saw is the master)
        desk.set_master(10, by="test")
        self.assertEqual(calls, [])
        desk.set_master(20, by="you")
        self.assertEqual(calls, [("brightness", 20, "living")])


if __name__ == "__main__":
    unittest.main()
