"""Any palette with any vibe (Peter, 10 Nov 2026: "the palette shouldn't have an impact on the feeling of the lights.
Any palette should work with any vibe"). The palette chooses the colours; the vibe owns the feel: the level range,
the contrast, the movement, the hits.

Seen in the virtual room on 9 Nov (clip ab-hype-vs-chill): on his palette "deep favez", Hype ran at about 15-35%
while Chill ran at 55-80% at the same moment of the same song. The cause wasn't the palette: the brightness the
desk sent was the same on every palette. Every move in Music (the beat, the turns between lights, a fixture's
travelling swell) only took light away from the top, so the vibes that move most sat darkest, Hype's tops and all
(it averaged 44% at a peak to Chill's 68%, on every palette). Deep favez only made it plain, its deep colours giving
less light on top. Now the moves swing round their own average (engine._swing), and a deep palette's hit, which
skips the paler-colour flash to stay deep, is a lift in level instead, by the light the paler flash would give on that light, measured (PR 4).

Through the real desk on a stepped clock, made-up loud music settling into a peak, in the afternoon, as it ships (colour
follows energy and all): every vibe on a deep palette (deep favez, copied here from the Pi), a soft one (Lavender haze)
and a bright one (Neon night). Measured as the light the bulbs give, against the palette's own average light (each
palette's colours give different light: deep favez's far less), so palette compares with palette by what he sees:

  - the calm vibes, which colour follows energy evens out (Ambient, Chill), give the same light on every palette;
  - the vibes keep their order on each palette, the deep one included: the range and the movement grow from Ambient
    to Hype;
  - Hype is judged by its own rules, not against Chill (manager's call 2, 3 Dec: energetic light is judged by its
    peaks and contrast, research/04-light-sound-colour.md:11, :54-55, :283): its peaks reach properly bright and its
    lights stand apart from each other, on every palette.

No lights contacted, nothing heard. About 30 seconds.

Run: .venv/Scripts/python.exe -m unittest tests.test_vibe_any_palette
"""
import json
from contextlib import ExitStack
import random
import tempfile
import unittest
from pathlib import Path

import numpy as np

from lightdesk import desk as desk_mod
from lightdesk.audio import Features
from lightdesk.drivers import WispDriver, WledE131SunBulb, WledStrip
from lightdesk.colour import light_output
from lightdesk.perception import deep_amount, harmonic_mean
from tests.helpers import FRAME, pin_monotonic, pin_wall_clock, real_desk

VIBES = ("ambient", "chill", "groove", "party", "hype")
# Peter's "deep favez" as the Pi has it (10 Nov 2026): wines, reds, plums and violets, every one of them deep.
DEEP_FAVEZ = [(150, 0, 70), (140, 0, 60), (150, 20, 50), (160, 0, 45), (170, 0, 40), (165, 0, 15), (150, 0, 8),
              (130, 20, 10), (125, 0, 30), (125, 0, 45), (105, 10, 12), (100, 0, 25), (100, 0, 40), (110, 0, 60),
              (120, 0, 80), (110, 0, 90), (100, 0, 105), (95, 0, 125), (80, 0, 170), (95, 0, 190), (100, 40, 195),
              (105, 0, 220), (90, 0, 255), (130, 0, 220), (120, 0, 185), (110, 0, 140), (115, 0, 115), (125, 0, 95),
              (140, 20, 90)]
DEEP_ID = "mine-deep-favez"
PALETTES = (DEEP_ID, "lavender-haze", "neon-night")     # deep, soft, bright
HOUR = 15.0
SECONDS, WARM, KEEP = 32.0, 12.0, 12.0     # the song: a groove, then loud from WARM; the last KEEP seconds measured


