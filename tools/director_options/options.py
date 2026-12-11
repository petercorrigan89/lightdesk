"""The option sketches: each one turns the song as the desk reads it (analyse.Frame) into per-light colours, the bar's
108 pixels and a caption, frame by frame. Demo only: nothing here is imported by the desk.

Levels are 0-1 of the light's full output; colours are 0-1 RGB. Every colour is named in the captions."""
from __future__ import annotations

import colorsys
import math
import random

import numpy as np

from lightdesk.colour import to_oklab
from lightdesk.colournames import COLOURS

LIGHTS = ["ceiling1", "ceiling2", "ceiling3", "sconceL", "sconceR", "island", "island2", "hall1", "hall2"]
BAR_N = 108
# How far each light sits from the room's centre (the bar under the TV), 0 = centre, 1 = the far hall
REACH = {"ceiling2": 0.2, "ceiling1": 0.4, "ceiling3": 0.4, "sconceL": 0.6, "sconceR": 0.6,
         "island": 0.8, "island2": 0.8, "hall1": 1.0, "hall2": 1.0}
WALLS, CEILS, BACK = ("sconceL", "sconceR"), ("ceiling1", "ceiling2", "ceiling3"), ("island", "island2", "hall1", "hall2")


def c255(rgb):
    return np.array(rgb, dtype=float) / 255.0


# D uses one fixed set so only the motion differs between options
KEY, FILL, ACCENT = c255(COLOURS["Burgundy"]), c255(COLOURS["Plum"]), c255(COLOURS["Magenta glow"])
WARM = c255((255, 180, 110))
D_NAMES = "key Burgundy (walls, bar) - fill Plum (ceilings) - accent Magenta glow - flash warm white"

# Peter's deep pool (mine-deep-favez on the Pi), in his order
DEEP_FAVEZ = [(150, 0, 70), (140, 0, 60), (150, 20, 50), (160, 0, 45), (170, 0, 40), (165, 0, 15), (150, 0, 8),
              (130, 20, 10), (125, 0, 30), (125, 0, 45), (105, 10, 12), (100, 0, 25), (100, 0, 40), (110, 0, 60),
              (120, 0, 80), (110, 0, 90), (100, 0, 105), (95, 0, 125), (80, 0, 170), (95, 0, 190), (100, 40, 195),
              (105, 0, 220), (90, 0, 255), (130, 0, 220), (120, 0, 185), (110, 0, 140), (115, 0, 115), (125, 0, 95),
              (140, 20, 90)]
FIRESIDE = [("Ember", COLOURS["Ember"]), ("Rust", COLOURS["Rust (L777)"]), ("Orange", COLOURS["Orange (L105)"]),
            ("Candle", COLOURS["Candle"])]


def colour_name(rgb) -> str:
    """A describing name for a pool colour (the Pi's own names aren't in the repo)."""
    r, g, b = (v / 255.0 for v in rgb)
    h, _, v = colorsys.rgb_to_hsv(r, g, b)
    deg = h * 360
    if deg >= 345 or deg < 8:
        hue = "red"
    elif deg < 30:
        hue = "brick red"
    elif deg >= 325:
        hue = "wine"
    elif deg >= 305:
        hue = "plum"
    elif deg >= 285:
        hue = "purple"
    elif deg >= 260:
        hue = "violet"
    else:
        hue = "indigo"
    tone = "dark " if v < 0.45 else ("deep " if v < 0.62 else "")
    return tone + hue


def lightness(rgb) -> float:
    return float(to_oklab(tuple(int(x) for x in rgb))[0])


POOL = [{"n": i + 1, "rgb": c, "col": c255(c), "name": f"{colour_name(c)} (Favez {i + 1})", "L": lightness(c),
         # hue as a line from red (0.49) to violet (0.78): turned so it wraps at cyan, well clear of the pool (261-5 deg)
         "hue": (0.5 - colorsys.rgb_to_hsv(*(v / 255 for v in c))[0]) % 1.0}
        for i, c in enumerate(DEEP_FAVEZ)]


