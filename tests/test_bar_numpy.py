"""The light bar worked out for the whole bar at once (numpy), against the way it was worked out before, one LED
at a time in plain Python (kept here as the reference). Same palettes, patterns and flash limit: every LED's red,
green and blue must come out the same, or at most 1 step apart. (The bar's own dither and soft power limit are gone
since the output tick: the desk caps its current (translate.StripTranslator), and each LED is rounded to its nearest
step.)"""
import copy
from dataclasses import replace
import math
import random
import tempfile
import unittest

import numpy as np

from lightdesk.audio import Features
from lightdesk.colour import (from_oklab, from_oklab_many, gradient, gradient_many, mix, mix_many, to_oklab,
                              to_oklab_many, with_lightness, with_lightness_many, rgb_many, xyz_many)
from lightdesk.drivers import WledStrip
from lightdesk.engine import (ISOLUMINANT, PART_PAN, approach, clamp01, fade_times, lerp, light_seed,
                              rise_time)
from lightdesk.perception import HOME_LIGHTNESS_FLOOR
from lightdesk.pixels import NAMES as PATTERNS, PixelPatterns as NewPatterns
from lightdesk.safety import FlashLimit
from tests.reference_pixels import PixelPatterns
from tests.helpers import real_desk


# --- the bar as it was worked out before (engine.py, desk.py and drivers.py up to 18 Oct 2026) ---------------

def old_pixel_shape(self, light_id: str, n: int, now: float, base_rgb) -> list[tuple[tuple, float]]:
    """Each LED's colour and how lit it is (0-1, relative to the light), left to right."""
    if self.mode != "music":
        return old_home_pixels(self, light_id, n, now, base_rgb)
    d, f = self.dials(), self.f
    part, _ = self.patch_of(light_id)
    if light_id not in self.pix:
        self.pix[light_id] = PixelPatterns(n, seed=light_seed(light_id))
    pp = self.pix[light_id]
    hit = bool(self.director.cues.bursts) and self.director.cues.bursts[-1] > self.pix_hit_seen.get(light_id, 0.0)
    if hit:
        self.pix_hit_seen[light_id] = self.director.cues.bursts[-1]
    tempo = clamp01((f.bpm - 70) / 90) if f.bpm and f.beat_confidence > 0.3 else 0.4
    # The bar answers no faster than a breath: slowly in Ambient, within a third of a second in Hype.
    blend = sum(share * self.parts[p] for p, share in (self.weights.get(light_id) or {"mix": 1.0}).items())
    fast = max(blend, 0.6 * self.loud)
    dt = min(0.1, now - self.pix_level_t) if self.pix_level_t else 0.02
    self.pix_level_t = now
    tau = lerp(1.5, 0.35, clamp01(d["pulse"] / 0.7))
    up, down = rise_time(tau, d), tau * fade_times(d)        # attack and fade dials (0.5: tau both ways)
    self.pix_level = approach(self.pix_level, fast, dt, up if fast > self.pix_level else down)
    spec = list(f.spectrum)
    if len(self.pix_spec) != len(spec):
        self.pix_spec = spec
    k_up, k_down = 1 - math.exp(-dt / up), 1 - math.exp(-dt / down)
    self.pix_spec = [s + (k_up if x > s else k_down) * (x - s) for s, x in zip(self.pix_spec, spec)]
    ctx = {"level": self.pix_level, "hit": hit, "spectrum": self.pix_spec,
           "attack": rise_time(lerp(0.5, 0.25, clamp01(d["pulse"] / 0.85)), d), "fade": fade_times(d), "highs": f.highs,
           "speed": clamp01(0.5 * tempo + 0.5 * d["motion"]),
           "drift": (now * lerp(0.004, 0.03, d["colour"])) % 1.0, "build_bars": self.song.build_bars}
    name = self.director.move.pattern(light_id)   # (the pick moved to the director in step 3: the same pick both ways)
    prev = self.pix_name.get(light_id)
    if name is None:
        name = prev or "phaser"
    elif prev != name:
        self.pix_name[light_id] = name
        if prev:
            self.pix_fade[light_id] = (prev, now)
    shape = pp.render(name, now, ctx)
    fade = self.pix_fade.get(light_id)
    old_shape = pp.render(fade[0], now, ctx) if fade and now - fade[1] < 1.5 else None
    cols = self._bar_colours(base_rgb)
    seen = self.perception()                              # deep palettes stay deep: less white, lower floor
    soft = seen.soft(d["colour"], self.soft, f.tone)
    cols = [cols[0]] + [seen.tint(c, soft) for c in cols[1:]]
    L_eq = seen.lightness(cols[0])

    def colour_at(pos, pattern):
        x = (pos % 1.0) * len(cols)
        a = int(x) % len(cols)
        rgb = mix(cols[a], cols[(a + 1) % len(cols)], x - int(x))
        return with_lightness(rgb, L_eq) if pattern in ISOLUMINANT else rgb

    pn = getattr(f, f"pan_{PART_PAN[part]}", 0.0)
    out = []
    for i, (pos, lit) in enumerate(shape):
        rgb = colour_at(pos, name)
        if old_shape is not None:                       # crossfade colour and brightness together
            k = (now - fade[1]) / 1.5
            rgb = mix(colour_at(old_shape[i][0], fade[0]), rgb, k)
            lit = old_shape[i][1] + (lit - old_shape[i][1]) * k
        u = (i + 0.5) / n
        side = clamp01(1 - max(0.0, pn)) if u < 0.5 else clamp01(1 + min(0.0, pn))
        side = 1 - abs(u - 0.5) * 2 * (1 - side)
        out.append((rgb, clamp01(lit) * side))
    return out


