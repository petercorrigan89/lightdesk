"""Colour follows energy (Peter, 10 Nov 2026: "make the robot controlling the lights make educated decisions based on
what is best for what is happening. If evening them out seems better in the moment, do it, if having contrast seems
better do that"). A palette's colours give very different amounts of light at the same brightness (deep favez's about
3.5 times, Lavender haze's too, Neon night's 1.8): left alone, which colour came up made the room twice as bright or
half as bright by chance (the virtual room, 10 Nov: Chill on deep favez at 31% one run, 69% the next).

The colour plan (lightdesk/colourplan.py) decides on the bar line between
  - even: each colour's level raised or lowered so it gives the palette's average light (calm, steady listening), and
  - contrast: the colours' differences kept and used, the darker ones in quiet parts, the brighter ones as the
    energy lifts, so the brightest colour arrives with the lift on purpose.

Through the real desk on a stepped clock, in the afternoon, a deep (deep favez), a soft (Lavender haze) and a bright
(Neon night) palette, the chords picking different colours each run (a seed):

  - steady listening (a steady groove, Chill and Hype): the room's light is about the same whichever colours come up;
  - a lift (quiet, then a peak, Hype): the quiet part is in the palette's darker colours, the peak brings its
    brightest colour in, and the colours in the room give more light on the lift;
  - even never takes a light above the room's level (the vibe keeps its range);
  - a cue from what knows the song (cue_colour, for "knows the drop") steers the lean.

No lights contacted, nothing heard. About a minute.

Run: .venv/Scripts/python.exe -m unittest tests.test_colour_follows_energy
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
from lightdesk.colour import light_output
from lightdesk.drivers import WispDriver, WledStrip
from tests.helpers import FRAME, pin_monotonic, pin_wall_clock, real_desk
from tests.test_vibe_any_palette import DEEP_FAVEZ

PALETTES = ("mine-deep-favez", "lavender-haze", "neon-night")     # deep, soft, bright
HOUR = 15.0
SEEDS = (1, 2, 3)


def heard(t, energy, chroma, period=0.4):
    beat = (t % period) < 0.05
    return Features(active=True, t=t, source="line in", silent=False, bass=0.3 + 0.6 * beat, mids=0.5, highs=0.4,
                    energy=energy, phrase=energy, section=energy, perc=0.7, harm=0.6, perc_share=0.5, lead=0.2,
                    bpm=60 / period, beat_confidence=0.9, key="E major", key_confidence=0.7, beat_anchor=0.0,
                    beat_period=period, drive=0.7, tone=0.5, chroma=chroma)


def play(add_cleanup, palette, vibe, script, seed, each=None):
    """The desk in Music on this palette and vibe hearing `script` ((seconds, energy, name) parts; the chords, from
    `seed`, choose the colours). For each named part, over its second half: the room's light (each bulb's level x its
    colour's light_output, averaged), the light of the colours the bulbs show (each one's palette colour), the
    brightest of them, and the engine. each(engine, desk) after every frame."""
    # (the shared listener's sound and the random picks go back as they were: later tests read both)
    add_cleanup(setattr, desk_mod.listener, "features", desk_mod.listener.features)
    add_cleanup(random.setstate, random.getstate())
    random.seed(seed)
    chroma = tuple(float(x) for x in np.random.default_rng(seed).random(12))
    folder = tempfile.TemporaryDirectory()
    add_cleanup(folder.cleanup)
    names = [f"Favez {k + 1}" for k in range(len(DEEP_FAVEZ))]
    (Path(folder.name) / "palettes.json").write_text(json.dumps(
        {"palettes": [{"id": "mine-deep-favez", "name": "deep favez", "mood": "Your palette", "colours": names}],
         "colours": [{"name": n, "rgb": list(rgb)} for n, rgb in zip(names, DEEP_FAVEZ)]}), encoding="utf-8")
    pinned = ExitStack()
    clock = pin_monotonic(pinned.callback, 1000.0)
    out = {}
    try:
        d = real_desk(add_cleanup, folder.name)
        d._hour = lambda: HOUR
        d.house.hour_fn = lambda: HOUR
        d.tune_mode("music", palette=palette, vibe=vibe, excitement=1.0, by="test")
        d.set_mode("music")
        d.set_master(100, by="test")
        eng = d.run.engine
        eng.hour_fn = lambda: HOUR
        for seconds, energy, name in script:
            room, shown, top = [], [], []
            frames = round(seconds / FRAME)
            for k in range(frames):
                clock.t += FRAME
                desk_mod.listener.features = heard(clock.t, energy, chroma)
                d.begin_frame(clock.t, False)
                lit, cols = [], []
                for i in d._all_ids():
                    light = d.lights[i]
                    if isinstance(light.driver, (WledStrip, WispDriver)) or i in eng.echo:
                        continue
                    o = d.boss.output(light)
                    if name and k >= frames // 2 and o.on and o.rgb is not None:
                        lit.append(light_output(o.rgb) * (o.exact if o.exact is not None else o.brightness))
                        cols.append(light_output(eng.light_colour[i].to))
                if each is not None:
                    each(eng, d)
                if lit:
                    room.append(np.mean(lit))
                    shown.append(np.mean(cols))
                    top.append(max(cols))
            if name:
                out[name] = {"room": float(np.mean(room)), "shown": float(np.mean(shown)), "top": float(np.mean(top)),
                             "section": eng.song.section, "engine": eng}
    finally:
        pinned.close()
    return out


class SteadyListening(unittest.TestCase):
    """A steady groove: whichever colours the chords bring, the room gives about the same light."""

    @classmethod
    def setUpClass(cls):
        pin_wall_clock(cls.addClassCleanup, HOUR)
        cls.r = {(p, v, s): play(cls.addClassCleanup, p, v, [(20, 0.6, None), (14, 0.6, "steady")], s)["steady"]
                 for p in PALETTES for v in ("chill", "hype") for s in SEEDS}

    def test_no_swings_from_which_colour_comes_up(self):
        for p in PALETTES:
            for v in ("chill", "hype"):
                rooms = [self.r[p, v, s]["room"] for s in SEEDS]
                colours = [self.r[p, v, s]["shown"] for s in SEEDS]
                self.assertLess(max(colours) / min(colours), 4.0, (p, v))         # (the colours did differ, or not)
                # before: up to 2.6 times on Lavender haze, 1.5 on Neon night, 1.2 on deep favez
                self.assertLessEqual(max(rooms) / min(rooms), 1.25, (p, v, [round(x, 2) for x in rooms]))

    def test_it_is_even(self):
        for key, r in self.r.items():
            self.assertEqual(r["section"], "groove", key)
            self.assertLess(r["engine"].contrast_amount, 0.35, key)


class TheLift(unittest.TestCase):
    """Quiet, then a peak (Hype): the darker colours in the quiet part, the brightest arriving with the lift."""

    @classmethod
    def setUpClass(cls):
        pin_wall_clock(cls.addClassCleanup, HOUR)
        cls.light = {}
        cls.r = {}
        for p in PALETTES:
            for s in SEEDS[:2]:
                cls.r[p, s] = play(cls.addClassCleanup, p, "hype",
                                   [(14, 0.6, None), (16, 0.3, "quiet"), (16, 0.97, "lift")], s)

    def test_dark_to_bright(self):
        for (p, s), r in self.r.items():
            q, lift = r["quiet"], r["lift"]
            self.assertEqual((q["section"], lift["section"]), ("quiet", "peak"), (p, s))
            # (intentional colour: the jobs, from his order) the quiet room is in key, fill and shadow, never his
            # accent; the lift brings the accent (his tertiary) to the dome
            r = q["engine"].roles()
            self.assertLessEqual(q["top"], max(light_output(c) for c in (r.key, r.fill, r.shadow)) + 1e-6, (p, s))
            acc = light_output(lift["engine"].roles().accent)
            self.assertGreaterEqual(lift["top"], acc - 1e-6, (p, s, "the accent comes with the lift"))
            # (the room's light, not the raw colours: on deep favez his first three colours are near-identical reds,
            # so the lift is the vibe's level and the accent, not the colours)
            self.assertGreater(lift["room"], 1.05 * q["room"], (p, s, q["room"], lift["room"]))
            self.assertGreater(getattr(lift["engine"], "contrast_amount", 0.0), 0.8, (p, s))


class InsideTheVibe(unittest.TestCase):
    def test_even_never_lifts_a_light_above_the_room(self):
        """Evening out lifts the darker colours, but never past the room's own level (the master, with the peak's
        headroom): the vibe keeps its range."""
        pin_wall_clock(self.addCleanup, HOUR)
        over, lifted = [-1e9], [1.0]

        def each(eng, d):
            top = eng.level * eng._headroom()
            for i in d._all_ids():
                o = d.boss.output(d.lights[i])
                if o.on and not isinstance(d.lights[i].driver, (WledStrip, WispDriver)):
                    over[0] = max(over[0], (o.exact if o.exact is not None else o.brightness) - top)
            seen = eng.perception()
            if not hasattr(seen.even, "spy"):                   # the evening out's lifts, as the engine gets them
                real = seen.even

                def spy(*a, **k):
                    g = real(*a, **k)
                    lifted[0] = max(lifted[0], g)
                    return g
                spy.spy = True
                seen.even = spy
        # (Fireside: its fill, Rust, is a dark warm colour in the room; intentional colour keeps Lavender haze's dark
        # violet out of its jobs, and its blue-violet fill is never lifted: Purkinje)
        play(self.addCleanup, "fireside", "chill", [(10, 0.6, None)], 2, each)
        self.assertGreater(lifted[0], 1.1, "(some colour was lifted)")
        self.assertLessEqual(over[0], 0.5)

    def test_blues_are_not_lifted_when_dim_or_late(self):
        """In dim light the eye favours blues and greens (Purkinje), and Peter finds them too bright late at night:
        evening out may lower them but never lifts them then. In a bright room by day it may."""
        from lightdesk.perception import Perception
        deep_blue, magenta = (20, 30, 160), (230, 40, 140)
        seen = Perception([deep_blue, magenta])
        self.assertGreater(seen.even(deep_blue, 1.0, (0.0, 0.0), 100.0, 0.0), 1.2)           # by day, full room
        self.assertLessEqual(seen.even(deep_blue, 1.0, (0.0, 0.0), 10.0, 0.0), 1.0)          # dim
        self.assertLessEqual(seen.even(deep_blue, 1.0, (0.0, 0.0), 100.0, 1.0), 1.0)         # late
        self.assertLess(seen.even(magenta, 1.0, (0.0, 0.0), 100.0, 1.0), 1.0)                # (the brighter one down)

    def test_a_cue_lands_on_the_next_bar_line_and_holds_its_bars(self):
        """What knows the song can hold the lean for some bars (a known build ramps it, a known drop goes bright): from
        the next bar line, for exactly the bars asked."""
        pin_wall_clock(self.addCleanup, HOUR)
        at, by_bar = [], {}

        def each(eng, d):
            bar = eng.song.bar_no
            if bar is None or eng.song.section != "peak":
                return
            if not at:
                eng.cue_colour(lean=-1.0, contrast=1.0, bars=2)
                at.append(bar)
            by_bar.setdefault(bar, (eng.lean,))
            by_bar[bar] = by_bar[bar] if bar == at[0] else (eng.lean,)
        play(self.addCleanup, "mine-deep-favez", "hype", [(14, 0.6, None), (12, 0.97, "peak")], 1, each)
        b = at[0]
        self.assertTrue(all(k in by_bar for k in (b, b + 1, b + 2, b + 3)), (b, sorted(by_bar)))
        self.assertEqual(by_bar[b][0], 1.0, "not mid-bar: the bar it came in on keeps its lean")
        self.assertEqual((by_bar[b + 1][0], by_bar[b + 2][0]), (-1.0, -1.0), "the next two bars, as cued")
        self.assertEqual(by_bar[b + 3][0], 1.0, "and no longer")


class ThePlan(unittest.TestCase):
    """The colour plan on its own (colourplan.ColourPlan)."""

    def test_a_groove_moves_its_lean_on_phrase_lines_only(self):
        """In a groove the lean follows the music a little (up when it's above its usual), but only on phrase lines and
        past a dead-band, so a groove that wobbles bar to bar doesn't flip the room's colours every other bar."""
        from types import SimpleNamespace
        from lightdesk.colourplan import ColourPlan
        plan = ColourPlan(lambda: HOUR)
        song = SimpleNamespace(section="groove", drop_time=-99.0, bars=[{"energy": 0.6}] * 8, e_mean=0.6, e_var=0.01,
                               build_bars=0)
        d = {"contrast": 0.95}
        leans = []
        for bar in range(1, 33):
            wobble = 0.68 if bar % 2 else 0.52                       # above and below its usual, bar by bar
            if bar >= 16:
                wobble = 0.75                                        # then clearly above it
            leans.append(plan._aim(song, SimpleNamespace(phrase=wobble), d, 0.0, 0.0, bar % 8 == 0)[1])
        changes = [bar for bar, (a, b) in enumerate(zip(leans, leans[1:]), start=2) if a != b]
        self.assertTrue(all(bar % 8 == 0 for bar in changes), changes)
        self.assertLessEqual(len(changes), 2, changes)
        self.assertEqual(leans[-1], 0.5)


if __name__ == "__main__":
    unittest.main()
