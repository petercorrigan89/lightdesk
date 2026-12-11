"""A beat you can see: who carries the beat, how the room moves to it, and when that changes (Music).

The listening check (17 Nov 2026) found the room moved to the music but not with the beat: the bulbs pulsed by
1-5% of their level on the beat, every light did its own thing, and looks changed at random moments. Peter: "Why
either/or? Can it be yes/and?" So the desk has many ways to move, and picks between them from the music and the
vibe, as a lighting operator would:

  Beat layer  The predicted beat (each light led by its own delay, so the hit lands on the beat) gets real depth
              on the lights carrying it: beat 1 hardest, the backbeat next. It goes on after the parts' mix-down
              and the swing's knee, so nothing rounds it off; it's divided by its own average, so the room keeps its
              level and a lively vibe is never darker than a calm one (palette and vibe stay independent).
  Carriers    The lights that carry the beat: every light in the room except a ring fixture (the ceiling dome) and
              the rooms that follow another (the hallway), which wash slowly. A drop or a big peak brings the dome in
              on the hits; a breakdown takes everything back to a wash.
  Modes       How the carriers share the beat (MODES). The director picks the mode, as a move (moves.py), at phrase
              starts and section changes (never mid-bar); a drop is the one change that lands at once. This file
              only plays the move it's given (set_mode).

Cued from the music only: the beat grid, the bar and the song's sections. Nothing here runs on a clock.
"""
from __future__ import annotations

import math

SLOT_GAIN = (1.0, 0.7, 0.55, 0.7)   # a hit's size by its place in the bar: beat 1 hardest, the backbeat (2 and 4) next
HIT_SWELL = 0.08                    # beats: a hit swells in over this share of a beat (0.04 s at 120 bpm, the WLED
                                    # retune's rise); the light's own latency is the profile's, led by the engine
HIT_DECAY = 0.45                    # ... and fades over this share of a beat (times the vibe's fade dial): long enough to
                                    # survive the grid's ~60 ms wobble and the bulbs' fade at 140 bpm (0.32 measured 5% there)
DEPTH = (0.15, 0.55)                # the beat's depth on a carrier, by the vibe's pulse (Ambient to Hype), at a peak:
                                    # the bulbs' fade and the grid's wobble take about a third off, so this lands the
                                    # 25-40% Peter's eye wants on the bulbs (0.45 measured 16-20% there, 17 Nov)
HIT_CAP = 2.5                       # a hit never lifts a light more than this over its level (a sparse mode's thin
                                    # average would otherwise blow a lone hit up past anything else in the room)
SECTION_DEPTH = {"silence": 0.0, "quiet": 0.45, "groove": 0.75, "build": 0.85, "peak": 1.0,
                 "breakdown": 0.0, "reset": 0.4}
MODE_CROSSFADE_BARS = 1.0               # a new mode crossfades in over a bar
STRENGTH_GLIDE_BARS = 1.0           # the beat's depth follows the section over about a bar
HEADROOM_KEEP = 0.5                  # a light near full keeps at least this share of its beat (a little darker, never flat)
# How each mode's hit is shaped, so the modes read apart by shape and timing (every mode plays the same palette, so
# colour can't tell them apart):
# (rise, decay) as multiples of HIT_SWELL and HIT_DECAY. A chase is short snappy blips that walk round the room; a
# call and response is long swells that hand across; mirrored pairs are a little tighter than all together.
SHAPE = {"together": (1.0, 1.0), "mirror": (1.0, 0.8), "chase": (0.6, 0.45), "call": (2.5, 1.6),
         "solo": (1.0, 1.2), "own": (1.0, 1.0), "wash": (1.0, 1.0)}

# name -> (what the readout calls it, how deep the off-beat lights dip (share of the depth), how calm the lights'
# own wobble keeps under it: the beat stands out when the rest holds still)
MODES = {
    "together": ("all together", 1.0, 0.7),
    "mirror": ("mirrored pairs", 0.8, 0.6),
    "chase": ("chase round the room", 0.75, 0.6),
    "call": ("call and response", 0.6, 0.5),
    "solo": ("one light alone", 0.0, 0.4),
    "own": ("each its own way", 1.0, 0.0),
    "wash": ("slow wash", 0.0, 0.0),
}
MODE_ABOUT = {
    "together": "Every beat light hits together, beat 1 hardest. Big hits and drops.",
    "mirror": "Pairs answer across the beat: wall lights and line fixtures (or, without both, the left and right sides) take two beats of the bar each, and the rest hit every beat.",
    "chase": "The beat walks round the room along the room plan's path, one light (or fixture) a beat, from a different start each time.",
    "call": "The lights it runs on split in two halves, front and back where the room plan allows: one half carries a bar, the other answers the next.",
    "solo": "One light carries the beat alone while the rest glow: a sparse intro or a quiet part.",
    "own": "Each light follows its own part of the music (kick, snare, held notes, voice), all on the beat.",
    "wash": "No beat: slow swells of colour, for breakdowns and the quietest parts.",
}