def loud(t, energy, period=0.4):
    beat = (t % period) < 0.05
    return Features(active=True, t=t, source="line in", silent=False, bass=0.3 + 0.6 * beat, mids=0.5, highs=0.4,
                    energy=energy, phrase=energy, section=energy, perc=0.7, harm=0.6, perc_share=0.5, lead=0.2,
                    bpm=60 / period, beat_confidence=0.9, key="E major", key_confidence=0.7, beat_anchor=0.0,
                    beat_period=period, drive=0.7, tone=0.5, kick_t=t - t % period, kick=1.0)   # (the listener's kick: a steady kick is the loudest of its second, so 1.0)


def lightness(light: float) -> float:
    """CIE L* of a bulb's light (100: the palette's average colour at full, as measure gives it): how bright it looks,
    a cube root above a small straight toe (research/04-light-sound-colour.md:145, where the bottom of the range is
    where the change you see is)."""
    y = max(light, 0.0) / 100
    return 116 * y ** (1 / 3) - 16 if y > (6 / 29) ** 3 else y * (29 / 3) ** 3


def measure(add_cleanup, palette: str, vibe: str) -> dict:
    """This vibe on this palette: every bulb's brightness over the last KEEP seconds (the hallway left out: it only
    drifts with the room), as mean, 10th and 90th percentile, and its movement (points a second); and the light they
    give (light*: the same, plus its 95th percentile and the contrast between the bulbs, the brightest over the
    dimmest at each moment, the middle moment's, and its movement as it looks: seen_move, in lightness), and the lit bulbs' mean saturation (HSV's, of the colour sent)."""
    # (the shared listener's sound and the random picks go back as they were: later tests read both)
    add_cleanup(setattr, desk_mod.listener, "features", desk_mod.listener.features)
    add_cleanup(random.setstate, random.getstate())
    random.seed(7)
    folder = tempfile.TemporaryDirectory()
    add_cleanup(folder.cleanup)
    names = [f"Favez {k + 1}" for k in range(len(DEEP_FAVEZ))]
    (Path(folder.name) / "palettes.json").write_text(json.dumps(
        {"palettes": [{"id": DEEP_ID, "name": "deep favez", "mood": "Your palette", "colours": names}],
         "colours": [{"name": n, "rgb": list(rgb)} for n, rgb in zip(names, DEEP_FAVEZ)]}), encoding="utf-8")
    pinned = ExitStack()
    clock = pin_monotonic(pinned.callback, 1000.0)
    try:
        d = real_desk(add_cleanup, folder.name)
        d._hour = lambda: HOUR
        d.house.hour_fn = lambda: HOUR
        d.tune_mode("music", palette=palette, vibe=vibe, excitement=1.0, by="test")
        d.set_mode("music")
        d.set_master(100, by="test")
        eng = d.run.engine
        eng.hour_fn = lambda: HOUR
        levels, moves, prev = [], [], {}
        lights, light_moves, prev_light = [], [], {}
        seen_moves = []     # the same movement as it looks (lightness: L* points a second)
        average = {}        # the palette's average light on each light model (they give different light)
        contrasts = []
        sats = []           # each lit bulb's colour as sent: its saturation (max - min over max, as HSV)
        for k in range(round(SECONDS / FRAME)):
            clock.t += FRAME
            moment = []
            desk_mod.listener.features = loud(clock.t, 0.55 if k * FRAME < WARM else 0.97)
            d.begin_frame(clock.t, False)
            for i in d._all_ids():
                light = d.lights[i]
                if isinstance(light.driver, (WledStrip, WispDriver)) or i in eng.echo:
                    continue
                o = d.boss.output(light)
                if k * FRAME < SECONDS - KEEP:
                    continue
                lv = (o.exact if o.exact is not None else o.brightness) if o.on else 0.0
                levels.append(lv)
                if i in prev:
                    moves.append(abs(lv - prev[i]) / FRAME)
                prev[i] = lv
                # the light it gives, against the palette's average light at that level (100: the palette's average
                # colour at full): what he sees, palette for palette
                model = light.driver.translator
                avg = average.get(model.light_key)
                if avg is None:
                    avg = average[model.light_key] = harmonic_mean([light_output(c, model) for c in eng.colours])
                lt = lv * light_output(o.rgb, model) / avg if o.on and o.rgb is not None else 0.0
                lights.append(lt)
                moment.append(lt)
                if o.on and o.rgb is not None and max(o.rgb) > 0:
                    sats.append((max(o.rgb) - min(o.rgb)) / max(o.rgb))
                if i in prev_light:
                    light_moves.append(abs(lt - prev_light[i]) / FRAME)
                    seen_moves.append(abs(lightness(lt) - lightness(prev_light[i])) / FRAME)
                prev_light[i] = lt
            if moment:
                contrasts.append(max(moment) / max(min(moment), 1.0))    # (an off bulb counts as 1: no divide by 0)
        section = eng.song.section
    finally:
        pinned.close()
    a, lt = np.array(levels), np.array(lights)
    return {"section": section, "mean": a.mean(), "p10": np.percentile(a, 10), "p90": np.percentile(a, 90),
            "move": float(np.mean(moves)), "light": lt.mean(), "light_p10": np.percentile(lt, 10),
            "light_p90": np.percentile(lt, 90), "light_p95": np.percentile(lt, 95),
            "light_move": float(np.mean(light_moves)), "light_contrast": float(np.median(contrasts)),
            "saturation": float(np.mean(sats)), "seen_move": float(np.mean(seen_moves))}


