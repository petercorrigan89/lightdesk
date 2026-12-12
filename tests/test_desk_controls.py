"""Vibes and the sun levels: the settings the phone shapes (no lights, nothing listened to)."""
import json
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from lightdesk import desk as desk_mod, dimmer, fire, sun
from lightdesk.files import wait_saved
from lightdesk.house import Habits
from lightdesk.scenes import living_targets
from lightdesk.vibes import BUILT_IN, VibeBook, clean
from tests.helpers import PLACE, close_sockets, desk_files, pin_time_zone

ROOT = Path(__file__).resolve().parent.parent
WINTER, SUMMER = date(2026, 12, 21), date(2026, 6, 21)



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


class SunLevels(unittest.TestCase):
    """Living's levels and how late it is come from the sun where the house is, not from clock hours (phase 3):
    seven in the evening is night in December and still day in June."""

    def setUp(self):
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)

    def at(self, hour, day, levels=None):
        undo = []
        pin_time_zone(undo.append, -8 if day.month in (1, 2, 11, 12) else -7)   # the place's own zone, that day
        try:
            return fire.lateness(hour, day), fire.room_level(hour, levels or fire.LEVELS, day)
        finally:
            for f in reversed(undo):
                f()

    def test_seven_in_the_evening_differs_winter_and_summer(self):
        winter_late, winter_level = self.at(19.0, WINTER)
        summer_late, summer_level = self.at(19.0, SUMMER)
        self.assertGreater(winter_late, 0.5)              # well after dusk: firelit, burning down
        self.assertEqual(summer_late, 0.0)                # two hours before sunset
        self.assertGreater(summer_level, winter_level + 20)

    def test_lateness_rises_through_the_evening(self):
        lates = [self.at(h, WINTER)[0] for h in (12.0, 16.5, 18.0, 21.0, 23.5)]
        self.assertEqual(lates[0], 0.0)
        self.assertEqual(lates, sorted(lates))
        self.assertAlmostEqual(lates[-1], 1.0, delta=0.05)  # embers by late night

    def test_levels_follow_the_settings(self):
        self.assertAlmostEqual(self.at(13.0, SUMMER, dict(fire.LEVELS, day=0.5))[1], 50, delta=1)
        self.assertAlmostEqual(self.at(1.0, WINTER, dict(fire.LEVELS, night=0.02))[1], 2, delta=0.5)

    def test_ceilings(self):
        lights = {"c": "ceiling", "w": "wall"}
        late = living_targets(lights, 23)
        self.assertLess(late["c"].brightness, late["w"].brightness)
        kept = living_targets(lights, 23, {"overhead": False})
        self.assertGreater(kept["c"].brightness, late["c"].brightness)

    def test_bad_values(self):
        self.assertEqual(fire.clean_levels({"day": "bright", "night": True, "overhead": 0}),
                         {**fire.LEVELS, "overhead": False})

    def test_the_old_warmth_dial_is_let_go(self):
        self.assertEqual(fire.clean_levels({"night": 0.05, "warmth": 0.7}), {**fire.LEVELS, "night": 0.05})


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
        self.desk.set_day(night=0.05)
        snap = json.loads(json.dumps(self.desk.snapshot()))
        self.assertEqual(snap["mode"]["day"]["night"], dimmer.share_shown(0.05))   # (on the phone's fader)
        self.assertNotIn("warmth", snap["mode"]["day"])
        self.assertEqual(set(snap["mode"]["day"]["now"]), {"kelvin", "level", "night"})
        self.assertEqual(snap["vibes"]["builtIn"]["groove"]["colours"], BUILT_IN["groove"]["colours"])
        state = self.desk._state_dict()
        self.assertEqual(state["day"]["night"], 0.05)

    def test_an_old_saved_warmth_loads_clean_and_saves_without_it(self):
        old = {"mode": "living", "day": {"evening": 0.5, "warmth": 0.9}}
        self.desk.state_path.write_text(json.dumps(old), encoding="utf-8")
        self.desk._load_state()
        self.assertEqual(self.desk.day, {**fire.LEVELS, "evening": 0.5})
        self.assertNotIn("warmth", self.desk._state_dict()["day"])
        self.desk.set_day(warmth=0.3)                     # an old phone still sending it: nothing changes
        self.assertNotIn("warmth", self.desk.day)

    def test_through_the_day_comes_back_as_follows_the_sun(self):
        """Through the day was folded into Follows the sun (Peter, 11 Dec 2026): a saved pick and a habit of it
        come back as Follows the sun."""
        old = {"mode": "living", "mode_settings": {"living": {"palette": "whites"},
                                                   "music": {"palette": "whites", "vibe": "auto"}}}
        self.desk.state_path.write_text(json.dumps(old), encoding="utf-8")
        self.desk._load_state()
        self.assertEqual({m: s["palette"] for m, s in self.desk.mode_settings.items()},
                         {m: "white-sun" for m in desk_mod.MODES})
        habits = self.desk.state_path.parent / "habits.json"
        habits.write_text(json.dumps({"choices": [{"what": "palette", "ctx": "living-sun", "value": "whites",
                                                    "band": "evening", "t": 1.0}]}), encoding="utf-8")
        self.assertEqual([r["value"] for r in Habits(habits).records], ["white-sun"])


class TheClockCurveIsGone(unittest.TestCase):
    """One measure of the time of day, the sun's (fire.lateness, fire.room_level): the clock-hour day curve, its
    names and the evening warmth dial are gone from the code (the docs keep their history). A palette's own
    "warmth" (how warm its colours are, lightdesk/palettes.py) is a different thing and stays."""
    GONE = re.compile(r"\bDAY\b|DAY_DEFAULTS|day_curve|day_point|late_amount|late_night\(|_warmth_span|WHITES_NAME|"
                      r"whitesName|clean_day|Evening warmth")
    WARMTH = re.compile(r"['\"]warmth['\"]")

    def test_nothing_left(self):
        found = []
        for folder, globs in (("lightdesk", ("*.py",)), ("tools", ("*.py",)), ("scripts", ("*.py",)),
                              ("web", ("*.js", "*.html")), ("app/lib", ("*.dart",))):
            for g in globs:
                for f in (ROOT / folder).rglob(g):
                    for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                        if self.GONE.search(line) or (self.WARMTH.search(line) and f.name != "palettes.py"):
                            found.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()}")
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
