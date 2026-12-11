"""Waking up and home (lightdesk/house.py): Follows the sun is the house's home look (Peter, 9 Nov 2026). The first
switch-on of the morning after a night off brings a soft morning white and learns what Peter changes; any other
switch-on after the lights were off, and "Let the house decide again", bring Follows the sun back. His own palette
holds until then, whatever's on. Nothing changes the lights by itself while they're on.
Simulated hours and nights; a stand-in desk.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import tempfile
import unittest
from pathlib import Path

from lightdesk import dimmer
from lightdesk.files import wait_saved
from lightdesk.audio import Features
from lightdesk.house import HOME_PALETTE, PALETTE_UNTIL, SUN_LEVEL, WAKE_PALETTE, WAKE_START, House
from tests.helpers import MUSIC, QUIET, FakeDesk

NIGHT = "deep-reds"
DAY = 86400


class WakeDesk(FakeDesk):
    def __init__(self):
        super().__init__()
        self.palette = NIGHT
        for m in self.mode_settings.values():
            m["palette"] = NIGHT

    def tune_mode(self, mode, by="you", **kw):
        if "palette" in kw:
            self.palette = kw["palette"]       # one palette for every mode, as the real desk
        super().tune_mode(mode, by=by, **kw)

    def palette_exists(self, pid):
        return pid in (NIGHT, "aurora") or str(pid).startswith("white")


class Waking(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.addCleanup(wait_saved, 10.0)   # (saves land before the folder is cleared)
        self.hour, self.now = 20.0, 20 * 3600.0
        self.house = House(Path(self.dir.name) / "habits.json", lambda: self.hour, clock=lambda: self.now)
        self.desk = WakeDesk()
        self.t = 0.0
        self.play(QUIET, 20)                   # the house has heard it's quiet: Living
        self.assertEqual(self.house.hearing.situation, "quiet")

    def at(self, day: int, hour: float) -> None:
        self.hour, self.now = hour % 24, day * DAY + hour * 3600

    def play(self, kind: dict, seconds: float, step: float = 0.1) -> None:
        f = Features(song=0, **kind)
        for _ in range(int(seconds / step)):
            self.t += step
            self.house.tick(self.t, f, self.desk)

    def night(self, off: tuple, on: tuple) -> None:
        """Lights off at (day, hour), All on at (day, hour)."""
        self.at(*off)
        self.house.switched_off()
        self.at(*on)
        self.house.all_on(self.desk)

    # --- when it's waking up ------------------------------------------------------------------------

    def test_morning_after_a_night_off_wakes_to_a_soft_white(self):
        self.night((0, 23.5), (1, 7.0))
        self.assertEqual(self.desk.palette, WAKE_PALETTE)
        self.assertEqual(self.house.waking, "morning")
        self.assertEqual(self.desk.master, WAKE_START)           # starts low ...
        d = self.house.describe(self.desk)
        self.assertTrue(d["summary"].startswith("Morning: "), d["summary"])
        self.assertTrue(d["waking"])
        self.play(QUIET, 10)
        self.assertTrue(WAKE_START < self.desk.master < SUN_LEVEL, self.desk.master)   # ... rises softly ...
        self.play(QUIET, 30)
        self.assertEqual(self.desk.master, SUN_LEVEL)           # ... into the sun's own curve (16 bars): no master
                                                                # of the house's on top (Peter, 24 Oct)

    def test_not_waking_but_home(self):
        cases = [((1, 7.0), (1, 7.5), "off for half an hour in the morning"),
                 ((1, 6.0), (1, 10.0), "off since after 5 am: out and back, not waking"),
                 ((0, 22.0), (0, 23.5), "evening"),
                 ((1, 0.5), (1, 4.0), "still the night"),
                 ((0, 23.0), (1, 16.0), "after 3 pm")]
        for off, on, why in cases:
            with self.subTest(why):
                self.desk.palette = NIGHT
                self.night(off, on)
                self.assertEqual(self.desk.palette, HOME_PALETTE)      # back to Follows the sun, not waking
                self.assertIsNone(self.house.waking)
                self.assertEqual(self.house.describe(self.desk)["choices"]["palette"]["by"], "house")

    def test_lie_in_still_wakes(self):
        self.night((0, 23.0), (1, 13.0))
        self.assertEqual(self.desk.palette, WAKE_PALETTE)
        self.assertEqual(self.house.waking, "afternoon")

    def test_a_single_light_by_hand_isnt_waking(self):
        self.at(0, 23.0)
        self.house.switched_off()
        self.at(1, 7.0)
        self.house.switched_on()              # (desk.set: one light by hand)
        self.assertEqual(self.desk.palette, NIGHT)

    def test_house_off_never_wakes(self):
        self.house.set_on(False, self.desk)
        self.at(0, 23.0)
        self.house.switched_off()
        self.at(1, 7.0)
        self.house.switched_on(self.desk)
        self.assertEqual(self.desk.palette, NIGHT)

    def test_his_brightness_wins(self):
        self.night((0, 23.0), (1, 7.0))
        self.house.chose("brightness", 40, "living")
        self.play(QUIET, 40)
        self.assertEqual(self.desk.master, WAKE_START)          # the rise stopped where he took over

    def test_music_ends_waking(self):
        self.night((0, 23.0), (1, 7.0))
        self.play(MUSIC, 30)
        self.assertEqual(self.house.hearing.situation, "music")
        self.assertIsNone(self.house.waking)

    # --- learning ---------------------------------------------------------------------------------

    def test_learns_his_wake_up_palette_and_brightness(self):
        for day in range(3):
            self.night((day, 23.0), (day + 1, 7.0 + day * 0.2))
            self.desk.tune_mode("living", palette="white-candle")
            self.house.chose_palette("white-candle")
            self.house.chose("brightness", 50, "living")
            self.assertEqual(self.house.describe(self.desk)["choices"]["palette"]["until"], PALETTE_UNTIL)
        self.night((3, 23.0), (4, 6.5))
        self.assertEqual(self.desk.palette, "white-candle")
        self.assertIn("as you usually wake up", self.house.wake_why)
        self.play(QUIET, 40)
        self.assertEqual(self.desk.master, 50)
        texts = [h["text"] for h in self.house.describe(self.desk)["habits"]]
        self.assertIn("When you wake up in the morning, you usually pick White Candle.", texts)
        self.assertIn(f"When you wake up in the morning, you usually have the lights at about {dimmer.shown(50)}%.", texts)
        self.assertTrue(all(h["now"] for h in self.house.describe(self.desk)["habits"]))
        # Learned for waking only: Living's own morning brightness isn't touched.
        self.assertFalse([r for r in self.house.habits.records if r["ctx"] == "living"])

    def test_a_learned_palette_thats_gone_falls_back(self):
        for day in range(3):
            self.night((day, 23.0), (day + 1, 7.0))
            self.house.chose_palette("my-old-palette")
        self.night((3, 23.0), (4, 7.0))
        self.assertEqual(self.desk.palette, WAKE_PALETTE)

    # --- home ---------------------------------------------------------------------------------------

    def pick(self, pid="aurora"):
        self.desk.tune_mode("living", palette=pid)
        self.house.chose_palette(pid)

    def test_an_evening_switch_on_is_home(self):
        self.night((0, 23.0), (1, 7.0))
        self.play(MUSIC, 30)                                     # waking is over
        self.pick()
        self.night((1, 9.0), (1, 17.5))                          # out for the day, back on after 5 pm
        self.assertEqual(self.desk.palette, HOME_PALETTE)
        self.assertIsNone(self.house.waking)
        self.assertEqual(self.house.describe(self.desk)["choices"]["palette"],
                         {"value": HOME_PALETTE, "name": "White Sun", "by": "house",
                          "why": "Switched on: Follows the sun, the house's own look", "until": None})

    def test_his_pick_holds_until_the_lights_next_come_on(self):
        self.night((0, 23.0), (1, 7.0))
        self.play(MUSIC, 30)
        self.pick()
        self.assertEqual(self.house.describe(self.desk)["choices"]["palette"]["until"], PALETTE_UNTIL)
        for kind in (QUIET, MUSIC, QUIET):                       # what's on changes, the modes with it
            self.play(kind, 40)
        self.at(1, 21.0)
        self.house.decide(self.desk)
        self.assertEqual(self.desk.palette, "aurora")            # his, all along
        self.night((1, 21.5), (1, 21.6))                         # off, then on again
        self.assertEqual(self.desk.palette, HOME_PALETTE)

    def test_never_changes_while_the_lights_are_on(self):
        """Peter, 18 Oct: up until 7 am with music on, nothing should jump to the morning (or evening) look."""
        self.night((0, 23.0), (1, 7.0))
        before = list(self.desk.calls)
        for hour in (12.0, 15.5, 17.5, 19.0, 23.0):              # on all day, through 3 pm and 5 pm, quiet
            self.at(1, hour)
            self.play(QUIET, 2)
        self.house.decide(self.desk)                             # (as at a new song or a change in what's on)
        self.assertEqual(self.desk.palette, WAKE_PALETTE)
        self.assertFalse([c for c in self.desk.calls[len(before):] if c[0] == "tune"])
        self.assertIsNone(self.house.waking)                     # 3 pm: no longer waking, the look stayed

    def test_up_all_night_his_palette_stays_until_they_next_come_on(self):
        self.pick()
        self.play(MUSIC, 30)
        for hour in (23.0, 2.0, 5.0, 7.0, 9.0):                  # the lights never go off: no morning, no home
            self.at(0 if hour > 12 else 1, hour)
            self.play(MUSIC, 2)
        self.house.decide(self.desk)
        self.assertEqual(self.desk.palette, "aurora")
        self.assertIsNone(self.house.waking)
        self.night((1, 9.5), (1, 9.6))                           # (not the morning after a night off: home)
        self.assertEqual(self.desk.palette, HOME_PALETTE)

    def test_his_pick_while_waking_holds_until_the_next_switch_on(self):
        self.night((0, 23.0), (1, 7.0))
        self.pick()
        self.play(QUIET, 10)
        self.assertEqual(self.desk.palette, "aurora")
        self.night((1, 10.0), (1, 19.0))
        self.assertEqual(self.desk.palette, HOME_PALETTE)

    def test_the_next_morning_is_the_morning_look(self):
        self.pick()
        self.night((0, 23.0), (1, 7.0))
        self.assertEqual(self.desk.palette, WAKE_PALETTE)
        self.assertEqual(self.house.waking, "morning")

    def test_let_the_house_decide_again_is_home(self):
        self.night((0, 23.0), (1, 7.0))
        self.play(MUSIC, 30)
        for what in ("palette", None):
            with self.subTest(what=what):
                self.pick()
                self.house.release(self.desk, what)
                self.assertEqual(self.desk.palette, HOME_PALETTE)
                self.assertEqual(self.house.describe(self.desk)["choices"]["palette"]["by"], "house")
        self.pick()
        self.house.release(self.desk, "vibe")                    # letting go of something else: his palette stays
        self.assertEqual(self.desk.palette, "aurora")

    def test_the_house_on_again_is_home(self):
        self.house.set_on(False, self.desk)
        self.pick()
        self.house.set_on(True, self.desk)
        self.assertEqual(self.desk.palette, HOME_PALETTE)

    def test_a_house_pick_isnt_undone_while_on(self):
        """The house's own choices (the morning look he usually wakes to) aren't his picks: a hand-back of
        something else leaves them be."""
        self.night((0, 23.0), (1, 7.0))
        self.house.release(self.desk, None)
        self.assertEqual(self.desk.palette, WAKE_PALETTE)

    def test_release_goes_back_to_the_morning_look(self):
        self.night((0, 23.0), (1, 7.0))
        self.desk.tune_mode("living", palette="aurora")
        self.house.chose_palette("aurora")
        self.house.release(self.desk, "palette")
        self.assertEqual(self.desk.palette, WAKE_PALETTE)


if __name__ == "__main__":
    unittest.main()