class AnyPaletteAnyVibe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pin_wall_clock(cls.addClassCleanup, HOUR)
        cls.r = {(p, v): measure(cls.addClassCleanup, p, v) for p in PALETTES for v in VIBES}

    def show(self, *keys):
        return "; ".join(f"{p} {v}: {self.r[p, v]['light']:.0f} ({self.r[p, v]['light_p10']:.0f}-"
                         f"{self.r[p, v]['light_p90']:.0f}, p95 {self.r[p, v]['light_p95']:.0f}), moves "
                         f"{self.r[p, v]['light_move']:.0f}/s (seen {self.r[p, v]['seen_move']:.0f}), contrast "
                         f"{self.r[p, v]['light_contrast']:.1f}, saturation {self.r[p, v]['saturation']:.3f}"
                         for p, v in keys)

    def test_the_palettes_are_what_they_say(self):
        from lightdesk.palettes import PALETTES as BUILT_IN, PaletteStore
        self.assertEqual(deep_amount(DEEP_FAVEZ), 1.0)
        store = PaletteStore(Path(tempfile.gettempdir()) / "no-such-palettes.json")
        for pid in PALETTES[1:]:
            self.assertTrue(any(p["id"] == pid for p in BUILT_IN), pid)
            self.assertEqual(deep_amount(store.rgbs(pid)), 0.0, pid)        # (so the deep one is the only deep one)

    def test_the_song_reached_its_peak(self):
        for key, r in self.r.items():
            self.assertEqual(r["section"], "peak", key)

    def test_ambient_gives_the_same_light_on_every_palette(self):
        self.check_calm_vibe("ambient")

    def test_chill_gives_the_same_light_on_every_palette(self):
        self.check_calm_vibe("chill")

    def check_calm_vibe(self, v):
        keys = [(p, v) for p in PALETTES]
        # (Ambient's range: the bulbs' ceiling, 2 Dec: Lavender haze's violet fill gives less light at full than the
        # room wants, so the make-up lifts its other colours past the rest (p90 110 to Neon night's 81) while
        # that fill sits low (p10 60 to 77); the average still holds to 8%. Peter's "A", 2 Dec: p10/p90 widen as
        # far as the bulb ceiling needs)
        band = 0.32 if v == "ambient" else 0.2
        for what, tol in (("light", 0.08), ("light_p10", band), ("light_p90", 0.4 if v == "ambient" else 0.2)):
            got = [self.r[k][what] for k in keys]
            self.assertLessEqual(max(got) / min(got), 1 + tol, f"{what}: {self.show(*keys)}")

    def test_the_vibes_keep_their_order(self):
        """Each livelier vibe: a range and movement at least as big. Movement is as it looks (seen_move, in lightness:
        research/04-light-sound-colour.md:145), since 3 Dec: in raw light points a light dipping deeper moves fewer
        points for the same change seen, so Hype's deep dips (DEEP_FILL) read as less movement when they weren't. It
        needs no slack (measured 3 Dec, Ambient to Hype: deep favez 1, 29, 42, 48, 51; Lavender haze 1, 36, 56, 61, 67;
        Neon night 1, 44, 59, 64, 68), where raw points needed 10 between Party and Hype."""
        for p in PALETTES:
            keys = [(p, v) for v in VIBES]
            spans = [self.r[k]["light_p90"] - self.r[k]["light_p10"] for k in keys]
            moves = [self.r[k]["seen_move"] for k in keys]
            for a, b in zip(range(len(VIBES)), range(1, len(VIBES))):
                # (the range slack is 3% since 2 Dec, not 3: Groove to Hype all get the full job split, so their range
                # ties by design, and with the role gains gone Lavender haze's grew 112 to 166, where the same small
                # wiggle (Party 169, Hype 166) passed an absolute 3 that was sized for the old, smaller ranges)
                self.assertGreaterEqual(spans[b], 0.97 * spans[a], f"range, {VIBES[a]} > {VIBES[b]}: {self.show(*keys)}")
                self.assertGreaterEqual(moves[b], moves[a], f"moves, {VIBES[a]} > {VIBES[b]}: {self.show(*keys)}")
            self.assertGreater(spans[-1], 3 * spans[0], self.show(*keys))      # Ambient calmest, Hype most
            self.assertGreater(moves[-1], 10 * moves[0], self.show(*keys))

    def test_hype_is_the_step_up_from_party(self):
        """Peter (3 Dec): Hype should feel like the step up from Party (he'd flipped between them and Party felt way
        more exciting). Judged on the research's arousal measures together (research/04-light-sound-colour.md:283:
        brightness, motion, contrast between layers, saturation): none lower than Party's, and the contrast between
        layers clearly higher. Peaks (light_p95) and saturation tie by design (the same room level and the same
        palette), so each may sit a hair under: peaks 1 lightness point (L*), saturation 0.01, both the builder's
        choice (3 Dec) on the measurement, where the gaps were at most 0.7 L* (deep favez 117 to 115) and 0.001. Measured
        3 Dec, Party / Hype: contrast 3.7 / 15.7, 3.6 / 16.1, 3.6 / 12.3; movement seen 48 / 51, 61 / 67, 64 / 68 (deep
        favez, Lavender haze, Neon night)."""
        for p in PALETTES:
            party, hype = self.r[p, "party"], self.r[p, "hype"]
            msg = self.show((p, "party"), (p, "hype"))
            # - 1 L*: Claude's choice (3 Dec), not Peter's. Basis: peaks tie by design, measured gaps at most 0.7 L* (deep
            # favez 117 to 115 in light level); 1 sits just over that and under the ~2.3 colour difference (Delta E) commonly
            # cited as just noticeable.
            self.assertGreaterEqual(lightness(hype["light_p95"]), lightness(party["light_p95"]) - 1.0, f"peaks: {msg}")
            self.assertGreaterEqual(hype["saturation"], party["saturation"] - 0.01, f"saturation: {msg}")
            self.assertGreaterEqual(hype["seen_move"], party["seen_move"], f"movement: {msg}")
            # 2x: Claude's choice (3 Dec), not Peter's or the research's. Basis: Hype measured 3.4-4.5x Party's contrast
            # (12.3 / 3.6 to 16.1 / 3.6, above); 2x sits well under that, so tuning doesn't trip it, but fails if
            # Hype's lights fall back toward Party's even room.
            self.assertGreater(hype["light_contrast"], 2 * party["light_contrast"], f"contrast: {msg}")

    def test_hypes_peaks_reach_properly_bright_on_every_palette(self):
        """Hype's peaks (its 95th percentile of light) reach at least 100, the palette's own average colour at full
        level, on every palette, the deep one included. The guard for 10 Nov (commit 14c624b): Peter saw Hype at about
        15-35% on deep favez, tops about 63%, far under this. Threshold: the builder's choice (PR 4, 3 Dec), on the
        measurement: deep favez 115, Lavender haze 143, Neon night 139 (the research: energetic light is judged by its
        peaks, research/04-light-sound-colour.md:11, :283)."""
        for p in PALETTES:
            self.assertGreaterEqual(self.r[p, "hype"]["light_p95"], 100.0, self.show((p, "hype")))

    def test_hypes_lights_stand_apart_on_every_palette(self):
        """Hype's contrast between the bulbs (the brightest over the dimmest at each moment, the middle moment's) is at
        least 10:1 on every palette: the research's "dramatic" contrast between layers (research/04-light-sound-colour.md
        :54), with the dim ones still lit (:48). Peter approved the deeper dips that reach it on 3 Dec (engine.DEEP_GLOW,
        DEEP_FILL); before them Hype measured 3.8-4.1, under PR 4's floor of the "noticeable" 3:1. Measured with them:
        deep favez 15.7, Lavender haze 16.1, Neon night 12.3 (Chill 1.6, 1.5, 1.6, unchanged)."""
        for p in PALETTES:
            self.assertGreaterEqual(self.r[p, "hype"]["light_contrast"], 10.0,
                                    f"{self.show((p, 'hype'))}, contrast {self.r[p, 'hype']['light_contrast']:.1f}")


