"""A desk restart doesn't flash the lamps white (Peter, 9 Nov 2026: about a second of white on a restart).

The cause: resuming the show glides every light in from what it shows. The bulbs say what they show; the lamps
can't, so they glided from their own setting (white, 2700 K, unused since the show took them) while really still
showing the show's palette (Lamp OS holds a paint for a minute or more). They now take the show's palette as it is.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import unittest

import numpy as np

from lightdesk.colour import rgb_many
from lightdesk.drivers import Output
from tests.helpers import DeskCase


def near_white(rgb) -> bool:
    return max(rgb) > 40 and min(rgb) / max(rgb) > 0.6


class LampsOnRestart(DeskCase):
    def resume(self, shown=None, frames=None):
        d = self.desk
        lamps = d.lights["lamps"]
        lamps.state.on, lamps.state.mode, lamps.state.kelvin, lamps.state.brightness = True, "white", 2700, 100
        d._resume_lights = None
        d._resume_show("living", shown or {}, frames)
        return d, lamps

    def palette(self, d, lamps):
        return [tuple(round(c) for c in rgb) for rgb in rgb_many(d.boss.lamp_palette(lamps, d.boss.output(lamps)))]

    def test_the_lamps_go_straight_to_the_shows_palette(self):
        d, lamps = self.resume()
        self.assertIn("lamps", d.run_lights)
        d.run.start -= 0.4                                    # early in the glide, as the wisp comes up
        early = self.palette(d, lamps)
        self.skip_glide()
        self.assertEqual(early, self.palette(d, lamps))
        if not all(near_white(c) for c in early):            # (Living's own look may be a white)
            self.assertFalse(any(near_white(c) for c in early), early)

    def test_bulbs_still_glide_from_what_they_said(self):
        said = Output(True, 30, rgb=(255, 0, 0))
        d, _ = self.resume({"ceiling1": said})
        self.assertEqual(d.run_from["ceiling1"], said)

    def test_a_bulb_glides_on_from_what_it_was_read_showing(self):
        """26 Nov audit: a restart never snaps. A bulb read showing something (its held last frame) glides from
        exactly that to the show, whatever its own setting is."""
        said = Output(True, 30, rgb=(0, 0, 255))
        d, _ = self.resume({"ceiling1": said})
        bulb = d.lights["ceiling1"]
        bulb.state.mode, bulb.state.kelvin = "white", 2700           # its own setting: never where it starts
        first = d.boss.output(bulb)
        self.assertLess(abs(first.brightness - said.brightness), 3, first)
        self.assertGreater(first.rgb[2], 200, first)                  # still the blue it was read showing
        self.skip_glide()
        last = d.boss.output(bulb)
        self.assertNotEqual(first, last)                             # ... and it moves on to the show

    def test_a_light_that_wasnt_read_has_nothing_to_glide_from(self):
        """A light counts as shown only when it has really been read: one that wasn't takes the show as it is."""
        d, _ = self.resume({"ceiling2": Output(True, 30, rgb=(0, 0, 255))})
        self.assertIn("ceiling1", d.run_lights)
        self.assertNotIn("ceiling1", d.run_from)
        self.assertNotIn("ceiling1", d.run_from_frames)

    def test_the_bar_glides_from_the_pixels_it_was_read_showing(self):
        bar = self.desk.lights["bar"]
        pixels = np.tile([10.0, 20.0, 200.0], (bar.profile.pixels, 1))
        d, _ = self.resume({"bar": Output(True, 50, rgb=(10, 20, 200))}, {"bar": pixels})
        self.assertIn("bar", d.run_lights)
        np.testing.assert_array_equal(d.run_from_frames["bar"], pixels)

    def test_a_stale_pattern_isnt_kept_for_a_light_read_without_one(self):
        d = self.desk
        d.run_from_frames["bar"] = np.zeros((d.lights["bar"].profile.pixels, 3))   # left from an earlier glide
        d, _ = self.resume({"bar": Output(True, 50, rgb=(10, 20, 200))})
        self.assertIn("bar", d.run_from)
        self.assertNotIn("bar", d.run_from_frames)

    def test_lamps_that_said_what_they_show_glide_from_it(self):
        said = Output(True, 30, rgb=(0, 0, 255))
        d, _ = self.resume({"lamps": said})
        self.assertEqual(d.run_from["lamps"], said)


if __name__ == "__main__":
    unittest.main()
