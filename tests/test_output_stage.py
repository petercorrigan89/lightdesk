"""The strip translator (lightdesk/translate.py) on the real ws2812-bar profile: the whole-frame power cap (a chase is
never cut, the whole bar stays under WLED's budget, deep colours keep more than pale ones), the white cap judged by the
strip's own profile, and a new strip (the vine) working from a profile alone; the bulbs' dusk handover (the bulb
translator); and that each of the stage's and the translators' rules has one home. No sound, no lights."""
import unittest
from unittest import mock

import numpy as np

from lightdesk import palettes as P
from lightdesk.colournames import COLOURS
from lightdesk.profiles import colour_profiles
from lightdesk import output_stage, perception, translate
from lightdesk.colour import xyz_many
from lightdesk.drivers import WledStrip
from lightdesk.translate import BulbLeds, BulbTranslator, StripTranslator

N = 108
BAR = colour_profiles()["ws2812-bar"]


class Strip(StripTranslator):
    """The strip translator fed bar RGB frames (as WledStrip feeds it: desk colour from the desk's numbers)."""

    def render(self, frame, raw=False):
        return self.drive(frame if raw else xyz_many(np.asarray(frame, dtype=float)), raw)


def renderer(profile=BAR, power_ma=1300) -> Strip:
    return Strip(profile, WledStrip.LEVEL, 55, power_ma, WledStrip.ESP_MA, WledStrip.SPARE_MA)


def ma(levels) -> float:
    """WLED's estimate of the current for these LED levels (as WledStrip sends them, rounded)."""
    levels = np.rint(np.asarray(levels, dtype=float))
    return float(levels.sum()) * 55 / 765 + len(levels)


def palette_colours(pid=None) -> list:
    return [COLOURS[c] for p in P.PALETTES if pid is None or p["id"] == pid for c in p["colours"]]


class PowerCap(unittest.TestCase):
    def test_a_chase_is_never_cut(self):
        r = renderer()
        frame = np.zeros((N, 3))
        frame[40:50] = 255                                       # 10 LEDs at full white
        led, k = r.render(frame)
        np.testing.assert_allclose(k[40:50], 1.0)
        np.testing.assert_allclose(led[40:50], np.tile(r.white(), (10, 1)))

    def test_the_whole_bar_stays_under_budget(self):
        r = renderer()
        for colour in [(255, 255, 255), (190, 210, 255), (255, 40, 170), (0, 255, 60), (255, 0, 0)]:
            led, _ = r.render(np.tile(colour, (N, 1)).astype(float))
            self.assertLessEqual(ma(led), 1300 - WledStrip.ESP_MA - WledStrip.SPARE_MA + N * 3 * 0.5 * 55 / 765,
                                 colour)

    def test_deep_colours_keep_more_than_pale_ones(self):
        r = renderer()
        frame = np.tile([255.0, 255.0, 255.0], (N, 1))
        frame[::2] = (255, 0, 0)                                  # half red, half white: over budget
        led, k = r.render(frame)
        self.assertLess(k[1], 1.0)
        self.assertGreater(k[0], k[1])                            # the red kept more of itself than the white
        self.assertEqual(k[0], 1.0)

    def test_under_budget_nothing_changes(self):
        r = renderer()
        frame = np.tile([170.0, 140.0, 255.0], (N, 1))
        _, k_full = r.render(frame * 0.4)
        np.testing.assert_allclose(k_full, 1.0)

    def test_no_limiter_no_cap(self):
        led, k = renderer(power_ma=0).render(np.full((N, 3), 255.0))
        np.testing.assert_allclose(k, 1.0)

    def test_raw_skips_the_profile_but_not_the_cap(self):
        r = renderer()
        led, _ = r.render(np.full((N, 3), 255.0), raw=True)
        self.assertLessEqual(ma(led), 1300 - WledStrip.ESP_MA - WledStrip.SPARE_MA + N * 3 * 0.5 * 55 / 765)
        led, _ = r.render(np.array([[0.0, 100.0, 0.0]]), raw=True)
        np.testing.assert_allclose(led, [[0.0, 100.0, 0.0]])    # past the profile and LEVEL