def old_home_pixels(self, light_id: str, n: int, now: float, base_rgb) -> list[tuple[tuple, float]]:
    """Living and Theatre: steady for the bias light and whites; otherwise colours of equal lightness
    drifting along the bar, a slow shimmer with no flicker."""
    if self.is_bias(light_id) or self.whites:
        return [(tuple(base_rgb), 1.0)] * n
    L = self.perception().lightness(base_rgb, HOME_LIGHTNESS_FLOOR)
    speed = lerp(0.04, 0.25, max(self.excitement, self.theatre_music))
    out = []
    for i in range(n):
        u = i / max(1, n - 1)
        wave = 0.05 * math.sin(2 * math.pi * (u * 1.3 - now * speed * 0.2))
        x = self.phase + self._home_place(light_id) - 0.15 + 0.35 * u + wave
        out.append((with_lightness(self._home_colour(x), L), 1.0))
    return out


def old_frame(guards: dict, light_id: str, now: float, shape, bright: float) -> list:
    """guards: one FlashLimit per LED id, so the old path stays purely per LED (one shared limit would count the
    LEDs as room lights in its room-wide ledger)."""
    frame = []
    for i, (rgb, lit) in enumerate(shape):
        key = f"{light_id}#{i}"
        guard = guards.setdefault(key, FlashLimit())
        colour, level = guard(key, now, tuple(xyz_many(rgb)[0]), bright * lit)
        frame.append(tuple(c * level / 100 for c in rgb_many(colour)[0]))
    return frame


