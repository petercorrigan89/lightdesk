"""Follows the sun's handover between daylight white and firelight glides on the bulbs (25 Nov 2026: after sunset
"the house went suddenly from daylight-like to quite dim and cold").

The cause: at 3000 K a bulb went in one frame from its white LEDs to its colour LEDs alone (a flame), and the white
LEDs give about 50x the colour LEDs' light, so the bulb dropped about 50x at once, evening and morning. Now the
white LEDs fade out under the fire's colour as the room becomes firelit (Engine.white_under), and the bulb's light
glides. Its two ends are as before: all white before the fire, all fire once firelit."""

import unittest

from lightdesk import fire, sun
from lightdesk.boss import Boss
from lightdesk.drivers import WledE131SunBulb
from lightdesk.engine import Engine
from tests.helpers import PLACE
from tests.test_e131 import Sock

ATHOM = {"matrix": [[1, 0, 0], [0.011, 0.266, 0], [0, 0, 0.35]], "white_leds": [2810, 4910]}
# The bulb's light at 255 per channel, as the camera saw it (calibration 20261125, camera Y): red, green, blue, the
# warm white, the cool white.
SEEN = (237, 3631, 724, 52019, 65054)
MOUNTS = {"c": "ceiling", "w": "wall", "f": "floor", "t": "table"}


class Handover(unittest.TestCase):
    def setUp(self):
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        self.rise, self.set = sun.sun_times()          # (today: the engine's fire runs on today's sun)
        self.hour = 12.0
        ids = list(MOUNTS)
        self.e = Engine({i: k for k, i in enumerate(ids)}, {i: (k / 4, 0.5) for k, i in enumerate(ids)}, MOUNTS,
                        None, lambda: self.hour, 0.0)
        self.e.configure(mode="living", whites=True, white_look="white-sun", now=0.0)
        self.e131 = WledE131SunBulb({"name": "B", "driver": "wled", "ip": "192.0.2.30", "protocol": "e131",
                                     "dmx_mode": 5, "colour": ATHOM}, sock=Sock())

    def output(self, lid, hour):
        """The bulb's Output at this hour, held still (no flicker), as the boss makes it (Desk._sun_step)."""
        self.hour = hour
        rgb, level, kelvin, flame = self.e.steady(lid)
        return Boss.look_output(rgb, kelvin, flame, level, self.e.white_under(lid))

    def seen(self, out):
        """The light the bulb gives for an output, as the camera sees it."""
        r, g, b, warm, cool = self.e131.mix(out)
        return (r * SEEN[0] + g * SEEN[1] + b * SEEN[2] + warm * SEEN[3] + cool * SEEN[4]) / 255

    def sweep(self, start, end, lid):
        """Lightness (cube root of the light, as the eye sees it, 1 the brightest) minute by minute."""
        ys = [self.seen(self.output(lid, start + m / 60)) for m in range(round((end - start) * 60) + 1)]
        top = max(ys) or 1                          # (a light the scene keeps off: 0 all along)
        return [(y / top) ** (1 / 3) for y in ys]

    def test_flame_is_a_float_at_every_hour(self):
        """steady's flame is 1.0 or 0.0, a float like Output.flame, lit or dark, firelit or not."""
        for hour in (0.0, 6.0, 12.0, self.set, self.set + 1, 22.0):
            self.hour = hour
            for lid in MOUNTS:
                flame = self.e.steady(lid)[3]
                self.assertIs(type(flame), float, f"{lid} at {hour}")
                self.assertIn(flame, (0.0, 1.0))

    def assertGlides(self, start, end):
        for lid in ("c", "w", "f", "t"):
            ls = self.sweep(start, end, lid)
            step = max(abs(b - a) for a, b in zip(ls, ls[1:]))
            # Gliding over the handover's ~50 minutes is about 0.02 a minute; the old switch dropped ~0.6 at once.
            self.assertLess(step, 0.05, f"{lid}: lightness jumps {step:.2f} in a minute")

    def test_the_evening_glides(self):
        self.assertGlides(self.set - 0.5, self.set + 2.5)

    def test_the_morning_glides(self):
        self.assertGlides(self.rise - 2.5, self.rise + 1.0)

    def test_its_ends_are_as_before(self):
        """Before the fire: the white LEDs alone at the sun's kelvin. Once firelit: the fire's colour alone."""
        for lid in MOUNTS:
            day = self.output(lid, self.set - 1.0)
            self.assertIsNone(day.rgb)
            self.assertIsNotNone(day.kelvin)
            self.assertIsNone(day.under)
            night = self.output(lid, self.set + 3.0)
            self.assertEqual(fire.look_state(self.set + 3.0)[1], 1.0)
            self.assertIsNone(night.kelvin)
            self.assertIsNone(night.under)
            self.assertIsNotNone(night.rgb)

    def test_the_white_fades_as_the_fire_comes_in(self):
        shares = []
        for m in range(0, 180):
            h = self.set - 0.5 + m / 60
            lit = fire.look_state(h)[1]
            under = self.output("c", h).under
            if 0 < lit < 1:
                self.assertIsNotNone(under)
                self.assertAlmostEqual(under[1], (1 - lit) ** 3)
                shares.append(under[1])
            else:
                self.assertIsNone(under)
        self.assertGreater(len(shares), 20)
        self.assertEqual(shares, sorted(shares, reverse=True))

    def test_a_warm_white_before_the_fire_stays_on_the_white_leds(self):
        """Before the fire comes (lit 0) with the sun's white already under 3000 K, white() leaves the light to the
        colour LEDs; it used to get no white share either, so it showed its colour LEDs alone (about 50x dimmer) and
        jumped to all white the moment the fire started. Now it's all white (share 1) until then."""
        self.e._fire = lambda: (0.0, 0.0)
        for kelvin, white, under in ((2800, None, (2800, 1.0)), (3500, 3500, None)):
            self.e.home_base = lambda lid, k=kelvin: (0.5, k)
            self.assertEqual(self.e.white("c"), white)
            self.assertEqual(self.e.white_under("c"), under)
        self.e.home_base = lambda lid: (0.5, 2800)
        self.e._fire = lambda: (1e-4, 0.0)
        self.assertAlmostEqual(self.e.white_under("c")[1], 1.0, places=3)     # just after: the same, no jump
        self.e._fire = lambda: (1.0, 0.0)
        self.assertIsNone(self.e.white_under("c"))                          # all fire

    def test_theatre_glides_too(self):
        """Under a sun look Theatre's lamps follow the sun's white too (scenes.theatre_targets), so they hand over
        the same way."""
        self.e.configure(mode="theatre", scene="casual", now=0.0)
        self.assertGlides(self.set - 0.5, self.set + 2.5)

    def test_other_lights_ignore_it(self):
        """Only the bulbs have white LEDs under a colour: a colour output with a share is the same colour to the
        others (the bar and lamps show rgb)."""
        out = self.output("c", self.set + 0.4)
        self.assertIsNotNone(out.under)
        self.assertIsNotNone(out.rgb)


if __name__ == "__main__":
    unittest.main()
