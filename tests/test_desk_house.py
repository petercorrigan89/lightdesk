"""The real desk's controls tell the house who chose what (no lights are contacted, nothing is listened to)."""
import json
import unittest
from pathlib import Path

from lightdesk import desk as desk_mod
from lightdesk.audio import Features
from lightdesk.files import wait_saved
from tests.helpers import DeskCase, close_sockets

ROOT = Path(__file__).resolve().parent.parent


class DeskHouse(DeskCase):
    def test_your_mode_is_held_and_learned(self):
        self.desk.house.hearing.situation = "music"
        self.desk.set_mode("living")
        house = self.desk.snapshot()["house"]
        self.assertEqual(house["choices"]["mode"]["by"], "you")
        self.assertEqual(house["choices"]["mode"]["until"], "until the music stops")
        self.assertEqual(self.desk.house.habits.records[-1]["what"], "mode")
        json.dumps(self.desk.snapshot())      # everything in it can go to the phone

    def test_house_changes_arent_yours(self):
        self.desk.give_back(mode="music")      # the house's Music on every light
        self.desk.house.hearing.situation = "quiet"
        self.desk.house.decide(self.desk)
        self.assertEqual(self.desk.mode, "living")
        self.assertEqual(self.desk.snapshot()["house"]["choices"]["mode"]["by"], "house")
        self.assertEqual(self.desk.house.habits.records, [])

    def test_master_to_zero_is_off(self):
        self.desk.set_master(0)
        self.assertTrue(self.desk.snapshot()["house"]["off"])
        self.desk.set_master(40)
        self.assertFalse(self.desk.house.off)
        self.assertEqual(self.desk.snapshot()["house"]["choices"]["brightness"]["by"], "you")

    def test_every_light_off_by_hand_is_off(self):
        self.desk.set(self.desk._all_ids(), on=False)
        self.assertTrue(self.desk.house.off)

    def test_palette_and_vibe_are_yours(self):
        self.desk.tune_mode("music", vibe="chill")
        self.assertEqual(self.desk.house.choices["vibe"]["by"], "you")
        self.desk.house_release()
        self.assertNotIn("vibe", self.desk.house.held)

    def test_house_switch(self):
        self.desk.house_auto(False)
        self.assertFalse(self.desk.snapshot()["house"]["on"])
        self.assertFalse(self.desk._state_dict()["house_on"])
        self.desk.house.tick(1.0, Features(), self.desk)

    def _overnight(self):
        """Lights off at 11 pm with a colour palette, back on with All on at 7 am."""
        self.desk.tune_mode("living", palette="velvet-bloom")
        clock = {"t": 23 * 3600.0}
        self.desk.house.clock = lambda: clock["t"]
        self.desk.house.hour_fn = lambda: (clock["t"] / 3600) % 24
        self.desk.house.hearing.situation = "quiet"
        self.desk.set(self.desk._all_ids(), on=False)
        clock["t"] = (24 + 7) * 3600.0
        return clock

    def test_all_on_wakes_up_with_the_house_on(self):
        self._overnight()
        self.desk.all_on()
        self.assertEqual(self.desk.palette, "white-sun")
        self.assertEqual(self.desk.mode, "living")
        self.assertTrue(self.desk.mode_whole())                   # every light back in the show
        house = self.desk.snapshot()["house"]
        self.assertTrue(house["waking"])
        self.assertEqual(house["choices"]["palette"]["by"], "house")
        self.assertTrue(house["summary"].startswith("Morning: Follows the sun"), house["summary"])
        self.assertNotIn("evening_palette", self.desk._state_dict())   # (last night's palette doesn't come back now)
        json.dumps(self.desk.snapshot())

    def test_an_evening_switch_on_is_follows_the_sun(self):
        """Peter, 9 Nov 2026: Follows the sun is home. His palette holds while the lights are on, and the next time
        they come on after being off (All on, the power button, the widget) it's Follows the sun again."""
        d, clock = self.desk, {"t": 19 * 3600.0}
        d.house.clock = lambda: clock["t"]
        d.house.hour_fn = lambda: (clock["t"] / 3600) % 24
        d.house.hearing.situation = "quiet"
        d.tune_mode("living", palette="velvet-bloom")              # his pick
        self.assertEqual(d.snapshot()["house"]["choices"]["palette"]["until"], "until the lights next come on")
        d.set(d._all_ids(), on=False)
        clock["t"] += 600
        d.all_on()
        self.assertEqual(d.palette, "white-sun")
        self.assertEqual(d.snapshot()["house"]["choices"]["palette"]["by"], "house")
        self.assertTrue(d.mode_whole())

    def test_all_on_with_the_house_off_is_as_before(self):
        self.desk.house_auto(False)
        self._overnight()
        self.desk.set_mode("living")
        self.desk.set(self.desk._all_ids(), on=False)
        self.desk.all_on()
        self.assertEqual(self.desk.palette, "velvet-bloom")
        self.assertTrue(self.desk.mode_whole())

    def _lamps(self):
        from lightdesk.drivers import WispDriver
        return [l for l in self.desk.lights.values() if isinstance(l.driver, WispDriver)]

    def test_all_on_after_all_off_switches_every_light_on(self):
        """All off switches each light off; All on must switch them on again, not only start the mode: the lamps
        stayed dark, and the phone showed every light off (Home's button stuck on All on)."""
        for house_on in (True, False):
            with self.subTest(house_on=house_on):
                self.desk.house_auto(house_on)
                self.desk.set_mode("living")
                self.desk.set(self.desk._all_ids(), on=False)          # All off
                self.desk.all_on()
                self.assertTrue(self.desk.mode_whole())
                self.assertTrue(all(l["on"] for l in self.desk.snapshot()["lights"]))
                for lamp in self._lamps():
                    self.assertTrue(self.desk.boss.lamp_palette(lamp, self.desk.boss.output(lamp)).any())

    def test_all_on_after_brightness_to_zero(self):
        self.desk.set_master(60)
        self.desk.set_master(0)
        self.desk.all_on()
        self.assertEqual(self.desk.master, 60)
        self.assertFalse(self.desk.house.off)

    def test_off_since_survives_a_restart(self):
        self._overnight()
        state = self.desk._state_dict()
        self.assertEqual(state["house_off_since"], 23 * 3600.0)
        self.assertTrue(wait_saved(5))       # (the desk's own saves land first)
        self.desk.state_path.write_text(json.dumps(state), encoding="utf-8")
        again = desk_mod.Desk(self.desk.config_path)
        self.addCleanup(close_sockets, again)
        again._load_state()
        self.assertEqual(again.house.off_since, 23 * 3600.0)
        again.house.switched_off()                                # start(): the lights were off
        self.assertEqual(again.house.off_since, 23 * 3600.0)      # still since 11 pm, not since the restart


if __name__ == "__main__":
    unittest.main()