class WhiteCap(unittest.TestCase):
    def test_no_palette_colour_shines_past_white_at_its_level(self):
        r = renderer()
        white = float(r.white() @ r.light)
        for c in palette_colours():
            led, _ = r.render(np.tile(c, (10, 1)).astype(float))
            self.assertLessEqual(float(led[0] @ r.light), max(c) / 255 * white + 1e-6, c)

    def test_main_stage_keeps_its_light(self):
        """Batch 1's miss: main-stage colours (pink, cyan, green) keep at least 98% of their light on average."""
        r = renderer()
        kept = [r.render(np.tile(c, (10, 1)).astype(float))[1][0] for c in palette_colours("main-stage")]
        self.assertGreaterEqual(np.mean(kept), 0.98)

    def test_pastels_as_bright_as_main_stage(self):
        """Pale colours aren't pushed below the main stage's light by the white cap (98% at least)."""
        r = renderer()

        def light(c):
            return float(r.render(np.tile(c, (10, 1)).astype(float))[0][0] @ r.light)
        pastels = [c for c in palette_colours() if min(c) >= 0.4 * max(c) and max(c) - min(c) > 20]
        self.assertTrue(pastels)
        main = np.mean([light(c) for c in palette_colours("main-stage")])
        self.assertGreaterEqual(np.mean([light(c) for c in pastels]), 0.98 * main)

    def test_measured_leds_cap_a_colour_brighter_than_white(self):
        """With measured LEDs a colour can out-shine the strip's white; the cap holds it there, by the profile."""
        bulb = colour_profiles()["athom-rgbcct"]
        r = Strip(bulb, 1.0, 55, 0, 0, 0)
        white = float(r.white() @ r.light)
        led, k = r.render(np.array([[0.0, 255.0, 0.0]]))
        self.assertLessEqual(float(led[0] @ r.light), white + 1e-6)


class NewStrip(unittest.TestCase):
    def test_a_vine_is_a_profile(self):
        """A stand-in vine strip: its own profile in lights.json, the same driver and translator, no new code."""
        vine = {"matrix": [[0.9, 0.05, 0.0], [0.0, 0.8, 0.05], [0.0, 0.1, 0.7]]}
        d = WledStrip({"id": "vine", "name": "Vine", "ip": "192.0.2.2", "pixels": 60, "colour": vine}, mock.Mock())
        d._push = mock.Mock(return_value=True)
        d._record = mock.Mock()
        frame = np.tile([255.0, 120.0, 40.0], (60, 1))
        d.send_pixels(xyz_many(frame))                        # (the bar's RGB, as desk colour)
        want = np.rint(np.clip(frame @ np.array(vine["matrix"]).T * WledStrip.LEVEL, 0, 255))
        np.testing.assert_allclose(d.last_frame, want, atol=1)


ATHOM = colour_profiles()["athom-rgbcct"]
FIRE = (255, 120, 30)                                             # a firelight amber