class Song:
    """Shared reading of the song: a smoothed build amount, hits and where the drop is."""

    def __init__(self, frames, lines, drops):
        self.frames, self.lines, self.drops = frames, lines, drops
        self.fps = round(1 / (frames[1].t - frames[0].t))
        self.period = float(np.median([f.period for f in frames]))
        n = len(frames)
        tens = np.zeros(n)
        k_up, k_dn = 1 - math.exp(-1 / (self.fps * 0.4)), 1 - math.exp(-1 / (self.fps * 4.0))
        s = 0.0
        for i, f in enumerate(frames):         # fast rise, slow fall, so the flicker between build and quiet calms
            s += (f.tension - s) * (k_up if f.tension > s else k_dn)
            tens[i] = s
        run = np.zeros(n)                     # the run-up to the next big line: the last 8 bars before a drop
        span = 8 * 4 * self.period
        for i, f in enumerate(frames):
            for d in drops:
                if d - span <= f.t < d:
                    run[i] = (f.t - (d - span)) / span
        self.tension, self.runup = np.clip(tens / 0.75, 0, 1), run
        self.build = np.maximum(self.tension, run)

    def since_drop(self, t):
        past = [t - d for d in self.drops if d <= t]
        return min(past) if past else None

    def drops_by(self, t):
        return sum(1 for d in self.drops if d <= t)

    def to_drop(self, t):
        ahead = [d - t for d in self.drops if d > t]
        return min(ahead) if ahead else None


def bar_fill(level_rgb, lo=0, hi=BAR_N):
    out = np.zeros((BAR_N, 3))
    out[max(0, lo):min(BAR_N, hi)] = level_rgb
    return out


class Decay:
    def __init__(self, tau):
        self.v, self.tau = 0.0, tau

    def step(self, hit, dt, amount=1.0):
        self.v *= math.exp(-dt / self.tau)
        if hit:
            self.v = max(self.v, amount)
        return self.v


def resting(fr, song, i):
    """Before and between builds: a calm room that breathes with the music's energy."""
    lvl = 0.22 + 0.3 * min(1.0, fr.energy)
    lights = {}
    for n in LIGHTS:
        col = FILL if n in CEILS else KEY
        lights[n] = col * lvl * (0.55 if n in BACK else 1.0)
    return lights, bar_fill(KEY * lvl)


def after_drop(fr, song, td, kick):
    """After the drop's opening: full room, kicks punch the bar and ceilings."""
    lights = {}
    for n in LIGHTS:
        col = ACCENT if n in CEILS else KEY
        lights[n] = col * (0.75 + 0.25 * kick) * (0.8 if n in BACK else 1.0)
    return lights, bar_fill(KEY * (0.7 + 0.3 * kick))


# ---------------------------------------------------------------- D: builds and drops