class OldBar:
    """The old WledStrip.send_pixels, as far as the bytes it sent (less its dither, retired), one LED at a time: at
    the bar's LEVEL and under its power cap (WLED's model, SPARE_MA under its limiter; since 27 Nov one ceiling on each
    LED's summed levels, found here by halving, so the LEDs drawing most are trimmed and the rest keep theirs)."""
    def __init__(self, pixels: int, reverse=False):
        self.pixels, self.reverse = pixels, reverse

    def bytes(self, frame) -> bytes:
        frame = list(frame)[: self.pixels]
        frame += [(0, 0, 0)] * (self.pixels - len(frame))
        if self.reverse:
            frame.reverse()
        levels = [max(0.0, min(255.0, c * WledStrip.LEVEL)) for px in frame for c in px]
        budget = WledStrip.POWER_MA - WledStrip.ESP_MA - WledStrip.SPARE_MA - self.pixels
        sums = [sum(levels[i:i + 3]) for i in range(0, len(levels), 3)]
        allowed = budget * 765 / WledStrip.LED_MA
        ceiling = max(sums, default=0.0)
        if sum(sums) > allowed:
            lo, hi = 0.0, ceiling
            for _ in range(60):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if sum(min(s, mid) for s in sums) <= allowed else (lo, mid)
            ceiling = lo
        k = [1.0 if s <= ceiling else ceiling / s for s in sums]
        return bytes(max(0, min(255, int(round(c * k[i // 3])))) for i, c in enumerate(levels))


class FakeSock:
    def __init__(self):
        self.data = b""

    def sendto(self, packet, addr):
        self.data += packet[10:]        # each DDP packet: a 10-byte header, then the LEDs' bytes


def new_bytes(drv: WledStrip, frame) -> bytes:
    """The bytes the bar sends for a frame in its red, green and blue (0-255), given to it as desk colour."""
    drv.sock.data = b""
    drv.send_pixels(xyz_many(np.asarray(frame, dtype=float).reshape(-1, 3)))
    return drv.sock.data


def rand_rgb(rng, n):
    kinds = rng.integers(0, 5, n)
    rgb = rng.uniform(0, 255, (n, 3))
    rgb[kinds == 0] = 0                                     # black
    rgb[kinds == 1] = np.round(rgb[kinds == 1])             # whole numbers, like a palette's
    full = np.flatnonzero(kinds == 2)
    rgb[full, rng.integers(0, 3, len(full))] = 255          # a channel already at full (with_lightness adds white)
    red = kinds == 3
    rgb[red] = np.stack((rng.uniform(150, 255, red.sum()), rng.uniform(0, 20, red.sum()),
                         rng.uniform(0, 20, red.sum())), axis=1)   # saturated reds (the red-flash rule)
    return rgb


class ColourMaths(unittest.TestCase):
    def test_oklab_both_ways(self):
        rgb = rand_rgb(np.random.default_rng(1), 4000)
        lab = to_oklab_many(rgb)
        back = from_oklab_many(lab)
        for k in range(len(rgb)):
            np.testing.assert_allclose(lab[k], to_oklab(tuple(rgb[k])), atol=1e-12)
            np.testing.assert_allclose(back[k], from_oklab(tuple(lab[k])), atol=1e-9)

    def test_mix(self):
        rng = np.random.default_rng(2)
        a, b = rand_rgb(rng, 4000), rand_rgb(rng, 4000)
        t = rng.uniform(-0.2, 1.2, 4000)
        t[::7] = 0.0
        t[::11] = 1.0
        got = mix_many(to_oklab_many(a), to_oklab_many(b), a, b, t)
        for k in range(4000):
            np.testing.assert_allclose(got[k], mix(tuple(a[k]), tuple(b[k]), float(t[k])), atol=1e-9)

    def test_with_lightness(self):
        rng = np.random.default_rng(3)
        rgb = rand_rgb(rng, 3000)
        for L in (0.0, 0.2, 0.35, 0.45, 0.5, 0.62, 0.8, 0.95):
            got = with_lightness_many(rgb, L)
            want = np.array([with_lightness(tuple(c), L) for c in rgb])
            self.assertLess(np.abs(got - want).max(), 0.02, L)          # far under one step of 255

    def test_gradient(self):
        rng = np.random.default_rng(4)
        for n in (1, 2, 3, 5):
            cols = [tuple(int(v) for v in rng.integers(0, 256, 3)) for _ in range(n)]
            x = rng.uniform(-3, 3, 500)
            got = gradient_many(cols, x)
            for k in range(500):
                np.testing.assert_allclose(got[k], gradient(cols, float(x[k])), atol=1e-9)


class Guard(unittest.TestCase):
    def test_same_as_one_led_at_a_time(self):
        """Fed the same frames, the whole-bar guard holds back exactly what the old per-LED guard did."""
        rng = np.random.default_rng(5)
        n = 108
        old, new = FlashLimit(), FlashLimit()      # one LED at a time, and the whole bar at once
        held = recoloured = 0
        prev = rand_rgb(rng, n)
        for f in range(3000):
            now = 100 + f * 0.025 + rng.uniform(0, 0.004)
            rgb = rand_rgb(rng, n)
            if f % 3:
                rgb = np.where(rng.random((n, 1)) < 0.7, prev, rgb)       # most LEDs keep their colour a while
            level = np.where(rng.random(n) < 0.3, rng.choice([0.0, 4.0, 30.0, 60.0, 100.0], n), rng.uniform(0, 100, n))
            colour = xyz_many(rgb)
            want = [old(f"bar#{i}", now, tuple(colour[i]), float(level[i])) for i in range(n)]
            got_colour, got_level = new("bar", now, colour, level)
            np.testing.assert_array_equal(got_colour, np.array([w[0] for w in want]))
            np.testing.assert_array_equal(got_level, np.array([w[1] for w in want]))
            held += int((got_level != level).sum())
            recoloured += int((got_colour != colour).any(axis=1).sum())
            prev = rgb
        self.assertGreater(held, 100)        # the test really did make it hold flashes back
        self.assertGreater(recoloured, 100)  # and hold red changes back


class Driver(unittest.TestCase):
    def test_bytes(self):
        rng = np.random.default_rng(6)
        for reverse in (False, True):
            old = OldBar(108, reverse)
            drv = WledStrip({"ip": "192.0.2.1", "pixels": 108, "reverse": reverse}, FakeSock())
            drv.keep_alive = 0.0          # every frame goes (the bytes are read off the wire)
            for f in range(400):
                frame = rng.uniform(0, 255, (108, 3)) * rng.uniform(0, 1)
                if f % 5 == 0:
                    frame[:, :] = rng.uniform(0, 3)                 # near black
                a = np.frombuffer(old.bytes([tuple(px) for px in frame]), np.uint8).astype(int)
                b = np.frombuffer(new_bytes(drv, frame), np.uint8).astype(int)
                self.assertLessEqual(np.abs(a - b).max(), 1, (reverse, f))
            old = OldBar(108, reverse)
            self.assertEqual(new_bytes(drv, [(10, 20, 30)] * 50),   # a short list: padded with black, as before
                             old.bytes([(10, 20, 30)] * 50))


class Patterns(unittest.TestCase):
    def test_every_pattern_same_as_before(self):
        """Every pattern, frame after frame with hits, builds and changing music, against the old one LED at a time:
        the same palette positions and brightness, and the same random choices (embers, twinkles, ripples)."""
        for n in (108, 7, 1):
            for name in PATTERNS:
                rng = np.random.default_rng(8)
                old, new = PixelPatterns(n, seed=5), NewPatterns(n, seed=5)
                for f in range(300):
                    now = 50 + f * 0.025 + rng.uniform(0, 0.01)
                    ctx = {"level": float(rng.uniform(0, 1)), "hit": f % 9 == 0, "highs": float(rng.uniform(0, 1)),
                           "spectrum": [float(v) for v in rng.uniform(0, 1, 12)], "attack": float(rng.uniform(0, 0.4)),
                           "fade": float(rng.uniform(0.3, 2)), "speed": float(rng.uniform(0, 1)),
                           "drift": float(rng.uniform(0, 1)), "build_bars": float(rng.uniform(0, 8))}
                    want = np.array(old.render(name, now, dict(ctx)), dtype=float)
                    got = new.render(name, now, dict(ctx))
                    self.assertEqual(got.shape, (n, 2))
                    np.testing.assert_allclose(got, want, atol=1e-9, err_msg=f"{name}, {n} LEDs, frame {f}")


class WholeBar(unittest.TestCase):
    """The real engine and desk on a copy of the settings, old way against new, frame after frame."""
    STATE = ("pix_hit_seen", "pix_follow", "pix_name", "pix_fade")

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.desk = real_desk(self.addCleanup, self.dir.name)
        self.desk.master = 100
        bars = [l for l in self.desk.lights.values() if isinstance(l.driver, WledStrip)]
        self.assertTrue(bars, "no light bar in lights.json: these checks need one")
        self.bar = bars[0]

    def music(self, t, rng):
        loud = 0.5 + 0.4 * math.sin(t * 0.7)
        hit = (t % 0.5) < 0.03
        return Features(active=True, t=t, silent=False, bass=loud * (1.0 if hit else 0.4), mids=loud * 0.7,
                        highs=float(rng.uniform(0, 1)), energy=loud, phrase=loud, section=loud, perc=0.5, harm=0.6,
                        perc_share=0.4, lead=0.2, bpm=124, beat_confidence=0.8, key="A minor", key_confidence=0.7,
                        beat_anchor=0.0, beat_period=60 / 124, mood=-0.3, pan_mids=float(rng.uniform(-0.6, 0.6)),
                        spectrum=tuple(float(v) for v in rng.uniform(0, 1, 12)))

    def compare(self, frames: int, pick=None) -> int:
        eng, bar = self.desk.run.engine, self.bar
        if not hasattr(eng, "pix_spec"):   # the old way's level and spectrum (one set for the room, as it was then)
            eng.pix_level, eng.pix_level_t, eng.pix_spec = 0.0, 0.0, []
        eng._kit_play = lambda light_id, n, now, d, pos, lit: (pos, lit)   # the port check: hits on top are tested in test_kit
        n = bar.driver.pixels
        rng = np.random.default_rng(7)
        old_guard, new_guard = {}, FlashLimit()
        old_drv = OldBar(n, bar.driver.reverse)
        new_drv = WledStrip({"ip": "192.0.2.1", "pixels": n, "reverse": bar.driver.reverse}, FakeSock())
        new_drv.keep_alive = 0.0          # every frame goes (here the bytes are read off the wire)
        worst, t0 = 0, 1000.0
        old_pix = {}                       # the old way's patterns (tests/reference_pixels.py), side by side
        for f in range(frames):
            now = t0 + f * 0.025
            eng.update(now, self.music(now, rng))
            if pick:
                pick(eng, f, now)
            base = tuple(float(c) for c in rng.uniform(0, 255, 3)) if f % 4 == 0 else (200.0, 120.0, 90.0)
            saved = {k: copy.deepcopy(getattr(eng, k)) for k in self.STATE}
            state = random.getstate()
            new_pix, eng.pix = eng.pix, old_pix
            want = old_pixel_shape(eng, bar.id, n, now, base)
            old_pix, eng.pix = eng.pix, new_pix
            for k, v in saved.items():
                setattr(eng, k, v)
            random.setstate(state)
            rgb, lit = eng.pixel_shape(bar.id, n, now, base)
            np.testing.assert_allclose(rgb, np.array([w[0] for w in want], dtype=float), atol=0.02)
            np.testing.assert_allclose(lit, np.array([w[1] for w in want]), atol=1e-9)
            bright = 20 + 80 * abs(math.sin(now))
            a = np.frombuffer(old_drv.bytes(old_frame(old_guard, bar.id, now, want, bright)), np.uint8).astype(int)
            g_colour, g_level = new_guard(bar.id, now, xyz_many(rgb), bright * lit)
            b = np.frombuffer(new_bytes(new_drv, rgb_many(g_colour * g_level[:, None] / 100)), np.uint8).astype(int)
            worst = max(worst, int(np.abs(a - b).max()))
        self.assertLessEqual(worst, 1)
        return worst

    def test_music_every_pattern_and_crossfade(self):
        self.desk.set_mode("music")
        names = list(PATTERNS)
        palettes = [p["id"] for p in self.desk.palettes.all()][:6]

        def pick(eng, f, now):
            if f % 60 == 0:
                self.desk.tune_mode("music", palette=palettes[(f // 60) % len(palettes)])
            name, prev = names[(f // 20) % len(names)], names[(f // 20 + 5) % len(names)]
            eng.director.moves.move = replace(eng.director.moves.move, bars=((self.bar.id, name),))
            eng.pix_name[self.bar.id] = name
            if f % 40 < 20:
                eng.pix_fade[self.bar.id] = (prev, now - (f % 20) * 0.07)    # mid crossfade between two patterns
            else:
                eng.pix_fade.pop(self.bar.id, None)
        self.compare(len(names) * 20 * 2, pick)

    def test_living_and_theatre(self):
        palettes = [p["id"] for p in self.desk.palettes.all()][:8]
        for mode in ("living", "theatre"):
            self.desk.set_mode(mode)
            for pid in palettes:
                self.desk.tune_mode(mode, palette=pid)
                self.compare(40)

    def test_desk_frame(self):
        """The desk's own frame for the bar: what goes to the driver is n rows of colour, as before."""
        self.desk.set_mode("music")
        self.desk.run.start -= 100
        frame = self.desk.boss.frame(self.bar, self.desk.run.start + 100)[1]
        self.assertEqual(np.shape(frame), (self.bar.driver.pixels, 3))


if __name__ == "__main__":
    unittest.main()