class BulbDusk(unittest.TestCase):
    """The bulbs' dusk handover on the real Athom profile: the white share is a share of light (DUSK_WARM_WHITE 0,
    Peter 27 Nov), the colour is the colour LEDs' own (the pixel lights' fire), and the white fades out under it."""

    def setUp(self):
        self.r = BulbTranslator(ATHOM)

    def mix(self, s, k=3000, level=0.7, r=None):
        t = r or self.r
        return t.leds(t.desk(FIRE), level, under=(k, s))

    def test_the_default_is_firelight(self):
        self.assertEqual(translate.DUSK_WARM_WHITE, 0.0)
        self.assertEqual(self.r.dusk, 0.0)

    def test_dusk_sweep_white_light_is_the_share(self):
        colour = np.asarray(ATHOM.colour(FIRE), dtype=float)
        for i in range(21):
            lit = i / 20
            s = (1 - lit) ** 3
            m = self.mix(s)
            total, white = self.r.light(m), self.r.light(BulbLeds(warm=m.warm, cool=m.cool))
            if s > 0:
                self.assertAlmostEqual(white / total, s, delta=1e-6, msg=lit)
            if s < 1 and max(m[:3]) > 0:                              # the colour part is the fire's own colour
                np.testing.assert_allclose(np.array(m[:3]) / max(m[:3]), colour / colour.max(), atol=1e-9)

    def test_below_the_warm_leds_white_follows_the_share(self):
        for k in (2700, 2400, 1850):
            for s in (0.9, 0.5, 0.125, 0.01):
                m = self.mix(s, k)
                self.assertLessEqual(self.r.light(BulbLeds(warm=m.warm, cool=m.cool)), s * self.r.light(m) + 1e-6, (k, s))
                self.assertEqual(m[4], 0.0, (k, s))                   # never the cool LEDs

    def test_no_step_at_either_end(self):
        np.testing.assert_allclose(self.mix(1.0), self.r.white(3000, 0.7))
        np.testing.assert_allclose(self.mix(1 - 1e-9), self.r.white(3000, 0.7), atol=1e-3)
        np.testing.assert_allclose(self.mix(1e-9)[3:], (0, 0), atol=1e-3)
        np.testing.assert_allclose(self.mix(0.0), (*ATHOM.colour(FIRE), 0, 0))

    def test_the_dial_at_warm_white_is_the_old_drive_mix(self):
        old = BulbTranslator(ATHOM, dusk_warm_white=1.0)
        colour = np.array((*ATHOM.colour(FIRE), 0.0, 0.0))
        for s in (0.7, 0.3, 0.125):
            want = (1 - s) * colour + s * np.array(old.white_leds(3000))
            np.testing.assert_allclose(self.mix(s, r=old), want)
            half = BulbTranslator(ATHOM, dusk_warm_white=0.5)
            np.testing.assert_allclose(self.mix(s, r=half), (np.array(self.mix(s)) + want) / 2)

    def test_the_home_bar_keeps_its_own_floor(self):
        """The home bar's floor is 0.45 (as before the stage), the patterns' 0.5; both 0.35 for a deep palette."""
        seen = perception.Perception([(255, 120, 30), (255, 200, 120)])
        dark = (60, 20, 10)
        self.assertAlmostEqual(seen.lightness(dark, perception.HOME_LIGHTNESS_FLOOR), 0.45)
        self.assertAlmostEqual(seen.lightness(dark), 0.5)

    def test_a_pastel_is_the_colour_leds_alone(self):
        for c in palette_colours():
            m = self.r.leds(self.r.desk(c), 0.8)
            self.assertEqual((m.warm, m.cool), (0.0, 0.0), c)


class OneDecider(unittest.TestCase):
    """Structure: the floors, Purkinje, deep palettes' effect, the tints, and evening out are
    decided in perception alone; the hall's share and dimmer in output_stage alone; the dusk balance and the power cap
    in translate alone (each light's translator). No other module keeps a second copy of any of them."""

    RULES = [
        (r"^\s*(HALL_FLOOR|EMBER)\s*=", "a constant of the stage's"),
        (r"def (path_dim|follow_level|hall_level|dim_output|undim_output|with_warm_base|_white_parts)",
         "a rule of the stage's"),
        (r"^\s*(SOFT_TINT|MOOD_TINT|\w*LIGHTNESS_FLOOR|PURKINJE_\w+|EVEN_GAIN|TINT_STEP|DIM_BELOW)"
         r"\s*=", "a constant of perception's"),
        (r"def (purkinje|deep_amount|_deep|depth|harmonic_mean|coolness|even_gain)\b", "a rule of perception's"),
        (r"deep_amount\(", "deep palettes' effect"),        # (palettes.py asks it for palette flow's night lean)
        (r"min\(0\.8, *to_oklab", "a lightness floor"),
        (r"level\s*<\s*25\b", "Purkinje"),
        (r"^\s*DUSK_WARM_WHITE\s*=", "the translators' dusk balance"),
        (r"/\s*765\b", "the power cap's current model"),
    ]
    PERCEPTION = ("a constant of perception's", "a rule of perception's", "deep palettes' effect", "a lightness floor",
                  "Purkinje")
    OWNER = {"the translators' dusk balance": "translate.py", "the power cap's current model": "translate.py",
             **{what: "perception.py" for what in PERCEPTION}}

    def test_only_the_output_stage_decides(self):
        import re
        from pathlib import Path
        root = Path(output_stage.__file__).parent
        self.assertFalse((root / "hall.py").exists())
        found = []
        for f in sorted(root.glob("*.py")):
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("#")[0]
                for pat, what in self.RULES:
                    if f.name == self.OWNER.get(what, "output_stage.py"):
                        continue
                    if re.search(pat, code) and not (f.name == "palettes.py" and "deep_amount" in pat):
                        found.append(f"{f.name}:{n} {what}: {line.strip()}")
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