def smooth(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


class Motion:
    """The beat layer and the movement modes for one engine. Rebuilt groups on set_groups (the room plan)."""

    def __init__(self):
        self.mode = "own"
        self.prev_mode = "own"
        self.why = ""                  # the readout: "Drop: all together"
        self.mode_at = None            # the beat position the mode changed at (its crossfade runs from there)
        self.strength = 0.0            # the beat's depth, 0-1, following the section (and the beat's confidence)
        self.join = 0.0                # how far the washers (the dome) join in on the hits, 0-1
        self.carriers: list[str] = []
        self.washers: set[str] = set()
        self.pairs: dict[str, int] = {}     # mirror: 0 hits on 1 and 3, 1 on 2 and 4, 2 on every beat
        self.front: set[str] = set()        # call and response: the front wall calls, the rest answer
        self.order: list[list[str]] = []    # chase: the stops, in the order of the sweep round the room
        self.solo = None                    # the light that carries the beat alone
        self.avg: dict[str, tuple[float, float]] = {}
        self.detail = {"reverse": False, "swap": False, "lead": 0}   # this time's details (set_mode)
        self.rate = 1.0                     # hits a beat: 0.5 every 2 beats, 1 every beat, 2 half beats (a build climbs)
        self.build_lift = 0.0               # how far into a build, 0-1: the beat deepens and the room holds stiller
        self.section = ""

    # --- the room ------------------------------------------------------------------------------------------------

    def set_groups(self, ids, layout: dict, mounts: dict, fixtures: dict, echo: dict, path: list | None,
                   centre: float, fine: set) -> None:
        """Who carries the beat and how they group, from the room plan: the ring fixture (the dome) and the following
        rooms (the hallway) wash; the rest carry. Pairs for the mirror: the wall lights (the sconces) one pair, each
        line fixture (the island light) another, the lights on their own (the bar) on every beat. fixtures: {bulb: its
        fixture's Zones} (a loop is a ring, else a line; its zones are its bulbs)."""
        ids = list(ids)
        self.washers = {lid for lid in ids if lid in echo or (lid in fixtures and fixtures[lid].loop)}
        self.carriers = [lid for lid in ids if lid not in self.washers]
        walls = [lid for lid in self.carriers if mounts.get(lid) == "wall"]
        lines = [lid for lid in self.carriers if lid in fixtures and not fixtures[lid].loop]
        self.pairs = {}
        for lid in self.carriers:
            self.pairs[lid] = 0 if lid in walls else 1 if lid in lines else 2
        if not walls or not lines:                    # another room: split by side instead
            for lid in self.carriers:
                x = layout.get(lid, (0.5, 0.5))[0]
                self.pairs[lid] = 2 if abs(x - centre) < 0.08 else (0 if x < centre else 1)
        front = {lid for lid in self.carriers if layout.get(lid, (0.5, 0.5))[1] < 0.5}
        self.front = front if 0 < len(front) < len(self.carriers) else set(self.carriers[: max(1, len(self.carriers) // 2)])
        stops = [[lid for lid in g if lid in self.carriers] for g in (path or [])]
        # a fixture is one stop (its bulbs hit together); lights off the path join at the end
        seen, order = set(), []
        for g in stops:
            g = [lid for lid in g if lid not in seen]
            if not g:
                continue
            fx = set()
            for lid in g:
                fx |= (set(fixtures[lid].names) if lid in fixtures else {lid}) & set(self.carriers)
            group = sorted(set(g) | fx)
            seen |= set(group)
            order.append(group)
        rest = [lid for lid in sorted(self.carriers, key=lambda i: layout.get(i, (0.5, 0.5))[0]) if lid not in seen]
        order += [[lid] for lid in rest]
        self.order = order
        self.solo = next((lid for lid in self.carriers if lid in fine), None) or (self.carriers[0] if self.carriers else None)

    # --- playing the director's move --------------------------------------------------------------------------

    def set_mode(self, mode: str, why: str, beat_pos: float, vary=None) -> None:
        """The director's move (moves.py) to play. vary: a random source for the details (which light leads, which way a chase runs, who calls first, which
        pair takes 1 and 3), different each time so the same move never looks quite the same."""
        if vary is not None:
            self.detail = {"reverse": vary() < 0.5, "swap": vary() < 0.5,
                           "lead": int(vary() * max(1, len(self.carriers)))}
        if mode != self.mode:
            self.prev_mode, self.mode = self.mode, mode
            self.mode_at = beat_pos
        self.why = f"{why}: {MODES[mode][0]}"

    # --- the layer -----------------------------------------------------------------------------------------------

    def step(self, dt: float, section: str, confidence: float, pulse: float, joined: float, bar_len: float) -> None:
        """Once a frame: the beat's depth glides to the section's (over about a bar), times how sure the grid is."""
        sure = max(0.0, min(1.0, (confidence - 0.2) / 0.25))      # (real songs sit at 0.4-0.8: full depth from 0.45)
        self.section = section
        want = SECTION_DEPTH.get(section, 0.75) * sure
        if section == "build":                                     # the beat digs in as the build climbs
            want = min(1.0, want * (0.8 + 0.4 * self.build_lift))
        if self.mode == "wash":
            want = 0.0
        k = 1 - math.exp(-dt / max(0.1, STRENGTH_GLIDE_BARS * bar_len))
        self.strength += k * (want - self.strength)
        self.join += k * (joined * sure - self.join)

    def _gain(self, mode: str, lid: str, beat: int, bar: int) -> float:
        """How hard this light hits on this beat in this mode (0: it doesn't)."""
        slot = beat % 4
        g = SLOT_GAIN[slot]
        if lid in self.washers:
            # the dome joins: beat 1; beat 3 too once half in; every beat when nearly all the way in
            return g if slot == 0 or self.join > 0.85 or (slot == 2 and self.join > 0.5) else 0.0
        if mode in ("together", "own"):
            return g
        dt = self.detail
        if mode == "mirror":
            p = self.pairs.get(lid, 2)
            if p < 2 and dt["swap"]:
                p = 1 - p
            return g if p == 2 or slot % 2 == p else 0.0
        if mode == "chase":
            if not self.order:
                return g
            n = len(self.order)
            step = bar * 4 + slot + dt["lead"]
            stop = (-step if dt["reverse"] else step) % n
            return g if lid in self.order[stop] else 0.0
        if mode == "call":
            calling = (bar % 2 == 0) == ((lid in self.front) != dt["swap"])
            return g if calling else 0.0
        if mode == "solo":
            lead = self.solo if not dt["lead"] or not self.carriers else self.carriers[dt["lead"] % len(self.carriers)]
            return g if lid == lead else 0.0
        return 0.0

    def _env(self, mode: str, lid: str, k: float, period: float, fade: float) -> float:
        """One hit's envelope at beat position k. The pulse rate (a build's climb) sets the hit spacing: every 2 beats
        (on 1 and 3, both strong), every beat, then half beats (the off-beat a little softer); a faster rate fades
        faster, so the hits stay apart. The mode sets the hit's shape (SHAPE)."""
        unit = 1.0 / max(0.5, min(2.0, self.rate))
        start = math.floor(k / unit + 1e-9) * unit
        beat = math.floor(start + 1e-9)
        since = (k - start) * period
        bar = beat // 4
        g = self._gain(mode, lid, beat, bar)
        if g <= 0:
            return 0.0
        if unit > 1.5 and beat % 4 == 2:
            g = max(g, 0.8)
        elif start - beat > 0.25:
            g *= 0.85
        rise_k, decay_k = SHAPE.get(mode, (1.0, 1.0))
        rise_t = HIT_SWELL * rise_k * period
        rise = smooth(since / rise_t)
        decay = HIT_DECAY * decay_k * period * fade * min(1.0, unit)
        return g * rise * math.exp(-max(0.0, since - rise_t) / max(0.05, decay))

    def level(self, lid: str, k: float, period: float, pulse: float, fade: float, now: float,
              headroom: float = 99.0) -> float:
        """The beat layer's multiplier on this light's level at beat position k (already led by the light's delay):
        1 when there's no beat to show. Divided by its own average over a few bars, so the room keeps its level.
        headroom: how far the light can rise (its top over its level). A hit that would clip there is made smaller,
        dips and all: a bright palette near full gets a subtler beat rather than a darker room (a lively vibe is never
        darker than a calm one: tests/test_vibe_any_palette)."""
        washer = lid in self.washers
        p = max(0.0, min(1.0, pulse))
        depth = (DEPTH[0] + (DEPTH[1] - DEPTH[0]) * p * p) * self.strength   # (Chill 0.18, Groove 0.29, Party 0.40, Hype 0.51)
        if washer:
            depth *= self.join
        if depth <= 0.002:
            self.avg.pop(lid, None)
            return 1.0
        x = self._env(self.mode, lid, k, period, fade)
        if self.mode_at is not None and self.prev_mode != self.mode:
            m = smooth((k - self.mode_at) / (4 * MODE_CROSSFADE_BARS))
            if m < 1:
                x = (1 - m) * self._env(self.prev_mode, lid, k, period, fade) + m * x
        avg, at = self.avg.get(lid, (0.3, now))
        a = 1 - math.exp(-max(0.0, min(0.5, now - at)) / (8 * period))
        avg += a * (x - avg)
        self.avg[lid] = (avg, now)
        mode = self.mode if not washer else "together"
        dip = MODES[mode][1] if not washer else 1.0
        top = min(HIT_CAP, 1 - depth + depth / max(0.12, avg))   # the multiplier at the top of a full hit
        if top > headroom:
            depth *= max(HEADROOM_KEEP, (headroom - 1) / max(1e-6, top - 1))
        if dip <= 0 and x <= 0:
            return 1.0
        return max(0.0, min(HIT_CAP, 1 - depth * max(dip, x > 0) + depth * x / max(0.12, avg)))

    def calm(self, lid: str) -> float:
        """How much of a carrier's own wobble (the parts' moves, the room pattern's turns) to hold still under the
        beat, 0-1: the beat reads when the rest keeps steady."""
        if lid in self.washers:
            return 0.0
        if self.section == "build":                       # a build tightens: the beat alone moves the room
            return self.strength
        return MODES[self.mode][2] * self.strength
