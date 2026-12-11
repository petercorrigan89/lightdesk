"""Vibes, the day curve and Theatre's levels: the settings the phone shapes (no lights, nothing listened to)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import desk as desk_mod, dimmer
from lightdesk.files import wait_saved
from lightdesk.scenes import DAY_DEFAULTS, clean_day, clean_theatre, day_curve, living_targets, theatre_plan
from lightdesk.vibes import BUILT_IN, VibeBook, clean
from tests.helpers import close_sockets, desk_files



class Vibes(unittest.TestCase):
    def test_settings_are_checked(self):
        s = clean({"dials": {"pulse": 7, "contrast": -1, "nonsense": 0.5}, "bar": ["field", "nope", "field"],
                   "room": "mirror", "colours": 9}, BUILT_IN["chill"])
        self.assertEqual(s["dials"]["pulse"], 1.0)
        self.assertEqual(s["dials"]["contrast"], 0.0)
        self.assertNotIn("nonsense", s["dials"])
        self.assertEqual(s["bar"], ["field"])
        self.assertEqual(s["room"], BUILT_IN["chill"]["room"])     # not a list: kept as it was
        self.assertEqual(s["colours"], 4)

    def test_built_ins_change_and_reset(self):
        book = VibeBook()
        book.save("hype", {"dials": {"darkness": 0.1}})
        self.assertEqual(book.dials("hype")["darkness"], 0.1)
        self.assertTrue(book.reset("hype"))
        self.assertEqual(book.get("hype"), BUILT_IN["hype"])
        book.save("hype", BUILT_IN["hype"])                         # saved as it started: not a change
        self.assertNotIn("hype", book.edits)

    def test_yours(self):
        book = VibeBook()
        a = book.save(None, {}, name="Late", start="chill")
        b = book.save(None, {}, name="Late", start=a)
        self.assertEqual((a, b), ("my-late", "my-late-2"))
        self.assertEqual(book.style(b), "chill")                     # a copy of a copy still belongs with Chill
        self.assertIsNone(book.save("my-nothing", {}))               # an id that doesn't exist isn't made up
        book.save(a, {"colours": 1}, name="Later")
        self.assertEqual(book.name(a), "Later")
        again = VibeBook()
        again.load(json.loads(json.dumps(book.to_dict())))
        self.assertEqual(again.describe(), book.describe())
        self.assertTrue(again.delete(a))
        self.assertFalse(again.delete("groove"))


class DayCurve(unittest.TestCase):
    # The curve the desk always had (hour, kelvin, level): the defaults must give exactly this.
    BEFORE = [(0.0, 2000, 12), (5.0, 2000, 12), (6.5, 2700, 35), (8.0, 3500, 70), (11.0, 4500, 90),
              (14.0, 4500, 90), (17.0, 3500, 75), (19.0, 2900, 60), (21.0, 2500, 42), (22.5, 2200, 25)]

    def test_defaults_are_the_old_curve(self):
        for hour, kelvin, level in self.BEFORE:
            k, lv, _ = day_curve(hour)
            self.assertAlmostEqual(k, kelvin, places=6)
            self.assertAlmostEqual(lv, level, places=6)

    def test_levels_follow_the_settings(self):
        self.assertAlmostEqual(day_curve(12, {"day": 0.5})[1], 50)
        self.assertAlmostEqual(day_curve(19, {"evening": 0.3})[1], 30)
        self.assertAlmostEqual(day_curve(3, {"night": 0.02})[1], 2)

    def test_warmth(self):
        self.assertEqual(day_curve(12, {"warmth": 1.0})[0], 4500)    # daytime stays neutral
        neutral, candle = day_curve(23, {"warmth": 0.0})[0], day_curve(23, {"warmth": 1.0})[0]
        self.assertGreater(neutral, 3900)
        self.assertLess(candle, 2000)

    def test_ceilings(self):
        lights = {"c": "ceiling", "w": "wall"}
        late = living_targets(lights, 23)
        self.assertLess(late["c"].brightness, late["w"].brightness)
        kept = living_targets(lights, 23, {"overhead": False})
        self.assertGreater(kept["c"].brightness, late["c"].brightness)

    def test_bad_values(self):
        self.assertEqual(clean_day({"day": "bright", "night": True, "overhead": 0}), {**DAY_DEFAULTS, "overhead": False})


class TheatreLevels(unittest.TestCase):
    def test_defaults_unchanged(self):
        self.assertEqual(theatre_plan("casual")["wall"], (2700, 22))
        self.assertEqual(theatre_plan("bright")["ceiling"], (3000, 35))
        self.assertEqual(theatre_plan("movie")["bias"], (6500, 10))

    def test_levels(self):
        lv = {"bias": 0.05, "casual": 0.44, "bright": 0.9}
        self.assertEqual(theatre_plan("movie", lv)["bias"][1], 5)
        self.assertEqual(theatre_plan("casual", lv)["bias"][1], 7.5)  # Casual keeps its bias 1.5 times Movie's
        self.assertEqual(theatre_plan("casual", lv)["floor"][1], 36)  # the scene keeps its shape
        self.assertEqual(theatre_plan("bright", lv)["wall"][1], 90)
        self.assertIsNone(theatre_plan("casual", {"casual": 0})["wall"])
        self.assertEqual(clean_theatre({"music": 3})["music"], 1.0)


class DeskControls(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        desk_files(d)
        patches = [mock.patch.object(desk_mod.listener, "start"), mock.patch.object(desk_mod.listener, "stop")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.desk = desk_mod.Desk(d / "lights.json")
        self.addCleanup(close_sockets, self.desk)

    def tearDown(self):
        wait_saved(10.0)                    # (saves land before the folder is cleared)
        self.dir.cleanup()

    def test_shaping_ends_when_the_page_closes(self):
        page, other = object(), object()
        self.desk.set_mode("music")
        self.desk.try_vibe(None, {"dials": {"pulse": 0.0}}, start="hype", by=page)
        eng = self.desk.run.engine
        self.assertEqual(eng.trying["from"], "hype")
        self.assertEqual(eng.vibe_now(), "hype")
        self.assertEqual(self.desk.snapshot()["vibes"]["trying"]["vibe"], None)
        self.desk.page_closed(other)
        self.assertIsNotNone(eng.trying)
        self.desk.page_closed(page)
        self.assertIsNone(eng.trying)
        self.assertIsNone(self.desk.snapshot()["vibes"]["trying"])

    def test_yours_with_the_house(self):
        vid = self.desk.save_vibe(None, {}, name="Sunday", start="chill")
        self.desk.tune_mode("music", vibe=vid)
        self.assertEqual(self.desk.house.choices["vibe"]["by"], "you")
        self.assertEqual(self.desk.house_name("vibe", vid), "Sunday")
        self.assertIn(vid, self.desk.snapshot()["mode"]["vibeHints"])
        self.desk.delete_vibe(vid)
        self.assertEqual(self.desk.mode_settings["music"]["vibe"], "auto")
        self.desk.tune_mode("music", vibe=vid, by="house")         # a habit for a vibe that's gone: ignored
        self.assertEqual(self.desk.mode_settings["music"]["vibe"], "auto")

    def test_snapshot(self):
        self.desk.set_day(night=0.05, warmth=None)
        self.desk.set_theatre_levels(bright=0.6)
        snap = json.loads(json.dumps(self.desk.snapshot()))
        self.assertEqual(snap["mode"]["day"]["night"], dimmer.share_shown(0.05))   # (on the phone's fader)
        self.assertEqual(snap["mode"]["day"]["warmth"], DAY_DEFAULTS["warmth"])
        self.assertEqual(set(snap["mode"]["day"]["now"]), {"kelvin", "level", "night"})
        self.assertEqual(snap["mode"]["theatreLevels"]["scenes"]["bright"]["wall"], dimmer.shown(60))
        self.assertEqual(snap["vibes"]["builtIn"]["groove"]["colours"], BUILT_IN["groove"]["colours"])
        state = self.desk._state_dict()
        self.assertEqual(state["day"]["night"], 0.05)
        self.assertEqual(state["theatre_levels"]["bright"], 0.6)


if __name__ == "__main__":
    unittest.main()
