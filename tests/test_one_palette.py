"""One palette for every mode: switching modes keeps it; only picking a palette changes it (no lights contacted)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import desk as desk_mod
from lightdesk.files import wait_saved
from tests.helpers import close_sockets, desk_files



class OnePalette(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name)
        desk_files(self.path)
        for p in (mock.patch.object(desk_mod.listener, "start"), mock.patch.object(desk_mod.listener, "stop")):
            p.start()
            self.addCleanup(p.stop)
        self.desk = self.fresh()

    def fresh(self):
        d = desk_mod.Desk(self.path / "lights.json")
        self.addCleanup(close_sockets, d)
        return d

    def tearDown(self):
        wait_saved(10.0)                    # (saves land before the folder is cleared)
        self.dir.cleanup()

    def shown(self, d=None):
        d = d or self.desk
        return {m: d.mode_settings[m]["palette"] for m in desk_mod.MODES}

    def test_switch_modes_palette_stays(self):
        d = self.desk
        d.set_mode("music")
        d.tune_mode("music", palette="turrell")
        for m in ("living", "music", "living"):
            d.set_mode(m)
            self.assertEqual(d.mode_settings[m]["palette"], "turrell", m)
            self.assertEqual(d.run.engine.palette_name, d.palettes.get("turrell")["name"], m)

    def test_the_house_switching_modes_keeps_it_too(self):
        d = self.desk
        d.tune_mode("living", palette="blue-hour")
        d.give_back(mode="living")                        # (the house runs the show on every light)
        for sit in ("music", "screen", "quiet"):
            d.house.held.clear()
            d.house.hearing.situation = sit
            d.house.decide(d)
            self.assertEqual(d.mode_settings[d.mode]["palette"], "blue-hour", sit)

    def test_picking_on_any_page_changes_the_running_show(self):
        d = self.desk
        d.set_mode("living")
        d.tune_mode("music", palette="homage")            # chosen while looking at the Music page
        self.assertEqual(d.run.engine.palette_name, d.palettes.get("homage")["name"])

    def test_whites(self):
        d = self.desk
        d.tune_mode("music", palette="turrell")
        d.tune_mode("living", palette="white-sun")
        self.assertEqual(self.shown(), {m: "white-sun" for m in desk_mod.MODES})   # every palette in every mode
        d.set_mode("music")                               # Music runs the whites, the music on top
        self.assertTrue(d.run.engine.whites)
        d.set_mode("living")                              # and in Living
        self.assertTrue(d.run.engine.whites)

    def test_unknown_palette_is_ignored(self):
        d = self.desk
        d.tune_mode("music", palette="turrell")
        d.tune_mode("music", palette="no-such-palette")
        self.assertEqual(d.palette, "turrell")

    def test_remembered_across_restarts(self):
        self.desk.tune_mode("living", palette="homage")
        self.desk._save_state_now()
        again = self.fresh()
        again._load_state()
        self.assertEqual(self.shown(again), {m: "homage" for m in desk_mod.MODES})

    def test_older_saved_state_still_loads(self):
        old = {"mode": "music", "mode_settings": {"living": {"palette": "whites"},
                                                  "music": {"palette": "turrell", "vibe": "auto"}}}
        (self.path / "state.json").write_text(json.dumps(old), encoding="utf-8")
        d = self.fresh()
        self.assertEqual(d._load_state(), "music")
        self.assertEqual(self.shown(d), {m: "turrell" for m in desk_mod.MODES})   # the running mode's palette

    def test_older_state_resting_in_living_whites(self):
        old = {"mode": "living", "mode_settings": {"living": {"palette": "whites"},
                                                   "music": {"palette": "turrell", "vibe": "auto"}}}
        (self.path / "state.json").write_text(json.dumps(old), encoding="utf-8")
        d = self.fresh()
        d._load_state()
        self.assertEqual(self.shown(d), {m: "white-sun" for m in desk_mod.MODES})   # Through the day is Follows the sun now
        self.assertEqual(d.colour_palette, "turrell")     # kept as the fallback colour palette

    def test_flow_is_off_by_default(self):
        self.assertFalse(self.desk.mode_settings["music"]["flow"])

    def test_flow_switched_off_once_in_older_saves(self):
        old = {"mode": "music", "mode_settings": {"music": {"palette": "turrell", "vibe": "auto", "lean": "groove",
                                                            "flow": True}}}
        (self.path / "state.json").write_text(json.dumps(old), encoding="utf-8")
        d = self.fresh()
        d._load_state()
        self.assertFalse(d.mode_settings["music"]["flow"])
        d.tune_mode("music", flow=True)                   # turned back on by Peter: it stays on
        d._save_state_now()
        again = self.fresh()
        again._load_state()
        self.assertTrue(again.mode_settings["music"]["flow"])

    def test_deleting_the_palette_in_use(self):
        d = self.desk
        pid = d.save_palette("Mine", ["#ff0000", "#00ff00"])
        d.tune_mode("music", palette=pid)
        d.delete_palette(pid)
        self.assertEqual(self.shown(), {m: desk_mod.MODE_DEFAULTS["music"]["palette"] for m in desk_mod.MODES})

    def test_the_phone_sees_your_palette(self):
        self.desk.tune_mode("music", palette="turrell")
        c = self.desk.snapshot()["house"]["choices"]["palette"]
        self.assertEqual((c["by"], c["value"]), ("you", "turrell"))


if __name__ == "__main__":
    unittest.main()
