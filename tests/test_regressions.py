"""Bugs found after the Pi move (18 Oct 2026): the real desk, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import re
import unittest
from pathlib import Path

from tests.helpers import DeskCase

ROOT = Path(__file__).resolve().parent.parent


class PaletteOnShow(DeskCase):
    """Saving changes to the palette that's on show, or deleting it, reaches the room at once (an edited colour
    already did). Before, the room kept the old colours until the mode was started again."""

    def colours(self):
        return [tuple(round(c) for c in rgb) for rgb in self.desk.run.engine.colours]

    def test_editing_the_palette_on_show(self):
        pid = self.desk.save_palette("Mine", ["Primary Red (L106)", "Deep Blue (L120)"])
        self.desk.tune_mode("living", palette=pid)
        self.desk.set_mode("living")
        before = self.colours()
        self.desk.save_palette("Mine", ["Primary Red (L106)", "Deep Blue (L120)", "Yellow"], pid)
        self.assertEqual(len(self.colours()), 3, before)
        self.assertEqual(self.colours(), [self.desk.palettes.rgb(c) for c in ("Primary Red (L106)", "Deep Blue (L120)", "Yellow")])

    def test_editing_another_palette_leaves_the_room_alone(self):
        self.desk.set_mode("living")
        before = self.colours()
        self.desk.save_palette("Other", ["Primary Red (L106)", "Deep Blue (L120)"])
        self.assertEqual(self.colours(), before)

    def test_deleting_the_palette_on_show(self):
        pid = self.desk.save_palette("Mine", ["Primary Red (L106)", "Deep Blue (L120)"])
        self.desk.tune_mode("living", palette=pid)
        self.desk.set_mode("living")
        self.desk.delete_palette(pid)
        self.assertNotEqual(self.desk.palette, pid)
        self.assertEqual(self.colours(), [tuple(c) for c in self.desk.palettes.rgbs(self.desk.palette)])


class WebAllOn(unittest.TestCase):
    def test_the_web_pages_all_on_asks_the_desk(self):
        """As the app's button: the mode back on every light (the house deciding), not each light on by hand (which
        took them out of the show, plain white, and held them)."""
        js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        handler = re.search(r'\$\("allOn"\)\.onclick = .*', js).group(0)
        self.assertIn('send({ type: "all_on" })', handler)


if __name__ == "__main__":
    unittest.main()
