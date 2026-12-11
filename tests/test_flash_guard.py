"""The flash guard (output_stage.FlashGuard) on what each real light shows: every device type of the repo's lights
(bulbs, the bar, the lamps), built as the desk builds them, measured after colour translation (Driver.seen), the
last thing before the wire. No network: every driver gets a fake socket or none, nothing is sent. (COL-01, -03, -04,
-06 of the 3 Dec review.)"""
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from lightdesk import housefiles, profiles
from lightdesk.colour import DeskColour, xyz_many
from lightdesk.drivers import Output, WispDriver, WledE131SunBulb, WledStrip, wled_pwm_light
from lightdesk.output_stage import DIM_STEPS, TOLERANCE, FlashGuard
from lightdesk.safety import STEP, FlashLimit
from lightdesk.translate import desk_seen, wire_rows
from tests.helpers import FixedLimit

ROOT = Path(__file__).resolve().parent.parent

BLUE = (0.0, 0.0, 255.0)
WHITE_RGB = (255.0, 255.0, 255.0)
RED = (255.0, 0.0, 0.0)
GREEN = (0.0, 255.0, 0.0)
TICK = 0.1                      # 10 changes a second: well past the limit of 3


class _Sock:
    def sendto(self, data, addr):
        return len(data)


def _registry() -> dict:
    return {p.id: p for p in profiles.load(housefiles.path("lights.json"))}


def light(kind: str):
    """A light of the repo as the desk builds it (its lights.json entry, colour profile and channels), with a fake
    socket: kind is "bulb", "bar" or "lamps"."""
    reg = _registry()
    if kind == "bulb":
        p = next(p for p in reg.values() if p.driver is WledE131SunBulb)
        drv = WledE131SunBulb(dict(p.cfg), sock=_Sock())
    elif kind == "bar":
        p = reg["bar"]
        drv = WledStrip(dict(p.cfg), _Sock())
    else:
        p = reg["lamps"]
        drv = WispDriver(dict(p.cfg))
    return SimpleNamespace(id=p.id, profile=p, driver=drv, last_sent=None)


def desk_rows(rgb, n: int) -> np.ndarray:
    """n rows of desk colour (XYZ) for a bar rgb colour at full."""
    return np.tile(xyz_many(np.asarray([rgb], dtype=float))[0], (n, 1))


def seen_y(lt, out, frame=None) -> np.ndarray:
    return np.asarray(lt.driver.seen(out, frame, False)[0], dtype=float)


def flashes(levels: list[np.ndarray], window: float = 1.0) -> int:
    """The most flashes any one row makes in any second, from a list of per-tick levels (percent of white): a flash
    is a rise of at least STEP from the trough before it, as safety.FlashLimit counts them; the guard must keep it
    to 3."""
    lv = np.asarray(levels, dtype=float)
    per = max(1, int(round(window / TICK)))
    worst = 0
    for r in range(lv.shape[1]):
        rises, rising, low, high = [], False, lv[0, r], lv[0, r]
        for i, v in enumerate(lv[:, r]):
            if rising:
                high = max(high, v)
                if v <= high - STEP:
                    rising, low = False, v
            else:
                low = min(low, v)
                if v >= low + STEP:
                    rising, high = True, v
                    rises.append(i)
        for a in rises:
            worst = max(worst, sum(a <= b < a + per for b in rises))
    return worst


ON_BLUE = Output(on=True, brightness=100, rgb=BLUE, exact=100.0)
ON_WHITE = Output(on=True, brightness=100, kelvin=4000, exact=100.0)   # a bulb's white: its white LEDs


def own(levels, full: float) -> list[np.ndarray]:
    """Levels (percent of the light's white) as a percent of the most one colour can show (full, percent of white):
    the scale a full on/off of that colour is judged on (safety.DARK)."""
    return [np.asarray(lv, dtype=float) * 100.0 / full for lv in levels]


OFF = Output(on=False, brightness=1)


def is_blue(out) -> bool:
    return out.rgb is not None and np.allclose(out.rgb, BLUE)