class DeepHit(unittest.TestCase):
    """Perception.hit: a deep palette's accent lifts the level by the light the paler flash would give on that light
    model, to the power HIT_STRENGTH, never past the top."""
    RGB = (150, 0, 70)

    def lift(self, deep, flash, model=None):
        from lightdesk.colour import paler
        from lightdesk.perception import HIT_STRENGTH
        rgb = self.RGB
        return (light_output(paler(rgb, flash * deep.deep), model) / light_output(rgb, model)) ** HIT_STRENGTH

    def test_the_paler_flashs_light_at_hit_strength(self):
        from lightdesk.perception import Perception
        deep = Perception(DEEP_FAVEZ)
        self.assertGreater(deep.deep, 0.0)
        for flash in (1.0, 0.5):
            self.assertAlmostEqual(deep.hit(40.0, 100.0, flash, self.RGB), 40.0 * self.lift(deep, flash), places=6)
        self.assertGreater(deep.hit(40.0, 100.0, 1.0, self.RGB), deep.hit(40.0, 100.0, 0.5, self.RGB))
        self.assertGreater(deep.hit(40.0, 100.0, 0.5, self.RGB), 40.0)
        self.assertEqual(deep.hit(100.0, 100.0, 1.0, self.RGB), 100.0)          # never past the top
        self.assertEqual(deep.hit(90.0, 100.0, 1.0, self.RGB), min(100.0, 90.0 * self.lift(deep, 1.0)))
        self.assertEqual(deep.hit(40.0, 100.0, 0.0, self.RGB), 40.0)            # no accent, no hit

    def test_each_light_model_its_own_lift(self):
        from lightdesk.perception import Perception
        from lightdesk.profiles import colour_profiles
        from lightdesk.translate import for_light
        deep = Perception(DEEP_FAVEZ)
        bulb = for_light(WledE131SunBulb, colour_profiles()["athom-rgbcct"])
        self.assertAlmostEqual(deep.hit(40.0, 100.0, 1.0, self.RGB, bulb), 40.0 * self.lift(deep, 1.0, bulb), places=6)
        self.assertNotAlmostEqual(self.lift(deep, 1.0, bulb), self.lift(deep, 1.0), places=3)

    def test_not_deep_no_hit(self):
        from lightdesk.perception import Perception
        self.assertEqual(Perception([(255, 120, 40), (40, 200, 255)]).hit(40.0, 100.0, 1.0, (255, 120, 40)), 40.0)


if __name__ == "__main__":
    unittest.main()
