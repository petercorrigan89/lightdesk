"""The light bar's patterns as they were worked out up to 18 Oct 2026, one LED at a time in plain Python: the
reference the whole-bar (numpy) patterns in lightdesk/pixels.py are checked against (tests/test_bar_numpy.py)."""
import math
import random


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def bloom(age: float, c: dict) -> float:
    """New things (a ripple, a comet) fade in over the vibe's attack instead of popping on: gently in
    Ambient and Chill, quick in Hype."""
    a = c.get("attack", 0.05)
    x = clamp01(age / a) if a > 0 else 1.0
    return x * x * (3 - 2 * x)


class PixelPatterns:
    """Keeps the moving state for one pixel light (ripples in flight, the meter's falling peak, embers...)."""

    def __init__(self, n: int, seed: int = 1):
        self.n = n
        self.rng = random.Random(seed)
        self.ripples: list[tuple[float, float, float]] = []     # (start time, position, palette position)
        self.comets: list[tuple[float, float]] = []              # (start time, palette position)
        self.peak = 0.0                                          # meter's falling peak (0-1 from the middle)
        self.peak_v = 0.0
        self.flow = [(0.0, 0.0)] * (n // 2 + 1)                 # waterfall buffer from the middle outwards
        self.flow_acc = 0.0
        self.heat = [0.0] * n                                    # embers
        self.glow = [0.0] * n                                    # what's shown: rises gently to the heat
        self.twinkles: dict[int, tuple[float, float, float]] = {}  # led -> (start, length, palette position)
        self.last = 0.0

    def render(self, name: str, now: float, ctx: dict) -> list[tuple[float, float]]:
        dt = min(0.1, now - self.last) if self.last else 0.02
        self.last = now
        return getattr(self, "_" + name, self._phaser)(now, dt, ctx)

    # --- music-driven ---------------------------------------------------------------------------

    def _meter(self, now, dt, c):
        """A level meter from the middle, with a peak that falls back under gravity (Gravcenter)."""
        level = clamp01(c["level"])
        if level > self.peak:
            self.peak, self.peak_v = level, 0.0
        else:
            self.peak_v += dt * 1.6                       # gravity
            self.peak = max(level, self.peak - self.peak_v * dt)
        out = []
        for i in range(self.n):
            d = abs((i + 0.5) / self.n - 0.5) * 2         # 0 at the middle, 1 at the ends
            lit = clamp01((level - d) / 0.12 + 1) * (0.55 + 0.45 * (1 - d))
            lit = max(lit, math.exp(-((d - self.peak) / 0.035) ** 2))
            out.append((c["drift"] + 0.35 * d, lit))
        return out

    def _ripples(self, now, dt, c):
        """Each drum hit drops a ripple somewhere along the bar that spreads out and fades (Ripple Peak)."""
        if c["hit"]:
            self.ripples = (self.ripples + [(now, self.rng.uniform(0.1, 0.9), self.rng.random())])[-6:]
        out = []
        for i in range(self.n):
            u = (i + 0.5) / self.n
            lit, pos = 0.12 * c["level"], c["drift"]
            for start, at, ppos in self.ripples:
                age = now - start
                r = age * 0.55
                k = math.exp(-((abs(u - at) - r) / 0.03) ** 2) * math.exp(-age / (0.9 * c.get("fade", 1.0))) * bloom(age, c)
                if k > lit:
                    lit, pos = k, ppos
            out.append((pos, lit))
        return out

    def _spectrum(self, now, dt, c):
        """The music's spectrum, bass in the middle and highs out at both ends, mirrored (Freqwave)."""
        spec = c["spectrum"]
        out = []
        for i in range(self.n):
            d = abs((i + 0.5) / self.n - 0.5) * 2
            x = d * (len(spec) - 1)
            k = int(x)
            v = spec[k] + (spec[min(k + 1, len(spec) - 1)] - spec[k]) * (x - k)
            out.append((d * 0.8 + c["drift"], clamp01(v) ** 1.4))
        return out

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
        out = []
        for i in range(self.n):
            d = int(abs((i + 0.5) / self.n - 0.5) * 2 * (half - 1))
            pos, lit = self.flow[d]
            out.append((pos * 0.7 + c["drift"], lit * (1 - 0.4 * d / half)))
        return out

    def _comets(self, now, dt, c):
        """Comets with fading tails race across the room's way (left to right) on the big hits (Meteor)."""
        if c["hit"]:
            self.comets = (self.comets + [(now, self.rng.random())])[-4:]
        out = []
        for i in range(self.n):
            u = (i + 0.5) / self.n
            lit, pos = 0.15 * c["level"], c["drift"]
            for start, ppos in self.comets:
                head = (now - start) * 1.4
                behind = head - u
                if 0 <= behind < 0.35:
                    k = (1 - behind / 0.35) ** 2 * bloom(now - start, c)
                    if k > lit:
                        lit, pos = k, ppos
            out.append((pos, lit))
        return out

    def _stack(self, now, dt, c):
        """A build: the lit part grows in from both ends, bar by bar, shimmering as it rises."""
        reach = clamp01(0.15 + 0.12 * c["build_bars"])
        out = []
        for i in range(self.n):
            d = abs((i + 0.5) / self.n - 0.5) * 2
            edge = 1 - d                                   # 0 at the ends, 1 in the middle
            lit = clamp01((reach - edge) / 0.1 + 1)
            shimmer = 0.8 + 0.2 * math.sin(now * 9 + i * 0.7)
            out.append((c["drift"] + 0.3 * edge, lit * shimmer * (0.4 + 0.6 * c["level"])))
        return out

    # --- from the colour research ------------------------------------------------------------------

    def _shimmer(self, now, dt, c):
        """Colours drift through each other in slow layered waves; brightness stays almost still (the
        engine sets every colour to the same lightness), so it reads as light on water, not flicker."""
        s = 0.02 + 0.06 * c["speed"]
        out = []
        for i in range(self.n):
            u = i / self.n
            w = (0.5 * math.sin(2 * math.pi * (u * 1.7 - now * s))
                 + 0.3 * math.sin(2 * math.pi * (u * 4.3 + now * s * 1.6) + 1.7)
                 + 0.2 * math.sin(2 * math.pi * (u * 9.1 - now * s * 2.3) + 0.4))
            out.append((c["drift"] + 0.22 * w, 0.82 + 0.06 * c["level"]))
        return out

    def _field(self, now, dt, c):
        """One colour field across the whole bar, breathing slowly between neighbouring colours, softly
        darker at the very ends (Turrell)."""
        pos = c["drift"] + 0.12 * math.sin(2 * math.pi * now * 0.015)
        out = []
        for i in range(self.n):
            d = abs((i + 0.5) / self.n - 0.5) * 2
            out.append((pos + 0.04 * d, (0.7 + 0.25 * c["level"]) * (1 - 0.25 * d ** 3)))
        return out

    def _edge(self, now, dt, c):
        """Two opposite colours of the palette, at equal lightness, meet at a border that wanders slowly
        and leans with the music. Equal-lightness opposites make the border vibrate (Albers)."""
        b = 0.5 + 0.22 * math.sin(2 * math.pi * now * (0.02 + 0.04 * c["speed"])) + 0.15 * (c["level"] - 0.5)
        out = []
        for i in range(self.n):
            u = (i + 0.5) / self.n
            k = clamp01((u - b) / 0.08 + 0.5)
            k = k * k * (3 - 2 * k)
            out.append((c["drift"] + 0.5 * k, 0.88))
        return out

    # --- ambient --------------------------------------------------------------------------------

    def _pacifica(self, now, dt, c):
        """Slow, layered swells rolling along the bar like waves (WLED Pacifica)."""
        out = []
        for i in range(self.n):
            u = i / self.n
            a = math.sin(2 * math.pi * (u * 1.3 - now * 0.07))
            b = math.sin(2 * math.pi * (u * 2.7 + now * 0.045) + 1.3)
            w = 0.5 + 0.25 * a + 0.25 * b
            out.append((c["drift"] + 0.25 * w, 0.35 + 0.65 * w * (0.6 + 0.4 * c["level"])))
        return out

    def _embers(self, now, dt, c):
        """Embers that glow up and die away at random, quicker when the music is fuller (Fire, gently)."""
        rate = (2 + 10 * c["level"]) * dt
        for _ in range(int(rate) + (1 if self.rng.random() < rate % 1 else 0)):
            self.heat[self.rng.randrange(self.n)] = 1.0
        out = []
        for i in range(self.n):
            self.heat[i] *= math.exp(-dt / (0.9 * c.get("fade", 1.0)))     # the fade dial: how long they die away
            h = max(self.heat[i], 0.5 * max(self.heat[max(0, i - 1)], self.heat[min(self.n - 1, i + 1)]))
            self.glow[i] += (1 - math.exp(-dt / 0.35)) * (h - self.glow[i])   # glows up, never pops on
            g = self.glow[i]
            out.append((0.15 * g, 0.25 + 0.75 * g))        # low palette positions: the warm end
        return out

    def _twinkle(self, now, dt, c):
        """Single LEDs fade up and back down at random, more of them when the hats are busy (Twinkle)."""
        rate = (3 + 14 * c["highs"]) * dt
        for _ in range(int(rate) + (1 if self.rng.random() < rate % 1 else 0)):
            i = self.rng.randrange(self.n)
            if i not in self.twinkles:
                self.twinkles[i] = (now, self.rng.uniform(1.2, 2.5), self.rng.random())
        out = []
        for i in range(self.n):
            lit, pos = 0.18, c["drift"]
            tw = self.twinkles.get(i)
            if tw:
                age = (now - tw[0]) / tw[1]
                if age >= 1:
                    del self.twinkles[i]
                else:
                    lit, pos = max(lit, math.sin(math.pi * age)), tw[2]
            out.append((pos, lit))
        return out

    def _phaser(self, now, dt, c):
        """The pro console "phaser": a sine wave spread across the LEDs, with a width and mirrored wings,
        moving at a speed set by the music."""
        speed = 0.15 + 0.6 * c["speed"]
        width = 0.35
        out = []
        for i in range(self.n):
            d = abs((i + 0.5) / self.n - 0.5) * 2          # wings: mirrored from the middle
            phase = (d * 1.5 - now * speed) % 1.0
            lit = clamp01(1 - abs(phase - 0.5) / width) ** 1.5
            out.append((c["drift"] + 0.3 * d, 0.2 + 0.8 * lit * (0.5 + 0.5 * c["level"])))
        return out
