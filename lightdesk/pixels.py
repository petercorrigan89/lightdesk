"""Pixel patterns for lights made of many LEDs (the WLED light bar), driven by the music.

Each pattern returns, for every LED (left to right as you face the room), a palette position (0-1, where
the engine picks the colour from the palette in play) and how lit it is (0-1). Ideas from WLED's
sound-reactive set (Gravcenter, Ripple Peak/Puddlepeak, Waterfall, Freqwave), its ambient set (Pacifica,
Fire, Twinkle, Meteor) and the "phaser" model of pro consoles (a waveform spread across fixtures, with a
width and mirrored wings). All are flash-safe by design: anything that pulses is tied to drum hits, which
the engine limits to 3 a second, and the desk's flash guard checks every LED as well.

Patterns: meter, ripples, spectrum, waterfall, pacifica, embers, twinkle, comets, stack, phaser,
and from the colour research (docs/research/light-and-colour-research.html): shimmer, field, edge.
"""
import math
import random

import numpy as np

from .blocks import Look, block_mask, wobble_treatment

NAMES = {
    "meter": "Meter", "ripples": "Ripples", "spectrum": "Spectrum", "waterfall": "Waterfall",
    "pacifica": "Ocean", "embers": "Embers", "twinkle": "Twinkle", "comets": "Comets",
    "stack": "Build-up", "phaser": "Phaser", "shimmer": "Shimmer", "field": "Field", "edge": "Edge",
}
DESCRIPTIONS = {
    "meter": "a level meter grows from the middle with the music, with a peak that falls back",
    "ripples": "drum hits drop ripples that spread out along the bar",
    "spectrum": "the music's frequencies: bass in the middle, highs out at the ends",
    "waterfall": "the sound flows out from the middle to both ends",
    "pacifica": "slow layered swells rolling along like waves",
    "embers": "warm embers glowing up and dying away",
    "twinkle": "single lights fading up and down at random",
    "comets": "comets with tails race across on the big hits",
    "stack": "fills in from both ends as a build rises",
    "phaser": "a smooth wave moving outwards from the middle",
    "shimmer": "colours of equal brightness drifting through each other, like light on water (Monet)",
    "field": "one slow field of colour that breathes, after James Turrell",
    "edge": "two colours of equal brightness meeting at a slowly moving border that hums (Albers)",
}
# Which patterns each vibe uses, for each part of the song (moves.py picks among them for variety).
# Each vibe keeps its own language, so the room never feels like a different show has cut in:
#   Ambient  everything flows; nothing reacts to single hits. Swells, embers, slow waves.
#   Chill    still flowing, with gentle movement on the beat: soft ripples at most, never punches.
#   Groove   the middle: follows the music's shape (waterfall, phaser, a meter) and ripples on the peaks.
#   Party    reacts to the music: meter, spectrum and ripples, comets saved for the peaks.
#   Hype     the punchy set: meter, spectrum and comets, with sparse twinkle in the quiet parts so the
#            drop has darkness to land in (contrast is the effect).
# Builds are "Build-up" (stack) everywhere: the bar filling in is how every vibe signals a drop is coming. The
# patterns that hit hard (comets, meter, spectrum) only appear from Groove up, and the slow ambient ones
# (ocean, embers) stay below Party, so a Chill evening never gets a Hype pattern and the other way round.
BY_VIBE = {
    "ambient": {"silence": ["field"], "quiet": ["field", "shimmer", "pacifica"], "breakdown": ["field", "pacifica"],
                "reset": ["field"], "groove": ["shimmer", "field", "pacifica"], "build": ["stack"],
                "peak": ["shimmer", "waterfall"]},
    "chill":   {"silence": ["field"], "quiet": ["shimmer", "pacifica", "embers", "field"], "breakdown": ["field", "twinkle"],
                "reset": ["field", "pacifica"], "groove": ["shimmer", "phaser", "waterfall"], "build": ["stack"],
                "peak": ["waterfall", "shimmer", "ripples"]},
    "groove":  {"silence": ["field"], "quiet": ["shimmer", "pacifica", "twinkle"], "breakdown": ["twinkle", "field"],
                "reset": ["phaser", "field"], "groove": ["waterfall", "phaser", "shimmer", "edge"], "build": ["stack"],
                "peak": ["ripples", "waterfall", "spectrum", "edge"]},
    "party":   {"silence": ["twinkle"], "quiet": ["twinkle", "shimmer"], "breakdown": ["twinkle", "field"],
                "reset": ["phaser", "waterfall"], "groove": ["meter", "spectrum", "edge", "waterfall"], "build": ["stack"],
                "peak": ["ripples", "spectrum", "edge"]},
    "hype":    {"silence": ["twinkle"], "quiet": ["twinkle", "field", "shimmer"], "breakdown": ["twinkle"],
                "reset": ["phaser"], "groove": ["meter", "spectrum", "edge", "waterfall"], "build": ["stack"],
                "peak": ["ripples", "spectrum", "meter", "edge", "waterfall"]},   # (+ waterfall, shimmer: Peter's own
                                                                                 # Hype list, 11 Nov 2026)
}
# Patterns whose colours are all set to the same perceived lightness: the eye reads equal-lightness
# colour as movement and shimmer, with no change in brightness at all (Livingstone).
ISOLUMINANT = {"shimmer", "field", "edge"}
# Without a vibe: which patterns suit each part of the song.
BY_SECTION = {
    "silence": ["pacifica"],
    "quiet": ["pacifica", "twinkle", "embers"],
    "breakdown": ["pacifica", "twinkle"],
    "reset": ["pacifica", "phaser"],
    "groove": ["meter", "waterfall", "phaser", "spectrum"],
    "build": ["stack"],
    "peak": ["ripples", "spectrum", "waterfall"],
}


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def bloom(age: float, c: dict) -> float:
    """New things (a ripple, a comet) fade in over the vibe's attack instead of popping on: gently in
    Ambient and Chill, quick in Hype."""
    a = c.get("attack", 0.05)
    x = clamp01(age / a) if a > 0 else 1.0
    return x * x * (3 - 2 * x)