class D1:
    """Narrow and climb: the room pulls in to the centre and the hits speed up with the build; the drop opens it all."""
    title = "D1  Narrow and climb"

    def __init__(self, song):
        self.song, self.pulse = song, Decay(0.10)

    def step(self, i, fr, dt):
        s, b = self.song, self.song.build[i]
        td = s.since_drop(fr.t)
        if td is not None and td < 2 * 4 * s.period:          # the drop: everything open, held two bars
            lights = {n: (ACCENT if n in CEILS else KEY) * 1.0 for n in LIGHTS}
            return lights, bar_fill(KEY), "drop: every light opens at full and holds 2 bars"
        if td is not None:
            p = self.pulse.step(fr.kick, dt)
            lights, bar = after_drop(fr, s, td, p)
            return lights, bar, "after the drop: full room, kicks punch"
        if b < 0.12:
            p = self.pulse.step(False, dt)
            lights, bar = resting(fr, s, i)
            return lights, bar, "resting: calm room, follows the music's energy"
        # hits on quarters, then eighths, then sixteenths as the build climbs
        div = 1 if b < 0.45 else (2 if b < 0.8 else 4)
        sub = (fr.beat * div) % 1.0
        hit = sub < (dt / s.period) * div
        p = self.pulse.step(hit, dt)
        top = 0.3 + 0.35 * b                                  # capped near two thirds of the drop's level
        lights = {}
        for n in LIGHTS:
            keep = max(0.0, 1.0 - max(0.0, REACH[n] - (1.0 - b)) * 2.5)   # outer lights fade first
            col = FILL if n in CEILS else KEY
            lights[n] = col * top * keep * (0.6 + 0.4 * p)
        half = int(BAR_N / 2 * (1.0 - 0.6 * b))                # the bar narrows to its middle
        bar = bar_fill(KEY * top * (0.6 + 0.4 * p), BAR_N // 2 - half, BAR_N // 2 + half)
        rate = {1: "quarters", 2: "eighths", 4: "sixteenths"}[div]
        return lights, bar, f"build {b:.0%}: room narrows to the middle, hits on {rate}, held under 2/3 of the drop"


class D2:
    """Breath before the drop: the build holds back, the room near-blacks for the last half bar, a blinder lands it."""
    title = "D2  Breath before the drop"

    def __init__(self, song):
        self.song, self.pulse = song, Decay(0.14)

    def step(self, i, fr, dt):
        s, b = self.song, self.song.build[i]
        td, ahead = s.since_drop(fr.t), s.to_drop(fr.t)
        if ahead is not None and ahead < 2 * s.period and b > 0.5:
            fade = min(1.0, (2 * s.period - ahead) / 0.25)
            lights = {n: KEY * 0.4 * (1 - fade) + KEY * 0.03 * fade for n in LIGHTS}
            return lights, bar_fill(KEY * (0.4 * (1 - fade) + 0.02 * fade)), \
                "the breath: half a bar near black just before the drop (needs the beat-clock fix)"
        if td is not None and td < 4 * s.period:              # blinder on beat one, one bar
            k = 1.0 - td / (4 * s.period)
            mix = WARM * k + (ACCENT * (1 - k))
            lights = {n: (mix if n in CEILS else WARM * k + KEY * (1 - k)) for n in LIGHTS}
            return lights, bar_fill(WARM * k + KEY * (1 - k)), "drop: warm white blinder on beat one, melting into colour over a bar"
        if td is not None:
            p = self.pulse.step(fr.kick, dt)
            lights, bar = after_drop(fr, s, td, p)
            return lights, bar, "after the drop: full room, kicks punch"
        if b < 0.12:
            self.pulse.step(False, dt)
            lights, bar = resting(fr, s, i)
            return lights, bar, "resting: calm room, follows the music's energy"
        p = self.pulse.step(fr.kick, dt, 0.7)
        lvl = 0.3 + 0.2 * b                                   # held back: the build barely rises
        lights = {n: (FILL if n in CEILS else KEY) * lvl * (0.75 + 0.25 * p) for n in LIGHTS}
        return lights, bar_fill(KEY * lvl * (0.7 + 0.3 * p)), f"build {b:.0%}: held back at half level, steady kicks, saving it"


ORDER = ["sconceL", "ceiling1", "ceiling2", "ceiling3", "sconceR", "hall2", "hall1", "island2", "island"]


class D3:
    """Run-up: a chase round the room speeds up; the bar fills in from both ends; the drop bursts from the middle out."""
    title = "D3  Run-up"

    def __init__(self, song):
        self.song, self.pulse = song, Decay(0.12)
        self.burst_from_bars = 0                              # (the blend shows the burst from its second bar)

    def step(self, i, fr, dt):
        s, b = self.song, self.song.build[i]
        td = s.since_drop(fr.t)
        if td is not None and td < 2 * 4 * s.period:
            burst = max(0.0, td - self.burst_from_bars * 4 * s.period) / (0.6 * 4 * s.period)   # far hall in ~0.6 bar
            lights = {}
            for n in LIGHTS:
                on = 1.0 if burst >= REACH[n] else 0.15
                wave = 0.75 + 0.25 * math.sin(2 * math.pi * (td / (4 * s.period) - REACH[n]))
                lights[n] = (ACCENT if n in CEILS else KEY) * on * wave
            x = np.abs(np.arange(BAR_N) - BAR_N / 2) / (BAR_N / 2)
            bar = np.where((x <= burst * 2.5)[:, None], KEY[None, :], KEY[None, :] * 0.1)
            return lights, bar, "drop: bursts out from the bar to the far hall, then slow sweeps"
        if td is not None:
            p = self.pulse.step(fr.kick, dt)
            lights, bar = after_drop(fr, s, td, p)
            sweep = 0.75 + 0.25 * np.sin(2 * math.pi * (np.arange(BAR_N) / BAR_N - td / (8 * s.period)))
            return lights, bar * sweep[:, None], "after the drop: full room, slow sweeps along the bar"
        if b < 0.12:
            lights, bar = resting(fr, s, i)
            return lights, bar, "resting: calm room, follows the music's energy"
        steps_per_beat = 1 if b < 0.4 else (2 if b < 0.75 else 4)
        pos = (fr.beat * steps_per_beat) % len(ORDER)
        lights = {}
        for k, n in enumerate(ORDER):
            d = (pos - k) % len(ORDER)
            tail = math.exp(-d / (1.2 * steps_per_beat))
            base = (FILL if n in CEILS else KEY)
            lights[n] = base * (0.12 + (0.35 + 0.35 * b) * tail)
        fill = int(BAR_N / 2 * b)
        bar = np.full((BAR_N, 3), 0.08) * KEY
        bar[:fill] = KEY * (0.35 + 0.3 * b)
        bar[BAR_N - fill:] = KEY * (0.35 + 0.3 * b)
        return lights, bar, f"build {b:.0%}: chase round the room, {steps_per_beat} step(s) a beat; bar fills from both ends"


class DBlend:
    """Yes/and: one build uses all three in turn, weighted by how far in it is."""
    title = "D blend  all three, in turn"

    def __init__(self, song):
        self.song, self.parts = song, (D1(song), D2(song), D3(song))
        self.parts[2].burst_from_bars = 1                     # D3 has the second bar: its burst starts there

    def step(self, i, fr, dt):
        s, b = self.song, self.song.build[i]
        out = [p.step(i, fr, dt) for p in self.parts]          # keep every part's clocks running
        td, ahead = s.since_drop(fr.t), s.to_drop(fr.t)
        if td is not None:
            k = 1 if td < 4 * s.period else (2 if td < 8 * s.period else 0)
            pick = {1: "D2 blinder", 2: "D3 burst outward", 0: "D1 full room"}[k]
            lights, bar, _ = out[k]
            return lights, bar, f"drop: {pick} (blinder, then burst, then full room)"
        if ahead is not None and ahead < 2 * s.period and b > 0.5:
            return out[1][0], out[1][1], "the breath from D2 (needs the beat-clock fix)"
        if b < 0.12:
            return out[0][0], out[0][1], "resting: calm room, follows the music's energy"
        if b < 0.45:
            return out[2][0], out[2][1], f"build {b:.0%}: early on, D3's chase"
        return out[0][0], out[0][1], f"build {b:.0%}: later, D1 narrows and climbs"


# ---------------------------------------------------------------- F: colour from the pool

def pick_roles(rng, avoid, prefer_far_from=None):
    """Key, fill and accent from the pool: key not used lately; fill at least 0.10 lighter or darker than key;
    accent the most different hue left."""
    cands = [c for c in POOL if c["n"] not in avoid] or POOL
    if prefer_far_from is not None:
        cands = sorted(cands, key=lambda c: -abs(c["hue"] - prefer_far_from))[:6]
    key = rng.choice(cands)
    fills = [c for c in POOL if abs(c["L"] - key["L"]) >= 0.10 and c is not key] or [c for c in POOL if c is not key]
    fill = min(fills, key=lambda c: abs(c["hue"] - key["hue"]) + 0.3 * rng.random())
    accent = max((c for c in POOL if c is not key and c is not fill), key=lambda c: abs(c["hue"] - key["hue"]))
    return key, fill, accent


def roles_room(key, fill, accent, lvl, pop):
    lights = {}
    for n in LIGHTS:
        if n in CEILS:
            col = fill["col"]
        elif n in BACK:
            col = fill["col"] * 0.6
        else:
            col = key["col"]
        lights[n] = col * lvl
    lights["ceiling2"] = lights["ceiling2"] * (1 - pop) + accent["col"] * pop
    bar = bar_fill(key["col"] * lvl)
    mid = slice(BAR_N // 2 - 14, BAR_N // 2 + 14)
    bar[mid] = bar[mid] * (1 - pop) + accent["col"] * pop
    return lights, bar


def roles_caption(key, fill, accent, extra=""):
    return (f"key {key['name']} on walls and bar - fill {fill['name']} on ceilings and kitchen - "
            f"accent {accent['name']} on hits{extra}")


class FBase:
    def __init__(self, song):
        self.song, self.pulse = song, Decay(0.18)
        self.lines = [t for t, bar, size, why in song.lines if size >= 8]
        self.k = -1

    def phrase_index(self, t):
        return sum(1 for x in self.lines if x <= t)

    def level(self, fr, i):
        td = self.song.since_drop(fr.t)
        return (0.85 if td is not None else 0.3 + 0.35 * self.song.build[i])


class F1(FBase):
    """Roles by section: key, fill and accent re-picked from the pool on each phrase line; drops get the most
    contrasting set."""
    title = "F1  Roles by phrase"

    def __init__(self, song):
        super().__init__(song)
        self.rng, self.recent, self.roles = random.Random(3), [], None
        self.drops_seen = 0

    def step(self, i, fr, dt):
        k = self.phrase_index(fr.t)
        drops = self.song.drops_by(fr.t)
        if self.roles is None or k != self.k or drops > self.drops_seen:
            far = None
            if drops > self.drops_seen:                       # every drop: the most contrasting set
                far, self.drops_seen = (self.roles[0]["hue"] if self.roles else None), drops
            self.roles = pick_roles(self.rng, self.recent[-6:], far)
            self.recent += [c["n"] for c in self.roles]
            self.k = k
        key, fill, accent = self.roles
        p = self.pulse.step(fr.snare or fr.kick, dt)
        lights, bar = roles_room(key, fill, accent, self.level(fr, i), p)
        return lights, bar, roles_caption(key, fill, accent)


class F2(FBase):
    """Walk the pool: the pool laid out red to violet; a window of three neighbours steps one along each phrase and
    jumps halfway across at a drop."""
    title = "F2  Walk the pool"
    ORDERED = sorted(POOL, key=lambda c: c["hue"])

    def __init__(self, song):
        super().__init__(song)
        self.at, self.drops_seen = 4, 0

    def step(self, i, fr, dt):
        k = self.phrase_index(fr.t)
        if k != self.k:
            if self.k >= 0:
                self.at += 1
            self.k = k
        drops = self.song.drops_by(fr.t)
        if drops > self.drops_seen:                           # every drop: halfway across
            self.at, self.drops_seen = self.at + len(POOL) // 2, drops
        n = len(self.ORDERED)
        win = [self.ORDERED[(self.at + j) % n] for j in range(3)]
        p = self.pulse.step(fr.snare or fr.kick, dt)
        lvl = self.level(fr, i)
        lights = {}
        spots = {"sconceL": 0, "ceiling1": 0, "island": 0, "hall1": 0, "ceiling2": 1, "island2": 1,
                 "sconceR": 2, "ceiling3": 2, "hall2": 2}
        for name, j in spots.items():
            lights[name] = win[j]["col"] * lvl * (0.6 if name in BACK else 1.0)
        x = np.linspace(0, 2, BAR_N)
        a = np.clip(x, 0, 1)[:, None]
        b2 = np.clip(x - 1, 0, 1)[:, None]
        bar = (win[0]["col"] * (1 - a) + win[1]["col"] * a) * (x <= 1)[:, None] + \
              (win[1]["col"] * (1 - b2) + win[2]["col"] * b2) * (x > 1)[:, None]
        bar = bar * lvl * (0.8 + 0.2 * p)
        cap = (f"left {win[0]['name']} - middle {win[1]['name']} - right {win[2]['name']}; "
               f"steps one along each phrase, jumps at the drop")
        return lights, bar, cap


class F3(FBase):
    """Accent palette pops: the room stays in one pool set per phrase; hits flash a second palette (Fireside) and fade."""
    title = "F3  Accent palette pops"

    def __init__(self, song):
        super().__init__(song)
        self.rng, self.recent, self.roles = random.Random(5), [], None
        self.pop_i, self.pop = 0, Decay(0.35)

    def step(self, i, fr, dt):
        k = self.phrase_index(fr.t)
        if self.roles is None or k != self.k:
            self.roles = pick_roles(self.rng, self.recent[-6:])
            self.recent += [c["n"] for c in self.roles]
            self.k = k
        key, fill, _ = self.roles
        hit = fr.snare
        if hit:
            self.pop_i = (self.pop_i + 1) % len(FIRESIDE)
        v = self.pop.step(hit, dt)
        name, rgb = FIRESIDE[self.pop_i]
        acc = {"col": c255(rgb), "name": f"{name} (Fireside)"}
        lights, bar = roles_room(key, fill, acc, self.level(fr, i), 0.0)
        for n in ("ceiling2", "sconceL", "sconceR"):
            lights[n] = lights[n] * (1 - v) + acc["col"] * v
        mid = slice(BAR_N // 2 - 20, BAR_N // 2 + 20)
        bar[mid] = bar[mid] * (1 - v) + acc["col"] * v
        cap = (f"key {key['name']} - fill {fill['name']}; snares pop Fireside: Ember, Rust, Orange, Candle "
               f"(now {name})")
        return lights, bar, cap


class FBlend(F1):
    """Yes/and: F1's roles as the backbone; the next pick leans to a pool neighbour (F2); Fireside pops only on the
    drop and the hardest hits (F3)."""
    title = "F blend  roles + walk + pops at the drop"

    def __init__(self, song):
        super().__init__(song)
        self.pop, self.pop_i = Decay(0.35), 0

    def step(self, i, fr, dt):
        k = self.phrase_index(fr.t)
        td = self.song.since_drop(fr.t)
        if self.roles is None or k != self.k:
            prev = self.roles[0] if self.roles else None
            ordered = F2.ORDERED
            if prev is not None:                               # lean to a neighbour of the last key
                j = ordered.index(prev)
                avoid = set(self.recent[-6:])
                near = [ordered[(j + d) % len(ordered)] for d in (1, -1, 2, -2, 3)]
                near = [c for c in near if c["n"] not in avoid] or near
                key = self.rng.choice(near[:3])
                fills = ([c for c in POOL if abs(c["L"] - key["L"]) >= 0.10]       # far enough apart in lightness,
                         or [max(POOL, key=lambda c: abs(c["L"] - key["L"]))])    # else the farthest there is
                fill = min(fills, key=lambda c: abs(c["hue"] - key["hue"]) + 0.3 * self.rng.random())
                accent = max((c for c in POOL if c is not key and c is not fill),
                             key=lambda c: abs(c["hue"] - key["hue"]))
                self.roles = (key, fill, accent)
            else:
                self.roles = pick_roles(self.rng, [])
            self.recent += [c["n"] for c in self.roles]
            self.k = k
        key, fill, accent = self.roles
        p = self.pulse.step(fr.kick, dt)
        lights, bar = roles_room(key, fill, accent, self.level(fr, i), p * 0.7)
        hot = td is not None and td < 8 * self.song.period and fr.snare
        if hot:
            self.pop_i = (self.pop_i + 1) % len(FIRESIDE)
        v = self.pop.step(hot, dt)
        extra = ""
        if v > 0.05 or (td is not None and td < 8 * self.song.period):
            name, rgb = FIRESIDE[self.pop_i]
            for n in ("ceiling2", "sconceL", "sconceR"):
                lights[n] = lights[n] * (1 - v) + c255(rgb) * v
            extra = f"; drop pops {name} (Fireside)"
        return lights, bar, roles_caption(key, fill, accent, extra)


OPTIONS = {"d1": D1, "d2": D2, "d3": D3, "dblend": DBlend, "f1": F1, "f2": F2, "f3": F3, "fblend": FBlend}