class Bulb(unittest.TestCase):
    """A bulb: its light as its translator drives it, white LEDs and all."""

    def setUp(self):
        self.guard, self.lt = FlashGuard(FlashLimit()), light("bulb")

    def run_strobe(self, a, b, ticks=40):
        levels = []
        for i in range(ticks):
            out = self.guard.apply(self.lt, i * TICK, a if i % 2 == 0 else b, None, False)[0]
            self.lt.last_sent = out
            levels.append(100 * seen_y(self.lt, out))
        return levels

    def test_blue_white_strobe_is_held(self):
        """Blue to white is most of a bulb's light: a strobe of it passes no more than 3 flashes a second."""
        self.assertGreater(100 * (seen_y(self.lt, ON_WHITE)[0] - seen_y(self.lt, ON_BLUE)[0]), STEP)
        self.assertLessEqual(flashes(self.run_strobe(ON_BLUE, ON_WHITE)), 3)

    def test_on_off_strobe_is_held(self):
        off = Output(on=False, brightness=1)
        self.assertLessEqual(flashes(self.run_strobe(ON_WHITE, off)), 3)

    def test_blue_on_off_is_held(self):
        """Peter, 3 Dec ("Yes, catch them"): a full on/off is a flash whatever its colour. Saturated blue is under
        1% of a bulb's white, so on the white share alone it never counted; judged on blue's own scale it is held to
        3 a second. Regression: failed before the full on/off rule."""
        full = 100 * seen_y(self.lt, ON_BLUE)[0]
        self.assertLess(full, STEP)                                # under a step of the bulb's white
        self.assertLessEqual(flashes(own(self.run_strobe(ON_BLUE, OFF), full)), 3)

    def test_rgb_white_on_off_is_held(self):
        """RGB white on a Sun bulb goes out on its colour LEDs only, about 4% of the bulb's white: its on/off is a
        full on/off, held like any other. Regression: failed before the full on/off rule."""
        on = Output(on=True, brightness=100, rgb=WHITE_RGB, exact=100.0)
        full = 100 * seen_y(self.lt, on)[0]
        self.assertLess(full, STEP)
        self.assertLessEqual(flashes(own(self.run_strobe(on, OFF), full)), 3)

    def test_fast_change_between_lit_colours_stays_allowed(self):
        """The full on/off rule leaves fades between colours to the white-share rule: blue to magenta and back,
        10 times a second, is a small change in the bulb's light (its trough is blue, lit far above DARK), so every
        tick goes out untouched. Neither colour is a saturated red, so the red rule stays out of it."""
        magenta = Output(on=True, brightness=100, rgb=(255.0, 0.0, 255.0), exact=100.0)
        rise = 100 * (seen_y(self.lt, magenta)[0] - seen_y(self.lt, ON_BLUE)[0])
        self.assertLess(rise, STEP)
        for i in range(40):
            want = ON_BLUE if i % 2 == 0 else magenta
            out = self.guard.apply(self.lt, i * TICK, want, None, False)[0]
            self.lt.last_sent = out
            self.assertIs(out, want, f"tick {i}")

    def test_steady_light_untouched(self):
        for i in range(10):
            self.assertIs(self.guard.apply(self.lt, i * TICK, ON_WHITE, None, False)[0], ON_WHITE)

    def test_raw_strobe_held_and_raw_dropped(self):
        """A colour test's raw levels strobing: held like any light, and what's held goes out as desk colour, never
        calibration levels past the limit."""
        hi = replace(ON_WHITE, raw=(255, 255, 255, 255, 255))
        lo = replace(ON_WHITE, raw=(0, 0, 10, 0, 0))
        held = 0
        levels = []
        for i in range(30):
            out, _, raw = self.guard.apply(self.lt, i * TICK, hi if i % 2 == 0 else lo, None, True)
            if out.raw is None:
                held += 1
                self.assertFalse(raw)
            levels.append(100 * seen_y(self.lt, out))
        self.assertGreater(held, 0)
        self.assertLessEqual(flashes(levels), 3)

    def test_red_judged_on_the_bulb(self):
        """COL-06: red changes counted on the colour the bulb really shows (its own profile): a saturated red
        strobe at a level too small to be a general flash is still held. Regression: the red rule's "visibly lit"
        floor is judged on how lit the bulb is for that colour, not on its share of white (red at 30% gives under 1%
        of the bulb's white, so it never counted)."""
        red = Output(on=True, brightness=30, rgb=RED, exact=30.0)
        green = Output(on=True, brightness=30, rgb=GREEN, exact=30.0)
        shown = []
        for i in range(30):
            out = self.guard.apply(self.lt, i * TICK, red if i % 2 == 0 else green, None, False)[0]
            self.lt.last_sent = out
            shown.append(out.rgb == RED or (out.rgb is not None and out.rgb[0] > out.rgb[1]))
        changes = sum(a != b for a, b in zip(shown, shown[1:]))
        self.assertLessEqual(changes, 3 * 3 + 1)   # 3 seconds, at most 3 changes each (+1 at the window edge)

    def test_held_colour_restores_what_was_shown(self):
        """Regression: a second held tick restores the colour the bulb really showed, not one the limit never
        let out."""
        guard, lt = self.guard, self.lt
        for i in range(8):                          # use up the flashes on a blue/white strobe
            lt.last_sent = guard.apply(lt, i * TICK, ON_BLUE if i % 2 == 0 else ON_WHITE, None, False)[0]
        out = guard.apply(lt, 8 * TICK, ON_WHITE if is_blue(lt.last_sent) else ON_BLUE, None, False)[0]
        lt.last_sent = out
        out2 = guard.apply(lt, 9 * TICK, ON_WHITE if is_blue(out) else ON_BLUE, None, False)[0]
        shown2 = np.asarray(lt.driver.seen(out2, None, False)[1], dtype=float)[0]
        np.testing.assert_allclose(guard._shown[lt.id][0], shown2, atol=2.0)


    def test_held_colour_after_dark_restores_the_last_lit_output(self):
        """Regression: a colour held back after the bulb went dark restores the last output it let out, not the
        colour it showed re-sent as desk colour (that went through the bulb's profile twice)."""
        lt = self.lt
        red = Output(on=True, brightness=60, rgb=RED, exact=60.0)
        guard = FlashGuard(FixedLimit(lambda lid, now, colour, level: (colour, level)))
        guard.apply(lt, 0.0, red, None, False)
        shown_red = tuple(np.asarray(lt.driver.seen(red, None, False)[1], dtype=float)[0])
        lt.last_sent = Output(on=False, brightness=1)
        guard.limit.rule = lambda lid, now, colour, level: (shown_red, level)        # the red held
        out = guard.apply(lt, 0.1, Output(on=True, brightness=60, rgb=GREEN, exact=60.0), None, False)[0]
        self.assertEqual(out.rgb, RED)

    def test_held_colour_after_a_raw_hold_is_sent_as_desk_colour(self):
        """Regression (PR #23 audit): a colour held back right after a colour test's raw hold restores the colour it
        showed as desk colour. The raw output's rgb is raw LED levels (colourtest.raw_output), not desk colour:
        re-sent as desk colour it went through the bulb's profile a second time and showed another colour."""
        lt = self.lt
        p = lt.profile
        levels = tuple({"red": 40, "green": 0, "blue": 200}.get(c, 0) for c in p.channels)
        rgb = tuple(levels[p.channels.index(c)] for c in ("red", "green", "blue"))
        held = Output(True, 100, rgb=rgb, exact=100.0, raw=levels)
        guard = FlashGuard(FixedLimit(lambda lid, now, colour, level: (colour, level)))
        lt.last_sent = guard.apply(lt, 0.0, held, None, True)[0]
        self.assertIsNotNone(lt.last_sent.raw)
        shown = tuple(guard._shown[lt.id][0])
        guard.limit.rule = lambda lid, now, colour, level: (shown, level)          # the raw hold's colour held
        out = guard.apply(lt, 0.1, Output(on=True, brightness=100, rgb=GREEN, exact=100.0), None, False)[0]
        self.assertIsNone(out.raw)
        self.assertNotEqual(tuple(out.rgb), rgb)
        np.testing.assert_allclose(out.rgb, DeskColour(shown).to_rgb())

    def test_held_colour_with_nothing_to_restore_drops_white_and_firelight(self):
        """Regression (PR #23 re-audit): a colour held back with no lit output to restore goes out as the colour the
        limit saw, alone. Before, the new output's firelight, handover white and fading white went out with it, so
        the light showed another colour than the one the limit held."""
        lt = self.lt
        guard = FlashGuard(FixedLimit(lambda lid, now, colour, level: (colour, level)))
        guard.apply(lt, 0.0, Output(on=True, brightness=100, rgb=RED, exact=100.0), None, False)
        shown = tuple(guard._shown[lt.id][0])
        guard._out.pop(lt.id, None)
        lt.last_sent = None                                                        # nothing lit to restore
        guard.limit.rule = lambda lid, now, colour, level: (shown, level)          # the red held
        asked = Output(on=True, brightness=100, rgb=GREEN, exact=100.0, flame=0.5, under=(2000.0, 0.5),
                       fade_white=(2700.0, 0.5))
        out = guard.apply(lt, 0.1, asked, None, False)[0]
        np.testing.assert_allclose(out.rgb, DeskColour(shown).to_rgb())
        self.assertEqual(out.flame, 0.0)
        self.assertIsNone(out.under)
        self.assertIsNone(out.fade_white)
        self.assertIsNone(out.kelvin)

    def test_held_colour_shows_the_level_the_limit_allows(self):
        """Regression (PR #23 re-audit, round 3): a held colour goes out as bright as the limit lets it, not at the
        brightness asked of the new output. A Sun bulb asked for a dim white with its red held back showed the red
        at that dim white's brightness: under 1% of its white where the limit allowed 50%, so letting the hold go was
        a full on/off nobody counted."""
        lt = self.lt
        red = Output(on=True, brightness=100, rgb=RED, exact=100.0)
        guard = FlashGuard(FixedLimit(lambda lid, now, colour, level: (colour, level)))
        lt.last_sent = guard.apply(lt, 0.0, red, None, False)[0]
        shown = tuple(guard._shown[lt.id][0])
        full_red = float(100 * seen_y(lt, red)[0])
        self.assertLess(full_red, 50.0)             # (the case: the red can't reach what the limit allows)
        guard.limit.rule = lambda lid, now, colour, level: (shown, 50.0)            # the red held, at 50% of white
        out = guard.apply(lt, 0.1, replace(ON_WHITE, brightness=3, exact=3.0), None, False)[0]
        self.assertAlmostEqual(float(100 * seen_y(lt, out)[0]), full_red, delta=100 / 255)


    def test_raw_held_for_level_keeps_the_colour_it_shows(self):
        """Regression (PR #23 audit, round 4): a colour test's raw output held back for level alone goes out as the
        colour it showed, white LEDs and all. Its rgb is the red, green and blue LED levels (colourtest._raw), its
        white LEDs in raw alone: kept as desk colour, a mostly-white raw went out as its little red, or dark."""
        lt = self.lt
        p = lt.profile
        for mix in ({"red": 60, "warm": 200}, {"cool": 255}, {"red": 255, "warm": 40, "cool": 120},
                    {"blue": 30, "warm": 90, "cool": 90}):
            with self.subTest(mix=mix):
                levels = tuple(mix.get(c, 0) for c in p.channels)
                rgb = tuple(levels[p.channels.index(c)] for c in ("red", "green", "blue"))
                raw = Output(True, 100, rgb=rgb, exact=100.0, raw=levels)
                y0, colour0 = lt.driver.seen(raw, None, True)[:2]
                y0, colour0 = float(np.asarray(y0).reshape(-1)[0]), np.asarray(colour0, dtype=float).reshape(-1, 3)[0]
                guard = FlashGuard(FixedLimit(lambda lid, now, colour, level: (colour, level / 2)))   # level held
                out = guard.apply(lt, 0.0, raw, None, True)[0]
                self.assertIsNone(out.raw)
                y, colour = lt.driver.seen(out, None, False)[:2]
                y, colour = float(np.asarray(y).reshape(-1)[0]), np.asarray(colour, dtype=float).reshape(-1, 3)[0]
                self.assertAlmostEqual(y, y0 / 2, delta=0.02)
                xy0, xy = colour0[:2] / colour0.sum(), colour[:2] / colour.sum()   # the same colour (chromaticity)
                np.testing.assert_allclose(xy, xy0, atol=0.01)


    def test_nothing_fits_is_dark_in_level_and_exact(self):
        """Held to nothing (the limit lets no light show): the bulb goes out on but dark, its level and exact both
        nought, never level 1 with exact 0 (output_stage._fit, round 4 of the PR #23 audit)."""
        guard = FlashGuard(FixedLimit(lambda lid, now, colour, level: (colour, 0.0)))
        out = guard.apply(self.lt, 0.0, ON_WHITE, None, False)[0]
        self.assertEqual((out.brightness, out.exact), (0, 0.0))
        self.assertEqual(float(np.asarray(seen_y(self.lt, out)).reshape(-1)[0]), 0.0)

    def test_raw_held_past_the_desks_reach_stays_within_the_limit(self):
        """A raw mix desk colour can't give (deep green and blue on the bulb's colour LEDs: past the desk's green, and
        a red below nothing): held for level, it goes out as the nearest desk colour, never above the level held."""
        lt = self.lt
        p = lt.profile
        levels = tuple({"green": 255, "blue": 100}.get(c, 0) for c in p.channels)
        raw = Output(True, 100, rgb=(0, 255, 100), exact=100.0, raw=levels)
        y0 = float(np.asarray(lt.driver.seen(raw, None, True)[0]).reshape(-1)[0])
        guard = FlashGuard(FixedLimit(lambda lid, now, colour, level: (colour, level / 2)))
        out = guard.apply(lt, 0.0, raw, None, True)[0]
        self.assertIsNone(out.raw)
        y = float(np.asarray(lt.driver.seen(out, None, False)[0]).reshape(-1)[0])
        self.assertGreater(y, 0.0)
        self.assertLessEqual(y, y0 / 2 + 0.02)


