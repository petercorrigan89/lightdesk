"""Most used palettes (Peter, 9 Nov 2026: "rather than recents, I think I want favourites, or most used or something.
The recents often doesn't even have my recent palettes in it").

The desk counts the time each palette is really on the lights, whoever put it there (lightdesk/usage.py): a long
unbroken stretch counts less and less, older use fades, and it's kept in state.json.

Run: .venv/Scripts/python.exe -m unittest tests.test_palette_use
"""
import json
import time
import unittest

from lightdesk.files import wait_saved
from lightdesk import usage
from lightdesk.usage import PaletteUse
from tests.helpers import DeskCase

DAY = 86400.0


def run(use, pid, seconds, now, step=60.0):
    t = 0.0
    while t < seconds:
        use.tick(pid, step, now + t)
        t += step
    return now + seconds


class Counting(unittest.TestCase):
    def test_a_night_left_on_counts_about_two_evenings(self):
        self.assertAlmostEqual(usage.credit(45 * 60), 38.8, delta=0.1)          # (half an hour, then a bit)
        self.assertAlmostEqual(usage.credit(8 * 3600), 90, delta=0.1)
        use, now = PaletteUse(), 1e9
        now = run(use, "night", 8 * 3600, now)                   # left on all night, asleep
        use.tick(None, 60, now)                                  # off
        for _ in range(3):                                       # three evenings of real use, 45 minutes each
            now = run(use, "evening", 45 * 60, now)
            use.tick(None, 60, now)
        self.assertEqual([p["id"] for p in use.top(now)], ["evening", "night"])

    def test_a_stretch_ends_with_a_change_or_the_dark(self):
        use, now = PaletteUse(), 1e9
        now = run(use, "a", 30 * 60, now)
        now = run(use, "a", 30 * 60, now)                        # the same stretch: past its first half hour
        one = use.now(now)["a"]
        use2, now2 = PaletteUse(), 1e9
        now2 = run(use2, "a", 30 * 60, now2)
        use2.tick(None, 60, now2)                                # off in between: two fresh stretches
        now2 = run(use2, "a", 30 * 60, now2)
        self.assertGreater(use2.now(now2)["a"], one + 10)

    def test_older_use_fades(self):
        use, now = PaletteUse(), 1e9
        now = run(use, "old", 3600, now)
        use.tick(None, 60, now)
        now += 28 * DAY                                          # four weeks on
        now = run(use, "new", 20 * 60, now)
        top = {p["id"]: p["minutes"] for p in use.top(now)}
        self.assertAlmostEqual(top["old"], 45 / 4, delta=1)      # two half-lives
        self.assertGreater(top["new"], top["old"])

    def test_saved_and_back(self):
        use, now = PaletteUse(), 1e9
        now = run(use, "a", 600, now)
        back = PaletteUse()
        back.load(json.loads(json.dumps(use.to_dict())))
        self.assertEqual(back.top(now), use.top(now))
        for junk in (None, [], {"base": "x", "minutes": {}}, {"base": 1.0, "minutes": {"a": "x", "b": -1, 3: 4}}):
            p = PaletteUse()
            p.load(junk)
            self.assertEqual(p.top(now), [])

    def test_a_rebase_keeps_the_numbers(self):
        use, now = PaletteUse(), 1e9
        now = run(use, "a", 600, now)
        before = use.now(now + 40 * DAY)["a"]
        use.tick("b", 60, now + 40 * DAY)                        # (past REBASE: reckoned again from now)
        self.assertAlmostEqual(use.now(now + 40 * DAY)["a"], before, places=6)


class OnTheDesk(DeskCase):
    def test_counts_what_is_on_whoever_put_it_there(self):
        d = self.desk
        d.tune_mode("living", palette="turrell", by="house")    # the house's pick counts too
        d.set_mode("living")
        self.assertEqual(d._palette_on(), "turrell")
        d.palette_use.tick(d._palette_on(), 600, time.time())
        top = d.snapshot()["paletteUse"]
        self.assertEqual(top[0]["id"], "turrell")
        self.assertEqual(top[0]["minutes"], 10)
        d.set_master(0, by="test")                               # dark: nothing counts
        self.assertIsNone(d._palette_on())

    def test_kept_across_a_restart(self):
        d = self.desk
        d.palette_use.tick("turrell", 600, time.time())
        d._save_state_now()
        self.assertTrue(wait_saved(5))       # (the save has reached the file)
        state = json.loads(d.state_path.read_text())
        self.assertIn("turrell", state["palette_use"]["minutes"])
        d.palette_use = PaletteUse()
        d._load_state()
        self.assertEqual(d.palette_use.top(time.time())[0]["id"], "turrell")

    def test_a_deleted_palette_goes(self):
        d = self.desk
        pid = d.save_palette("Mine", ["Primary Red (L106)", "Deep Blue (L120)"])
        d.palette_use.tick(pid, 600, time.time())
        d.delete_palette(pid)
        self.assertNotIn(pid, [p["id"] for p in d.snapshot()["paletteUse"]])


if __name__ == "__main__":
    unittest.main()
