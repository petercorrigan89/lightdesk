"""Colour names: one way a name becomes a colour (colournames.resolve), and an unknown name is logged and shown as
the night-safe amber, never a silent white or a silent drop."""
import tempfile
import unittest
from pathlib import Path

from lightdesk.colour import from_kelvin
from lightdesk.colournames import COLOURS, NIGHT_SAFE, WHITE_LOOK_KELVIN, UnknownColour, known, resolve
from lightdesk.palettes import PaletteStore


class ResolveTest(unittest.TestCase):
    def test_library_colours_come_back_byte_for_byte(self):
        for name, rgb in COLOURS.items():
            self.assertEqual(resolve(name).to_rgb(rounded=True), tuple(rgb), name)

    def test_his_own_colours_then_the_white_looks(self):
        self.assertEqual(resolve("Mine", {"Mine": (10, 200, 30)}).to_rgb(rounded=True), (10, 200, 30))
        only_white = next(n for n in WHITE_LOOK_KELVIN if n not in COLOURS)
        self.assertEqual(resolve(only_white), from_kelvin(WHITE_LOOK_KELVIN[only_white]))
        self.assertTrue(known(only_white))

    def test_an_unknown_name_raises(self):
        for name in ("No such colour", None, 3):
            with self.assertRaises(UnknownColour):
                resolve(name)
            self.assertFalse(known(name))

    def test_night_safe_is_dim_and_warm(self):
        for r, g, b in NIGHT_SAFE:
            self.assertGreater(r, g)
            self.assertGreater(g, b)


class StoreFallbackTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = PaletteStore(Path(self.dir.name) / "palettes.json")

    def tearDown(self):
        self.dir.cleanup()

    def test_unknown_name_is_logged_and_shown_night_safe(self):
        with self.assertLogs("lightdesk", "WARNING") as logs:
            self.assertEqual(self.store.rgb("No such colour"), NIGHT_SAFE[0])
            self.store.rgb("No such colour")
        self.assertEqual(len(logs.records), 1)          # once a name, however often it's asked for

    def test_a_palette_drops_an_unknown_name_out_loud(self):
        with self.assertLogs("lightdesk", "WARNING"):
            self.assertEqual(self.store._colours({"colours": ["Candle", "Gone"]}), ["Candle"])


if __name__ == "__main__":
    unittest.main()