class Bar(unittest.TestCase):
    """The bar: every LED on its own, measured through its translator, white LED and power cap."""

    def setUp(self):
        self.guard, self.lt = FlashGuard(FlashLimit()), light("bar")
        self.n = 108
        self.blue = desk_rows(BLUE, self.n)
        self.white = desk_rows(WHITE_RGB, self.n)
        self.out = Output(on=True, brightness=100)

    def run_frames(self, a, b, ticks=40):
        levels = []
        for i in range(ticks):
            _, frame, _ = self.guard.apply(self.lt, i * TICK, self.out, a if i % 2 == 0 else b, False)
            levels.append(100 * seen_y(self.lt, self.out, frame))
        return levels

    def test_blue_white_strobe_is_held_per_led(self):
        self.assertLessEqual(flashes(self.run_frames(self.blue, self.white)), 3)

    def test_dim_blue_on_off_is_held_per_led(self):
        """The full on/off rule on the bar (many rows): blue at a quarter is under a step of each LED's white, yet
        its on/off is a quarter of what blue can show, a flash on blue's own scale, held to 3 a second. Regression:
        failed before the full on/off rule."""
        dim = self.blue * 0.25
        self.assertLess(float(100 * seen_y(self.lt, self.out, dim)[0]), STEP)
        full = float(100 * seen_y(self.lt, self.out, self.blue)[0])      # blue at its most, on the bar
        self.assertLessEqual(flashes(own(self.run_frames(dim, np.zeros_like(dim)), full)), 3)

    def test_slow_white_fade_in_is_not_held(self):
        """Slow fade-ins of white across the whole bar, dark to 6% of its white over a fifth of a second (0.6 points
        a tick at 50 a second), back to dark and again, five a second: a rise under a step of white, and under a step
        of white's own scale, so never a flash; the guard lets every frame out as it is. White's own scale (lit) is
        white at full on each LED on its own, not under the whole bar's power cap. Regression: with the cap, white
        rows read about 1.8 times as lit, so each climb to 6% counted as a full on/off and the fourth in a second was
        held."""
        tick, ramp = 0.02, 10
        for i in range(100):
            frame = self.white * (0.06 * (i % (ramp + 1)) / ramp)
            _, sent, _ = self.guard.apply(self.lt, i * tick, self.out, frame, False)
            np.testing.assert_allclose(sent, frame, err_msg=f"tick {i} held")

    def test_half_bar_strobe_never_brightens_the_rest(self):
        """Dimming the strobing half loosens the power cap: the steady half may not rise past what it showed."""
        steady = self.white.copy()
        a, b = steady.copy(), steady.copy()
        a[: self.n // 2] = 0.0
        base = None
        for i in range(30):
            _, frame, _ = self.guard.apply(self.lt, i * TICK, self.out, a if i % 2 == 0 else b, False)
            y = 100 * seen_y(self.lt, self.out, frame)[self.n // 2:]
            base = y if base is None else base
            self.assertLessEqual(float(y.max()), float(base.max()) + STEP)

    def test_never_lit_row_held_red_goes_out_dark(self):
        """Regression (PR #23 audit): a row that has never been lit turns saturated red with the rest of the bar
        full of white, and the change is held. It has no lit colour to go back to, so it goes out dark, and the limit
        is told so. Before, it went out red while the guard recorded the held colour as shown, so the red was never
        counted."""
        frame = self.white.copy()
        frame[0] = 0.0
        first = {}

        def hold(lid, now, colour, level):         # holds every colour at what it was on the first tick
            first.setdefault(lid, np.array(colour, dtype=float))
            return first[lid].copy(), level

        guard = FlashGuard(FixedLimit(hold))
        guard.apply(self.lt, 0.0, self.out, frame, False)
        red = frame.copy()
        red[0] = desk_rows(RED, 1)[0]
        _, sent, _ = guard.apply(self.lt, TICK, self.out, red, False)
        np.testing.assert_allclose(sent[0], 0.0)                        # not red: dark
        asked = seen_y(self.lt, self.out, red)[1:]                      # the rest: no brighter than asked (the dark
        self.assertTrue((seen_y(self.lt, self.out, sent)[1:] <= asked + TOLERANCE).all())   # row loosens the cap)
        kept = guard.limit.state[self.lt.id]
        self.assertEqual(kept["trough"][0], 0.0)                        # the limit knows row 0 showed dark
        self.assertFalse(kept["rising"][0])
        np.testing.assert_allclose(guard._desk[self.lt.id][0], 0.0)     # no red kept as its last lit colour

    def test_rows_put_out_dark_never_brighten_the_rest(self):
        """Regression (PR #23 review): rows still over what the limit allows after the dimming passes go out dark,
        which loosens the bar's power cap, so the rest are measured again until none is over. Before, the rest went
        out brighter than the limit allowed. (No passes here, so that last step does all of it.)"""
        def halve_even(lid, now, colour, level):    # every other row held to half of what it asked
            level = np.array(level, dtype=float)
            level[::2] *= 0.5
            return colour, level

        guard = FlashGuard(FixedLimit(halve_even))
        asked = 100 * seen_y(self.lt, self.out, self.white)
        target = asked.copy()
        target[::2] *= 0.5
        with mock.patch("lightdesk.output_stage.ROUNDS", 0):
            _, sent, _ = guard.apply(self.lt, 0.0, self.out, self.white, False)
        shown = 100 * seen_y(self.lt, self.out, sent)
        self.assertTrue((shown <= target + 100 * TOLERANCE).all(), f"over by {float((shown - target).max()):.2f}")

    def red_after_rises(self, rises):
        """Row 0, never lit, with `rises` flashes already in its window (noted at 0.2s, so they leave it at 1.35s),
        the rest of the bar white all along, turns from dark to red at 0.5s and stays red. Returns, per tick from the
        red on: (time, whether row 0 went out lit, whether the limit noted a flash for row 0 then)."""
        lid = self.lt.id
        dark = self.white.copy()
        dark[0] = 0.0
        red = dark.copy()
        red[0] = desk_rows(RED, 1)[0]
        self.guard.apply(self.lt, 0.0, self.out, dark, False)
        self.guard.limit.state[lid]["times"][0, :rises] = 0.2   # (flashes it made before; a row that flashed was
        seen = []                                               # lit, and would go back to that, not dark)
        for i in range(20):
            now = 0.5 + i * TICK
            _, sent, _ = self.guard.apply(self.lt, now, self.out, red, False)
            noted = bool((self.guard.limit.state[lid]["times"][0] == now).any())
            seen.append((now, bool(np.asarray(sent)[0].max() > 0), noted))
        return seen

    def test_a_row_the_wire_rounds_up_settles_lit_in_a_few_measures(self):
        """Step 3 audit (Music p95): a held row whose wire levels round up past its target, while it already sits on
        target without the power cap, must still be dimmed: it settles lit, under its target, in a few measures,
        not stuck at the same level until the passes run out and then put out dark."""
        last = desk_rows((11.2, 2.979, 0), self.n)          # (a dim orange the wire rounds up by about 0.4%)
        frame = desk_rows((255, 0, 0), self.n)                # brightest channel at full: restored as last itself
        held = np.ones(self.n, dtype=bool)
        dr = self.lt.driver
        target = np.asarray(dr.seen(self.out, last, False, False)[0], dtype=float)
        self.assertTrue((seen_y(self.lt, self.out, last) > target + TOLERANCE).all())   # (the case: wire over)
        calls = []
        real = FlashGuard._measure

        def counted(*a, **k):
            calls.append(1)
            return real(*a, **k)
        with mock.patch.object(FlashGuard, "_measure", side_effect=counted):
            work = self.guard._hold_many(self.lt, self.out, frame, last, held, target)
        y = seen_y(self.lt, self.out, work)
        self.assertTrue((y > 0).all())                        # still lit: dimmed, not put out dark
        self.assertTrue((y <= target + TOLERANCE).all())
        self.assertLessEqual(len(calls), 8)                   # (Claude's pick: a few rounds, not the 16-round cap)

    def test_dark_row_turning_red_counts_one_flash_and_shows_it(self):
        """Regression (PR #23 re-audit): a dark row turning red is one flash, its rise and its red change together.
        With two flashes in the window, the rise took the last slot and the red change was held: the row went out
        dark, yet the rise was counted, and counted again every tick after, so a row showing nothing used up a slot
        each tick. Now the red rides on the rise: one flash, and the row shows red."""
        seen = self.red_after_rises(2)
        for now, lit, noted in seen:
            if noted:
                self.assertTrue(lit, f"a flash counted at {now:.2f}s for a row that went out dark")
        self.assertLessEqual(sum(noted for _, _, noted in seen), 1)
        self.assertTrue(seen[0][1])                                     # a slot was free: red at once

    def test_dark_row_held_red_lights_once_a_slot_frees(self):
        """With the window full, a dark row turning red waits dark, counting nothing,
        and lights red once a slot frees."""
        seen = self.red_after_rises(3)
        self.assertFalse(seen[0][1])                                    # the window full: held, dark
        for now, lit, noted in seen:
            if noted:
                self.assertTrue(lit, f"a flash counted at {now:.2f}s for a row that went out dark")
        self.assertEqual(sum(noted for _, _, noted in seen), 1)
        self.assertTrue(seen[-1][1])                                    # lit red in the end
        first = next(i for i, (_, lit, _) in enumerate(seen) if lit)
        self.assertTrue(all(lit for _, lit, _ in seen[first:]))         # and stays lit

    def test_raw_strobe_held(self):
        raw_hi = replace(self.out, raw=(255, 255, 255))
        raw_lo = replace(self.out, raw=(0, 0, 0))
        levels, held = [], 0
        for i in range(30):
            o = raw_hi if i % 2 == 0 else raw_lo
            out, frame, raw = self.guard.apply(self.lt, i * TICK, o, self.white, True)
            held += not raw
            levels.append(100 * seen_y(self.lt, out, frame) if not raw
                          else 100 * np.asarray(self.lt.driver.seen(out, frame, True)[0]))
        self.assertGreater(held, 0)
        self.assertLessEqual(flashes(levels), 3)


class DimSteps(unittest.TestCase):
    """Audit of PR 20: a held bulb was dimmed in 30 halvings (about 4 ms a tick). DIM_STEPS is the fewest that still
    land within one wire step (8-bit: 100/255 of a 0-100 level) below the most it may show, on every kind of output."""

    def test_the_held_level_lands_within_one_wire_step(self):
        guard, lt, step = FlashGuard(FlashLimit()), light("bulb"), 100 / 255
        self.assertLess(100 / 2 ** DIM_STEPS, step)
        self.assertGreaterEqual(100 / 2 ** (DIM_STEPS - 1), step)      # (the fewest that do)

        def shows(o):
            return float(100 * seen_y(lt, o)[0])
        outs = [Output(True, 100, kelvin=2700), Output(True, 100, kelvin=6500), Output(True, 100, rgb=WHITE_RGB),
                Output(True, 100, rgb=RED), Output(True, 100, rgb=BLUE), Output(True, 100, rgb=(255, 120, 10)),
                Output(True, 60, rgb=(30, 200, 90)), Output(True, 100, kelvin=2200, rgb=(255, 80, 0))]
        for out in outs:
            out = replace(out, exact=float(out.brightness))
            for share in (0.02, 0.05, 0.1, 0.2, 0.33, 0.5, 0.7, 0.9):
                level = shows(out) * share
                with self.subTest(out=out, share=share):
                    got = guard._fit(lt, out, level, brighten=False)
                    self.assertLessEqual(shows(got), level + 100 * TOLERANCE)     # (its rounding allowance)
                    up = got.exact + step
                    self.assertTrue(up >= out.exact or shows(replace(out, exact=up)) > level)


class BlackedOut(unittest.TestCase):
    """Audit of PR 20: rows the guard can't bring under the limit in its passes go out dark. The limit must know they
    showed 0, not the level it allowed them, or the climb back from dark is never counted as a flash."""

    def test_the_climb_back_from_dark_is_a_flash(self):
        guard, lt, n = FlashGuard(FlashLimit()), light("bar"), 108
        dim, full = desk_rows(WHITE_RGB, n) * 0.3, desk_rows(WHITE_RGB, n)
        out = Output(on=True, brightness=100)
        levels = []
        with mock.patch("lightdesk.output_stage.ROUNDS", 0):    # (no passes: every held row goes out dark)
            for i in range(12):
                _, frame, _ = guard.apply(lt, i * TICK, out, full if i % 2 else dim, False)
                levels.append(100 * seen_y(lt, out, frame))
        self.assertTrue(any(float(lv.max()) == 0.0 for lv in levels))      # (the case: some tick went out dark)
        self.assertLessEqual(flashes(levels), 3)


class Lamps(unittest.TestCase):
    """The lamps: every palette colour measured as the lamps show it."""

    def test_blue_white_strobe_is_held(self):
        guard, lt = FlashGuard(FlashLimit()), light("lamps")
        out = Output(on=True, brightness=100)
        blue, white = desk_rows(BLUE, 4), desk_rows(WHITE_RGB, 4)
        levels = []
        for i in range(40):
            _, frame, _ = guard.apply(lt, i * TICK, out, blue if i % 2 == 0 else white, False)
            levels.append(100 * seen_y(lt, out, frame))
        self.assertLessEqual(flashes(levels), 3)


class WireIsWhatTheLimitKeeps(unittest.TestCase):
    """PR #23 re-audit, round 3: for every kind of light, the limit's state is what the wire really shows, measured
    once on the output as it goes out (after every hold, dim and cap), whatever the limit decided. A measuring limit
    (hold=False) fed only the measured wire, tick by tick, must end each tick in the same state: the same trough,
    crest, rise, red and colour, and the same flashes counted. Driven by a seeded mix of strobes, reds, darks, raw
    colour-test levels and a last-sent output that is sometimes there, sometimes dark, sometimes gone, so holds of
    level and of colour, restores from what was sent and from the guard's own record, and raw holds all happen."""

    TICKS = 60

    @staticmethod
    def _wire(lt, out, frame, raw):
        """What the light shows: (level percent of white, colour), measured from the output alone."""
        wire = wire_rows(lt.profile, out, frame, raw) if (raw and frame is not None) else frame
        y, colour = lt.driver.seen(out, wire, raw)[:2]
        return np.array(y, dtype=float).reshape(-1), np.array(colour, dtype=float).reshape(-1, 3), wire

    def _inputs(self, kind, rng):
        if kind == "bulb":
            p = light("bulb").profile
            raw_hi = tuple(255 for _ in p.channels)
            raw_lo = tuple({"blue": 10}.get(c, 0) for c in p.channels)
            pool = [(ON_BLUE, False), (ON_WHITE, False), (Output(True, 100, rgb=RED, exact=100.0), False),
                    (OFF, False), (replace(ON_WHITE, brightness=3, exact=3.0), False),
                    (Output(True, 100, rgb=GREEN, exact=100.0, flame=0.5, under=(2000.0, 0.5)), False),
                    (replace(ON_WHITE, raw=raw_hi), True), (replace(ON_WHITE, raw=raw_lo), True)]
            return [(o, None, r) for o, r in (pool[i] for i in rng.integers(0, len(pool), self.TICKS))]
        n = 108 if kind == "bar" else 4
        colours = [desk_rows(c, n) for c in (BLUE, WHITE_RGB, RED, GREEN)] + [np.zeros((n, 3))]
        out = Output(on=True, brightness=100)
        ticks = []
        for _ in range(self.TICKS):
            a, b = rng.integers(0, len(colours), 2)
            cut = int(rng.integers(0, n + 1))
            frame = np.vstack([colours[a][:cut], colours[b][cut:]]) * rng.choice([1.0, 0.3])
            raw = kind == "bar" and rng.random() < 0.2
            ticks.append((replace(out, raw=(255, 255, 255) if rng.random() < 0.5 else (0, 0, 0)) if raw else out,
                          frame, raw))
        return ticks

    def test_the_limit_keeps_what_the_wire_shows(self):
        for kind in ("bulb", "bar", "lamps"):
            for seed in range(3):
                with self.subTest(kind=kind, seed=seed):
                    self._run(kind, seed)

    def _run(self, kind, seed):
        rng = np.random.default_rng(seed)
        guard, lt, shadow = FlashGuard(FlashLimit()), light(kind), FlashLimit(hold=False)
        kept, held = None, 0
        for i, (out, frame, raw) in enumerate(self._inputs(kind, rng)):
            now = i * TICK
            got, gframe, graw = guard.apply(lt, now, out, frame, raw)
            g = guard.limit.state[lt.id]
            held += bool(np.any(np.asarray(g["want"]) & ~np.asarray(g["ok"])))
            pick = rng.random()                     # what the desk last sent: this, dark, or nothing
            lt.last_sent = got if pick < 0.7 else (OFF if pick < 0.85 else None)
            y, colour, wire = self._wire(lt, got, gframe, graw)
            if kept is not None:                    # a dark row keeps its last lit colour (no colour change from black)
                colour[y <= 0] = kept[y <= 0]
            kept = colour.copy()
            lit = guard._lit(lt, y, got, wire, graw)
            if frame is None:
                shadow(lt.id, now, tuple(colour[0]), float(100 * y[0]), float(lit[0]))
            else:
                shadow(lt.id, now, colour, 100 * y, lit)
            s = shadow.state[lt.id]
            for key in ("trough", "crest", "rising", "red"):
                np.testing.assert_allclose(np.asarray(g[key], dtype=float), np.asarray(s[key], dtype=float),
                                           atol=1e-6, err_msg=f"{kind} tick {i}: {key}")
            np.testing.assert_allclose(np.asarray(g["colour"], dtype=float).reshape(-1, 3),
                                       np.asarray(s["colour"], dtype=float).reshape(-1, 3), atol=1e-6,
                                       err_msg=f"{kind} tick {i}: colour")
            np.testing.assert_array_equal(np.asarray(guard.limit.flashed), np.asarray(shadow.flashed),
                                          err_msg=f"{kind} tick {i}: flashed")
        self.assertGreater(held, 0)                 # (the case: the limit held something back)


class SeenIsTheWire(unittest.TestCase):
    """PR #23 audit, round 4: each light's measure (Driver.seen) is of the bytes its driver really sends (the
    Sun bulb's frame(): its LEDs and its dimmer through WLED's curve; the bar's corrected(); the lamps' sent()), so
    what the limit records is exactly the wire. Two outputs that send the same bytes measure the same."""

    def test_bulb_measures_its_frame(self):
        lt = light("bulb")
        drv = lt.driver
        for out in (ON_WHITE, ON_BLUE, Output(True, 37, rgb=(255.0, 90.0, 10.0), exact=37.3),
                    Output(True, 3, kelvin=2700, exact=2.6), Output(True, 60, rgb=RED, exact=60.0, flame=0.7)):
            with self.subTest(out=out):
                dim, leds = drv.frame(out)
                close = replace(out, exact=out.exact * (1 + 1e-7))
                self.assertEqual(drv.frame(close), (dim, leds))             # (the case: the same bytes)
                np.testing.assert_array_equal(drv.seen(close, None, False)[0], drv.seen(out, None, False)[0])
                if dim == 255:                                              # at full: as the bytes, sent as raw
                    raw = replace(out, raw=leds)
                    np.testing.assert_allclose(drv.seen(out, None, False)[0], drv.seen(raw, None, True)[0])

    def test_bulb_measure_follows_the_dimmer_curve(self):
        lt = light("bulb")
        out = Output(True, 3, kelvin=4000, exact=3.0)
        dim, leds = lt.driver.frame(out)
        self.assertLess(dim, 255)
        full = float(np.asarray(lt.driver.seen(replace(out, raw=leds), None, True)[0]).reshape(-1)[0])
        y = float(np.asarray(lt.driver.seen(out, None, False)[0]).reshape(-1)[0])
        self.assertAlmostEqual(y, full * wled_pwm_light(dim), places=9)

    def test_bar_measures_its_corrected_bytes(self):
        lt = light("bar")
        n = lt.driver.pixels
        rng = np.random.default_rng(4)
        frame = desk_rows(WHITE_RGB, n) * rng.uniform(0.05, 1.0, (n, 1))
        frame[: n // 3] = desk_rows((255.0, 90.0, 10.0), n // 3) * 0.37
        out = Output(on=True, brightness=100)
        close = frame * (1 + 1e-9)
        np.testing.assert_array_equal(lt.driver.corrected(close), lt.driver.corrected(frame))
        np.testing.assert_array_equal(lt.driver.seen(out, close, False)[0], lt.driver.seen(out, frame, False)[0])
        wire = lt.driver.corrected(frame)
        if lt.driver.reverse:
            wire = wire[::-1]
        np.testing.assert_allclose(lt.driver.seen(out, frame, False)[0],
                                   lt.driver.seen(out, wire, True, capped=False)[0], atol=1e-12)

    def test_lamps_measure_what_they_are_sent(self):
        lt = light("lamps")
        rows = np.vstack([desk_rows(c, 1) * k for c, k in ((WHITE_RGB, 0.43), (BLUE, 0.71), (RED, 0.2))])
        close = rows * (1 + 1e-9)
        tr = lt.driver.translator
        self.assertEqual([tr.sent(DeskColour(tuple(r))) for r in close], [tr.sent(DeskColour(tuple(r))) for r in rows])
        out = Output(on=True, brightness=100)
        a, b = lt.driver.seen(out, rows), lt.driver.seen(out, close)
        np.testing.assert_array_equal(a[0], b[0])
        np.testing.assert_array_equal(a[1], b[1])


class TranslatedOnce(unittest.TestCase):
    """A steady send works its light out once: the guard measures what the send then reuses (a Pi 3B sends 40
    frames a second to each of ten lights)."""

    def test_bulb_steady_send_drives_once(self):
        guard, lt = FlashGuard(FlashLimit()), light("bulb")
        t = lt.driver.translator
        calls, drive = [], t.drive
        t.drive = lambda *a, **k: calls.append(1) or drive(*a, **k)

        def tick(i):
            out = guard.apply(lt, i * TICK, ON_BLUE, None, False)[0]
            lt.last_sent = out
            lt.driver.mix(out)
        tick(0)                                    # (the first also works out the bulb's full white, once)
        calls.clear()
        for i in range(1, 10):
            tick(i)
        self.assertEqual(calls, [])                # the same output every tick: worked out on the first alone

    def test_bar_send_reuses_the_guards_translation(self):
        for reverse in (False, True):
            guard, lt = FlashGuard(FlashLimit()), light("bar")
            lt.driver.reverse = reverse
            t = lt.driver.translator
            calls, work = [], t._leds
            t._leds = lambda *a, calls=calls, work=work, **k: calls.append(1) or work(*a, **k)
            out = Output(on=True, brightness=100)
            for i in range(5):
                rows = desk_rows((255.0, 40.0 * i, 0.0), 108)
                _, frame, _ = guard.apply(lt, i * TICK, out, rows, False)
                before = len(calls)
                lt.driver.send_pixels(frame)
                self.assertEqual(len(calls), before, f"reverse={reverse}: the send worked the frame out again")

    def test_the_limits_measure_is_worked_out_once_a_frame(self):
        """decide and commit can both want how lit the output is (a rise from dark, a change into red): what the
        guard lets out unchanged is measured once and reused in commit (step 3: it was measured again). The input
        changes every frame, so every frame decides (a light holding still reuses the last answer, measuring nothing)."""
        class Asking(FlashLimit):                  # a limit that asks for the measure in both, every frame
            def decide(self, light_id, now, colour, level, lit=None):
                lit()
                return super().decide(light_id, now, colour, level, lit)

            def commit(self, light_id, now, colour, level, lit=None):
                lit()
                return super().commit(light_id, now, colour, level, lit)
        for kind in ("bulb", "bar"):
            guard, lt = FlashGuard(Asking()), light(kind)
            with mock.patch.object(FlashGuard, "_lit", autospec=True, side_effect=FlashGuard._lit) as lit:
                for i in range(3):
                    out = replace(ON_BLUE, exact=100.0 - i) if kind == "bulb" else Output(on=True, brightness=100)
                    rows = None if kind == "bulb" else desk_rows((0.0, 0.0, 255.0 - i), 108)
                    guard.apply(lt, i * TICK, out, rows, False)
            self.assertEqual(lit.call_count, 3, kind)

    def test_a_light_holding_still_measures_nothing(self):
        """The same input again, nothing wanted or held: the guard reuses the last answer (FlashGuard._again) and
        measures nothing. (The skip asks FlashLimit.steady, not decide or commit: a subclass that changes those must
        change steady too; Asking above never holds still, so it always decides.)"""
        for kind in ("bulb", "bar"):
            guard, lt = FlashGuard(FlashLimit()), light(kind)
            out = ON_BLUE if kind == "bulb" else Output(on=True, brightness=100)
            rows = None if kind == "bulb" else desk_rows((0.0, 0.0, 255.0), 108)
            for i in range(3):                      # settle in: the first frames decide
                guard.apply(lt, i * TICK, out, rows, False)
            with mock.patch.object(FlashGuard, "_measure", autospec=True, side_effect=FlashGuard._measure) as measure:
                for i in range(3, 13):
                    guard.apply(lt, i * TICK, out, rows, False)
            self.assertEqual(measure.call_count, 0, kind)

    def test_a_raise_keeps_nothing_to_reuse(self):
        """A frame that raises part way (in decide, here) keeps nothing for _again: the next frame with the same
        input decides again instead of reusing the frame before."""
        class Once(FlashLimit):
            fail = False

            def decide(self, *a, **k):
                if self.fail:
                    raise RuntimeError("decide")
                return super().decide(*a, **k)
        for kind in ("bulb", "bar"):
            limit = Once()
            guard, lt = FlashGuard(limit), light(kind)
            out = ON_BLUE if kind == "bulb" else Output(on=True, brightness=100)
            rows = None if kind == "bulb" else desk_rows((0.0, 0.0, 255.0), 108)
            for i in range(3):
                guard.apply(lt, i * TICK, out, rows, False)
            new_out = replace(out, brightness=60) if kind == "bulb" else out
            new_rows = None if kind == "bulb" else desk_rows((0.0, 0.0, 200.0), 108)
            limit.fail = True
            with self.assertRaises(RuntimeError):
                guard.apply(lt, 3 * TICK, new_out, new_rows, False)
            self.assertNotIn(lt.id, guard._last, kind)
            limit.fail = False
            with mock.patch.object(FlashLimit, "steady", autospec=True, side_effect=FlashLimit.steady) as steady:
                guard.apply(lt, 4 * TICK, out, rows, False)
            self.assertEqual(steady.call_count, 0, kind)     # nothing kept: the whole way, not the skip

    def test_reversed_bar_sees_the_same_leds(self):
        lt = light("bar")
        rows = np.linspace(0, 255, 108 * 3).reshape(108, 3)
        lt.driver.reverse = False
        a = lt.driver.seen(Output(on=True, brightness=100), rows)
        lt.driver.reverse = True
        b = lt.driver.seen(Output(on=True, brightness=100), rows)
        np.testing.assert_allclose(a[0], b[0])
        np.testing.assert_allclose(a[1], b[1])


class Measure(unittest.TestCase):

    def test_blue_is_little_of_a_bulbs_white(self):
        """Blue alone is little of a bulb's light: measured, dim blue is under a step of the bulb's white. That is
        why a full on/off is judged on its own colour's scale (Bulb.test_blue_on_off_is_held), not the white
        share."""
        lt = light("bulb")
        dim_blue = Output(on=True, brightness=10, rgb=BLUE, exact=10.0)
        self.assertLess(100 * seen_y(lt, dim_blue)[0], STEP)

    def test_fallback_counts_the_white_share(self):
        """A light with no seen() of its own: a handover's white share counts in what it shows."""
        plain = Output(on=True, brightness=100, rgb=RED, exact=100.0)
        handover = replace(plain, under=(2700, 0.8))
        c0, c1 = desk_seen(plain, None)[1], desk_seen(handover, None)[1]
        self.assertFalse(np.allclose(c0, c1))       # the white share changes the colour seen


class PaleLift(unittest.TestCase):
    """What allow_lift did, now the guard's: a pale lift is a rise, held once the light's flashes are used up."""

    def test_lift_held_after_three_flashes(self):
        guard, lt = FlashGuard(FlashLimit()), light("bulb")
        low = Output(on=True, brightness=20, kelvin=4000, exact=20.0)
        high = replace(ON_WHITE)
        for i in range(7):                          # low, then three rises and three falls
            lt.last_sent = guard.apply(lt, i * TICK, low if i % 2 == 0 else high, None, False)[0]
        out = guard.apply(lt, 7 * TICK, high, None, False)[0]       # a fourth rise inside the window
        self.assertLess(100 * seen_y(lt, out)[0], 100 * seen_y(lt, high)[0] - STEP + 1e-6)


class BossUsesTheGuard(unittest.TestCase):

    def test_boss_decides_through_the_guard(self):
        from lightdesk import boss
        self.assertFalse(hasattr(boss.Boss, "_limit_one"))
        self.assertFalse(hasattr(boss.Boss, "_limit_rows"))
        src = (ROOT / "lightdesk" / "boss.py").read_text(encoding="utf-8")
        self.assertIn("self.guard.apply(", src)
        self.assertNotIn("allow_lift", (ROOT / "lightdesk" / "safety.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
