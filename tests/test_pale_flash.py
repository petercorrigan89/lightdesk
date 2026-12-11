"""A paler-colour flash (10 Nov 2026): an accent (a peak's hit, a drop) lifts each light towards a paler version of
its own colour, not white (Peter likes flashes when they fit, hates the classic white strobe). It counts against the
flash guard's three a second, and doesn't show when the guard is full.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import math
import unittest
from types import SimpleNamespace

from lightdesk.colour import paler, to_oklab, xyz_many
from lightdesk.engine import PALE_FLASH, Show
from lightdesk.safety import FlashLimit
from tests.helpers import DeskCase
from tests.test_theatre_music import music

MAGENTA = tuple(xyz_many((255, 0, 255))[0])      # (desk colour, XYZ: what the flash limit is handed)
COLOURS = [(230, 20, 60), (40, 90, 255), (255, 140, 0), (120, 0, 200), (0, 200, 120)]


def chroma_hue(rgb):
    _, a, b = to_oklab(rgb)
    return math.hypot(a, b), math.degrees(math.atan2(b, a))


class Paler(unittest.TestCase):
    def test_lighter_softer_same_hue_never_white(self):
        for rgb in COLOURS:
            p = paler(rgb, 1.0)
            self.assertGreater(to_oklab(p)[0], to_oklab(rgb)[0] + 0.05, rgb)
            c0, h0 = chroma_hue(rgb)
            c1, h1 = chroma_hue(p)
            self.assertLess(c1, c0, rgb)
            self.assertGreater(c1, 0.3 * c0, f"{rgb} keeps its colour (not white)")
            self.assertLess(abs((h1 - h0 + 180) % 360 - 180), 8, f"{rgb} keeps its hue")

    def test_eases_with_the_amount(self):
        rgb = (230, 20, 60)
        self.assertEqual(paler(rgb, 0), tuple(float(c) for c in rgb))
        L = [to_oklab(paler(rgb, a / 10))[0] for a in range(11)]
        self.assertTrue(all(b > a for a, b in zip(L, L[1:])))


class FakeEngine:
    def __init__(self, pale):
        self.pale = {}
        self._pale = pale
        self.flash = FlashLimit()
        self.director = SimpleNamespace(cues=SimpleNamespace(accent_t=1.0, accent_now=0.0))

    def update(self, now, f):
        pass

    def output(self, light_id, now, lead=0.0):
        self.pale[light_id] = self._pale
        return (230, 20, 60), 50.0


class ShowAppliesIt(unittest.TestCase):
    def test_lifted_when_the_guard_has_room(self):
        rgb, level = Show(FakeEngine(0.7), 0.0).output("a", 1.0, 0.0)
        self.assertEqual(rgb, paler((230, 20, 60), 0.7))      # unrounded: the driver rounds once, at its wire
        self.assertEqual(level, 50.0)

    def test_not_lifted_without_an_accent(self):
        rgb, _ = Show(FakeEngine(0.0), 0.0).output("a", 1.0, 0.0)
        self.assertEqual(rgb, (230, 20, 60))

class InTheShow(DeskCase):
    def start(self, palette):
        self.desk.tune_mode("music", palette=palette)
        self.desk.set_mode("music")
        self.skip_glide()
        eng = self.desk.run.engine
        lid = next(i for i in sorted(self.desk.run_lights) if i not in eng.echo)
        t = 0.0
        while t < 4.0:
            eng.update(t, music(t))                               # (the frame moves the world model on: Desk.begin_frame)
            self.desk.run.output(lid, t, 0.0)
            t += 1 / 15
        eng.director.cues.accent_now = 1.0
        eng.output(lid, t)
        return eng.pale.get(lid, 0.0)

    def test_colour_palettes_flash_paler(self):
        self.assertAlmostEqual(self.start("warm-and-cool"), PALE_FLASH, delta=0.05)

    def test_deep_palettes_stay_deep(self):
        self.assertLess(self.start("deep-reds-purples"), 0.05)


if __name__ == "__main__":
    unittest.main()