class PixelPatterns:
    """Keeps the moving state for one pixel light (ripples in flight, the meter's falling peak, embers...).

    Each pattern works on the whole bar at once (numpy): one LED at a time in plain Python, 40 times a second,
    was too much for a Raspberry Pi 3. Same formulas, step for step, and the same random choices in the same
    order. A pattern gives an array of n rows: (palette position, how lit)."""

    def __init__(self, n: int, seed: int = 1):
        self.n = n
        self.rng = random.Random(seed)
        self.ripples: list[tuple[float, float, float]] = []     # (start time, position, palette position)
        self.comets: list[tuple[float, float]] = []              # (start time, palette position)
        self.peak = 0.0                                          # meter's falling peak (0-1 from the middle)
        self.peak_v = 0.0
        self.flow = [(0.0, 0.0)] * (n // 2 + 1)                 # waterfall buffer from the middle outwards
        self.flow_acc = 0.0
        self.heat = np.zeros(n)                                  # embers
        self.glow = np.zeros(n)                                  # what's shown: rises gently to the heat
        self.twinkles: dict[int, tuple[float, float, float]] = {}  # led -> (start, length, palette position)
        self.last = 0.0
        i = np.arange(n)
        self.i = i
        self.u = i / n                                           # LED i's place along the bar, from 0
        self.mid = (i + 0.5) / n                                 # its centre
        self.d = np.abs(self.mid - 0.5) * 2                      # 0 at the middle, 1 at the ends

    def render(self, name: str, now: float, ctx: dict) -> np.ndarray:
        dt = min(0.1, now - self.last) if self.last else 0.02
        self.last = now
        return getattr(self, "_" + name, self._phaser)(now, dt, ctx)

    def _out(self, pos, lit) -> np.ndarray:
        return np.stack(np.broadcast_arrays(np.asarray(pos, dtype=float), np.asarray(lit, dtype=float)), axis=1)

    # --- music-driven ---------------------------------------------------------------------------

    def _meter(self, now, dt, c):
        """A level meter from the middle, with a peak that falls back under gravity (Gravcenter)."""
        level = clamp01(c["level"])
        if level > self.peak:
            self.peak, self.peak_v = level, 0.0
        else:
            self.peak_v += dt * 1.6                       # gravity
            self.peak = max(level, self.peak - self.peak_v * dt)
        d = self.d
        lit = np.clip((level - d) / 0.12 + 1, 0.0, 1.0) * (0.55 + 0.45 * (1 - d))
        lit = np.maximum(lit, np.exp(-((d - self.peak) / 0.035) ** 2))
        return self._out(c["drift"] + 0.35 * d, lit)

    def _ripples(self, now, dt, c):
        """Each drum hit drops a ripple somewhere along the bar that spreads out and fades (Ripple Peak)."""
        if c["hit"]:
            self.ripples = (self.ripples + [(now, self.rng.uniform(0.1, 0.9), self.rng.random())])[-6:]
        u = self.mid
        lit, pos = np.full(self.n, 0.12 * c["level"]), np.full(self.n, float(c["drift"]))
        for start, at, ppos in self.ripples:
            age = now - start
            r = age * 0.55
            k = np.exp(-((np.abs(u - at) - r) / 0.03) ** 2) * math.exp(-age / (0.9 * c.get("fade", 1.0))) * bloom(age, c)
            more = k > lit
            lit, pos = np.where(more, k, lit), np.where(more, ppos, pos)
        return self._out(pos, lit)

    def _spectrum(self, now, dt, c):
        """The music's spectrum, bass in the middle and highs out at both ends, mirrored (Freqwave)."""
        spec = np.asarray(c["spectrum"], dtype=float)
        d = self.d
        x = d * (len(spec) - 1)
        k = x.astype(int)
        v = spec[k] + (spec[np.minimum(k + 1, len(spec) - 1)] - spec[k]) * (x - k)
        return self._out(d * 0.8 + c["drift"], np.clip(v, 0.0, 1.0) ** 1.4)

    def _waterfall(self, now, dt, c):
        """The sound flows out from the middle: each moment's loudest band sets a colour that travels
        outwards to both ends (Waterfall / LedFx Scroll)."""
        spec = c["spectrum"]
        top = max(range(len(spec)), key=lambda k: spec[k])
        self.flow_acc += dt * (12 + 20 * c["speed"])
        while self.flow_acc >= 1:
            self.flow_acc -= 1
            self.flow = [(top / (len(spec) - 1), clamp01(c["level"]))] + self.flow[:-1]
        half = len(self.flow)
        d = (self.d * (half - 1)).astype(int)
        flow = np.asarray(self.flow, dtype=float)[d]
        return self._out(flow[:, 0] * 0.7 + c["drift"], flow[:, 1] * (1 - 0.4 * d / half))

    def _comets(self, now, dt, c):
        """Comets with fading tails race across the room's way (left to right) on the big hits (Meteor)."""
        if c["hit"]:
            self.comets = (self.comets + [(now, self.rng.random())])[-4:]
        u = self.mid
        lit, pos = np.full(self.n, 0.15 * c["level"]), np.full(self.n, float(c["drift"]))
        for start, ppos in self.comets:
            head = (now - start) * 1.4
            behind = head - u
            k = (1 - behind / 0.35) ** 2 * bloom(now - start, c)
            more = (0 <= behind) & (behind < 0.35) & (k > lit)
            lit, pos = np.where(more, k, lit), np.where(more, ppos, pos)
        return self._out(pos, lit)

    def _stack(self, now, dt, c):
        """A build: the lit part grows in from both ends, bar by bar, shimmering as it rises."""
        reach = clamp01(0.15 + 0.12 * c["build_bars"])
        edge = 1 - self.d                                  # 0 at the ends, 1 in the middle
        lit = np.clip((reach - edge) / 0.1 + 1, 0.0, 1.0)
        shimmer = 0.8 + 0.2 * np.sin(now * 9 + self.i * 0.7)
        return self._out(c["drift"] + 0.3 * edge, lit * shimmer * (0.4 + 0.6 * c["level"]))

    # --- from the colour research ------------------------------------------------------------------

    def _shimmer(self, now, dt, c):
        """Colours drift through each other in slow layered waves; brightness stays almost still (the
        engine sets every colour to the same lightness), so it reads as light on water, not flicker."""
        s = 0.02 + 0.06 * c["speed"]
        u = self.u
        w = (0.5 * np.sin(2 * math.pi * (u * 1.7 - now * s))
             + 0.3 * np.sin(2 * math.pi * (u * 4.3 + now * s * 1.6) + 1.7)
             + 0.2 * np.sin(2 * math.pi * (u * 9.1 - now * s * 2.3) + 0.4))
        return self._out(c["drift"] + 0.22 * w, 0.82 + 0.06 * c["level"])

    def _field(self, now, dt, c):
        """One colour field across the whole bar, breathing slowly between neighbouring colours, softly
        darker at the very ends (Turrell)."""
        pos = c["drift"] + 0.12 * math.sin(2 * math.pi * now * 0.015)
        d = self.d
        return self._out(pos + 0.04 * d, (0.7 + 0.25 * c["level"]) * (1 - 0.25 * d ** 3))

    def _edge(self, now, dt, c):
        """Two opposite colours of the palette, at equal lightness, meet at a border that wanders slowly
        and leans with the music. Equal-lightness opposites make the border vibrate (Albers)."""
        b = 0.5 + 0.22 * math.sin(2 * math.pi * now * (0.02 + 0.04 * c["speed"])) + 0.15 * (c["level"] - 0.5)
        k = np.clip((self.mid - b) / 0.08 + 0.5, 0.0, 1.0)
        k = k * k * (3 - 2 * k)
        return self._out(c["drift"] + 0.5 * k, 0.88)

    # --- ambient --------------------------------------------------------------------------------

    def _pacifica(self, now, dt, c):
        """Slow, layered swells rolling along the bar like waves (WLED Pacifica)."""
        u = self.u
        a = np.sin(2 * math.pi * (u * 1.3 - now * 0.07))
        b = np.sin(2 * math.pi * (u * 2.7 + now * 0.045) + 1.3)
        w = 0.5 + 0.25 * a + 0.25 * b
        return self._out(c["drift"] + 0.25 * w, 0.35 + 0.65 * w * (0.6 + 0.4 * c["level"]))

    def _embers(self, now, dt, c):
        """Embers that glow up and die away at random, quicker when the music is fuller (Fire, gently)."""
        rate = (2 + 10 * c["level"]) * dt
        for _ in range(int(rate) + (1 if self.rng.random() < rate % 1 else 0)):
            self.heat[self.rng.randrange(self.n)] = 1.0
        before = self.heat
        heat = before * math.exp(-dt / (0.9 * c.get("fade", 1.0)))     # the fade dial: how long they die away
        # Each LED glows with the brighter of itself and half its neighbours: the one to its left as it is now,
        # the one to its right as it was (the LEDs were updated left to right).
        left = np.concatenate((heat[:1], heat[:-1]))
        right = np.concatenate((before[1:], heat[-1:]))
        h = np.maximum(heat, 0.5 * np.maximum(left, right))
        self.heat = heat
        self.glow = self.glow + (1 - math.exp(-dt / 0.35)) * (h - self.glow)   # glows up, never pops on
        g = self.glow
        return self._out(0.15 * g, 0.25 + 0.75 * g)        # low palette positions: the warm end

    def _twinkle(self, now, dt, c):
        """Single LEDs fade up and back down at random, more of them when the hats are busy (Twinkle)."""
        rate = (3 + 14 * c["highs"]) * dt
        for _ in range(int(rate) + (1 if self.rng.random() < rate % 1 else 0)):
            i = self.rng.randrange(self.n)
            if i not in self.twinkles:
                self.twinkles[i] = (now, self.rng.uniform(1.2, 2.5), self.rng.random())
        lit, pos = np.full(self.n, 0.18), np.full(self.n, float(c["drift"]))
        for i, tw in sorted(self.twinkles.items()):
            age = (now - tw[0]) / tw[1]
            if age >= 1:
                del self.twinkles[i]
            else:
                lit[i], pos[i] = max(0.18, math.sin(math.pi * age)), tw[2]
        return self._out(pos, lit)

    def _phaser(self, now, dt, c):
        """The pro console "phaser": a sine wave spread across the LEDs, with a width and mirrored wings,
        moving at a speed set by the music."""
        speed = 0.15 + 0.6 * c["speed"]
        width = 0.35
        d = self.d                                         # wings: mirrored from the middle
        phase = np.mod(d * 1.5 - now * speed, 1.0)
        lit = np.clip(1 - np.abs(phase - 0.5) / width, 0.0, 1.0) ** 1.5
        return self._out(c["drift"] + 0.3 * d, 0.2 + 0.8 * lit * (0.5 + 0.5 * c["level"]))


class Kit:
    """The bar as an instrument: every separate hit the desk hears plays on it, over whatever pattern is running
    (Peter, 18 Nov: react to the specific hats, snares and hits). Each sound has its own shape, so the room can
    tell them apart by brightness and movement alone, never by colour:
      hat    a spark: a couple of LEDs flick on and die in a tenth of a second, somewhere new each time
      snare  a slash: a bright band whips the length of the bar in ~0.12 s (every other phrase it splits from the
             middle to both ends instead), leaving a fading trail
      kick   a punch: a block bursts out from the middle (every other phrase, in from both ends), as wide as the
             kick was hard
      stab   call and answer: one half of the bar swells and fades, the other half takes the next stab
      wobble the pattern underneath is carved by a wave travelling as fast as the wobble swings and as tight as
             it swells; it dips, never to black
      build  the bar fills in from both ends as the build runs, its front ticking on the beat, then the half
             beat, then the quarter as the drop nears; on each tick a runner shoots from each front to the middle
             (where the drop will land), over the part the build hasn't reached yet
      drop   an impact: a white-hot front sweeps from the middle to both ends in ~0.15 s, the bar lit behind it,
             easing back over two beats
    The director (director.py) says which of these play (gain 0 = heard but not shown) and adds three shapes:
      pad    a breakdown: one soft glow line breathing slowly along the bar over eight beats, no hits at all
      fill   the half bar before a phrase line: sparks scatter in a run from one end to the other
      breath the moment before a drop: the bar sinks to near dark with one faint ember in the middle
      club   the director's club moves (club.py): white hits, blinders, strobes (or deep late-night ones), the
             build ramp, a chase and sparkles, over it all; under a strobe or a blinder the hits sit out
    ctx["kit"] (0-1, from the vibe's pulse) sets how hard it all plays: Chill is soft and fades slower, Hype is a
    show. Layers combine by brightness: a hit shows where it is brighter than the pattern under it.
    The phrase's look (blocks.py, cue) says how the lead draws: step 1's shapes (the kick in from both ends, hat
    sparks that run, stab swells that slide, when the look travels) or blocks stepping along the bar on the beat,
    flashed by the lead's hits. The rest of the kit, under the lead, plays as small sparks that run a few LEDs and
    die. A new look glides in over a beat."""

    HAT_FADE, KICK_FADE, SNARE_FADE, STAB_FADE = 0.1, 0.18, 0.16, 0.3
    UNDER_FADE, UNDER_RUN, UNDER_TIME = 0.15, 6, 0.15     # an under spark: fade (s), run (LEDs), over (s)
    TALK_GAP = 0.34                                        # talk swaps sides no faster than this (s)

    def __init__(self, n: int, seed: int = 1):
        self.n = n
        self.rng = random.Random(seed + 7)
        self.u = (np.arange(n) + 0.5) / n
        self.d = np.abs(self.u - 0.5) * 2
        self.seen = {"kick": 0.0, "snare": 0.0, "hat": 0.0, "stab": 0.0}
        self.events: list[tuple] = []   # (kind, start, strength, place, way, role, a block)
        self.snares = 0
        self.stabs = 0
        self.wave = 0.0
        self.last = 0.0
        self.white = np.zeros(n)
        self.tint = np.zeros(n)                       # how far each LED goes to tint_rgb (a late-night deep strobe)
        self.tint_rgb: tuple | None = None
        self.hit_gain = 1.0                           # the hits' share under a strobe, blinder or ramp (eased)
        self.played = {"kick": 0, "snare": 0, "hat": 0, "stab": 0}
        self.np_rng = np.random.default_rng(seed + 11)
        self.grain = np.zeros(n, dtype=bool)          # which LEDs spark in this fill: picked once per fill
        self.fill_was: float | None = None
        self.look, self.old_look = Look(), None
        self.how, self.old_how = "carve", "carve"     # how the wobble shapes the look, and the old look (blocks.py)
        self.look_at: float | None = None             # when the look changed (it glides in over a beat)
        self.look_new = False
        self.beats = 0.0                              # a running beat count the blocks step on (never jumps back)
        self.bp_was: float | None = None
        self.wave_n = 0.0                             # wobble cycles, counted on (the stepper's cursor)
        self.talk_side, self.talk_mix, self.talk_t = 0, 0.0, -1.0

    def cue(self, look: Look, bp: float | None, lead: str | None = None) -> None:
        """The phrase's look and lead (the director's), and the song's beat position (None when it has no beat)."""
        if look != self.look:                 # the old look glides out as it was: its own treatment, frozen now
            self.old_look, self.old_how, self.look, self.look_new = self.look, self.how, look, True
        self.how = wobble_treatment(self.look, lead)
        if bp is None:
            return
        if self.bp_was is None:
            self.beats = bp % 1.0
        else:
            jump = bp - self.bp_was
            if 0 <= jump <= 0.5:
                self.beats += jump
            else:                                     # the reader re-counted: take up only the phase, never back
                new = math.floor(self.beats) + bp % 1.0
                if new < self.beats - 0.5:
                    new += 1.0
                self.beats = max(self.beats, new)
        self.bp_was = bp

    def heard(self, kind: str, t: float, strength: float, now: float, phrase: int, gain: float = 1.0) -> bool:
        """A hit the Listener heard at audio time t (only a new t counts); it starts playing now, at `gain` (the
        director's say: 1 the lead, less a support, 0 not shown at all)."""
        if t <= self.seen[kind]:
            return False
        first = self.seen[kind] == 0.0
        self.seen[kind] = t
        if (first and now - t > 0.5) or gain <= 0:   # a stale hit from before the bar listened, or not this phrase's
            return False
        role = "lead" if gain >= 0.9 else "support" if gain > 0.3 else "under"
        travel = self.look.picked and self.look.travel
        if kind == "stab" and now - self.talk_t >= self.TALK_GAP:     # talk: the stab's re-strikes swap the halves
            self.talk_side, self.talk_t = 1 - self.talk_side, now
        if role == "under":                 # under the lead: a small spark that runs a few LEDs
            self.events = [e for e in self.events if now - e[1] < 1.0][-24:]
            # where: spread along the bar by the golden ratio (each spark away from the last, no dice); it runs
            # toward the far end, as the hats travel
            place = 0.05 + 0.9 * ((sum(self.played.values()) * 0.6180339887) % 1.0)
            self.events.append((kind, now, max(0.3, min(1.0, strength)), place, 1 if place < 0.5 else -1, role, False))
            self.played[kind] += 1
            return True
        strength *= gain
        if kind == "hat":
            near = [e[3] for e in self.events if e[0] == "hat" and now - e[1] < 0.2]
            place = self.rng.uniform(0.04, 0.96)
            for _ in range(4):              # somewhere new: not on a spark still showing
                if all(abs(place - p) > 0.12 for p in near):
                    break
                place = self.rng.uniform(0.04, 0.96)
            way = (1 if place < 0.5 else -1) if travel else 0          # travelling: runs toward the far end
        elif kind == "snare":
            self.snares += 1
            place, way = 0.0, (2 if phrase % 2 else (1 if self.snares % 2 else -1))
        elif kind == "kick":
            # step 1's alternation (the director's way, which also flips for a second drop), and in from both ends
            # whenever the look travels
            place, way = 0.0, (-1 if travel or phrase % 2 else 1)
        else:
            self.stabs += 1
            place = 0.25 if self.stabs % 2 else 0.75
            way = (1 if place < 0.5 else -1) if travel else 0      # travelling: the swell slides to the other half
        blocky = role == "lead" and self.look.family == "blocks"   # flashes the look's blocks, not its own shape
        self.events = [e for e in self.events if now - e[1] < 1.0][-24:]
        self.events.append((kind, now, max(0.3, min(1.0, strength)), place, way, role, blocky))
        self.played[kind] += 1
        return True

    def play(self, now: float, pos: np.ndarray, lit: np.ndarray, c: dict) -> tuple[np.ndarray, np.ndarray]:
        dt = min(0.1, now - self.last) if self.last else 0.025
        self.last = now
        amt = clamp01(c.get("kit", 0.0))
        self.white = np.zeros(self.n)
        self.tint = np.zeros(self.n)
        if amt <= 0:
            return pos, lit
        slow = 1.0 + 1.5 * (1 - amt)                       # Chill's hits are softer and fade slower
        u, d = self.u, self.d
        accent = c.get("accent", 0.0)
        beat = max(0.2, c.get("beat", 0.5))
        if self.look_new:
            self.look_at, self.look_new = now, False
        mix = clamp01((now - self.look_at) / beat) if self.look_at is not None else 1.0   # the new look glides in
        old = self.old_look if mix < 1 else None
        # The wobble carves the pattern, in the look's treatment (the carve: a wave travelling at the wobble's
        # speed, tighter as it swells).
        on = clamp01(c.get("wobble_on", 0.0))
        self.talk_mix += (self.talk_side - self.talk_mix) * min(1.0, dt / 0.08)
        if on > 0.05:
            self.wave = (self.wave + dt * c.get("wobble_hz", 0.0)) % 1.0
            self.wave_n += dt * c.get("wobble_hz", 0.0)
            sw = clamp01(c.get("wobble", 0.0))
            carve = self._wobble_shape(self.look, self.how, sw)
            if old is not None:
                was = self._wobble_shape(old, self.old_how, sw)      # the old look's own wave: its aim and count
                carve = was + (carve - was) * mix
            depth = 0.65 * on * amt
            carve_lead = clamp01(float(c.get("carve_lead", 0.0)))           # glides in as the wobble takes the lead
            depth = min(0.85, depth * (1.0 + 0.25 * carve_lead))            # deeper when the wobble leads
            lit = np.maximum(lit * (1 - depth + depth * carve), 0.12 * on)   # dips, never black
        layer = np.zeros(self.n)
        lpos = np.full(self.n, float(accent))

        def over(k, p):
            nonlocal layer, lpos
            more = k > layer
            layer = np.where(more, k, layer)
            lpos = np.where(more, p, lpos)

        # The build: the bar fills from both ends, its front ticking quicker as the drop nears.
        b = c.get("build")
        build = None
        if b is not None:
            b = clamp01(b)
            reach = 0.1 + 0.9 * b
            edge = 1 - d
            fill = np.clip((reach - edge) / 0.06 + 1, 0.0, 1.0) * (0.25 + 0.35 * b)
            sub = 1 if b < 0.5 else (2 if b < 0.8 else 4)
            ph = (c.get("beat_pos", 0.0) * sub) % 1.0
            front = np.exp(-((edge - reach) / 0.03) ** 2) * (0.5 + 0.5 * math.exp(-ph * 6)) * (0.6 + 0.4 * b)
            run_at = reach + (1 - reach) * ph                         # each tick a runner shoots to the middle
            runner = np.exp(-((edge - run_at) / 0.025) ** 2) * math.sqrt(1 - ph) * (0.5 + 0.5 * b)
            build = np.maximum(np.maximum(fill, front), runner) * amt
            over(build, accent)
        # Blocks: one block (or a mirrored pair) gliding along the bar on the beat, flashed by the lead's hits.
        flash = sum(s * math.exp(-max(0.0, now - start) / (self.KICK_FADE * slow))
                    for _, start, s, _, _, _, blocky in self.events if blocky and now >= start)
        level = (0.3 + 0.7 * min(1.0, flash)) * (0.5 + 0.5 * amt)
        if self.look.family == "blocks":
            over(block_mask(self.n, self.look, self.beats) * level * mix, accent)
        if old is not None and old.family == "blocks":
            over(block_mask(self.n, old, self.beats) * level * (1 - mix), accent)
        # A breakdown: one soft line of light breathing slowly along the bar (eight beats a breath).
        pad = clamp01(c.get("pad", 0.0))
        if pad > 0:
            lit = lit * (1 - 0.6 * pad)                    # the beat-led pattern under it sinks back
            ph = (now / (8 * beat)) % 1.0
            breathe = 0.5 - 0.5 * math.cos(2 * math.pi * ph)
            centre = 0.5 + 0.3 * math.sin(2 * math.pi * now / (32 * beat))     # drifts, never parks
            width = 0.25 + 0.2 * breathe
            glow = np.exp(-((u - centre) / width) ** 2) * (0.18 + 0.22 * breathe) * pad * (0.5 + 0.5 * amt)
            over(glow, 0.5)
        # A fill: sparks race from one end to the other over the last half bar before a phrase line.
        fl = c.get("fill")
        if fl is not None and 0 <= fl <= 1:
            if self.fill_was is None or fl < self.fill_was:          # a new fill: pick its sparks once
                self.grain = self.np_rng.random(self.n) > 0.55
            head = fl if c.get("fill_way", 1) > 0 else 1 - fl
            behind = (u <= head) if c.get("fill_way", 1) > 0 else (u >= head)
            spark = np.where(behind & self.grain,np.exp(-np.abs(u - head) / 0.15), 0.0)
            front = np.exp(-((u - head) / 0.02) ** 2)
            over(np.maximum(spark * 0.8, front) * (0.5 + 0.5 * amt), accent)
        lift = clamp01(c.get("lift", 0.0))
        for kind, start, s, place, way, role, blocky in self.events:
            age = now - start
            if age < 0 or blocky:
                continue
            if role == "under":
                at = place + way * self.UNDER_RUN / self.n * clamp01(age / self.UNDER_TIME)
                f = 0.4 * s * math.exp(-age / (self.UNDER_FADE * slow))
                over(np.exp(-((u - at) * self.n / 1.2) ** 2) * f * (0.5 + 0.5 * amt), 0.0)
            elif kind == "hat":
                f = s * math.exp(-age / (self.HAT_FADE * slow))
                at = place + way * 0.05 * clamp01(age / 0.1)              # a travelling spark runs a few LEDs
                over(np.exp(-((u - at) / 0.008) ** 2) * f * (0.6 + 0.4 * amt), 0.0)
            elif kind == "snare":
                travel = clamp01(age / 0.12)
                x = d if way == 2 else (u if way > 0 else 1 - u)   # split from the middle, or a slash end to end
                dist = np.abs(x - travel)
                band = np.exp(-(dist / 0.05) ** 2)
                trail = np.where(x < travel, 0.45 * np.exp(-dist / 0.25), 0.0)
                f = s * math.exp(-max(0.0, age - 0.12) / (self.SNARE_FADE * slow))
                over(np.maximum(band, trail) * f * amt, 0.0)
            elif kind == "kick":
                width = (0.2 + 0.45 * s + 0.3 * lift) * clamp01(age / 0.05 + 0.2)   # wider just after a drop
                x = d if way > 0 else 1 - d                          # out from the middle, or in from both ends
                k = np.clip((width - x) / 0.06 + 1, 0.0, 1.0)
                over(k * s * math.exp(-age / (self.KICK_FADE * slow)) * amt, accent)
            else:
                at = place + way * 0.25 * clamp01(age / self.STAB_FADE)  # a travelling swell slides across
                k = np.clip(1 - np.abs(u - at) / 0.3, 0.0, 1.0) ** 0.7
                f = 0.6 * s * clamp01(age / 0.04) * math.exp(-age / (self.STAB_FADE * slow))
                over(k * f * amt, 0.5)
        # The drop: a white-hot front from the middle to both ends, the whole bar lit behind it.
        since = c.get("drop_since")
        if since is not None and 0 <= since < 4 * beat:
            travel = clamp01(since / 0.15)
            front = np.exp(-((d - travel) / 0.06) ** 2)
            behind = np.where(d < travel, 1.0, 0.0) * math.exp(-max(0.0, since - 0.15) / (2 * beat))
            gain = clamp01(c.get("drop_gain", 1.0))         # (a fake drop's hit eases off over a beat)
            dk = np.maximum(front, behind) * (0.5 + 0.5 * amt) * gain
            over(dk, 0.0)
            self.white = np.where(dk >= layer - 1e-9, front * (0.5 + 0.5 * amt) * gain, 0.0)   # how white-hot each LED is
        # A kick back off the grid: a soft bump from the middle, no white, no drop
        bump = c.get("bump_since")
        if bump is not None and 0 <= bump < beat:
            swell = clamp01(bump / 0.05) * math.exp(-max(0.0, bump - 0.05) / 0.12)
            over(np.exp(-(d / 0.6) ** 2) * 0.35 * swell * (0.5 + 0.5 * amt), 0.0)
        # The director's club moves (club.py), over it all. In a strobe or a blinder that is the rhythm: the hits
        # sit out (under the build ramp, half), easing out and back over about a beat, never a snap.
        club = c.get("club") or ([], [])
        moves, sparks = club
        if any(e["kind"] in ("strobe", "blinder") for e in moves):
            want = 0.0
        elif any(e["kind"] == "ramp" for e in moves):
            want = 0.5
        else:
            want = 1.0
        step = max(0.0, dt) / beat
        self.hit_gain += max(-step, min(step, want - self.hit_gain))
        if self.hit_gain < 1.0:
            g = self.hit_gain
            layer = layer * (g * g * (3 - 2 * g))
            if build is not None:                      # the build is no hit: its runners keep running under the ramp
                over(build, accent)
        if moves or sparks:
            ck, cw, ct, tint = self._club(moves, sparks, now)
            over(ck, accent)
            top = (ck > 0.02) & (ck >= layer - 1e-9)
            self.white = np.where(top, np.maximum(self.white, cw), self.white)
            if tint is not None:
                self.tint, self.tint_rgb = np.where(top, ct, 0.0), tint
        self.fill_was = fl if fl is not None and 0 <= fl <= 1 else None
        more = layer > lit
        pos, lit = np.where(more, lpos, pos), np.maximum(lit, layer)
        # A breath before the drop (the engine's own breath, eased in): everything on the bar, hits and fills
        # included, sinks to near dark, one faint ember in the middle.
        br = clamp01(c.get("breath", 0.0))
        if br > 0:
            ember = 0.08 * np.exp(-((u - 0.5) / 0.04) ** 2) * (0.7 + 0.3 * math.sin(now * 5.0))
            lit = np.maximum(lit * (1 - 0.94 * br), ember * br)
            self.white = self.white * (1 - br)
            self.tint = self.tint * (1 - br)
        return pos, lit

    def _club(self, moves: list[dict], sparks: list, now: float):
        """The club moves playing now (club.Club.frame) drawn on the bar: how lit each LED is, how white, how far to
        the tint (a deep late-night strobe) and the tint. A flash the flash budget refused comes as sparks (the
        director's, at the spots it picked)."""
        n, u = self.n, self.u
        k = np.zeros(n)
        w = np.zeros(n)
        t = np.zeros(n)
        tint = None
        for e in moves:
            kind, since = e["kind"], e["since"]
            if kind == "hit":                   # full white for a frame or two, then gone in about 150 ms
                f = 1.0 if since < 0.04 else math.exp(-(since - 0.04) / 0.05)
                k, w = np.maximum(k, f), np.maximum(w, f)
            elif kind == "blinder":             # full white, held, then a slow eased fade
                p = clamp01((since - e["hold"]) / e["fade"])
                f = 0.5 + 0.5 * math.cos(math.pi * p)
                k, w = np.maximum(k, f), np.maximum(w, f)
            elif kind in ("strobe", "ramp") and e["on"]:   # a whole-bar flash: about a frame and a half, out fast
                pl = e["pulse"]
                f = (1.0 if pl < 0.035 else math.exp(-(pl - 0.035) / 0.02)) * e["power"]
                k = np.maximum(k, f)
                if e["tint"] is not None:
                    t, tint = np.maximum(t, f), e["tint"]
                else:
                    w = np.maximum(w, f)
            elif kind == "chase":               # one bright block racing along the bar, there and back
                env = clamp01(since / 0.1) * clamp01((e["len"] - since) / 0.2)
                x = since / e["sweep"]
                at = 1 - abs(x % 2 - 1)
                width = max(3.0, n / 10) / n
                body = np.clip(1 - np.abs(u - (0.5 / n + at * (1 - 1 / n))) / width, 0.0, 1.0) ** 0.6
                tick = 0.8 + 0.2 * math.exp(-(since % e["step"]) / 0.05)    # a lift on each note
                f = body * tick * env
                k, w = np.maximum(k, f), np.maximum(w, 0.6 * f)
        for start, place, strength in sparks:   # each spark: three LEDs, white, gone in about a fifth of a second
            i = max(0, min(n - 3, int(place * n)))     # (a bar under three LEDs: from its start)
            f = strength * math.exp(-max(0.0, now - start) / 0.07)
            k[i:i + 3] = np.maximum(k[i:i + 3], f)
            w[i:i + 3] = np.maximum(w[i:i + 3], f)
        return k, w, t, tint

    def _wobble_shape(self, look: Look, how: str, swell: float) -> np.ndarray:
        """How the wobble shapes the bar, for this look (0-1 a LED, multiplied into the pattern; see blocks.py):
          carve    a wave travelling at the wobble's speed, tighter as it swells, the way the look aims (out from
                   the middle, in to it, right or left) with the look's count of comets
          stepper  three blocks a third of the bar apart, stepping along it one ninth a wobble, over
                   the carve
          talk     the carve in one half, the other at about a third; the stab's re-strikes swap them
          pump     the carve inside a meter from the middle, in steps, as wide as the swell (at least half the bar)
          squeeze  the carve inside one width from the middle, breathing with the swell; outside them, the carve at about a third
        Talk, pump and squeeze frame the travelling wave rather than replacing it: the light never stands still."""
        u, d = self.u, self.d
        k = (1.0 + 2.0 * swell) * look.count / 2
        x = {"in": -d, "right": 2 * u, "left": -2 * u}.get(look.aim, d)   # the way the wave runs
        wave = 0.5 - 0.5 * np.cos(2 * math.pi * (k * x - self.wave))
        if how == "stepper":                # three blocks a third of the bar apart, gliding one ninth a wobble,
            step = Look("blocks", layout="ninths", way=look.way, step="half")      # over the carve at half
            blocks = np.maximum.reduce([block_mask(self.n, step, (self.wave_n + 3 * i) / 2) for i in range(3)])
            return np.maximum(blocks, wave)
        if how == "talk":
            left = np.clip((0.5 - u) / 0.06 + 0.5, 0.0, 1.0)
            return wave * (0.35 + 0.65 * (left + (1 - 2 * left) * self.talk_mix))
        if how in ("pump", "squeeze"):
            w = max(0.5, round(swell * 4) / 4) if how == "pump" else 0.4 + 0.6 * swell
            return wave * (0.35 + 0.65 * np.clip((w - d) / 0.06 + 1, 0.0, 1.0))
        return wave
