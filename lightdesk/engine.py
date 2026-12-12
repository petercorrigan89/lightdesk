"""The lighting engine: one engine for Living, Theatre and Music (docs/design/rebuild-plan.html).

The modes are settings of the same engine, not separate engines. Its controls are the ones on the phone:
the Vibe (Music: Ambient to Hype, or Auto, which moves with each song), the Palette, Excitement (how much
it reacts) and Background (how far it may dip). Underneath, seven dials describe the character of the
moment: contrast, pulse, motion, colour, darkness, attack and fade (how fast light rises, how long it dies away).

It thinks at every time scale, the way a lighting designer paces a show:
  moment   drum swells and colour richness, always slew-limited (no snaps, no strobe)
  bar      room patterns step; new colours arrive on chord changes
  phrase   every 8 bars a small variation, so a long groove never sits still
  section  the look; when a section returns (the chorus again) its look returns, so the structure shows
  song     an arc: few colours in the intro, more as it opens up; the biggest look saved for the biggest
           moment
  evening  an energy budget: after a long run of peaks it leans calmer, so big moments still mean something

And it follows the light and colour research (docs/research/light-and-colour-research.html): colour moves before
brightness, equal-lightness colour for shimmer without flicker, walls and ceilings in different colours
(coloured shadows), every blend in Oklab, a little extra red in dim light (Purkinje), contrast after the
eye has adapted, and every change cued by the music, never a clock (Living's day curve is the one clock,
because daylight is one).

Theatre: the light at the TV is the bias light (steady neutral white, never reacts). The rest of the room
follows the film gently; when a scene turns musical (a steady beat and clear harmony for a few bars) it
eases into a music-led look scaled to the music's energy, within a gentler ceiling than Music, and eases
back when the dialogue returns.

Living: light for the day (bright by day, lower into the evening, a low glow late at night, overhead
lights dropping back first). It reacts only when music is playing, never to talking or typing.
"""
import colorsys
import logging
import zlib
import math
import random

import numpy as np

from . import clock, fire
from .audio import Features
from .colour import gradient, from_kelvin, light_output, mix, paler, round_whole, to_oklab, from_oklab, with_lightness
from .colour import from_oklab_many, gradient_many, mix_many, to_oklab_many, with_lightness_many
from .beats import DEFAULT_BEAT
from .house import Hearing
from .motion import MODE_ABOUT, MODES, Motion
from .moves import Scene
from .cues import Geometry
from .safety import MIN_GAP as MIN_TURN_GAP   # patterns step at most 3 times a second
from .musicnow import MusicNow
from .colourplan import ColourPlan
from .colourprofile import WHITE_RANGE
from .palettes import ROLE_NAMES, PaletteFlow, roles
from .pixels import BY_SECTION as PIXEL_BY_SECTION, BY_VIBE as PIXEL_BY_VIBE, DESCRIPTIONS as PIXEL_DESCRIPTIONS
from .pixels import ISOLUMINANT, NAMES as PIXEL_NAMES, Kit, PixelPatterns
from .output_stage import Hall
from .perception import EVEN_GAIN, HOME_LIGHTNESS_FLOOR, Perception
from .safety import FlashLimit
from .scenes import (THEATRE, THEATRE_NAMES, WHITE_LOOKS, clean_day, clean_theatre, day_curve, fire_look,
                     home_targets)
from .vibes import BUILT_IN as BUILT_IN_VIBES, DIALS, MAX_COLOURS, NAMES as VIBE_LABELS, ROOM_PATTERNS, VibeBook
from .sensing import NOTE_NAMES
from .song import SongReader
from .director import KINDS as HIT_KINDS, MOMENT_JOBS, ORCH_PARTS, Director, Room  # noqa: F401 (MOMENT_JOBS: tests)

log = logging.getLogger("lightdesk")


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def light_seed(light_id: str) -> int:
    """A light's own seed for its bar patterns (PixelPatterns, Kit): the same on every start. (Python's hash() of a
    string changes each start, so a bar's look for the same music did too: ENG-05.)"""
    return zlib.crc32(light_id.encode()) & 0xFFFF


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def smooth(t: float) -> float:
    t = clamp01(t)
    return t * t * (3 - 2 * t)


def soft_top(x: float, knee: float, top: float) -> float:
    """Moves divided by their own average, with a soft ceiling: unchanged up to the knee, then rounding off towards
    the top, never flat. Music (_swing) and Music over a look both use it: dividing by an average lifts whatever sits
    above it as far as the average dips, so a long dip elsewhere (a bar-long trade) would otherwise lift without end."""
    if x <= knee:
        return x
    return top - (top - knee) * math.exp(-(x - knee) / (top - knee))


MAKE_UP_KEEP = 1.0   # s: a light's last values count in the room's make-up this long after its send (_made_up)
MID_GLOW = 0.55 + 0.45 * 0.5     # the loudness glow (_music_output) at a mid loudness


def _make_up(lights) -> float:
    """The rise m on every light's level that gives the room the light it wants when some lights stop at their top:
    sum(min(m * wanted, top) * light) = sum(wanted * light), over (wanted, top, light) a light. At most EVEN_GAIN's top."""
    lights = [(w, t, k) for w, t, k in lights if w > 0 and k > 0]
    goal = sum(w * k for w, _, k in lights)
    if goal <= 0 or all(w <= t for w, t, _ in lights):
        return 1.0
    def gives(m):
        return sum(min(m * w, t) * k for w, t, k in lights)
    # (past the rise that brings the last light with room to its top there's nothing more to give: a room whose every
    # light is at its top rises nowhere)
    hi = min(EVEN_GAIN[1], max((t / w for w, t, _ in lights if w < t), default=1.0))
    if gives(hi) <= goal:
        return hi
    lo = 1.0
    for _ in range(30):                     # (gives rises with m: halve the gap)
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if gives(mid) < goal else (lo, mid)
    return hi


def job_split(contrast: float) -> float:
    """How far the jobs' levels split (0 even, 1 the full steps), by the vibe's contrast, along JOB_SPLIT."""
    pts = JOB_SPLIT
    if contrast >= pts[-1][0]:
        return pts[-1][1]
    for (c0, s0), (c1, s1) in zip(pts, pts[1:]):
        if contrast <= c1:
            return lerp(s0, s1, clamp01((contrast - c0) / (c1 - c0)))
    return pts[-1][1]


def deep_dips(darkness: float) -> float:
    """How far a vibe's dips go deep (0 none, 1 Hype's full depth), by its darkness, along DEEP_DARKNESS: one measure
    for the presence glow and the fill and shadow's levels (Engine.output, Engine._job_level)."""
    lo, hi = DEEP_DARKNESS
    return clamp01((darkness - lo) / (hi - lo))


# A palette longer than this is laid round the room, and drifts, at the pace of one this long: the room still shows
# a few colours at a time (two or three, the research says), each changing as slowly; it just takes longer to go round.
LONG_PALETTE = 8
FIXTURE_MAX_SPEED = 0.3  # turns a second at most inside a fixture: bulbs answer in about 0.1 s and fade softly,
                         # so each bulb's swell should last 3 s or more
ECHO_DRIFT = 3.0        # seconds: how slowly a following room (the hallway) drifts after the music
ECHO_DRIFT_MIN = 0.4    # ... at least, however fast a test run's clock (clock.pace): still no flicker copied
PERCEIVED = 1 / 2.2     # light level to roughly how bright it looks (the eye is far more sensitive in the dark)


def _clamp_rgb(rgb) -> tuple:
    """A frame's colour kept to 0-255, unrounded (Engine.output's last step): each light's driver rounds once, at
    its wire, so a slow fade or a sunset's kelvin ramp never steps the wrong way from rounding twice."""
    return tuple(max(0.0, min(255.0, float(c))) for c in rgb)


def approach(x: float, target: float, dt: float, tau: float) -> float:
    return target if tau <= 0 else x + (1 - math.exp(-dt / tau)) * (target - x)


# --- character ---------------------------------------------------------------------------------------

VIBES = {vid: v["dials"] for vid, v in BUILT_IN_VIBES.items()}   # (one table: vibes.BUILT_IN)
VIBE_NAMES = {"auto": "Auto", **VIBE_LABELS}                         # (the names: vibes.NAMES)
VIBE_HINTS = {
    "auto": "Moves with each song, around the vibe you lean it towards.",
    "ambient": "Everything flows. Nothing reacts to single hits.",
    "chill": "Flowing, with gentle movement on the beat.",
    "groove": "Follows the music's shape.",
    "party": "Reacts to the music, with room patterns on the hits.",
    "hype": "The punchy set, with dark quiet parts so the drop lands.",
}
AUTO_LOG_MARGIN = 0.03   # the Auto vibe's log line: how far past the boundary between two vibes before it's logged
LOOK_HOLD_BARS = 16        # Music over a look: the most bars it holds while the music is hard to hear (then the look)
AUTO_ANCHORS = [(0.05, "ambient"), (0.25, "chill"), (0.48, "groove"), (0.68, "party"), (0.88, "hype")]
# Living and Theatre: the most each dial may reach. Theatre's music moments lift towards the second set.
HOME_CAPS = {"contrast": 0.12, "pulse": 0.0, "motion": 0.08, "colour": 0.35, "darkness": 0.0}
THEATRE_MUSIC_CAPS = {"contrast": 0.45, "pulse": 0.35, "motion": 0.35, "colour": 0.65, "darkness": 0.0}
# ... and for intense music (an action scene's score) they rise towards these, close to what Music would pick. A
# sliding scale from Theatre's calm to Music, never a jump; darkness stays 0 (no blackouts inside a film).
THEATRE_MUSIC_TOP_CAPS = {"contrast": 0.85, "pulse": 0.8, "motion": 0.8, "colour": 0.9, "darkness": 0.0}
LOOK_MUSIC_IN_BARS = 2    # Music over a look: the music moment eases in over about two bars ...
LOOK_MUSIC_OUT_BARS = 0.75  # ... and back out quickly (a moment or two, never a snap) when the music stops
# ...and the least attack and fade may be there: never quicker or snappier than the vibes have always been.
HOME_FLOORS = {"attack": 0.5, "fade": 0.5}
MIN_RISE = 0.03          # seconds: the quickest any swell may rise, however far attack is turned down
QUICK_BARS = 12          # a new song: Auto settles quickly for its first 12 bars (25 s at 120 bpm), then slowly


def hundredths(v: float) -> float:
    """round(v, 2), exactly as it was. A numpy float (often, from the music's features) rounds numpy's way: times 100,
    to the nearest whole (ties to even), back; done here on a plain float, quicker. inf and nan stay as they are.
    Anything else rounds Python's way, which differs near ties (0.645: Python 0.65, numpy 0.64)."""
    if type(v) is not np.float64:
        return round(v, 2)
    return round_whole(float(v) * 100.0) / 100.0


def attack_times(d: dict) -> float:
    """Attack as a multiplier on every rise time: 0 about 3 times quicker, 0.5 as always, 1 about 4 times slower."""
    a = d.get("attack", 0.5)
    return 3.0 ** (2 * a - 1) if a < 0.5 else 4.0 ** (2 * a - 1)


def fade_times(d: dict) -> float:
    """Fade as a multiplier on every die-away time: 0 about 3 times shorter, 0.5 as always, 1 about 3 times longer."""
    return 3.0 ** (2 * d.get("fade", 0.5) - 1)


def rise_time(t: float, d: dict) -> float:
    """A rise time with attack applied (never under MIN_RISE unless it always was)."""
    return max(min(t, MIN_RISE), t * attack_times(d))

# Which part of the music each light follows, per vibe (Peter's room; others fall back by room order).
PARTS = ("kick_bass", "snare_hats", "drums", "held", "voice", "mix")
PART_PAN = {"kick_bass": "bass", "snare_hats": "highs", "drums": "bass", "held": "mids", "voice": "mids", "mix": "mids"}
SWING_BEATS = 16                 # Music: the beats a light's moves are averaged over (_swing)
SWING_FLOOR = 0.4                # ... the lowest average they're divided by (at most 2.5 times up)
SWING_LEVEL = 0.85               # ... where their average sits, as a share of the look's level: room above for the hits
SWING_KNEE = 0.8                 # ... where the top starts to round off towards full
LOOK_KNEE = 1.08                 # Music over a look: its moves' rise over the look's level rounds off from here ...
LOOK_TOP = 1.2                   # ... towards this, so a bar-long trade (call and response) can't lift the lit half
                                 # past the look's room (its average sits low for a bar, and the lit half was divided by it)
SWING_PEAK = 0.95                # ... where their average sits at a peak (high, so a deeper beat rounded off in the
                                 # knee doesn't leave the drops dimmer than the rhythm around them)
# Music's resting level, as a share of the room's, before Music has played a groove to measure it (_rest): the look's
# level at rest (Groove's look 0.74 at mid contrast, the parts' 0.8, the glow at a mid loudness, MID_GLOW) times where
# the moves' average sits (SWING_LEVEL). Claude's pick, 4 Dec (loudness 5 Dec): the resting point of Music's own level
# maths, at the middle of the glow's range, as before a song has played nothing says how loud it is. Only a first
# guess: Music's real rest, at the song's own loudness, is measured as it plays (_rest), so no margin is needed.
MUSIC_REST = 0.74 * 0.8 * MID_GLOW * SWING_LEVEL
# How far up the room must be (the cues' blackout, 1 = on) for a frame to count in Music's learnt rest (_seen_rest).
# Claude's pick, 5 Dec: a gap's blackout comes back up with a 0.08 s glide, so 0.95 leaves out its dip and about the
# first quarter second back, and nothing of a groove with no gap in it (black sits at 1).
REST_LIT = 0.95
PALE_FLASH = 0.7                 # how far an accent lifts a light towards a paler version of its colour (colour.paler)
ACCENT_LEVEL = 0.5               # a breakdown accent's top, as a share of the room's level
# Tension and drops, round 2 (17 Nov)
PRESENCE = (1.0, 0.6)            # the glow a light keeps in the music, as a share of the floor (groove etc., breakdown/quiet)
BUILD_FLOOR = 0.6     # how far a build lifts the presence floor at its top (Hype: ~1.5x)
DROP_LIFT = (0.45, 1.0)          # the whole room at the drop, as a share of the top (Chill to Hype, by pulse)
WOB_DEPTH = (0.4, 0.65)          # how deep the room dips with a wobble's fall (by pulse); it keeps at least a third
WOB_QUICK_HZ = 2.4               # a wobble faster than this swings only WOB_QUICK_DIP points (the flash guard's step is 9)
WOB_QUICK_DIP = 8.0
HAT_BEAT_LIFT = 7.0              # on a light carrying the beat, a hat lifts at most this many points: under the flash
                                 # guard's step (9), so hats never use up the beat's 3 flashes a second
HAT_LIFT = (0.15, 0.4)           # a hat tick's lift, as a share of the room's level (by pulse)
KEEP_LEVEL = 0.3                 # the one light left in a breakdown, as a share of the room's level
DROP_SPREAD = 0.25               # beats between the drop's rings, opening out from the middle of the room
DROP_FALL = 0.45                 # seconds: the drop's all-together hit falls away over this (the WLED retune; was 0.6)
# How far the jobs' levels split, by the vibe's contrast: none at Ambient (0.30, an even wash), from 0.35 up, all of it
# from 0.7 (Chill 0.45 about 0.3 of it; Groove, Party and Hype all).
JOB_SPLIT = ((0.35, 0.0), (0.7, 1.0))
BIG_PEAK_BARS = 8               # ... once this many bars of the song have been heard (the first peak isn't big by default)
BIG_PEAK = 0.97                  # a peak this close to the song's loudest so far is a big one (the dome's accent)
KEY_RATIO = (1.5, 3.0)           # the key light against the fill's, by the vibe's contrast (C1b: Chill to Hype)
# Hype's deep dips (Peter's yes, 3 Dec): the research's "dramatic" contrast is about 10:1 between the brightest and the
# dimmest light (research/04-light-sound-colour.md:54), with the dim ones still lit, not black (:48). How far a vibe
# takes them, by its darkness: none at Party's 0.65 and under, all of it at Hype's 0.85 (vibes.py; a background show's
# lower darkness takes less). At full depth the presence glow is DEEP_GLOW of the room's level (lerp(0.4, 0.2) of it
# otherwise) and a fill or shadow under the key sits DEEP_FILL times further under it at rest, its moves kept full
# size (_dipped), so a dip is about a tenth of the palette's full light. Both the builder's choice (3 Dec), measured as
# round values that clear 10:1 on every palette on the middle frame (deep favez 15.7, Lavender haze 16.1, Neon night
# 12.3; a glow of 0.10 left Neon night at 9.9), the peaks untouched (p95 115 / 143 / 139, test_vibe_any_palette).
DEEP_DARKNESS = (0.65, 0.85)    # Claude's call (3 Dec), not Peter's: basis vibes.py's darkness dials, Party 0.65 (no
                                # deep dips: his Party stays as it is) to Hype 0.85 (all of them)
DEEP_GLOW = 0.08
DEEP_FILL = 3.0
BUILD_TOP = 0.92                 # how far a build climbs before the drop (the rest is the drop's)
BUILD_UNDER = 0.7                # ... with the build_under trial on (director.TRIALS): well under the drop


def colour_bars(c: float) -> int:
    """Colour's own clock (R5): how many bars the lead colour holds before it may move, by the colour dial.
    Half a phrase at the least (17 Nov 2026: Hype's colours moved every bar, 2-8 changes a minute, at random places in
    the phrase; an operator changes on the phrase): Hype, Party and Groove 4, Chill 8, Ambient 16."""
    return 4 if c >= 0.55 else 8 if c >= 0.35 else 16


def colour_glide(c: float, beat: float) -> float:
    """How long a colour change glides: 4 beats on a calm vibe down to 1 on Hype (seconds, from the beat)."""
    return lerp(4.0, 1.0, c) * beat


WAVE_STEP = 0.09                 # seconds between neighbours in a travelling sweep (apparent motion)
# Room chases on the beat (16 Nov 2026, Peter: Hype "felt pretty similar all the time... a little slow and lacking";
# movement and chases are welcome, harsh strobing and random flashing are not). With a steady beat, a lively vibe's
# room pattern steps on the beat grid instead of on loud hits, as often as the director's move says (moves.chase_beats).
# Never above MIN_TURN_GAP's 3 a second.
CHASE_DIP = 0.7                  # a chase's lights between steps dip this share of a hit-led turn's dip: on every beat,
                                 # full dips took the room's level down (Hype's drops 56 -> 47 in the A/B)
FATIGUE_CUT = 0.1                # after a long run of peaks: this much off pulse, motion and contrast (was 0.25)
FATIGUE_LEAN = 0.05              # ... and Auto leans this much calmer (was 0.1)

ROOM_DESCRIPTIONS = {
    "ping-pong": "left and right trade on the hits",
    "mirror": "the sides against the middle",
    "outside-in": "the outer lights, then the inner ones",
    "centre-out": "the middle first, then outwards",
    "sweep": "a wave travels left to right across the room",
    "rising": "lights join one at a time as a build rises",
    "call-response": "left and right answer each other bar by bar",
    "sparkle": "a different light lifts on each big hit",
}
def key_family(name: str) -> str:
    """'A minor' and 'C major' use the same notes; both become 'C', the major key's root."""
    try:
        root, kind = name.split()
        k = NOTE_NAMES.index(root)
    except ValueError:
        return ""
    return NOTE_NAMES[(k + 3) % 12] if kind == "minor" else NOTE_NAMES[k]


# Who hears the room pattern's turns (record tonight, the scorecard's render): each is called with the pattern and
# the lights it dips on purpose, or (None, []) when none is on. Logging only: nothing here changes what the lights do.
ROOM_LOG: list = []


def spatial_patterns(layout: dict[str, tuple[float, float]], centre: float = 0.5) -> dict[str, list[set[str]]]:
    """Patterns from where the lights really are (0-1 across and front to back): left/right, mirror (the
    middle against the sides), centre-out, sweeps left to right, rising, call and response, sparkle.

    `centre` is where left meets right (0-1 across): the speakers and TV, which needn't be the room's middle (in
    Peter's room they're at 3.5 of 4.5 m). Left/right and the mirror are judged from there. If every light sits on
    one side of it, ping-pong falls back to the room's middle: still a bounce across the room, just not stereo."""
    ids = list(layout)
    if len(ids) < 2:
        return {}
    x = {i: layout[i][0] for i in ids}
    out: dict[str, list[set[str]]] = {}
    for c in (centre, 0.5):
        left, right = {i for i in ids if x[i] < c - 0.08}, {i for i in ids if x[i] > c + 0.08}
        if left and right:
            out["ping-pong"] = [left, right]
            out["call-response"] = [left, right]
            break
    d = {i: abs(x[i] - centre) for i in ids}
    groups: list[list[str]] = []
    for i in sorted(ids, key=lambda i: d[i]):
        if groups and d[i] - d[groups[-1][0]] < 0.06:
            groups[-1].append(i)
        else:
            groups.append([i])
    inner: set[str] = set()
    for g in groups:
        if inner and len(inner) + len(g) > len(ids) / 2:
            break
        inner |= set(g)
    if min(len(inner), len(ids) - len(inner)) < len(ids) / 3:
        inner = set(sorted(ids, key=lambda i: d[i])[: len(ids) // 2])
    if inner and len(inner) < len(ids):
        out["mirror"] = [set(ids) - inner, inner]
    ranked = sorted(ids, key=lambda i: math.hypot(layout[i][0] - centre, layout[i][1] - 0.5))
    k = len(ranked)
    cuts = [0, max(1, k // 3), max(2, (2 * k) // 3), k]
    bands = [set(ranked[a:b]) for a, b in zip(cuts, cuts[1:]) if ranked[a:b]]
    if len(bands) >= 2:
        out["centre-out"] = bands
        out["outside-in"] = bands[::-1]
    steps: list[set[str]] = []
    last_x = None
    for i in sorted(ids, key=lambda i: x[i]):
        if steps and x[i] - last_x < 0.08:
            steps[-1].add(i)
        else:
            steps.append({i})
            last_x = x[i]
    if len(steps) >= 2:
        out["sweep"] = steps
        out["rising"] = [set().union(*steps[:j + 1]) for j in range(len(steps))]
    if len(ids) >= 3:
        out["sparkle"] = [{i} for i in sorted(ids)]
    return out


class Glide:
    """A colour on its way from one to another, blended in Oklab. A slow, big change of hue dips through
    darkness (a theatrical dark change); a quick one blends straight across (a quick dip reads as a blink)."""

    def __init__(self, frm, to, start: float, dur: float):
        self.frm, self.to, self.start, self.dur = tuple(frm), tuple(to), start, dur

    def at(self, now: float) -> tuple:
        k = smooth((now - self.start) / self.dur) if self.dur > 0 else 1.0
        if k >= 1:
            return self.to
        ha, hb = _hue(self.frm), _hue(self.to)
        big = ha is not None and hb is not None and min(abs(ha - hb), 360 - abs(ha - hb)) > 75
        if not big or self.dur < 1.5:
            return mix(self.frm, self.to, k)
        if k < 0.5:
            return tuple(c * (1 - 0.85 * smooth(k * 2)) for c in self.frm)
        return tuple(c * (0.15 + 0.85 * smooth((k - 0.5) * 2)) for c in self.to)


def _hue(rgb) -> float | None:
    h, s, v = colorsys.rgb_to_hsv(*(max(0.0, c) / 255 for c in rgb))
    return None if s < 0.15 or v < 0.05 else h * 360


class AutoVibe:
    """Auto: where the room sits on the Ambient-to-Hype scale, from the music itself (loudness and fullness
    most, then kick-and-bass drive, drums, tempo and a steady beat). With a vibe to lean towards, it moves at
    most `freedom` either side of it. Slow within a song, quick to settle on a new one."""

    def __init__(self, book: VibeBook | None = None):
        self.book = book or VibeBook()
        self.score = 0.45
        self.song = None
        self.quick_bars = 0.0             # bars left of settling quickly on a new song
        self.base: str | None = None
        self.freedom = 0.25
        self.lean = 0.0                     # the evening's energy budget leans it calmer (0 .. -0.1)

    def update(self, now: float, dt: float, f: Features) -> None:
        if f.silent:
            return
        if f.song != self.song:
            self.song = f.song
            self.quick_bars = QUICK_BARS
        beat = f.beat_period if f.beat_confidence > 0.3 and f.beat_period > 0 else DEFAULT_BEAT
        quick = self.quick_bars > 0
        self.quick_bars = max(0.0, self.quick_bars - dt / (4 * beat))
        tempo = clamp01((f.bpm - 80) / 70) if f.beat_confidence > 0.3 and f.bpm else 0.3
        steady = clamp01((f.beat_confidence - 0.2) / 0.5)
        target = 0.40 * f.phrase + 0.30 * f.drive + 0.08 * f.perc + 0.12 * tempo + 0.10 * steady
        self.score = approach(self.score, target, dt, 6.0 if quick else 20.0)

    def position(self) -> float:
        s = self.score + self.lean
        if self.base is None:
            return clamp01(s)
        b = dict((n, a) for a, n in AUTO_ANCHORS)[self.book.style(self.base)]
        return clamp01(b + max(-self.freedom, min(self.freedom, (s - 0.48) * 1.2)))

    def between(self) -> tuple[str, str, float]:
        """The two built-in vibes the room sits between, and how far from the first to the second."""
        s = self.position()
        if s <= AUTO_ANCHORS[0][0]:
            return AUTO_ANCHORS[0][1], AUTO_ANCHORS[0][1], 0.0
        for (a, na), (b, nb) in zip(AUTO_ANCHORS, AUTO_ANCHORS[1:]):
            if s <= b:
                return na, nb, (s - a) / (b - a)
        return AUTO_ANCHORS[-1][1], AUTO_ANCHORS[-1][1], 0.0

    def dials(self) -> dict:
        na, nb, t = self.between()
        a, b = self.book.dials(na), self.book.dials(nb)
        return {k: lerp(a[k], b[k], t) for k in DIALS}

    def colours(self) -> int:
        na, nb, t = self.between()
        return round(float(lerp(self.book.get(na)["colours"], self.book.get(nb)["colours"], t)))

    def nearest(self) -> str:
        p = self.position()
        return min(AUTO_ANCHORS, key=lambda a: abs(a[0] - p))[1]


class Engine:
    """Living, Theatre and Music. update() listens; output() gives each light's colour and level (0-100);
    white() says when a bulb should use its true white LEDs; pixel_shape() draws the LEDs of the bar."""

    def __init__(self, positions: dict[str, int], layout: dict, mounts: dict[str, str], bias: str | None,
                 hour_fn, now: float, pool=None, vibes: VibeBook | None = None, hearing: Hearing | None = None,
                 seed: int | None = None, votes: dict | None = None, flash: FlashLimit | None = None):
        # The desk's own chance: a seed makes a run repeatable whatever ran before; without one it's drawn from
        # Python's shared random once, here (so seeding that before building an engine still pins the desk's picks).
        self.rng = random.Random(seed if seed is not None else random.getrandbits(64))
        self.positions = dict(positions)
        self.pale: dict[str, float] = {}   # this frame's paler-colour flash per light, for Show (judged at the send, by the flash guard)
        self.centre = 0.5                  # where left meets right across the room (set_layout)
        self.mounts = dict(mounts)
        self.bias = bias
        self.hour_fn = hour_fn
        self.mode = "music"
        self.scene = "casual"
        self.vibe = "auto"
        self.book = vibes or VibeBook()  # every vibe's dials, patterns and colours (vibes.py)
        self.auto = AutoVibe(self.book)
        self.trying: dict | None = None  # a vibe being shaped on the phone, shown before it's saved
        self._dials_memo = None
        self.day = clean_day(None)       # Living through the day (Peter's settings)
        self.levels = clean_theatre(None)  # Theatre's levels
        self.excitement = 0.5
        self.background = 0.0
        self.whites = False
        self.white_look = "whites"     # which white, while the whites are on (scenes.WHITE_LOOKS)
        self.level = 100.0
        self.colours: list[tuple] = [(255, 160, 60)]
        self.palette_colours: list[tuple] = list(self.colours)   # the room's palette, as set (Music's flow walks colours)
        self.left: dict | None = None    # colour Music: the room's colours as Living left them at the switch (keep_room)
        self.hsv: list[tuple] = []
        self.palette_name = ""
        self.flow = PaletteFlow(pool or [], lambda: self.hour_fn())   # (the frame's hour, as every reader here)
        self.flow_on = True
        self.chase_beat = None           # the last beat the room pattern stepped on, chasing on the grid
        self.auto_bar = None             # Auto's vibe, checked once a bar for the log
        self.auto_seen = None
        self.song = SongReader()
        # The one director: who leads this phrase, and every light's plan once a bar (votes: Peter's More/Less)
        self.flash = flash if flash is not None else FlashLimit()   # the one flash limit (the desk passes its output's)
        self.director = Director(seed=self.rng.getrandbits(64), votes=votes, flash=self.flash)
        self.song.on_line = lambda now: self.director.on_half_line(now, self.song)   # a level change waits for the count's line
        self.f = Features()
        self.last = 0.0
        # listening: the one "is it music" (the house's, shared; its own when run without a house) and the one record
        # of where the music is, built each frame (musicnow.py)
        self.hearing = hearing if hearing is not None else Hearing()
        self.owns_hearing = hearing is None
        self.music_now = MusicNow()
        self.loud = 0.0
        self.parts = {k: 0.0 for k in PARTS}
        self.soft = 0.0
        self.look_music = 0.0         # Music over a look: how far the music has taken the look (its music moment)
        self._look_avg: dict[str, tuple[float, float]] = {}   # Music over a look: each light's moves on average
        self._moves: dict[str, float] = {}                     # Music: this frame's moves per light (output swings them)
        self._moves_avg: dict[str, tuple[float, float]] = {}   # Music: each light's moves on average (swing)
        self._rest_seen: dict[str, tuple[float, float]] = {}   # Music: each light's real resting light (_rest)
        self._swing_at = (None, SWING_LEVEL)          # this frame's level for the moves' average (_swing)
        self.lm_music = False            # ... music heard (with a margin, so it doesn't flicker on and off)
        self.lm_low_bars = 0.0           # ... Music over a look: bars in a row the music has been hard to hear
        self.lm_gate = 0.0               # ... 0-1, eased in over LOOK_MUSIC_IN_BARS, out over LOOK_MUSIC_OUT_BARS
        self.lm_intensity = 0.0          # ... 0-1: energy x confidence of the music, how far up the Theatre-Music scale
        self.lm_strength = 0.0           # ... how far the music, as heard, takes it
        self.lm_beat = DEFAULT_BEAT      # ... counted in the last steady beat heard (the music may have stopped)
        self.swell, self.mean = 0.3, 0.3 # Living/Theatre: the sound's fullness, and its usual level
        self.phase = 0.0                 # Living/Theatre: how far the colours have drifted round the palette
        self.drift_push = 0.0            # ... and a chord change's lean on it still to come
        # colour
        self.turn = 0                    # a long palette: which of his other colours stands in as the fill (phrases)
        self.swap = False                # key and fill trade places (walls and lamps <-> the island): a returning chorus
        self.big_peak = False            # this peak came in on a drop: the dome takes his accent (sparingly)
        # the drop the reader heard, live on its own bar (director.drop_bar is the same drop confirmed a bar or more later)
        self.heard_drop_bar = None       # the bar a drop came in on: the accent everywhere for that bar
        self._job_memo = (None, {})      # the jobs' levels for the roles, vibe and jobs in the room (_job_level)
        self._job_shown: dict[str, float] = {}   # each light's job level as last sent, and its glide to a new job's
        self._job_fade: dict[str, tuple] = {}    # ... (from, start, seconds, its dip from): with its colour, never in one frame
        self._job_dip: dict[str, float] = {}     # each light's deep dip as last sent (_job_level: Hype's DEEP_FILL)
        self._dip_rest: dict[str, float] = {}    # ... and the level it's a share of: its job's own (_music_output)
        self._make_up_at = (None, 1.0)   # the frame and its make-up for lights at full (_made_up)
        self._make_up_seen: dict[str, tuple] = {}   # each light's last (time, wanted, top, light) for it
        self.swap_look = None            # the section (its start) a returning chorus swapped key and fill in
        self.colour_bar = None           # the bar the chords last moved the colour clock on (R5)
        self.harmony_bar = None          # the bar the harmony was last read in (a new one = a bar line)
        self.chord_since = None          # a clear chord change waiting for its bar line
        self.light_colour: dict[str, Glide] = {}
        self.section_seen = self.song.section
        self.drops_seen = 0
        self.plan = ColourPlan(lambda: self.hour_fn())  # colour follows energy (colourplan.py): even or contrast
        self._perception: tuple = ((), None)   # (palette, its Perception): perception()
        # pacing
        self.load = 0.3                  # the evening's recent intensity (about ten minutes)
        self.fatigue = 0.0
        self.looks: dict = {}            # remembered looks for sections that may come back
        # orchestration
        self.weights: dict = {}          # light -> {part: share}, gliding towards the director's plan over a bar
        self.echo: dict = {}             # light -> share of brightness, for rooms that follow another softer
        self.night_path: set = set()     # lights that become a very dim path late at night in Living
        self.echo_drift: dict = {}       # light -> (level, time): the hallway's slow follow
        self.fixture_of: dict = {}       # bulb -> its fixture
        self.fixture_zones: dict = {}    # fixture -> its Zones (its bulbs, zones.py)
        self.light_zones: dict = {}      # pixel light -> its Zones (its profile's, zones.py)
        self.fix_phase = 0.0             # how far the movement inside fixtures has turned (0-1)
        self.fix_push = 0.0              # extra speed from a chord change or a drop, fading over a beat
        self.fine: set = set()           # the bar: its roles in the show (the keeper, no accent ring, no flicker)
        self.deep: set = set()           # lights that fade smoothly to black (WLED's); others snap off at the bottom
        self.white_range: dict = {}      # light id -> the whites its white LEDs make, (warmest, coldest) kelvin
        self.light_models: dict = {}     # light id -> its output stage, how much light each colour gives on it (light_output)
        #                                  (its registry entry, profiles.py; WHITE_RANGE for a light not in it)
        self.slow_lights: set = set()    # lights that take only a couple of updates a second (the lamps)
        self.look_for = None             # which remembered section the current look belongs to
        self.look_song = None
        self.phrase_bar = None
        # space
        self.patterns: dict = {}
        self.pattern_step = 0            # where the room's pattern has got to (the director picks the pattern)
        self.room_on = None              # (pattern, its seed) being played: a new one starts from its first step
        self.sparkle_n = 0               # a sparkle's jumps so far (where it jumps: from the director's seed)
        self.turn_level = {lid: 1.0 for lid in self.positions}
        self.room_said = (None, ())
        self.waves: list[float] = []
        self.turn_bar = None
        self.place: dict = {}
        self.mirror: dict = {}
        self.spread = WAVE_STEP          # seconds between neighbours in a sweep, set by the music (R3)
        self.last_turn = 0.0
        self.hit_armed = True
        # moments (the cues themselves are the director's: director.cues)
        self._frame_t = 0.0
        self.event = ""
        # safety
        self.slew: dict = {}
        # the bar
        self.pix: dict = {}
        self.kits: dict = {}             # each bar's hit layer (pixels.Kit)
        self.pix_lights: dict = {}       # the lights with pixels (light -> its count), each with its own pattern
        self.pix_name: dict = {}         # the bar pattern each bar is playing (to crossfade a new one in)
        self.pix_fade: dict = {}
        self.pix_hit_seen: dict = {}
        self.pix_follow: dict = {}       # each bar's own smoothed level and spectrum: light -> [level, when, spectrum]
        # palette flow
        self.flow_song = None
        self.flow_key, self.key_candidate, self.key_since = None, None, 0
        self.flow_section = "groove"
        self.flow_drops = 0
        self.flow_bar = -99
        self.palette_since = now
        self.target: list | None = None
        self.chord_moved = False
        self.last_step = 0
        self.morph_bar = None
        self.pending_why = None          # a palette change waiting to learn whether the section is a return
        # Worked out once a frame (the frame's time and the clock's second), not per light and call: the room's
        # base for each light and the sun's state.
        self._frame = 0.0
        self._memo_key = None
        self._base_memo: dict = {}
        self._fire_memo = None
        self._room_memo: float | None = None             # Music's scale to the room's light, this frame (_room)
        self._music_colours: dict = {}                   # each Music light's colour this frame (_music_colour)
        self._fire_clock, self._clock_at = 0.0, None   # the fire's own clock, slower as it burns down
        self._hearths: dict = {}                        # the bar's pixel fire, per light (fire.Hearth)
        self._flame: dict = {}                          # light -> the flame's share this frame, applied after the slew
        self._flame_on: set = set()                     # lights burning as a flame this frame (Output.flame)
        # A beat you can see (motion.py): the beat layer playing the director's movement mode.
        self.motion = Motion()
        self.move_serial = None          # the director's move the beat layer last took up
        self.motion_song = None          # the song the movement memory is on (Motion.new_song)
        self.narrow_key = None           # a build narrows the room towards the key: this frame's key colour
        self.kit_pad = 0.0               # the bar's breakdown pad, glided (0-1)
        self.club_now: tuple = ([], [])  # this frame's club moves and sparks (director.club.frame), for every bar
        self.club_lit: list = []         # the bars' lit means this frame, for the club's "out of the dark"
        self.kit_carve = 0.0             # the wobble's deeper carve when it leads, glided (0-1)
        self.out_scale: dict[str, float] = {}   # each light's trim x the master's gain (set by the desk), for headroom
        self.set_layout(layout)

    # --- settings ------------------------------------------------------------------------------------

    def configure(self, mode: str | None = None, scene: str | None = None, vibe: str | None = None,
                  lean: str | None = "", freedom: float | None = None, colours=None, palette_name: str | None = None,
                  whites: bool | None = None, excitement: float | None = None, background: float | None = None,
                  flow: bool | None = None, now: float = 0.0, nudges: dict | None = None, pins: dict | None = None,
                  leans: dict | None = None, fluidity="", echo: dict | None = None, night_path=None,
                  fine=None, fixtures=None, trying="", day=None, levels=None, white_look: str | None = None,
                  slow=None, deep=None, zones: dict | None = None, white_range: dict | None = None,
                  light_models: dict | None = None) -> None:
        self._memo_key = None                                # settings change: work everything out afresh
        if mode in ("living", "theatre", "music"):
            self.mode = mode
        if scene in THEATRE:
            self.scene = scene
        if vibe == "auto" or vibe in self.book:
            self.vibe = vibe
        if lean != "":
            self.auto.base = lean if lean in self.book else None
        if trying != "":
            self.trying = trying
        if day is not None:
            self.day = clean_day(day)
        if levels is not None:
            self.levels = clean_theatre(levels)
        if freedom is not None:
            self.auto.freedom = clamp01(float(freedom))
        leaving_white = whites is not None and self.whites and not whites
        if whites is not None:
            self.whites = bool(whites)
        if white_look in WHITE_LOOKS:
            self.white_look = white_look
        if excitement is not None:
            self.excitement = clamp01(float(excitement))
        if background is not None:
            self.background = clamp01(float(background))
        if flow is not None:
            self.flow_on = bool(flow)
        if nudges is not None:
            nudges = {lid: {p: max(-1.0, min(1.0, float(v))) for p, v in n.items() if p in ORCH_PARTS}
                      for lid, n in nudges.items() if isinstance(n, dict)}
        if pins is not None:
            pins = {lid: part for lid, part in pins.items() if part in ORCH_PARTS}
        if leans is not None:
            leans = {kind: {p: max(0.0, float(v)) for p, v in lean.items() if p in ORCH_PARTS}
                     for kind, lean in leans.items() if kind in self.director.leans and isinstance(lean, dict)}
        if fluidity != "":
            fluidity = None if fluidity is None else clamp01(float(fluidity))
        if nudges is not None or pins is not None or leans is not None or fluidity != "":
            self.director.configure(nudges=nudges, pins=pins, leans=leans, fluidity=fluidity)
        if echo is not None:
            self.echo = {lid: clamp01(float(v)) for lid, v in echo.items()}
        if night_path is not None:
            self.night_path = set(night_path)
        if fine is not None:
            self.fine = set(fine)
        if deep is not None:
            self.deep = set(deep)
        if slow is not None:
            self.slow_lights = set(slow)
        if white_range is not None:
            self.white_range = dict(white_range)
        if light_models is not None:
            self.light_models = dict(light_models)
            self._rest_seen.clear()
        if fixtures is not None:                             # (the desk's, read and checked when it loaded)
            self.fixture_zones = dict(fixtures)
            self.fixture_of = {b: fid for fid, zs in self.fixture_zones.items() for b in zs.names}
        if zones is not None:
            for lid in set(zones) | set(self.light_zones):
                if zones.get(lid) is not self.light_zones.get(lid):
                    self.pix.pop(lid, None)                  # (its patterns and kit run along its new flow)
                    self.kits.pop(lid, None)
            self.light_zones = dict(zones)
        if fixtures is not None or echo is not None or fine is not None:
            self._motion_groups()
        if palette_name is not None:
            self.palette_name = palette_name
        if colours:
            new = [tuple(float(x) for x in c) for c in colours]
            if new != self.palette_colours:
                # Only a new palette of the room's rests elsewhere. Not a retune that hands the same palette back
                # while Music's flow walks colours of its own: that keeps the rest Music has learnt this song.
                self._rest_seen.clear()
            self.palette_colours = new
            if new != self.colours:
                self.colours = new
                self.hsv = [colorsys.rgb_to_hsv(*(c / 255 for c in rgb)) for rgb in new]
                self.turn = 0
                self.target = None
                self.palette_since = now or self.last
                self._recolour(now or self.last, 1.5, first=not self.light_colour)
        if leaving_white and self.light_colour:
            # From a white to colours: the desk crossfades the whole look from what the lights showed
            # (Desk._configure), so the colours start where they're going, not from the ones held under the white
            # (which would show through the crossfade on the way).
            self._recolour(now or self.last, 0, first=True)

    def set_layout(self, layout, mounts: dict | None = None, bias: str | None = "", path=None,
                   centre: float | None = None) -> None:
        """Where the lights are (0-1 across and front to back), and `centre`: where left meets right across the
        room (the speakers and TV, Room.centre), kept as it was when not given."""
        self._memo_key = None
        if centre is not None:
            self.centre = max(0.0, min(1.0, float(centre)))
        if mounts is not None:
            self.mounts = dict(mounts)
        if path is not None:
            self.path = [list(g) for g in path]
        if bias != "":
            self.bias = bias
        layout = {i: p for i, p in (layout or {}).items() if i in self.positions}
        if len(layout) != len(self.positions):
            n = max(1, len(self.positions) - 1)
            layout = {lid: (pos / n, 0.5) for lid, pos in self.positions.items()}
        self.layout = layout
        self.patterns = spatial_patterns(layout, self.centre)
        steps = [set(g) & set(layout) for g in getattr(self, "path", [])]
        steps = [s for s in steps if s]
        if len(steps) >= 2:
            # The path round the room, in the order a sweep looks natural. Lights off the path (the hallway)
            # aren't part of it: they do their own thing.
            self.patterns["sweep"] = steps
            self.patterns["rising"] = [set().union(*steps[:j + 1]) for j in range(len(steps))]
        sweep = self.patterns.get("sweep")
        self.place = {lid: k for k, s in enumerate(sweep) for lid in s} if sweep else {}
        self._motion_groups()
        bands = self.patterns.get("centre-out") or []
        self.mirror = {lid: k for k, s in enumerate(bands) for lid in s} or dict(self.place)   # the drop opens out
        # from the middle (a room with no "centre-out" pattern cascades along the sweep instead)

    # --- character -----------------------------------------------------------------------------------

    def _motion_groups(self) -> None:
        """Who carries the beat and how they group (motion.Motion.set_groups), from the room plan."""
        layout = getattr(self, "layout", None)
        if layout is None or not hasattr(self, "motion"):
            return
        fixtures = {b: self.fixture_zones[fid] for b, fid in self.fixture_of.items()}
        self.motion.set_groups(self.positions, layout, self.mounts, fixtures, self.echo,
                               getattr(self, "path", None), self.centre, self.fine)

    def vibe_now(self) -> str:
        """The vibe playing: the one being shaped on the phone, the chosen one, or Auto's nearest."""
        if self.trying is not None:
            return self.trying["from"] if self.trying["id"] == "new" else self.trying["id"]
        return self.auto.nearest() if self.vibe == "auto" else self.vibe

    def style_now(self) -> str:
        """The built-in the vibe playing belongs with (for its bar patterns per part of the song)."""
        if self.trying is not None:
            return self.trying["from"]
        return self.book.style(self.vibe_now())

    def vibe_def(self) -> dict | None:
        """The vibe playing's settings (dials, bar, room, colours), or None for Auto."""
        if self.trying is not None:
            return self.trying
        return None if self.vibe == "auto" else self.book.get(self.vibe)

    def _scaled(self, d: dict, e: float) -> dict:
        """Excitement (50% leaves a vibe as it is), the evening's budget and Background, applied to dials."""
        d = dict(d)
        # Below half, down to nothing; above it, up to half as much again (not double: doubling clamps Groove, Party
        # and Hype at the top together, so at full excitement they'd all look the same).
        boost = 2 * e if e <= 0.5 else 1 + (e - 0.5)
        d["pulse"] = clamp01(d["pulse"] * boost)
        d["motion"] = clamp01(d["motion"] * boost)
        d["contrast"] = clamp01(d["contrast"] * lerp(0.7, 1.15, e))
        for k in ("pulse", "motion", "contrast"):
            d[k] *= 1 - FATIGUE_CUT * self.fatigue           # calmer after a long run of peaks
        d["darkness"] *= 1 - self.background
        return d

    def dials(self) -> dict:
        """The seven dials right now. Asked for many times a frame by every light, so the last answer is kept
        until anything it is worked out from changes (the music's Auto score, a setting, a saved vibe)."""
        a = self.auto
        key = (self.mode, self.whites, self.vibe, self.excitement, self.fatigue, self.background, self.look_music, self.lm_intensity,
               a.score, a.lean, a.base, a.freedom, self.book.revision)
        memo = self._dials_memo
        if memo is not None and memo[0] == key and memo[1] is self.trying and memo[2] is self.book:
            return dict(memo[3])
        d = self._dials()
        self._dials_memo = (key, self.trying, self.book, d)   # holds on to them, so "is" can't be fooled
        return dict(d)

    def _dials(self) -> dict:
        if self.mode == "music":
            v = self.vibe_def()
            d = self._scaled(self.auto.dials() if v is None else v["dials"], self.excitement)
            if self.whites:                 # over a look: never snappier than the vibes always were (as Theatre's)
                d.update({k: max(d[k], HOME_FLOORS[k]) for k in HOME_FLOORS})
            return d
        home = self._scaled(VIBES["chill"], self.excitement)
        home = {k: max(home[k], HOME_FLOORS[k]) if k in HOME_FLOORS else min(home[k], HOME_CAPS[k]) for k in DIALS}
        if self.mode == "theatre" and self.look_music > 0:
            # A musical scene takes its character from the music (as Auto would), within Theatre's ceiling.
            scene = self._scaled(self.auto.dials(), 0.5)
            scene = {k: max(scene[k], HOME_FLOORS[k]) if k in HOME_FLOORS else min(scene[k], lerp(THEATRE_MUSIC_CAPS[k], THEATRE_MUSIC_TOP_CAPS[k], self.lm_intensity))
                     for k in DIALS}
            return {k: lerp(home[k], scene[k], self.look_music) for k in DIALS}
        return home

    def patch_of(self, light_id: str) -> tuple[str, str]:
        """The part this light is mostly following right now (for colour slots and the bar's pan)."""
        entry = self.director.bar_plan.of(light_id) if self.director.bar_plan else None
        w = self.weights.get(light_id)
        if entry is None and not w:
            return ("mix", "both")
        part = entry.main if entry is not None else max(w, key=w.get)
        return (part, self._side(light_id))

    def _side(self, light_id: str) -> str:
        """Lights to the left follow the left speaker's beat, to the right the right's (from Groove up)."""
        if self.dials()["pulse"] < 0.45:
            return "both"
        x = self.layout.get(light_id, (self.centre, 0.5))[0]       # (left and right of the speakers, not the room)
        return "left" if x < self.centre - 0.1 else "right" if x > self.centre + 0.1 else "both"

    def _arrange(self, dt: float, f: Features, d: dict) -> None:
        """The director plans every light once a bar, on the music's count (its parts, role, level band, colour
        slot); the renderer's weights glide to the plan's shares over about a bar."""
        director = self.director
        director.hear_parts(dt, f)
        if director.due(self.music_now, self.song.section, self.positions):
            room = Room(self.positions, self.layout, self.centre, self.mounts, self.zones(),
                        frozenset({director.cues.keeper}) if director.cues.keeper else frozenset())
            director.plan_bar(self.music_now, self.song, room, d["pulse"], d["motion"], d["colour"])
        bar_len = self.song.beat_period() * 4
        for lid, entry in director.bar_plan.entries():
            target = entry.parts
            cur = self.weights.setdefault(lid, dict(target))
            for part in ORCH_PARTS:
                cur[part] = approach(cur[part], target[part], dt, bar_len)

    def zones(self) -> dict:
        """{light or fixture: its Zones}: the fixtures' bulbs and the pixel lights' runs."""
        return {**self.fixture_zones, **self.light_zones}

    def arrangement(self) -> dict:
        """The director's plan for this bar (JSON): per light its main parts for the phone, its pin, its plan."""
        return self.director.bar_plan.to_dict() if self.director.bar_plan else {}

    # --- listening -----------------------------------------------------------------------------------

    def update(self, now: float, f: Features) -> None:
        if self.last and now <= self.last:
            return                              # (once a frame: Desk.begin_frame)
        dt = min(0.2, now - self.last) if self.last else 0.02
        self.last = now
        self.f = f
        self._frame_t = now
        if self.owns_hearing:
            self.hearing.update(now, f)
        if self.mode != "living":
            self.auto.update(now, dt, f)
            if self.vibe == "auto" and self.mode == "music" and self.music_now.bar != self.auto_bar:
                self.auto_bar = self.music_now.bar                 # (once a bar: Auto moves slowly)
                near, p = self.auto.nearest(), self.auto.position()
                anchor = dict((n, a) for a, n in AUTO_ANCHORS)
                # Logged only once past the boundary by AUTO_LOG_MARGIN, so music sitting on it logs once, not a bar.
                if near != self.auto_seen and (self.auto_seen is None or
                                               abs(p - anchor[self.auto_seen]) - abs(p - anchor[near]) > 2 * AUTO_LOG_MARGIN):
                    if self.auto_seen is not None:
                        log.info("Vibe (Auto): %s (was %s), the music's energy at %.2f", near, self.auto_seen,
                                 self.auto.position())
                    self.auto_seen = near
        if self.mode == "music":
            self._budget(dt)
        d = self.dials()
        song = self.song
        song.update(now, f)
        self.director.update(now, f, song, self._budget_share(d) if self.mode == "music" else 0.0)
        mn = self.music_now = MusicNow.read(now, self.director, song, f, self.music_now, self.hearing)
        self._presence(dt, f, mn)
        d = self.dials()
        # The bar's pad and the wobble's deeper carve glide in and out over about a beat and a half, never in a frame
        glide = 0.75 * max(0.2, song.beat_period())
        self.kit_pad = approach(self.kit_pad, 1.0 if self.director.lead == "pad" else 0.0, dt, glide)
        self.kit_carve = approach(self.kit_carve, 1.0 if self.director.lead == "wobble" else 0.0, dt, glide)
        if self.mode == "music" and not self.whites:
            self.plan.step(self, now, dt, f, d)
        if song.section != self.section_seen:
            self.section_seen = song.section
            # A big peak (his accent on the dome): one a drop launches, or one that tops the song so far; a lesser
            # peak keeps the dome in the fill. Decided as the peak comes in, held to its end.
            self.big_peak = song.section == "peak" and (self.big_peak or (
                song.song_top > 0 and song.song_bars >= BIG_PEAK_BARS and f.energy >= BIG_PEAK * song.song_top))
            self._recolour(now, song.change_dur)
            cues = self.director.cues
            cues.build_sink = song.section == "build" and cues.build_end - song.build_bars <= 4   # (as just coloured)
        self._movement(now, dt, f, d)
        if song.song_no != self.look_song:                  # a new song: its own structure, its own looks
            self.look_song, self.looks, self.look_for = song.song_no, {}, None
        if song.section_id is not None and song.section_id != self.look_for:
            self._section_colours(now)
        if song.drops != self.drops_seen:
            self.drops_seen = song.drops
            # The drop is a colour event: his accent (tertiary) everywhere on the downbeat, opening out from the middle
            # with the level's cascade; on the next bar line the room cascades back to the peak's layout.
            self.heard_drop_bar = self.music_now.bar
            self.big_peak = True                           # (the peak it launches: the dome in his accent)
            self._recolour(now, 0.3, cascade=False)       # (all together on beat 1, then the room opens out)
            self.fix_push = max(self.fix_push, 0.25)        # the fixtures turn with the drop
            self.event = "Drop"
        elif song.event and song.event != self.event and song.event != "Drop":
            self.event = song.event
        self._listen(dt, f, d)
        self._arrange(dt, f, d)
        self._fixture_phase(dt, f, d)
        self._colour_turns(now)
        # The director's cues: builds, blackouts, the breath, accents, the support's ticks and the bursts (cues.py)
        event, sunk = self.director.cues.step(now, dt, f, d, song, mn, self.cue_geometry(), self.mode == "music",
                                              self._on_drop_bar())
        if event:
            self.event = event
        if sunk:
            self._recolour(now, 4 * song.beat_period())
        self._club(now, song, d)
        self.spread = approach(self.spread, self._spread_aim(), dt, 2 * song.beat_period())
        self._room_turns(now, dt, d)
        quiet = clamp01((0.72 - f.phrase) / 0.35) if not f.silent else 1.0
        target = quiet * (1.0 - song.drop_env)
        self.soft = approach(self.soft, target, dt, 0.3 if target < self.soft else 4.0)
        self._chords(now, f)
        self._drop_back(now)
        if self.mode == "music" and not self.whites:
            self._flow(now, f, d)
        else:
            self._drift(dt, f)

    def _movement(self, now: float, dt: float, f: Features, d: dict) -> None:
        """Once a frame, after the song's reading: the director picks the room's moves (moves.py) on bar lines, phrase
        starts, sections and drops, never mid-bar; the beat layer (motion.py) plays the mode it picked."""
        song, mn, m = self.song, self.music_now, self.motion
        if song.song_no != self.motion_song:                # a new song: its own build and drop, no held breath
            self.motion_song = song.song_no
            self.flow.new_song()
            self.director.cues.new_song()
            self.heard_drop_bar = None                      # the last song's drop (its 'opening' bar)
        music = self.mode == "music" and not self.whites
        vibe = self.vibe_def() or self.book.get(self.auto.nearest())
        scene = Scene(music=music, mode=self.mode, motion=d["motion"], pulse=d["pulse"], energy=clamp01(f.phrase),
                      big=self.big_peak, seed=self._section_seed(), room_set=tuple(vibe["room"]),
                      bar_set=tuple(vibe["bar"]), patterns=tuple(self.patterns),
                      by_vibe=PIXEL_BY_VIBE.get(self.style_now(), {}), by_section=PIXEL_BY_SECTION,
                      key_confidence=f.key_confidence, mood=f.mood, beat_confidence=f.beat_confidence,
                      colour=d["colour"], pixel_lights=tuple(self.pix_lights))
        new_bar, drop = self.director.step_moves(now, mn, song, scene, song.build_bars)
        if not music:
            m.strength, m.join = 0.0, 0.0
            m.rate, m.build_lift = 1.0, 0.0
            self.director.cues.build_rate = self.director.cues.narrow = 0.0
            self.narrow_key = None
            return
        cues = self.director.cues
        cues.build_tension(dt, d, song, new_bar, drop)
        m.rate = cues.build_rate or 1.0
        m.build_lift = cues.build_now
        self.narrow_key = self.roles().of("key") if cues.narrow > 0.002 else None
        mv = self.director.move
        if mv.serial != self.move_serial:
            self.move_serial = mv.serial
            m.set_mode(mv.mode, mv.why, song.beat_position(now) - song.slot(),
                       random.Random(mv.vary).random if mv.vary is not None else None)
        joined = self.director.dome_join(song.section, d["pulse"], self.big_peak)      # the dome's share of the hits
        m.step(dt, song.section, f.beat_confidence if f.beat_anchor is not None else 0.0, d["pulse"], joined,
               4 * song.beat_period())

    def _section_seed(self) -> int:
        """The same part of the same song gives the same seed each time it plays (Peter, 17 Nov: the desk analyses the
        music, so a song should get a recognisably similar treatment): its kind, its place in the song's arc, its key and
        how loud it is (in steps), and the phrase into it."""
        song, f = self.song, self.f
        key = (f"{song.section}|{song.sections_in_song}|{key_family(f.key)}|{round(4 * clamp01(f.phrase))}|"
               f"{self.music_now.section_phrase}|{song.drops}")
        return zlib.crc32(key.encode())

    def _beat(self, light_id: str, now: float, lead: float, d: dict, level: float = 0.0) -> float:
        """The beat layer's multiplier on a light's level (motion.Motion.level), led by its delay so it lands on the beat."""
        f = self.f
        if self.motion.strength <= 0.002 or f.beat_anchor is None:
            return 1.0
        k = self.song.beat_position(now + lead) - self.song.slot()
        top = self._real_top(light_id)
        return self.motion.level(light_id, k, self.song.beat_period(), d["pulse"], fade_times(d), now,
                                 top / level if level > 0 else 99.0)

    def _presence(self, dt: float, f: Features, mn: MusicNow) -> None:
        """Music over a look's music moment (and Theatre's, until it goes), from the one Hearing (the same "is it music" the house and Living read), as
        MusicNow carries it (is_music): no second "is it music" here, only the hold over a hard-to-hear part."""
        hearing = self.hearing
        if self.mode == "theatre" or self._over_look():
            # Peter, 19 Oct: music in a show or a film moves the room in its own look, never a hard shift. It eases
            # in over two phrases (smoothstep, counted in bars of the music) and eases out the same way when the
            # music stops, holding how far it had gone while it fades.
            if f.beat_confidence >= 0.3 and f.beat_period > 0:
                self.lm_beat = max(0.25, min(1.5, f.beat_period))
            bar = 4 * self.lm_beat
            over = self._over_look()
            if over and self.lm_music:
                # Music over a look holds through a part where the music is hard to hear, for up to
                # LOOK_HOLD_BARS bars, or until the music stops (the listener's silence): a beatless breakdown or a
                # DJ's blend let it go, and the white look came on across the room mid-song for the length of the
                # breakdown, then the show snapped back (Peter, a night in Nov 2026: "took me out of the
                # experience"; traced 16 Nov on a real song, whose breakdown read as no music for 11 s). Counted in
                # bars, so talk or a TV after the song (never silent) lets go too, not only silence.
                self.lm_low_bars = self.lm_low_bars + dt / bar if not mn.is_music else 0.0
                self.lm_music = not f.silent and self.lm_low_bars < LOOK_HOLD_BARS
            else:
                self.lm_music = mn.is_music
                self.lm_low_bars = 0.0
            if self.lm_music:
                # Music over a look (Peter, 7 Nov 2026) goes all the way; Theatre to its music level.
                share = 1.0 if over else self.levels["music"]
                sure = 1.0 if over else clamp01((hearing.score - 0.4) / 0.4)
                want = sure * lerp(0.45, 1.0, clamp01(f.phrase)) * share
                self.lm_strength = approach(self.lm_strength, want, dt, 2 * bar)
                # Where on the scale: how energetic the music is (Auto's reading) times how sure it is music.
                energy = clamp01((self.auto.position() - 0.3) / 0.5)
                self.lm_intensity = approach(self.lm_intensity, energy * sure, dt, 2 * bar)
            elif self.look_music <= 0.0:
                self.lm_intensity = 0.0
            step = dt / ((LOOK_MUSIC_IN_BARS if self.lm_music else LOOK_MUSIC_OUT_BARS) * bar)
            self.lm_gate = clamp01(self.lm_gate + (step if self.lm_music else -step))
            g = self.lm_gate
            self.look_music = g * g * (3 - 2 * g) * self.lm_strength
        else:
            self.look_music = self.lm_gate = self.lm_strength = self.lm_intensity = 0.0
            self.lm_music = False

    def _budget(self, dt: float) -> None:
        """The evening's energy budget: about ten minutes of how intense the room has been. After a long run
        of peaks it leans calmer (DJs and lighting designers pace a night in waves, or it wears people out)."""
        now_intensity = {"peak": 1.0, "build": 0.7, "groove": 0.5, "reset": 0.4}.get(self.song.section, 0.15)
        self.load = approach(self.load, now_intensity, dt, 600.0)
        self.fatigue = clamp01((self.load - 0.6) / 0.25)
        self.auto.lean = -FATIGUE_LEAN * self.fatigue

    def _listen(self, dt: float, f: Features, d: dict) -> None:
        mn = self.music_now                                      # the listener's hits (audio.py), one record
        self.loud = approach(self.loud, f.energy, dt, 2.0)
        p = d["pulse"]
        # The drop's bar: each kick lands at full. The listener's levels are relative to the last few seconds, so
        # after a drum-less build the drop's first kicks can read no stronger than the groove's; this is its impact.
        kick = 1.0 if self._on_drop_bar() and mn.kick > 0.0 else mn.kick
        drum_weight = 0.5 + 0.5 * clamp01(f.perc_share * 2.0) if f.perc or f.harm else 1.0
        targets = {
            # Drums swell in over 60-70 ms and ease out: a push of light, not a flash.
            "kick_bass": (max(kick, 0.6 * f.bass), 0.07, lerp(0.8, 0.35, p)),
            "snare_hats": (max(mn.snare, mn.hat) * drum_weight, 0.06, 0.3),
            "held": (f.harm if (f.perc or f.harm) else f.mids, 0.3, 1.2),
            "voice": (max(f.lead * (0.5 + 0.5 * f.harm), 0.6 * f.harm) if (f.perc or f.harm) else f.mids, 0.2, 1.0),
            "mix": (f.energy, 0.5, 2.0),
        }
        fade = fade_times(d)                                     # attack and fade dials: 0.5 leaves these as they are
        for part, (x, attack, release) in targets.items():
            self.parts[part] = approach(self.parts[part], x, dt, rise_time(attack, d) if x > self.parts[part] else release * fade)
        self.parts["drums"] = max(self.parts["kick_bass"], self.parts["snare_hats"])
        # Living and Theatre: a slow measure of fullness, against its usual level.
        heard = 0.0 if f.silent else f.phrase
        if self.mode == "living" or self._over_look():
            heard = lerp(self.mean, heard, self.hearing.score)          # only when music is playing
        self.swell = approach(self.swell, heard, dt, lerp(8.0, 1.5, self.excitement))
        self.mean = approach(self.mean, heard, dt, 60.0)

    def _predicted(self, part: str, now: float, lead: float, d: dict) -> float:
        """The drum envelope from the predicted beat grid, looking ahead by this light's delay."""
        f = self.f
        period = f.beat_period
        k = ((now + lead) - f.beat_anchor) / period
        beat = math.floor(k)
        since = (k - beat) * period
        slot = (beat - self.song.slot()) % 4
        up, fade = rise_time(0.08, d), fade_times(d)
        swell = smooth(since / up)
        if part == "kick_bass":
            if beat % (2 if period < MIN_TURN_GAP else 1):
                return 0.0
            return swell * math.exp(-max(0.0, since - up) / (lerp(0.8, 0.35, d["pulse"]) * fade * min(1.0, period / 0.45)))
        if part in ("snare_hats", "drums"):
            return swell * math.exp(-max(0.0, since - up) / (0.3 * fade)) if slot in (1, 3) else 0.0
        return 0.0

    # --- colour --------------------------------------------------------------------------------------

    def roles(self):
        """The jobs of the palette in the room (palettes.roles, from his order). The colours no job holds (its rest)
        take turns as the fill on the colour turns, so every colour comes round; his primary stays the key."""
        cols = self.colours
        turns = self._fill_turns()
        k = turns[self.turn % len(turns)]
        if k != 1:
            cols = list(cols)
            cols[1], cols[k] = cols[k], cols[1]
        return roles(cols)

    def _fill_turns(self) -> list:
        """The palette places that take turns as the fill: his own fill, then each colour no job holds (palettes.roles'
        rest, however many colours the palette has). Only his fill when every colour already has a job. While the
        colours walk to a new palette (self.target), its jobs set the turns, so a colour crossing the shadow's lightness
        part way through the walk can't make the fill jump to another colour."""
        pal = self.target if self.target is not None else self.colours
        return [1] + [k for k in roles(pal).rest if k < len(self.colours)]

    def _group(self, light_id: str) -> str:
        """walls, ring, back or bar: the light's part of the room, from the room plan. The lamps (on a table, or the
        slow lights the wisp drives) are with the walls: key at eye level."""
        mount = self.mounts.get(light_id, "ceiling")
        if mount in ("wall", "table") or light_id in self.slow_lights:
            return "walls"
        if mount == "floor":
            return "bar"
        return "back" if self.layout.get(light_id, (0.5, 0.5))[1] > 0.5 else "ring"

    def _job_light(self, r, job: str, model) -> float:
        """The light a job's colour gives at its level (roles' gain) on a light model (light_output)."""
        return light_output(r.of(job), model) * r.level(job)

    def _room_job_light(self, r, job: str) -> float:
        """A job's light across the room: the average over the lights in the show of what its colour gives on each one's
        own model (the bar and the bulbs differ, deep colours most), so a room-wide choice weighs what the room shows."""
        models = [self.light_models.get(lid) for lid in self.positions if lid not in self.echo] or [None]
        return sum(self._job_light(r, job, m) for m in models) / len(models)

    def _job_level(self, light_id: str, even: float, d: dict, now: float | None = None, keep: bool = True) -> float:
        """The level for this light's job, against the key's: as far as the plan is contrast, the colours' own light
        (roles' gain) with the key light brighter than the fill and shadow by the vibe (KEY_RATIO, C1b); as far as it is
        even, every job at the same light round the palette's average (even), the fill and shadow still under the key.
        Each light's colours' light is its own model's (light_output): the same fill can sit under the key on the bar
        and over it on the bulbs.
        A deep vibe (deep_dips: Hype) puts a fill or shadow under the key up to DEEP_FILL times further under (one set
        lighter than the key stays as it is): not in the level returned, but as this light's dip (_job_dip, the share
        of its job's resting level it sits under it), which output takes off after the moves, so a light that sits
        lower still swings as far (_dipped). Never on the hallway: it carries the room's level, not its moves."""
        r = self.roles()
        ratio = lerp(*KEY_RATIO, clamp01((d["contrast"] - 0.35) / 0.55))
        e = 1 - self.plan.amount
        split = job_split(d["contrast"])
        lit = [(self._slot(lid), self.light_models.get(lid)) for lid in self.positions if lid not in self.echo]
        memo = (r, hundredths(ratio), hundredths(e), hundredths(split),
                tuple(sorted((job, getattr(m, "light_key", ())) for job, m in lit)))

        def factor(job, model):
            # Even: the colours' own differences evened out, the fill and shadow at 1/ratio of the key's light (C1b).
            # Contrast: the colours as they are, the fill and shadow at most 1/ratio of the key's (one set lighter
            # stays lighter). The vibe owns contrast: the calm vibes keep the room even (Ambient none of the split,
            # Chill a little), Groove and up all of it (JOB_SPLIT).
            j = ROLE_NAMES.index(job)
            even_rel = 1.0
            key, mine = self._job_light(r, "key", model), self._job_light(r, job, model)
            rel = mine / max(1e-4, key)                   # as they are
            under = job in ("fill", "shadow") and rel <= 1
            if job in ("fill", "shadow"):
                even_rel = 1 / ratio
                rel = min(rel, 1 / ratio) if rel <= 1 else rel   # (a fill set lighter than the key stays lighter)
            contrast = rel * key / max(1e-4, mine) * r.gain[j] if job != "key" else r.gain[0]
            return ((even_rel ** e) * (contrast ** (1 - e))) ** split, under

        if memo != self._job_memo[0]:
            # The vibe owns the room's level: the jobs' levels are spread round it (the key above, the fill and shadow
            # under), so the room's average stays where the vibe and the evening out put it, whatever the palette. One
            # average for the whole room, so a kind of light alone in the room (the bar) keeps its job's contrast.
            mean = sum(factor(job, m)[0] for job, m in lit) / len(lit) if lit else 1.0
            self._job_memo = (memo, {"mean": max(1e-4, mean)})
        model, slot = self.light_models.get(light_id), self._slot(light_id)
        levels = self._job_memo[1]
        at = (getattr(model, "light_key", ()), slot)
        got = levels.get(at)
        if got is None:
            f, under = factor(slot, model)
            got = levels[at] = (f / levels["mean"], under)
        level, under = got
        if not keep:                     # (its job's level at rest, no glide and nothing kept: _room's)
            return even * level
        # Hype's deep dips (DEEP_FILL): after the room's average, so the dips go deeper and the key doesn't rise.
        dip = 1 - 1 / lerp(1.0, DEEP_FILL, deep_dips(d["darkness"])) if under and light_id not in self.echo else 0.0
        # A new job's level glides in with its colour (from the level last sent, over the colour's glide), so the
        # drop, the bar after, a swap or a phrase turn never steps a light's level in one frame.
        fade = self._job_fade.get(light_id)
        if fade is not None and now is not None:
            frm, start, dur, frm_dip = fade
            k = smooth((now - start) / dur) if dur > 0 else 1.0
            if k >= 1:
                del self._job_fade[light_id]
            else:
                level, dip = lerp(frm, level, k), lerp(frm_dip, dip, k)
        self._job_shown[light_id] = level
        self._job_dip[light_id] = dip
        return even * level

    def _keeping(self, light_id: str) -> float:
        """How far this light is the breakdown's keeper now (0-1): the only light, at its own level, out of Hype's deep
        dips and its deep glow."""
        cues = self.director.cues
        return cues.keep * (1 - cues.black) if light_id == cues.keeper and cues.keep > 0 and cues.black < 1 else 0.0

    def _dipped(self, light_id: str, level: float, rest: float) -> float:
        """Music: a light's level with its deep dip (_job_dip) taken off: its dip's share of its resting level (rest: its
        job's own level, as its moves swing round it: _dip_rest), so it sits as far under as DEEP_FILL says while its
        moves keep their full size; a swing's low that would go under nothing rests on the presence glow instead
        (output)."""
        dip = self._job_dip.get(light_id, 0.0)
        return max(0.0, level - dip * rest) if dip > 0 else level

    @property
    def contrast_amount(self) -> float:
        return self.plan.amount

    @property
    def lean(self) -> float:
        return self.plan.lean

    def cue_colour(self, lean: float | None = None, contrast: float | None = None, bars: int = 4) -> None:
        """For what knows the song's structure ahead (known builds and drops): colourplan.ColourPlan.cue."""
        self.plan.cue(self.music_now.bar, lean, contrast, bars)

    def _in_play(self) -> int:
        """How many palette colours the vibe puts in the room at once (Music: its colours; Living and Theatre: the colour
        dial), before the song shapes it (_shown)."""
        n = len(self.colours)
        if self.mode == "music":
            v = self.vibe_def()
            return max(1, min(n, self.auto.colours() if v is None else v["colours"]))
        return max(1, min(n, 1 + round(self.dials()["colour"] * (MAX_COLOURS - 1))))

    def _shown(self) -> int:
        """How many palette colours are in the room: by the colour dial and the part of the song, and the
        song's arc (an intro starts with one or two; more arrive as the song opens up)."""
        shown = self._in_play()
        section = self.song.section
        if section in ("build", "breakdown"):
            return 1                                       # builds converge; breakdowns simplify
        if section in ("quiet", "silence", "reset"):
            shown = min(2, shown)
        arc = 1 + self.song.sections_in_song // 2
        return max(1, min(shown, arc if section != "peak" else arc + 1))

    @property
    def light_job(self) -> dict:
        """Each light's colour slot now (key, fill, accent, shadow), as the director last turned them."""
        return {lid: self._slot(lid) for lid in self.positions}

    def _slot(self, light_id: str) -> str:
        return self.director.slots.get(light_id, "key")

    def _recolour(self, now: float, dur: float, first: bool = False, cascade: bool = False) -> None:
        """A colour turn: the director gives every light its slot for the moment; each glides to its colour."""
        beat, song, r = self.song.beat_period(), self.song, self.roles()
        moment = {"section": song.section, "drop_bar": self._on_drop_bar(),
                  "build_left": self.director.cues.build_end - song.build_bars, "big_peak": self.big_peak, "swap": self.swap,
                  "quiet_key": ("fill" if self.plan.target >= 0.5
                                and self._room_job_light(r, "fill") < self._room_job_light(r, "key") else "key"),
                  "ambient": self.mode == "music" and self.style_now() == "ambient", "shown": self._shown()}
        lights = {}
        for lid in self.positions:
            lead = (self.fixture_zones[self.fixture_of[lid]].names[0]
                    if lid in self.fixture_of else lid)            # (its first bulb in the show)
            lights[lid] = (self._group(lid), self.positions.get(lead, 0))
        slots = self.director.turn_colours(moment, lights)
        for lid in self.positions:
            to = r.of(slots[lid])
            frm = to if first or lid not in self.light_colour else self.light_colour[lid].at(now)
            delay = DROP_SPREAD * beat * self.mirror.get(lid, 0) if cascade else 0.0
            self.light_colour[lid] = Glide(frm, to, now + delay, 0 if first else dur)
            if first or lid not in self._job_shown:
                self._job_fade.pop(lid, None)
            else:
                self._job_fade[lid] = (self._job_shown[lid], now + delay, dur, self._job_dip.get(lid, 0.0))

    def _on_drop_bar(self) -> bool:
        """This bar is the one a drop came in on (the reader heard it, counted on the one clock)."""
        return self.heard_drop_bar is not None and self.music_now.bar == self.heard_drop_bar

    def _drop_back(self, now: float) -> None:
        """The bar after the drop's: the room cascades back from the accent to the peak's layout, on the bar line."""
        if self.heard_drop_bar is not None and self.music_now.bar is not None and self.music_now.bar != self.heard_drop_bar:
            self.heard_drop_bar = None
            self._recolour(now, self.song.beat_period(), cascade=True)

    def _chords(self, now: float, f: Features) -> None:
        """The chords no longer pick the colours (the jobs do); they keep the colour clock (R5) palette flow walks on: a
        clear chord change moves it on its bar line, at most every colour_bars() bars, never in a build."""
        if len(self.colours) < 2 or not any(f.chroma) or self.mode != "music":
            return
        bar = self.music_now.bar
        on_bar_line = bar is not None and bar != self.harmony_bar
        self.harmony_bar = bar
        if f.change > 0.6 and self.chord_since is None:
            self.chord_since = now
        if not on_bar_line or self.chord_since is None or self.song.section == "build":
            return
        held = bar - self.colour_bar if self.colour_bar is not None and bar > self.colour_bar else 99
        if held >= colour_bars(self.dials()["colour"]) and self.music_now.half_line:   # on a half-phrase line
            self.chord_since = None
            self.colour_bar = bar
            self.chord_moved = True

    def _fixture_phase(self, dt: float, f: Features, d: dict) -> None:
        """How the bulbs inside a fixture move, from the music, never a clock: with the beat when there is one
        (as far a beat as the director's move says), with the sound when there isn't, leaned on by a
        chord change and turned by a drop. Kept slow enough for bulbs to fade through."""
        if not self.fixture_zones:
            return
        if self.mode == "music" and not self.whites:      # (Music over a look moves them as a musical scene does)
            per_beat = self.director.move.drift             # the director's (moves.drift)
            if f.beat_confidence > 0.3:
                speed = per_beat / max(0.25, self.song.beat_period())
            else:
                speed = lerp(0.004, 0.03, d["motion"]) * (0.6 + 0.8 * self.swell)
            if f.change > 0.6:
                self.fix_push = max(self.fix_push, 0.05 + 0.1 * d["motion"])
        else:
            e = max(self.excitement, 0.5 * self.look_music)
            speed = lerp(0.002, 0.03, e) * (0.6 + 0.8 * self.swell)
        self.fix_push = approach(self.fix_push, 0.0, dt, self.song.beat_period())
        self.fix_phase = (self.fix_phase + dt * min(FIXTURE_MAX_SPEED, speed + self.fix_push)) % 1.0

    def _fixture_pixel(self, light_id: str, rgb, level: float, d: dict) -> tuple[tuple, float]:
        """A bulb as one pixel of its fixture. A gentle brighter swell travels round a ring (or end to end
        along a line), and the bulbs hold close shades of the fixture's colour at equal perceived lightness;
        with the colour dial high, the bulb furthest from the swell takes the next palette colour. Builds
        converge and breakdowns simplify, as everywhere else."""
        zs = self.fixture_zones[self.fixture_of[light_id]]
        place, n = zs.place(light_id), len(zs.zones)        # (its zone's place along the fixture's flow)
        if not zs.loop:
            at = 0.5 - 0.5 * math.cos(2 * math.pi * self.fix_phase)          # glides end to end and back
            near = 1 - abs(place - at)
        else:
            near = 0.5 + 0.5 * math.cos(2 * math.pi * (place - self.fix_phase))
        section = self.song.section
        if self.mode == "music" and not self.whites:
            depth = lerp(0.15, 0.55, d["motion"]) + 0.2 * d["darkness"] * d["motion"]
            spread = lerp(4.0, 22.0, d["colour"])                 # degrees of hue between the shades
            accent = 0.5 * clamp01((d["colour"] - 0.5) * 2)
            if section in ("build", "breakdown"):
                spread, accent = spread * 0.4, 0.0
            elif section in ("quiet", "silence"):
                depth, accent = depth * 0.5, accent * 0.5
        else:
            depth = 0.15 * max(self.excitement, self.look_music) * self.hearing.score   # only moves when music is playing
            spread = 0.0 if self.whites else lerp(6.0, 14.0, d["colour"])
            accent = 0.0
        level *= 1 - depth * (1 - near)
        if spread or accent:
            L, a, b = to_oklab(rgb)
            turn = math.radians(spread * (near - 0.5) * 2)
            a, b = a * math.cos(turn) - b * math.sin(turn), a * math.sin(turn) + b * math.cos(turn)
            rgb = from_oklab((L, a, b))
            if accent and n >= 3:
                other = self._next_colour(light_id)
                if other is not None:
                    rgb = mix(rgb, with_lightness(other, L), accent * clamp01((0.35 - near) / 0.35))
        return rgb, level

    def _next_colour(self, light_id: str):
        """The job beside this light's own (a fixture's other bulbs): the key's partner is the fill; a ceiling light
        never takes the walls' key, so the shadows keep their colour."""
        if light_id not in self.light_colour or self._shown() < 2:
            return None
        job = self._slot(light_id)
        ceiling = self.mounts.get(light_id) == "ceiling"
        nxt = {"key": "fill", "fill": "shadow" if ceiling else "key", "shadow": "fill",
               "accent": "fill" if ceiling else "key"}[job]
        return self.roles().of(nxt)

    def _drift(self, dt: float, f: Features) -> None:
        """Living and Theatre: colours drift slowly round the palette, a little quicker with fuller sound,
        and a chord change leans them on a touch when music is playing."""
        e = max(self.excitement, 0.5 * self.look_music)
        speed = lerp(0.0015, 0.02, e) * (0.6 + 0.8 * self.swell)
        if f.change > 0.6 and self.hearing.score > 0.5:
            self.drift_push += 0.02 * e
        # The lean is spent over about a beat, not in one frame (it was a small jolt on every bulb at once).
        lean = self.drift_push * min(1.0, dt / max(0.25, self.song.beat_period()))
        self.drift_push -= lean
        self.phase = (self.phase + (dt * speed + lean) * self._stretch()) % 1.0

    def _flow(self, now: float, f: Features, d: dict) -> None:
        """Music: new palettes when the music turns (a new song, a key change that holds 4 bars, into a quiet
        part, a peak or a reset), at most once a phrase except on a new song. The new colours arrive one at
        a time on chord changes, are held back through a build, and land all at once on the drop."""
        if not self.flow_on or f.silent or not self.flow.pool:
            return
        song = self.song
        why = None
        if self.flow_song is not None and f.song != self.flow_song:
            why = "new song"
            self.flow_key = None
        self.flow_song = f.song
        bar = self.music_now.bar if self.music_now.bar is not None else 0
        key = key_family(f.key)
        if key and f.key_confidence > 0.35:
            if self.flow_key is None:
                self.flow_key = key
            elif key != self.flow_key:
                if self.key_candidate != key:
                    self.key_candidate, self.key_since = key, bar
                elif bar - self.key_since >= 4:
                    self.flow_key, self.key_candidate = key, None
                    why = why or "key change"
            else:
                self.key_candidate = None
        turned = song.section != self.flow_section
        if turned:
            before, self.flow_section = self.flow_section, song.section
            if song.section in ("quiet", "breakdown") and before in ("groove", "peak", "build"):
                why = why or "quieter part"
            elif song.section in ("peak", "reset"):
                why = why or song.section
            if why in ("quieter part", "peak", "reset") and any(m["kind"] == song.section for m in song.memory):
                self.pending_why, why = why, None          # might be a return: wait until it's known (4 bars)
        drop = song.drops != self.flow_drops
        self.flow_drops = song.drops
        if why and (why == "new song" or bar - self.flow_bar >= 8 or bar < self.flow_bar):
            mood = f.mood if f.key_confidence > 0.3 else 0.0
            energy = clamp01(0.5 * self.auto.position() + 0.5 * f.phrase)
            choice = self.flow.choose(self.colours, mood, energy, settled=now - self.palette_since,
                                      seed=self._section_seed())
            if choice:
                log.info("Palette (colour flow): %s, for the %s", choice[0], why)
                self.palette_name, self.target = choice[0], [tuple(float(x) for x in c) for c in choice[1]]
                self.palette_since = now
                self.flow_bar = bar
        if self.target is None:
            self.chord_moved = False
            return
        new_bar = self.music_now.bar is not None and bar != self.morph_bar
        self.morph_bar = bar
        phrase_start = new_bar and self.music_now.phrase_pos == 0 and (bar - self.last_step >= 16 or bar < self.last_step)
        if drop or (turned and song.section in ("peak", "reset", "quiet")):
            self._flow_step(now, bar, True, 0.3 if drop else song.change_dur)
        elif song.section != "build" and ((self.chord_moved and bar != self.last_step) or phrase_start):
            self._flow_step(now, bar, False, colour_glide(d["colour"], song.beat_period()))
        self.chord_moved = False

    def _flow_step(self, now: float, bar: int, all_at_once: bool, dur: float) -> None:
        """One step of the walk to the new palette: one colour a chord, the ones in the room first. Once those
        have all arrived, the rest (unseen, however long the palette) land together."""
        cur = list(self.colours)
        if not all_at_once:
            seen = [k for k in self.roles().index if k is not None and k < len(cur) and k < len(self.target)]
            i = next((k for k in seen if cur[k] != self.target[k]), None)
            if i is None:
                all_at_once = True
            else:
                cur[i] = self.target[i]
        if all_at_once:
            cur = list(self.target)
        self.last_step = bar
        self.colours = cur
        self.hsv = [colorsys.rgb_to_hsv(*(c / 255 for c in rgb)) for rgb in cur]
        self._recolour(now, dur)
        self.event = "New colours" if all_at_once else "Colour drift"
        if cur == self.target:
            self.target = None

    # --- pacing: phrases and sections ----------------------------------------------------------------

    def _colour_turns(self, now: float) -> None:
        """The colours move on the phrase lines the director's bar plan marks (its colour_turn, or its fallback after a
        long run without one): a long palette's next colour comes in as the fill (so every colour comes round), a
        short one's key and fill trade places (never under a returning chorus that still has its look)."""
        song, plan, bar = self.song, self.director.bar_plan, self.music_now.bar
        if (self.mode != "music" or self.whites or plan is None or bar is None or plan.bar != bar
                or not plan.phrase or bar == self.phrase_bar):
            return
        self.phrase_bar = bar
        recolour = False
        if plan.colour_turn:
            if len(self._fill_turns()) > 1:            # a colour no job holds: it comes in as the fill
                self.turn += 1
                recolour = True
            elif len(self.colours) > 1 and self.swap_look != song.changed_at:
                self._swap(bar)
                recolour = True
        if not recolour and plan.colour_fallback and self.swap_look != song.changed_at:
            self._swap(bar)                                # no chorus came back: key and fill trade places anyway
            recolour = True
        if recolour:
            self._recolour(now, colour_glide(self.dials()["colour"], song.beat_period()))
        self.event = "New phrase"

    def _swap(self, bar: int | None) -> None:
        """Key and fill trade places (the walls and lamps with the island): a returning chorus, or the fallback."""
        self.swap = not self.swap
        self.director.colours_moved(bar)

    def _section_colours(self, now: float) -> None:
        """A section has been recognised (two bars in). If it's one that came before, its colours come back: the same
        palette and colour order (its moves and arrangement come back through the director). Otherwise its colours
        are remembered for it."""
        song = self.song
        self.look_for = song.section_id
        look = self.looks.get(song.section_id)
        if song.recognised and look:
            if look.get("palette") and look["palette"] != self.colours and self.flow_on:
                self.target, self.palette_name = list(look["palette"]), look["palette_name"]
                self._flow_step(now, self.music_now.bar or 0, True, max(1.5, 2 * self.song.beat_period() * 4))
            self.turn = look.get("turn", self.turn)          # its colours in the same jobs
            if song.section in ("groove", "peak"):
                self._swap(self.music_now.bar)                    # a returning chorus: key and fill trade places
                self.swap_look = song.changed_at
            self._recolour(now, max(0.8, song.change_dur))
            self.event = "Section returns"
        else:
            if self.pending_why and self.flow_on and self.flow.pool:   # new after all: now choose its colours
                mood = self.f.mood if self.f.key_confidence > 0.3 else 0.0
                choice = self.flow.choose(self.colours, mood, clamp01(0.5 * self.auto.position() + 0.5 * self.f.phrase),
                                          settled=now - self.palette_since, seed=self._section_seed())
                if choice:
                    log.info("Palette (colour flow): %s, for the %s", choice[0], self.pending_why)
                    self.palette_name, self.target = choice[0], [tuple(float(x) for x in c) for c in choice[1]]
                    self.palette_since = now
            self.looks[song.section_id] = {"turn": self.turn, "palette": list(self.target or self.colours),
                                           "palette_name": self.palette_name}
            kept = {m["id"] for m in song.memory}           # looks only for the sections still remembered
            self.looks = {k: v for k, v in self.looks.items() if k in kept}
        self.pending_why = None

    # --- space ---------------------------------------------------------------------------------------

    @property
    def pattern(self) -> str | None:
        """The room's pattern now: the director's pick (director.move.room), None when the room holds still."""
        room = self.director.move.room
        return room if room in self.patterns else None

    def _room_turns(self, now: float, dt: float, d: dict) -> None:
        """The room's pattern plays: the lights take turns on the beat grid (a chase) or on the loud hits, a build's
        rising climbs with its bars, call-and-response trades each bar. Which pattern, and how often it chases, are
        the director's (director.move); without one the room holds still."""
        m, mv, room = d["motion"], self.director.move, self.pattern
        steps = self.patterns[room] if room else ()
        # Tell ROOM_LOG when the room pattern (or its lights) changes: the lights not lit in every step take turns.
        # Rising only adds lights as a build goes on, never back and forth, so it takes no turns.
        said = () if room == "rising" else steps
        if ROOM_LOG and (room != self.room_said[0] or said is not self.room_said[1]):
            self.room_said = (room, said)
            ids = sorted(set().union(*said) - set.intersection(*said)) if said else []
            for hear in ROOM_LOG:
                hear(room if ids else None, ids)
        if room is None:
            for lid in self.turn_level:
                self.turn_level[lid] = approach(self.turn_level[lid], 1.0, dt, 0.3)
            return
        if (room, mv.room_seed) != self.room_on:            # a new pick (or a returning one): from its first step
            self.room_on, self.pattern_step = (room, mv.room_seed), 0
        n = len(steps)

        def advance() -> None:
            # a sparkle jumps (where to: from the director's seed, no dice here); the rest step round in order
            if room == "sparkle" and n > 1:
                self.sparkle_n += 1
                jump = 1 + zlib.crc32(f"{mv.room_seed}:{self.sparkle_n}".encode()) % (n - 1)
            else:
                jump = 1
            self.pattern_step = (self.pattern_step + jump) % n
            if room == "sweep":
                self.waves = (self.waves + [now])[-3:]

        strongest = self.music_now.new_hit
        bar = self.music_now.bar
        if room == "rising":
            self.pattern_step = min(n - 1, max(0, self.song.build_bars - 1))
        elif room == "call-response":
            if bar is not None and bar != self.turn_bar:
                self.turn_bar = bar
                self.pattern_step = (self.pattern_step + 1) % 2
        elif (every := mv.chase) is not None:
            beat = math.floor(self.song.beat_position(now) - self.song.slot())
            # (on the beat grid it's a chase, not flashing: the retrigger plan leaves it be, the output's flash limit is the backstop)
            if beat != self.chase_beat and beat % every == 0 and now - self.last_turn >= MIN_TURN_GAP:
                self.chase_beat, self.last_turn = beat, now
                advance()
        elif (d["pulse"] >= 0.2 and strongest > 0.75 and self.hit_armed
              and self.director.cues.flash.retrigger(now, self.last_turn, bar, self.song.beat_period())):
            self.hit_armed = False
            self.last_turn = now
            advance()
        elif strongest < 0.4:
            self.hit_armed = True
        chase_dip = CHASE_DIP if mv.chase is not None else 1.0
        rel = lerp(0.6, 0.15, d["pulse"]) * fade_times(d)
        for lid in self.positions:
            dip = lerp(0.35 * m, m, self._drum_share(lid)) * chase_dip   # beat-led lights take bigger turns
            if room == "sweep":
                place = next((k for k, s in enumerate(steps) if lid in s), None)
                lift = 0.0
                for w in self.waves:
                    t0 = w + (place or 0) * self.spread
                    if place is not None and now >= t0:
                        lift = max(lift, math.exp(-(now - t0) / (0.28 * fade_times(d))))
                target = 1.0 - dip + dip * lift if place is not None else 1.0
            else:
                involved = set().union(*steps)
                lit = steps[self.pattern_step % len(steps)]
                target = 1.0 if lid not in involved or lid in lit else 1.0 - dip
            self.turn_level[lid] = approach(self.turn_level[lid], target, dt, rise_time(0.08, d) if target > self.turn_level[lid] else rel)

    # --- moments -------------------------------------------------------------------------------------

    def _spread_aim(self) -> float:
        """How far apart the lights move (R3, ChamSys/MA spread), in seconds from the beat: a groove's sweep a fifth of
        a beat between neighbours; a build pulls everything together as it climbs (all as one by the drop); a peak
        opens wider the harder it hits. A whole sweep never takes longer than two beats."""
        song = self.song
        if song.section == "build":
            b = lerp(0.2, 0.0, self.director.cues.build_now)
        elif song.section == "peak":
            b = lerp(0.12, 0.32, clamp01((self.f.phrase - 0.5) / 0.4))
        else:
            b = 0.19
        steps = max(1, len(self.patterns.get("sweep") or []) - 1)
        return min(b, 2.0 / steps) * song.beat_period()

    @staticmethod
    def _budget_share(d: dict) -> float:
        """The vibe's budget for the director: 0 in Chill (one soft lead) to 1 in Hype (a lead and a support)."""
        return clamp01((d["pulse"] - 0.3) / 0.5)

    def pick_lead(self, kind: str | None) -> None:
        """Peter's pick of what leads (kick, snare, hat, stab, wobble or pad): wins now, holds to the next phrase
        line, then the director carries on. None hands back at once."""
        self.director.pick_lead(kind, self.last)

    def cue_geometry(self) -> Geometry:
        """The room as the cues need it: the lights, the sweep and centre-out orders, the fine lights, and the quick
        lights round the room for the support's ticks (the sconces and the island; not the bar, which plays the lead;
        not the dome, which changes on sections and the drop; not the lamps, which take two changes a second)."""
        lights = [lid for lid in self.positions if lid not in self.echo]
        place = lambda lid: self.layout.get(lid, (self.centre, 0.5))   # noqa: E731
        ring = sorted(lights, key=lambda lid: (math.atan2(place(lid)[1] - 0.5, place(lid)[0] - self.centre), lid))
        return Geometry(lights=tuple(lights),
                        sweep=tuple(lid for step in (self.patterns.get("sweep") or []) for lid in sorted(step)),
                        middle=tuple(lid for band in (self.patterns.get("centre-out") or []) for lid in sorted(band)),
                        fine=frozenset(self.fine),
                        ring=tuple(lid for lid in ring if self._group(lid) in ("walls", "back")
                                   and lid not in self.slow_lights and lid not in self.fine))

    def black_for(self, light_id: str) -> float:
        """How far up a light is through blackouts: the room's, the keeper's own through a breakdown, the breath (the
        director's cues). A breakdown accent is not in here: it is its own level, capped at ACCENT_LEVEL of the room
        (_music_output), so a gentle accent never opens a light up to the room's full look."""
        return self.director.cues.black_for(light_id, light_id in self.deep)

    def _look(self, section: str, d: dict) -> float:
        c, dk = d["contrast"], d["darkness"]
        low = 0.5 * c + 0.5 * dk
        return {"silence": lerp(0.5, 0.25, dk), "quiet": lerp(0.6, 0.18, low), "breakdown": lerp(0.55, 0.12, low),
                "reset": lerp(0.72, 0.5, c), "groove": lerp(0.78, 0.7, c), "build": lerp(0.8, 0.62, c),
                "peak": 1.0}.get(section, 0.8)

    def _headroom(self) -> float:
        """Save the biggest look for the biggest moment: a peak that isn't the loudest of the song so far
        gets a little less, so the one that is gets everything."""
        top = self.song.song_top
        if self.song.section != "peak" or top <= 0:
            return 1.0
        return lerp(0.95, 1.0, clamp01((self.f.energy - 0.85 * top) / (0.15 * top)))   # (dims at most 5%, not more: a deeper
        # cut dims every drop but the song's loudest, so drops sit dimmer than the rhythm around them)

    # --- output --------------------------------------------------------------------------------------

    def _fresh(self) -> float:
        """The hour, and whether this frame's kept values still hold (cleared when the frame, the clock's second
        or a setting changes)."""
        hour = self.hour_fn()
        key = (self._frame, round(hour * 3600), self.mode, self.scene, self.whites, self.white_look, self.bias)
        if key != self._memo_key:
            self._memo_key, self._base_memo, self._fire_memo, self._room_memo = key, {}, None, None
            self._music_colours = {}
        return hour

    def home_base(self, light_id: str) -> tuple[float, float]:
        hour = self._fresh()
        kept = self._base_memo.get(light_id)
        if kept is not None:
            return kept
        # The room's look is one look: worked out for every light at once, the first time a frame asks for any
        mounts = dict(self.mounts)
        mounts.setdefault(light_id, "ceiling")
        look = self.white_look if self.whites else None
        for lid, t in home_targets(self.mode, mounts, hour, self.day, look, self.scene, self.bias, self.levels).items():
            level = t.exact if t.exact is not None else float(t.brightness)
            self._base_memo[lid] = ((level if t.on else 0.0), float(t.kelvin))
        return self._base_memo[light_id]

    def _room(self) -> float:
        """Music's levels, anchored to the room: the master (self.level) times this. Music's light at rest (each
        light's real resting level, _rest, in its colour this frame, _music_colour) is scaled to the light Living
        gives now: its own level on each light (home_base) in the colour Living left it at the switch (_home_rgb,
        keep_room: where the drift had got to and how rich it was then; audit, 5 Dec: anchored to the palette's
        starting colours, Music sat 0.75-1.05 of Living by where the drift was). As the hour moves on while Music
        plays, the levels follow it as Living's would and the colours stay as he left them, so Music tracks the room
        Living would give with its drift held where it was. One scale for every level and top in Music, so peaks, dips
        and the sections keep their ratios to each other; only where they sit moves (manager, 4 Dec, Peter's "Fixed
        scale (a)": Music's average had climbed up to 30% over Living's on some palettes). Worked out once a frame,
        beside home_base, for every light in the room whichever lights are due."""
        self._fresh()
        if self._room_memo is not None:
            return self._room_memo
        d = self.dials()
        home = music = 0.0
        for lid in self.positions:
            if lid in self.echo:                         # (the hallway carries the room's level, not its own light)
                continue
            model = self.light_models.get(lid)
            rgb, _, _, _, even = self._music_colour(lid, self._frame, d)
            home += self.home_base(lid)[0] * light_output(self._home_rgb(lid), model)
            music += self.level * self._rest(lid, rgb, even, d, model)
        room = home / music if music > 1e-6 and home > 0 else 1.0
        # Capped where Music's peaks just reach full (manager's call (a), 4 Dec, from Peter's reason for the fixed
        # scale: peaks and contrast keep their ratios): its top (the master times this) at the real top of the light
        # the desk scales up most (_real_top). Past it the peaks would stop at 100% and only the dips would rise, so
        # by day at a high master Music sits under the room's light rather than flattening against the top.
        # Never under 1, though: the cap only stops the scale lifting Music further, it never takes Music under its own
        # level at the master (a light trimmed over 1 reaches full under the master's 100, and already did before the
        # scale: by day it would otherwise take every light down with it; audit, 4 Dec).
        cap = min((self._real_top(lid) for lid in self.positions if lid not in self.echo), default=100.0) / max(1e-6, self.level)
        self._room_memo = min(room, max(1.0, cap))
        return self._room_memo

    def _rest(self, light_id: str, rgb: tuple, even: float, d: dict, model) -> float:
        """Music's real resting light on this light: its level times its colour's light_output, as a share of the room's
        level (the master times _room), at the song's own loudness: its average over the groove's last SWING_BEATS beats,
        as output sent it (_seen_rest). In light, not level (audit, 5 Dec): the evening out lifts a dimmer colour's
        level, so a level's average times this frame's colour put Music's light 3-8% over what it gave, most on the
        palettes whose colours differ most in light (stardust). As sent, so
        every move, floor, lift and the loudness glow Music gives it counts, whatever the palette and however loud the
        song (audit, 5 Dec: a fixed estimate missed Music's real
        average by -6% to +3% by palette, the presence glow lifting a dim palette's dips most). Until Music has played
        a groove, the estimate from its own level maths: its job's level at the moves' rest (MUSIC_REST), or the
        floors where they hold it higher (a dim palette's colours evened down rest on the glow), in this frame's colour."""
        seen = self._rest_seen.get(light_id)
        if seen is not None:
            return seen[0]
        level = max(MUSIC_REST * self._job_level(light_id, even, d, keep=False), self._glow_share(d), 0.5 * self.background)
        return level * light_output(rgb, model)

    def _seen_rest(self, light_id: str, rgb: tuple, level: float, now: float) -> None:
        """Output's light on a light in the groove (its level in the colour it sends), as it sends it (every floor, the slew, wobble, hat and flame in;
        audit, 5 Dec: taken before the slew, Music sat 6% under its own measure), taken into its resting level (_rest): only where
        nothing rides on the rest (a build, the drop, the breakdown's keeper are the song's shape, which the scale
        must keep, not average away; nor a gap's blackout and its way back up, REST_LIT: the rest is the groove's lit
        light, re-audit 3, 5 Dec), and as a share of the room's level with the loudness glow left in (Peter's
        call (b), 5 Dec: each song's average sits at the room's level, loud or quiet, and the glow pulses round it
        within the song; with the glow divided out at a mid loudness a loud song sat up to 29% over the room, and the
        glow's range, 0.55-1, is wider than the 0.75-1 band Music may sit in). Averaged over SWING_BEATS beats,
        Claude's pick, 5 Dec: the window the moves' own swing averages over, so a phrase's rises and falls in
        loudness still show and only the song's level as a whole is evened to the room. The scale it is a share of is
        _room's own, so measuring it moves nothing: the share is the same at any scale."""
        since = self.director.drop_since(now)               # (the drop and its fall, as _music_output's moves have it)
        cues = self.director.cues
        # A gap's first three quarters of a beat still count: the blackout only comes once the quiet has lasted that
        # long (cues: gap_for), and until then the light really is shown at that level. Nor can it be told apart: till
        # then a gap is just a quiet beat, and leaving out every quiet beat would leave the rest only the groove's loud
        # ones, set too high. What it costs is small: a dip no deeper than the glow's (to 0.55 of its top) for 0.75 of
        # the SWING_BEATS window moves the rest by 0.75 / 16 x 0.45, about 2% at most (Claude's arithmetic, 5 Dec, not
        # a measurement), and the next beats carry it back.
        if (self.song.section != "groove" or cues.build_now > 0 or (since is not None and since < 3.0)
                or self._keeping(light_id) > 0 or cues.black < REST_LIT):
            return
        scale = self.level * self._room()
        if scale <= 1e-6:
            return
        model = self.light_models.get(light_id)
        if light_id not in self._rest_seen:              # (from the estimate, so the first groove glides off it)
            d = self.dials()
            got = self._music_colour(light_id, now, d)
            self._rest_seen[light_id] = (self._rest(light_id, got[0], got[4], d, model), now)
        was, at = self._rest_seen[light_id]
        dt = max(0.0, min(0.5, now - at))
        light = level * light_output(rgb, model) / scale
        self._rest_seen[light_id] = (approach(was, light, dt, SWING_BEATS * self.song.beat_period()), now)

    @staticmethod
    def _glow_share(d: dict, keeping: float = 0.0) -> float:
        """The presence glow's depth (output): a share of the room's level by the vibe's darkness, Hype's deep dips
        lower still (DEEP_GLOW), except on the breakdown's keeper (keeping, _keeping)."""
        return lerp(lerp(0.4, 0.2, d["darkness"]), DEEP_GLOW, deep_dips(d["darkness"]) * (1 - keeping))

    def _real_top(self, light_id: str) -> float:
        """The level at which this light reaches 100%: the desk scales the level by his trim and the master's gain
        (out_scale) and stops at 100%."""
        return 100.0 / max(1e-3, self.out_scale.get(light_id, 1.0))

    def _music_colour(self, light_id: str, now: float, d: dict) -> tuple:
        """Music: this light's colour as it's sent this frame (its glide, a build's narrowing, the tints) and its
        evening out (the gain that brings it to the palette's average light): (rgb, soft, warm, mood, even). Once a frame
        for each light (_fresh), shared by _music_output and _room."""
        self._fresh()                                    # (a new frame starts the memo again before it's read)
        got = self._music_colours.get(light_id)
        if got is None:
            f = self.f
            glide = self.light_colour.get(light_id)
            rgb = glide.at(now) if glide else (255.0, 255.0, 255.0)
            if self.narrow_key is not None:                # a build narrows the room towards its key colour
                rgb = mix(rgb, self.narrow_key, self.director.cues.narrow)
            soft = self.perception().soft(d["colour"], self.soft, f.tone)
            rgb = Perception.tint(rgb, soft)
            mood = f.mood if f.key_confidence > 0.3 else 0.0
            warm = 0.12 * mood if mood > 0 else 0.0
            if warm:
                rgb = Perception.mood(rgb, warm)
            # even: this colour (as it's sent, tints and all) at the palette's average light, never above the room's
            # level, so the vibe keeps its range (the evening out's own cap stays on the master: a scale on it would
            # feed back into the scale)
            even = self.perception().even(rgb, 1 - self.plan.amount, (soft, warm), self.level, self.plan.late,
                                          self.light_models.get(light_id))
            got = self._music_colours[light_id] = (rgb, soft, warm, mood, even)
        return got

    def _colour_music(self) -> bool:
        return self.mode == "music" and not self.whites

    def room_now(self) -> dict:
        """The room's colours as they stand, for the next show to take over (Desk.start_mode, keep_room): how far
        they have drifted round the palette and how rich they are. Living and Theatre drift, so it's theirs now; colour
        Music doesn't drift, so it hands on what it took over."""
        if self._colour_music() and self.left is not None:
            return dict(self.left)
        return {"phase": self.phase, "richness": self.richness(self.swell, self.excitement)}

    def keep_room(self, left: dict) -> None:
        """Take over the room's colours as the last show left them (room_now). Living and Theatre drift on from
        where they were (not from the palette's start); colour Music anchors its level to the light they give
        (_room, _home_rgb) and hands them on unchanged, so Living comes back to the colours it left."""
        self.left = {"phase": float(left["phase"]) % 1.0, "richness": float(left["richness"])}
        self.phase = self.left["phase"]
        self._room_memo = None

    def _home_rgb(self, light_id: str) -> tuple:
        """The colour Living gives this light, before its flicker: the bias light's white, a white look's firelight,
        or the palette where it has drifted to. Shared by _home_output and _room. In colour Music, Living's drift
        doesn't run: it's the colour Living left this light at the switch (keep_room: the drift's place and richness
        then, on the room's palette, self.palette_colours, not the colours Music's flow walks), so Music's level is
        anchored to the room as he left it. Its level and white (home_base) still follow the hour, as Living's would."""
        level, kelvin = self.home_base(light_id)
        if self.is_bias(light_id):
            return fire.fire_rgb(kelvin) if self._firelit() else from_kelvin(6500).to_rgb()
        if self.whites:
            return fire.fire_rgb(kelvin)
        if self._colour_music():
            left = self.left or {"phase": 0.0, "richness": self.richness(0.3, self.excitement)}
            n = len(self.palette_colours)
            return self._home_colour(left["phase"] + self._home_place(light_id, n), self.palette_colours,
                                     left["richness"])
        return self._home_colour(self.phase + self._home_place(light_id))

    def _fire(self) -> tuple[float, float] | None:
        """With Follows the sun (or Firelight) on: how firelit the room is and how far the fire has burned down (0-1
        each)."""
        if not self.whites or not WHITE_LOOKS.get(self.white_look, {}).get("sun"):
            return None
        hour = self._fresh()
        if self._fire_memo is None:
            _, lit, burn, _ = fire.look_state(hour, fire_look(self.white_look))
            self._fire_memo = (lit, burn)
        return self._fire_memo

    def _firelit(self) -> bool:
        f = self._fire()
        return f is not None and f[0] > 0

    def _fire_time(self, burn: float) -> float:
        """The fire's clock: it runs with the frames, slower as the fire burns down (worked out step by step, so a
        change of speed never jumps it)."""
        if self._frame != self._clock_at:
            if self._clock_at is not None:
                self._fire_clock += max(0.0, min(0.5, self._frame - self._clock_at)) * fire.flicker_speed(burn)
            self._clock_at = self._frame
        return self._fire_clock

    def _flicker(self, light_id: str, now: float, slow: bool = False) -> float:
        """The fire on this light, a share of its level; 0 where it holds steady (no fire). Each
        kind of light burns its own way (fire.py, firelight-v2-research.md): a fixture's bulbs as one flame (the
        sofa light, the kitchen pair), a light on the wall as a torch (the sconces), the bar as a pixel fire (its
        level holds: the fire is in its LEDs), the lamps slow (the mesh), anything else the room's flicker."""
        burns = self._burns(light_id, slow)
        if burns is None:
            return 0.0
        kind, depth = burns
        t = self._fire_time(self._fire()[1])
        seed = zlib.crc32(light_id.encode()) & 0xFFFF
        if kind == "fixture":
            fid = self.fixture_of[light_id]
            zs = self.fixture_zones[fid]
            fx_seed = zlib.crc32(fid.encode()) & 0xFFFF       # the fixture's own: the same flame for any of its bulbs
            return depth * fire.fixture_flame(t, fx_seed, zs.place(light_id), len(zs.zones), zs.loop, seed)
        if kind == "torch":
            return depth * fire.torch(t, seed)
        if depth <= 0:
            return 0.0
        return depth * fire.flicker(t, seed, slow or self.mounts.get(light_id, "ceiling") == "ceiling")

    def _burns(self, light_id: str, slow: bool = False) -> tuple[str, float] | None:
        """How the fire burns on this light and how deep (a share of its level): a fixture's bulbs as one flame
        ("fixture"), a light on the wall as a torch ("torch"), anything else the room's flicker ("flicker"). None
        where it holds steady: no fire, the bar (its fire is in its pixels), a following room's light off the wall.
        The one place that decides it, for the live flicker (_flicker) and the held look (steady)."""
        f = self._fire()
        mount = self.mounts.get(light_id, "ceiling")
        if f is None or f[0] <= 0 or light_id in self.fine or (light_id in self.echo and mount != "wall"):
            return None
        theatre = self.mode == "theatre"
        if not slow and light_id in self.fixture_of:
            return "fixture", fire.flame_amount(f[0], f[1], theatre)
        if not slow and mount == "wall":
            return "torch", fire.flame_amount(f[0], f[1], theatre)
        return "flicker", fire.flicker_depth(f[0], f[1], mount, theatre)

    def steady(self, light_id: str) -> tuple[tuple, float, int | None, float]:
        """A white look held still, for calibration (Desk._sun_step): this light's (rgb, level, white kelvin or None,
        flame: 1.0 or 0.0) as output and white give them with no music and the fire's flicker at zero, a following
        room (the hallway) settled on its level. The same pieces the live frame uses: home_base, _burns, white, followed."""
        level, kelvin = self.home_base(light_id)
        if level <= 0:
            return _clamp_rgb(from_kelvin(kelvin).to_rgb()), 0.0, self.white(light_id), 0.0
        rgb = fire.fire_rgb(kelvin)
        if self.is_bias(light_id) and not self._firelit():
            return _clamp_rgb(from_kelvin(6500).to_rgb()), level, self.white(light_id), 0.0
        burns = None if light_id in self.slow_lights or self.is_bias(light_id) else self._burns(light_id)
        flame = 1.0 if burns is not None and burns[1] > 0 else 0.0
        level = self.followed(light_id, level)
        if light_id not in self.echo and light_id not in self.deep:
            off_below = fire.OFF_BELOW if self._fire() is not None else 0.6
            if level < off_below:
                level = 0.0
        return _clamp_rgb(rgb), level, self.white(light_id), flame

    def flame(self, light_id: str) -> float:
        """Whether this light burns as a flame this frame (Output.flame, 1.0 or 0.0): then a bulb shows it on its
        colour LEDs only (RGB, its white LEDs at 0), never mixed with warm white."""
        return 1.0 if light_id in self._flame_on else 0.0

    def followed(self, light_id: str, level: float) -> float:
        """Where a light settles for this level of the look's, before the master: a light in a following room (the
        hallway) at its share of it, a path light late at night in Living, never below the floor (output_stage.Hall,
        as output does once its drift has caught up); any other light, the level as it is. For the room's real
        level (Desk._room)."""
        return Hall.follow(light_id, level, self.echo, self.night_path, self._path_night())

    def _path_night(self) -> float | None:
        """The day curve's night value while a path light is lit (Living, or Music over Living's look), else None."""
        return day_curve(self.hour_fn(), self.day)[2] if self.mode == "living" or self._over_look() else None

    def _over_look(self) -> bool:
        """Music over a white look (Peter, 7 Nov 2026: "act exactly like it was, and then just add the excitement and
        stuff from the music settings"): Living's look as it is (its colours, levels and fire), and the music moves
        it the way Theatre's music moment does, all the way, by Music's own vibe and excitement. No blackouts, no
        palette flow, no colours from elsewhere."""
        return self.mode == "music" and self.whites

    def is_bias(self, light_id: str) -> bool:
        return self.mode == "theatre" and light_id == self.bias

    def warmest(self, light_id: str) -> float:
        """The warmest white this light's white LEDs make (its registry entry's white range)."""
        return self.white_range.get(light_id, WHITE_RANGE)[0]

    def white(self, light_id: str) -> int | None:
        """A kelvin when this light should show true white: the bias light, or the whites palette."""
        if self.is_bias(light_id) and not self._firelit():
            return 6500                                       # (firelit, the bias light is the hearth)
        if self.whites:
            kelvin = self.home_base(light_id)[1]
            f = self._fire()
            if f is not None and (f[0] > 0 or kelvin < self.warmest(light_id)):
                return None                   # firelight (or handing over to it: white_under): from the colour LEDs
            return round(kelvin)
        return None

    def white_under(self, light_id: str) -> tuple[float, float] | None:
        """While the room hands over to firelight (0 < lit < 1, evening and morning): (kelvin, share), the share of a
        bulb's light still its white at that kelvin, the rest its fire colour on the colour LEDs: (1 - lit)^3, the one
        dusk curve (12.5% half way through dusk), so the white fades out as the fire comes in rather than switching (25
        Nov 2026: "suddenly from daylight-like to quite dim"). How a bulb shows that share is its renderer's
        (translate.BulbTranslator.handover, by the dusk balance DUSK_WARM_WHITE). At lit 0 and 1 the light is all
        white or all fire, as before. Every light hands over: under a sun look each follows the sun's white, 3000 K or
        more until the fire comes (fire.living, scenes.theatre_targets), and the sun's white goes on cooling under 3000
        K while the fire comes in, so no light's own white decides it. Before the fire comes (lit 0) with the sun's
        white under 3000 K, white() leaves the light to the colour LEDs, so it's all white here (share 1), the same
        light as just after: no drop at the moment the fire starts. None at any other time (true white from white(),
        or all fire)."""
        f = self._fire()
        if f is None or f[0] >= 1 or self.white(light_id) is not None:
            return None
        return self.home_base(light_id)[1], (1 - f[0]) ** 3

    def _stretch(self, n: int | None = None) -> float:
        """How much of the palette a stretch of room (or of drift) covers: all of it up to LONG_PALETTE colours, less
        for longer ones, so they move colour by colour as slowly as a palette of that length (n colours: the
        palette's own length unless given)."""
        return min(1.0, LONG_PALETTE / max(1, len(self.colours) if n is None else n))

    def _home_place(self, light_id: str, n: int | None = None) -> float:
        x = self.layout.get(light_id, (0.5, 0.5))[0]
        return (0.5 if self.mounts.get(light_id) == "ceiling" else 0.0) + 0.3 * x * self._stretch(n)

    @staticmethod
    def richness(swell: float, excitement: float) -> float:
        """Living's colours: how rich they are (0.8 greyed to 1.0 the palette's own), fuller with the sound's swell
        and a livelier excitement."""
        return lerp(0.8, 1.0, clamp01(swell * (0.5 + excitement)))

    def _home_colour(self, x: float, colours: list | None = None, richness: float | None = None) -> tuple:
        rgb = gradient(self.colours if colours is None else colours, x)
        if richness is None:
            richness = self.richness(self.swell, self.excitement)
        L = to_oklab(rgb)[0]
        return mix(from_oklab((L, 0.0, 0.0)), rgb, richness)

    def _home_colours(self, x: np.ndarray) -> np.ndarray:
        """_home_colour() at many points at once."""
        rgb = gradient_many(self.colours, x)
        richness = self.richness(self.swell, self.excitement)
        lab = to_oklab_many(rgb)
        grey = from_oklab_many(np.stack((lab[:, 0], np.zeros(len(x)), np.zeros(len(x))), axis=-1))
        return mix_many(to_oklab_many(grey), lab, grey, rgb, np.full(len(x), richness))

    def _part_env(self, part: str, light_id: str, now: float, lead: float, d: dict) -> float:
        f = self.f
        env = self.parts[part]
        lock = clamp01((d["pulse"] - 0.3) / 0.5) * clamp01((f.beat_confidence - 0.3) / 0.4) \
            if f.beat_anchor is not None and part in ("kick_bass", "snare_hats") else 0.0
        if lock > 0:
            env = lerp(env, self._predicted(part, now, lead, d), lock)
        side = self._side(light_id)
        if side != "both" and part in ("kick_bass", "snare_hats"):
            pn = getattr(f, f"pan_{PART_PAN[part]}", 0.0)
            env *= clamp01(1 - max(0.0, pn)) if side == "left" else clamp01(1 + min(0.0, pn))
        return env

    def _drum_share(self, light_id: str) -> float:
        w = self.weights.get(light_id, {})
        return w.get("kick_bass", 0.0) + w.get("snare_hats", 0.0)

    def _rhythm(self, light_id: str, now: float, lead: float, d: dict, top: float = 0.75) -> float:
        """How this light moves with its blend of the music's parts (0-1, applied to its level). top: the deepest a
        beat-led light dips at full pulse (0.75 in Music; a look under the music keeps 0.6)."""
        w = self.weights.get(light_id) or {"mix": 1.0}
        env = sum(share * self._part_env(part, light_id, now, lead, d) for part, share in w.items() if share > 0.01)
        drums = self._drum_share(light_id)
        depth = lerp(lerp(0.15, 0.5 if top > 0.6 else 0.45, d["pulse"]), lerp(0.1, top, d["pulse"]), drums)
        return (1 - depth) + depth * env

    def _swing(self, light_id: str, moves: float, now: float) -> float:
        """Music: a light's moves (the beat, the turns, a fixture's swell; each 0-1, multiplied) as a share of the
        level they move round, 0-1. Each move only takes light away, so the vibes that move most (Party, Hype) used
        to sit darkest: Hype ran at about half Chill's level, tops and all (Peter, 10 Nov 2026: "the palette
        shouldn't have an impact on the feeling of the lights. Any palette should work with any vibe"). Divided by
        their own average over a few bars (as Music over a look does), they rise and fall round the level instead:
        a lively vibe has the deeper dips and the hits that reach the top, and every vibe keeps the room's level.
        The average sits a little under the look's level (SWING_LEVEL), so Music never climbs above the room it took
        over and the hits have room to rise; the top is a soft knee, so a hit still rises into it, never flat at full."""
        avg, at = self._moves_avg.get(light_id, (moves, now))
        avg = approach(avg, moves, max(0.0, min(0.5, now - at)), SWING_BEATS * self.song.beat_period())
        self._moves_avg[light_id] = (avg, now)
        if self._swing_at[0] != now:                      # (once a frame: gliding with the section's change)
            self._swing_at = (now, self.song.blend(now, lambda s: SWING_PEAK if s == "peak" else SWING_LEVEL))
        return soft_top(self._swing_at[1] * moves / max(SWING_FLOOR, avg), SWING_KNEE, 1.0)

    def output(self, light_id: str, now: float, lead: float = 0.0) -> tuple[tuple, float]:
        self._frame = now
        d, song = self.dials(), self.song
        moves = None
        if self.mode == "music" and not self.whites:
            rgb, level, lifted = self._music_output(light_id, now, lead, d)
            moves = self._moves.pop(light_id, None)          # (None for the hallway: it doesn't make the moves)
        else:
            rgb, level = self._home_output(light_id, now, lead, d)
            lifted = 1.0
            if (level <= 0 or self.is_bias(light_id)) and light_id not in self.echo:
                return _clamp_rgb(rgb), level
        if moves is not None:
            if light_id in self.fixture_of:
                rgb, swell = self._fixture_pixel(light_id, rgb, 1.0, d)
                moves *= swell
            calm = self.motion.calm(light_id)          # under a movement mode, the beat leads: its own wobble holds still
            if calm > 0:
                moves += (1 - moves) * calm
            level *= self._swing(light_id, moves, now)
            # The beat you can see: after the swing (its knee would round the hit off), on the lights carrying it.
            level *= self._beat(light_id, now, lead, d, level)
            # Hype's deep dips: taken off after the moves, so a light sitting deeper still swings as far (Peter, 11
            # Nov: Hype the liveliest); it rests where the swing's average sits (SWING_LEVEL, SWING_PEAK). Only its
            # job's own level dips (_dip_rest): the breakdown's keeper and a spark are what they are.
            level = self._dipped(light_id, level, self._dip_rest.pop(light_id, 0.0) * self._swing_at[1])
            # A deep palette's hit: the paler flash would wash its deep colour out (it stays deep), so the hit is in
            # the level instead, as much light as the paler flash would give on this light's model, up to the room's level.
            if self.perception().deep > 0:
                top = self.level * self._room() * self.black_for(light_id) * self._headroom()
                level = self.perception().hit(level, top, self.director.cues.accent_now * PALE_FLASH, rgb,
                                              self.light_models.get(light_id))
        elif light_id in self.fixture_of and level > 0:
            rgb, level = self._fixture_pixel(light_id, rgb, level, d)
        if not self.whites:                                   # Purkinje: reds fade first in dim light
            level = self.perception().purkinje(rgb, level, lifted)
        # The floors below are shares of the room's level (the master times _room). Where they hold a light up (on a
        # dim palette the glow props it over its own evened-out level), _room counts them in Music's light at rest,
        # so the scale takes the whole room down to Living's light, rather than each floor being taken down on its
        # own (that left Music up to a third dimmer than before by day, where the scale can't lift it: audit, 4 Dec).
        floor = self.level * self._room() * 0.5 * self.background if self.mode == "music" and not self.whites else 0.0
        level = max(level, floor)
        music = self.mode == "music" and not self.whites and light_id not in self.echo and not self.f.silent
        drop = 0.0
        if music:
            # The presence floor (R2): however the looks stack up (a mirror's dip, a shadow, the beat), a light in the
            # music keeps a deep glow; only a blackout or the breath takes it lower, and a dark room nobody is
            # playing wakes back up to it after about a phrase.
            hold = PRESENCE[0] if song.section not in ("breakdown", "quiet") else PRESENCE[1]
            glow = self.level * self._room() * self._headroom() * self._glow_share(d, self._keeping(light_id)) * hold
            # A build lifts the glow with it, as far as the vibe's contrast takes the build's climb, so a light
            # resting on the glow still climbs (and glides back down after a build that fades out).
            glow *= 1 + (BUILD_FLOOR * self._build_top() / BUILD_TOP * self.director.cues.build_now
                         * lerp(0.3, 1.0, d["contrast"]))
            level = max(level, glow * max(self.black_for(light_id), self.director.cues.wake))
            # The drop arrives everywhere at once, from Chill's swell to Hype's slam.
            drop = self.director.cues.drop_lift(now, self.song.beat_period())
            if drop > 0:
                level = max(level, self.level * self._room() * self._headroom()
                            * lerp(DROP_LIFT[0], DROP_LIFT[1], d["pulse"]) * drop)
        # Rooms that follow another (the hallway): the same show, softer; late at night in Living, a path light.
        if light_id in self.echo:
            level *= self.echo[light_id]
            # Slower and more ambient than the room: it drifts towards the room's level over a few seconds
            # instead of following each swell, so it feels part of the music without copying it. Seconds of the
            # lights' clock: a Follows-the-sun test run's fast clock (clock.pace) shortens it to match, down to
            # ECHO_DRIFT_MIN, so the hallway keeps up with the sped-up evening instead of trailing it, still
            # smoothing the fire's flicker (pace 1 normally: unchanged).
            was, was_rgb, at = self.echo_drift.get(light_id, (level, rgb, now))
            dt = max(0.0, min(0.5, now - at))
            drift = max(ECHO_DRIFT_MIN, ECHO_DRIFT / clock.pace())
            level = approach(was, level, dt, drift)
            rgb = mix(was_rgb, rgb, 1 - math.exp(-dt / (1.5 * drift)))   # colours drift in a little later
            self.echo_drift[light_id] = (level, rgb, now)
            level = Hall.settle(level, self._path_night() if light_id in self.night_path else None)   # (never dark)
        # Slew limit: no light may brighten faster than 60-160 points a second (by pulse) or dim faster
        # than 1.5 times that, so hits are swells and hand-overs crossfades. The drop is the one exception.
        prev, at = self.slew.get(light_id, (level, now))
        step = lerp(60.0, 160.0, d["pulse"]) * max(0.0, min(0.2, now - at))
        since = self.director.drop_since(now)
        if since is None or since > 0.3 or self.mode != "music" or d["pulse"] < 0.4:   # drops punch from Groove up
            if light_id in self.deep:
                # The bar and the bulbs: limit the speed in perceived brightness, not raw level. Raw, a fade held near the top
                # and then rushed through the dark end, so it looked like it dimmed and then dropped out. Same
                # length of fade, spread evenly to the eye.
                lp, lt, s = (max(0.0, prev) / 100) ** PERCEIVED, (max(0.0, level) / 100) ** PERCEIVED, step / 100
                level = 100 * max(lp - 1.5 * s, min(lp + s, lt)) ** (1 / PERCEIVED)
            else:
                level = max(prev - 1.5 * step, min(prev + step, level))
        self.slew[light_id] = (level, now)
        hat = 0.0
        if music:
            # The wobble: the room rides the sub-bass swell, dipping as it falls back, never black. A quick wobble
            # (over WOB_QUICK_HZ) swings only a few points, under the flash guard's step; a slow one may go deep.
            f = self.f
            if f.wobble_on > 0.05 and d["pulse"] >= 0.25 and song.section in ("groove", "peak", "build"):
                depth = level * lerp(WOB_DEPTH[0], WOB_DEPTH[1], d["pulse"])
                # (the faster of the smoothed rate and the quick-rising one: a wobble that jumps to eighths is quick now)
                if max(f.wobble_rate, f.wobble_rate_peak) / max(0.2, song.beat_period()) > WOB_QUICK_HZ:
                    depth = min(depth, WOB_QUICK_DIP)
                level -= depth * f.wobble_on * (1 - f.wobble)
            hat = self.director.cues.hat(light_id, now) if self.director.cues.hat_spark else 0.0
            if hat > 0:
                lift = self.level * self._room() * self._headroom() * lerp(HAT_LIFT[0], HAT_LIFT[1], d["pulse"])
                m = self.motion
                if m.strength > 0.002 and f.beat_anchor is not None and light_id in m.carriers:
                    lift = min(lift, HAT_BEAT_LIFT)        # the beat's light: a tick under the guard's step
                level = min(self._real_top(light_id), level + lift * hat)
        # The flame goes on after the slew: the room's level (a music swell, Theatre's music moment) still glides at
        # the usual speed, while a torch's flicker keeps its quick licks. The flash guard comes after this (Show).
        flame = self._flame.pop(light_id, None)
        if flame is None:
            self._flame_on.discard(light_id)
        else:
            self._flame_on.add(light_id)
            level *= flame
        # A music blackout cuts every light but the bar (fine: the keeper's line) and the echo. Apart from that, a
        # light that can't fade smoothly below 1% goes off near the bottom rather than sit at 1%, and in firelight
        # at OFF_BELOW, where it doesn't show as a step; the deep set (WLED: the bar steps down evenly, all its
        # LEDs together, and the bulbs dither their bottom steps) skips only that and keeps fading all the way
        # down.
        off_below = fire.OFF_BELOW if self._fire() is not None else 0.6
        cues = self.director.cues
        lit = max(cues.blackout_for(light_id), cues.wake, drop, hat)
        if cues.sparks:
            lit = max(lit, cues.spark(light_id, now))      # (a breakdown accent keeps its bulb on while it plays)
        cut = self.mode == "music" and not self.whites and lit < 0.03 and self.background == 0
        if light_id not in self.echo and ((light_id not in self.fine and cut)
                                          or (light_id not in self.deep and level < off_below)):
            level = 0.0
        rgb = _clamp_rgb(rgb)
        if music:                                             # (as sent: the slew, wobble and hat in)
            self._seen_rest(light_id, rgb, level, now)
        return rgb, level

    def _build_top(self) -> float:
        """How far a build climbs: BUILD_TOP, or BUILD_UNDER with the build_under trial on."""
        return BUILD_UNDER if "build_under" in self.director.trials else BUILD_TOP

    def perception(self) -> Perception:
        """How the eye sees the room's palette (deep palettes, the tints, lightness floors, Purkinje, evening out:
        perception.Perception), made once a palette."""
        key = tuple(map(tuple, self.colours))
        if self._perception[1] is None or self._perception[0] != key:
            self._perception = (key, Perception(key))
        return self._perception[1]

    def _made_up(self, light_id: str, wanted: float, light: float) -> float:
        """Music: how far every light's level rises so the room's light stays where the vibe and the evening out put
        it when some lights can't give theirs (Peter, 2 Dec: "a": a colour that can't reach the room's light at full,
        Lavender haze's violet fill, has the others make up the shortfall). wanted is this light's level before it (the
        look's, on its job), light its colour's light per level. Lights already at full stay there (the desk stops each
        at its real top: his trim and the master's gain, out_scale), so the rise lands on the others. Worked out once
        a frame from every light's last values (each light's own level never feeds back into it), at most the
        evening out's own top (EVEN_GAIN): a room whose every light is at full has nothing to give. 1 when nothing
        is short. (Each light keeps its own send times, so one frame holds only some of the room: the rest come from
        their last send, while it's under MAKE_UP_KEEP old.)"""
        frame, made = self._make_up_at
        seen = self._make_up_seen
        if frame != self._frame:
            now = self._frame
            for lid in [lid for lid, v in seen.items() if not 0 <= now - v[0] <= MAKE_UP_KEEP]:
                del seen[lid]
            made = _make_up(v[1:] for v in seen.values()) if seen else 1.0
            self._make_up_at = (now, made)
        seen[light_id] = (self._frame, wanted, self._real_top(light_id), light)
        return made

    def _music_output(self, light_id: str, now: float, lead: float, d: dict) -> tuple[tuple, float, float]:
        song = self.song
        w = self.weights.get(light_id) or {"mix": 1.0}
        base = song.blend(now, lambda s: self._look(s, d))
        top = self._build_top()
        if self.director.cues.build_now > 0 and base < top:
            # The build's climb towards its top, as far as the vibe's contrast takes it (a calm vibe's build is a
            # gentle rise, Hype's goes nearly all the way); still gliding down for a bar after the build is over.
            base += (top - base) * self.director.cues.build_now * lerp(0.3, 1.0, d["contrast"])
        entry = self.director.bar_plan.of(light_id) if self.director.bar_plan else None
        # the plan's levels for this light (the section's restraint by its parts), on its gliding shares
        weight = lerp(0.8, song.blend(now, lambda s: entry.level(s, w)) if entry else 0.8, d["contrast"])
        # The moves: the beat, an accent, the drop, the turns between lights (and, in output, a fixture's swell).
        # The level they move round is the section's look under the vibe (weight: the contrast between parts of
        # the song); output swings the moves round their own average (_swing), so a lively vibe moves more, not darker.
        moves = self._rhythm(light_id, now, lead, d)
        moves += (1 - moves) * 0.3 * self.director.cues.accent_now
        since = self.director.drop_since(now)               # (the show's commit to the drop, on beat one)
        if since is not None and since < 3.0 and d["pulse"] >= 0.2:   # the drop: everything, then it falls away
            moves = max(moves, math.exp(-since / DROP_FALL) * self.director.drop_gain(now))
        turn = self.turn_level.get(light_id, 1.0) if song.section not in ("silence", "breakdown", "reset") else 1.0
        turn = max(turn, song.drop_env)
        glow = 0.55 + 0.45 * self.loud
        # the colour as it's sent (tints and all) and its evening out to the palette's average light (_music_colour)
        rgb, _, _, mood, even = self._music_colour(light_id, now, d)
        room = self.level * self._room()      # the room's level: the master, anchored to Living's light (_room)
        top = room * self._headroom()
        model = self.light_models.get(light_id)
        # A colour the evening out lifts (a dark fill, his order) may rise above the room's level, as far as the lift:
        # its light up to the palette's average, the key's, within what the bulb has left (the desk caps at full);
        # so may the key the jobs' split puts above the room. Without it a dark fill sat at the room's top, dimmer
        # than the key (a calm vibe's room went dark on Lavender haze), and a lively vibe's split was lost at the top.
        lift = even
        even = self._job_level(light_id, even, d, now)
        if light_id not in self.echo:
            own_light = light_output(rgb, model)
            wanted = min(top * max(1.0, lift, even), room * base * weight * glow * self._headroom() * even)
            # (as far as the vibe is an even wash: where it splits the jobs, a key at its top is contrast the others
            # can't give back by rising, only take away: on a lively vibe, fills rising to make up a clipped key flatten
            # its moves below a calmer vibe's; so Ambient all of it, Chill some, Groove and up none)
            even *= lerp(1.0, self._made_up(light_id, wanted * self.black_for(light_id), own_light),
                         1 - job_split(d["contrast"]))
        top_even = top * max(1.0, lift, even)
        if light_id in self.echo:       # the hallway: the room's mood and level, not its moves
            level = min(top, room * base * glow * self._headroom() * even)
            own = level                     # (its job never dips: _job_level decides that, and only there)
        else:
            top = top_even
            level = min(top, room * base * weight * glow * self._headroom() * even) * self.black_for(light_id)
            own = level                     # its job's own level: all Hype's deep dip is a share of (_dipped)
            cues = self.director.cues
            k = self._keeping(light_id)
            if k > 0:
                # The keeper through a breakdown: a slow wash at KEEP_LEVEL of the room (not held down by its part's
                # restraint: it's the only light), breathing over two bars on the beat's clock
                b = (song.beat_position(now) - self.song.slot()) / 8
                held = min(top, room * KEEP_LEVEL * self._headroom() * even) * (1 - 0.15 * (1 - math.cos(2 * math.pi * b)))
                level = (1 - k) * level + k * held * (1 - cues.breath_for(light_id in self.deep))
                own *= 1 - k                # (the keeper's wash is the only light: it never dips)
            if cues.sparks:
                spark = cues.spark(light_id, now)
                if spark > 0:
                    lit = max(level, min(top, room * ACCENT_LEVEL * self._headroom() * even) * spark)
                    # (a spark over its job's level shows as itself: the dip shrinks by the job's share as it
                    # rises over, so nothing steps where it crosses)
                    own *= level / lit if lit > 0 else 1.0
                    level = lit
            self._moves[light_id] = moves * turn
        dim = 1 + 0.1 * mood if mood < 0 else 1.0
        level *= dim
        self._dip_rest[light_id] = own * dim    # (its job's own level, as it's sent: _dipped)
        # The accent (a peak's hit, a drop) also lifts the colour towards a paler version of itself, easing back
        # with it: a flash of the palette's colour, never a white strobe. Deep palettes stay deep (late nights): their
        # hit is a lift in level instead (output); the hallway only drifts. Show applies it once the flash guard has room for it.
        if light_id not in self.echo:
            self.pale[light_id] = self.perception().pale(self.director.cues.accent_now * PALE_FLASH)
        return rgb, level, even                       # (even: the evening out's lift, so Purkinje never doubles it)

    def _home_output(self, light_id: str, now: float, lead: float, d: dict) -> tuple[tuple, float]:
        level, kelvin = self.home_base(light_id)
        if level <= 0:
            return from_kelvin(kelvin).to_rgb(), 0.0
        if self.is_bias(light_id):
            if not self._firelit():
                return self._home_rgb(light_id), level              # the bias light never moves with the music
            return fire.fire_rgb(kelvin), level * (1 + self._flicker(light_id, now))   # ... but burns as the hearth
        depth = 0.35 * self.excitement
        lift = clamp01((self.swell - self.mean) * 2 + 0.5) * 2 - 1
        if lift < 0:
            lift *= 1 - self.background
        gentle = 1 + depth * lift
        tm = self.look_music
        if tm > 0 and self._over_look():
            # Music over a look: Living's own swell with the music, and on top the same moves as a musical scene (the
            # beat, the turns between lights), divided by their own average over a few bars, so they rise and fall
            # round that level instead of dimming it.
            moves = self._rhythm(light_id, now, lead, d, top=0.6) * self.turn_level.get(light_id, 1.0)
            avg, at = self._look_avg.get(light_id, (moves, now))
            avg = approach(avg, moves, max(0.0, min(0.5, now - at)), 16 * self.song.beat_period())
            self._look_avg[light_id] = (avg, now)
            gentle *= lerp(1.0, soft_top(moves / max(0.2, avg), LOOK_KNEE, LOOK_TOP), tm)
        elif tm > 0:                                         # a musical scene: move with the music, gently
            gentle = lerp(gentle, self._rhythm(light_id, now, lead, d, top=0.6) * self.turn_level.get(light_id, 1.0) * 1.1, tm)
        level *= gentle
        if self.whites:
            if light_id not in self.slow_lights:         # the lamps flicker in their palette (lamp_fire)
                fl = self._flicker(light_id, now)
                if fl:
                    self._flame[light_id] = 1 + fl       # (applied after the slew, in output)
                warmest = self.warmest(light_id)
                if kelvin < warmest - 50:             # only in colour: a white LED stays on its white
                    kelvin += fire.flame_kelvin(fl) * clamp01((warmest - 50 - kelvin) / 150)
            return fire.fire_rgb(kelvin), level
        return self._home_rgb(light_id), level

    # --- the bar -------------------------------------------------------------------------------------

    def pixel_shape(self, light_id: str, n: int, now: float, base_rgb) -> tuple[np.ndarray, np.ndarray]:
        """Each LED's colour (an array of n rows of red, green, blue) and how lit it is (n values 0-1, relative
        to the light), left to right. A light with zones plays along its flow (up the vine's climber, along the
        runner, out of both shoots at once). Its dark pixels aren't blanked here (nor by Zones.lay): only
        Boss._strip blanks them, on every frame that goes out."""
        zs = self.light_zones.get(light_id)
        if zs is None:
            return self._pixel_run(light_id, n, now, base_rgb)
        return zs.lay(*self._pixel_run(light_id, zs.length, now, base_rgb))

    def _pixel_run(self, light_id: str, n: int, now: float, base_rgb) -> tuple[np.ndarray, np.ndarray]:
        """A run of n pixels, first to last: colours and how lit, the whole run worked out together (numpy)."""
        self._frame = now
        if self.mode != "music" or self.whites:
            return self._home_pixels(light_id, n, now, base_rgb)
        d, f = self.dials(), self.f
        part, _ = self.patch_of(light_id)
        if light_id not in self.pix:
            self.pix[light_id] = PixelPatterns(n, seed=light_seed(light_id))
        pp = self.pix[light_id]
        bursts = self.director.cues.bursts
        hit = bool(bursts) and bursts[-1] > self.pix_hit_seen.get(light_id, 0.0)
        if hit:
            self.pix_hit_seen[light_id] = bursts[-1]
        tempo = clamp01((f.bpm - 70) / 90) if f.bpm and f.beat_confidence > 0.3 else 0.4
        # The bar answers no faster than a breath: slowly in Ambient, within a third of a second in Hype.
        blend = sum(share * self.parts[p] for p, share in (self.weights.get(light_id) or {"mix": 1.0}).items())
        fast = max(blend, 0.6 * self.loud)
        follow = self.pix_follow.setdefault(light_id, [0.0, 0.0, []])   # (each strip follows at its own frame rate)
        level, level_t, smooth = follow
        dt = min(0.1, now - level_t) if level_t else 0.02
        tau = lerp(1.5, 0.35, clamp01(d["pulse"] / 0.7))
        up, down = rise_time(tau, d), tau * fade_times(d)        # attack and fade dials (0.5: tau both ways)
        level = approach(level, fast, dt, up if fast > level else down)
        spec = list(f.spectrum)
        if len(smooth) != len(spec):
            smooth = spec
        k_up, k_down = 1 - math.exp(-dt / up), 1 - math.exp(-dt / down)
        smooth = [s + (k_up if x > s else k_down) * (x - s) for s, x in zip(smooth, spec)]
        follow[:] = level, now, smooth
        ctx = {"level": level, "hit": hit, "spectrum": smooth,
               "attack": rise_time(lerp(0.5, 0.25, clamp01(d["pulse"] / 0.85)), d), "fade": fade_times(d), "highs": f.highs,
               "speed": clamp01(0.5 * tempo + 0.5 * d["motion"]),
               "drift": (now * lerp(0.004, 0.03, d["colour"])) % 1.0, "build_bars": self.song.build_bars}
        self.pix_lights[light_id] = n                   # the director picks a pattern for every light with pixels
        name = self.director.move.pattern(light_id)       # this light's own pattern, the director's pick (moves.py)
        prev = self.pix_name.get(light_id)
        if name is None:
            name = prev or "phaser"                       # (its first frame, before the director has heard of it)
        elif prev != name:
            self.pix_name[light_id] = name
            if prev:
                self.pix_fade[light_id] = (prev, now)        # the old pattern crossfades out
        shape = pp.render(name, now, ctx)
        fade = self.pix_fade.get(light_id)
        old_shape = pp.render(fade[0], now, ctx) if fade and now - fade[1] < 1.5 else None
        cols = self._bar_colours(base_rgb)
        seen = self.perception()                              # deep palettes stay deep: less white, lower floor
        soft = seen.soft(d["colour"], self.soft, f.tone)
        cols = [cols[0]] + [Perception.tint(c, soft) for c in cols[1:]]
        L_eq = seen.lightness(cols[0])
        cols_rgb = np.asarray(cols, dtype=float)
        cols_lab = to_oklab_many(cols_rgb)

        def colour_at(pos, pattern):
            x = np.mod(pos, 1.0) * len(cols)
            whole = np.floor(x)
            a = whole.astype(int) % len(cols)
            b = (a + 1) % len(cols)
            rgb = mix_many(cols_lab[a], cols_lab[b], cols_rgb[a], cols_rgb[b], x - whole)
            return with_lightness_many(rgb, L_eq) if pattern in ISOLUMINANT else rgb

        pn = getattr(f, f"pan_{PART_PAN[part]}", 0.0)
        pos, lit = np.asarray(shape, dtype=float).T
        pos, lit = self._kit_play(light_id, n, now, d, pos, lit)
        rgb = colour_at(pos, name)
        kit = self.kits.get(light_id)
        white = kit.white if kit is not None else None
        if white is not None and white.any():                                     # the drop's front runs white-hot
            rgb = rgb + (np.array([255.0, 244.0, 230.0]) - rgb) * (0.85 * white)[:, None]
        if kit is not None and kit.tint_rgb is not None and kit.tint.any():       # a late-night strobe's deep colour
            rgb = rgb + (np.array(kit.tint_rgb, dtype=float) - rgb) * kit.tint[:, None]
        if old_shape is not None:                           # crossfade colour and brightness together
            k = (now - fade[1]) / 1.5
            old_pos, old_lit = np.asarray(old_shape, dtype=float).T
            old = colour_at(old_pos, fade[0])
            rgb = mix_many(to_oklab_many(old), to_oklab_many(rgb), old, rgb, np.full(len(pos), k))
            lit = old_lit + (lit - old_lit) * k
        u = (np.arange(len(pos)) + 0.5) / n
        side = np.where(u < 0.5, clamp01(1 - max(0.0, pn)), clamp01(1 + min(0.0, pn)))
        side = 1 - np.abs(u - 0.5) * 2 * (1 - side)
        return rgb, np.clip(lit, 0.0, 1.0) * side

    def _club(self, now: float, song, d: dict) -> None:
        """Once a frame: the director's club moves (club.py) decide, then hand every bar this frame's moves and
        sparks. Music only, and never over a white look."""
        club, dr = self.director.club, self.director
        if self.mode != "music" or self._over_look():
            self.club_now, self.club_lit = ([], []), []
            club.sit_out(now, dr, song)                      # (a drop now passes it by: never fired late)
            return
        if self.club_lit:
            club.feed_dark(now, sum(self.club_lit) / len(self.club_lit))
            self.club_lit = []
        club.update(now, dr, song, d["pulse"], self.hour_fn(), dr.cues.breath)
        bp = song.beat_position(now)
        self.club_now = club.frame(now, bp if not math.isnan(bp) else 0.0, max(0.2, song.beat_period()), dr)

    def _kit_play(self, light_id: str, n: int, now: float, d: dict, pos, lit):
        """The bar played as an instrument (pixels.Kit): each hat, snare, kick and stab the Listener heard plays its
        own shape (or flashes the look's blocks) over the pattern, the wobble carves it in the look's treatment, a
        build fills it and a drop sweeps it. How hard: off in
        Ambient (pulse under ~0.15), soft in Chill, a show in Hype."""
        if light_id not in self.kits:
            self.kits[light_id] = Kit(n, seed=light_seed(light_id))
        kit, f, song = self.kits[light_id], self.f, self.song
        amt = clamp01((d["pulse"] - 0.15) / 0.6)
        beat = max(0.2, song.beat_period())
        bp = song.beat_position(now)
        dr = self.director
        way = dr.way()                                       # flips each phrase, and again for a second drop
        gains = dr.gains()                                   # the lead plays, the support softer, the rest not
        kit.cue(dr.look, bp if not math.isnan(bp) else None, dr.lead)    # the phrase's look (the director's) and the beat count
        for kind in HIT_KINDS:
            kit.heard(kind, getattr(f, f"{kind}_t", 0.0), getattr(f, kind, 0.0), now, way, gain=gains[kind])
        in_bar = (bp - song.slot()) % 4 if not math.isnan(bp) else 0.0   # beats into the bar
        fill = (in_bar - 2) / 2 if dr.fill_bar is not None and dr.fill_bar == dr.bar_no and in_bar >= 2 else None
        # The breath: the engine's one held-breath decision (_breath), as a share of its depth
        cues = dr.cues
        breath = clamp01(cues.breath / cues.breath_depth) if cues.breath_depth > 0 else 0.0
        ctx = {"kit": amt, "beat": beat, "beat_pos": bp % 1.0 if not math.isnan(bp) else 0.0, "accent": 0.99,
               "wobble": f.wobble, "wobble_on": f.wobble_on, "wobble_hz": f.wobble_rate / beat,
               "build": clamp01(song.build_bars / max(8, cues.build_end)) if song.section == "build" else None,
               "drop_since": dr.drop_since(now), "drop_gain": dr.drop_gain(now), "bump_since": dr.bump_since(now),
               "pad": self.kit_pad, "fill": fill, "fill_way": 1 if way % 2 else -1,
               "breath": breath, "lift": dr.lift(dr.bar_no) * self._budget_share(d),
               "carve_lead": self.kit_carve, "club": self.club_now}
        pos, lit = kit.play(now, pos, lit, ctx)
        self.club_lit.append(float(np.mean(lit)) if len(lit) else 0.0)
        return pos, lit

    def _bar_colours(self, base_rgb) -> list:
        """The bar's colours, a gradient (C1a) its patterns move along: its own job's colour, then down the jobs' ladder
        (fill, then shadow), so the in-between shades run from one job to the next; at a peak the hits reach his accent
        (tertiary) before the shadow, and only there (the accent is kept for the big moments). The vibe sets how many
        are in play (_in_play), at least two."""
        if len(self.colours) < 2:
            return [tuple(base_rgb)]
        r = self.roles()
        ramp = [r.fill, r.accent, r.shadow] if self.song.section == "peak" else [r.fill, r.shadow]
        return [tuple(base_rgb)] + ramp[:max(2, self._in_play()) - 1]

    def _home_pixels(self, light_id: str, n: int, now: float, base_rgb) -> tuple[np.ndarray, np.ndarray]:
        """Living and Theatre: steady for the bias light and whites; otherwise colours of equal lightness
        drifting along the bar, a slow shimmer with no flicker."""
        f = self._fire()
        if f is not None and f[0] > 0:
            return self._hearth(light_id, n, now, f)
        if self.is_bias(light_id) or self.whites:
            return np.tile(np.asarray(base_rgb, dtype=float), (n, 1)), np.ones(n)
        L = self.perception().lightness(base_rgb, HOME_LIGHTNESS_FLOOR)
        speed = lerp(0.04, 0.25, max(self.excitement, self.look_music))
        u = np.arange(n) / max(1, n - 1)
        wave = 0.05 * np.sin(2 * math.pi * (u * 1.3 - now * speed * 0.2))
        x = self.phase + self._home_place(light_id) + (-0.15 + 0.35 * u + wave) * self._stretch()
        return with_lightness_many(self._home_colours(x), L), np.ones(n)

    def _hearth(self, light_id: str, n: int, now: float, f: tuple[float, float]) -> tuple[np.ndarray, np.ndarray]:
        """The bar as a pixel fire uplighting the wall (fire.Hearth): flame tongues, a glowing bed, sparks; embers
        late. It comes in with the firelight at dusk (from the plain colour) and is gentler in Theatre."""
        lit_amount, burn = f
        kelvin = self.home_base(light_id)[1]
        t = self._fire_time(burn)
        h = self._hearths.get(light_id)
        if h is None or h.n != n:
            h = self._hearths[light_id] = fire.Hearth(n, zlib.crc32(light_id.encode()) & 0xFFFF)
        h.step(t, burn, fire.FLICKER_THEATRE if self.mode == "theatre" else 1.0)
        rgb, lit = h.frame(t, kelvin, burn)
        a = lit_amount * lit_amount
        if a < 1:                                            # at dusk: from the plain colour into the fire
            flat = np.asarray(fire.fire_rgb(kelvin), dtype=float)
            rgb = flat + (rgb - flat) * a
            lit = 1 - (1 - lit) * a
        return rgb, lit

    def lamp_fire(self, light_id: str, now: float) -> tuple[list[float], float] | None:
        """With Follows the sun on, for the lamps (a palette the wisp spreads over them): the fire's colour
        temperatures (fire.fire_rgb makes each a colour) and the flicker (a share of the level, slow: the lamps take
        two palettes a second and fade between). Firelight is three related fire colours, so each lamp burns a little
        differently. None otherwise (the lamps keep their usual palette)."""
        self._frame = now
        f = self._fire()
        if f is None or light_id not in self.positions:
            return None
        kelvin = self.home_base(light_id)[1]
        if f[0] <= 0:
            return [kelvin], 0.0
        spread = 160 * f[0]
        return [kelvin + d for d in (spread * 0.6, 0.0, -spread)], self._flicker(light_id, now, slow=True)

    # --- telling the phone ---------------------------------------------------------------------------

    def describe(self) -> str:
        if self.mode == "living":
            return "Living"
        if self.mode == "theatre":
            bits = [f"Theatre · {THEATRE_NAMES[self.scene]}"]
            if self.look_music > 0.15:
                bits.append("music scene")
            return " · ".join(bits)
        part = {"silence": "no music", "quiet": "quiet part", "groove": "main part", "build": "building",
                "peak": "peak", "breakdown": "breakdown", "reset": "after the peak"}.get(self.song.section, "")
        if self.trying is not None:
            name = f"Shaping {self.trying['name']}"
        elif self.vibe == "auto":
            name = f"Auto ({self.book.name(self.auto.nearest())} now)"
        else:
            name = self.book.name(self.vibe)
        bits = [name, part]
        if self.palette_name:
            bits.append(("flowing to " if self.target else "") + self.palette_name)
        if self.f.key:
            bits.append(self.f.key)
        if self.motion.why and not self.whites:
            bits.append(self.motion.why)
        if self.event:
            bits.append(f"last: {self.event.lower()}")
        return " · ".join(bits)

    def now_playing(self) -> dict:
        """The patterns in play, for the phone: names, a line on what each does, and the votes."""
        out = {}
        if self.mode != "music" or self.whites:
            return out
        m = self.motion
        if m.why:
            out["motion"] = {"key": m.mode, "name": MODES[m.mode][0].capitalize(), "about": MODE_ABOUT[m.mode],
                             "why": m.why, "depth": round(m.strength, 2)}
        bar = next((self.director.move.pattern(lid) for lid in self.pix_lights), None)   # (the readout names one)
        if bar:
            out["bar"] = {"key": bar, "name": PIXEL_NAMES[bar], "about": PIXEL_DESCRIPTIONS[bar],
                          "vote": self.director.votes.get(f"bar:{bar}", 0)}
        if self.pattern:
            out["room"] = {"key": self.pattern, "name": ROOM_PATTERNS.get(self.pattern, self.pattern),
                           "about": ROOM_DESCRIPTIONS.get(self.pattern, ""), "vote": self.director.votes.get(f"room:{self.pattern}", 0)}
        return out

    def debug(self) -> dict:
        return {"mode": self.mode, "describe": self.describe(), "section": self.song.section,
                "dials": {k: round(v, 2) for k, v in self.dials().items()}, "auto": round(self.auto.position(), 2),
                "music": round(self.hearing.score, 2), "look_music": round(self.look_music, 2),
                "fatigue": round(self.fatigue, 2), "black": round(self.director.cues.black, 2), "breakdown": self.director.cues.breakdown,
                "keeper": self.director.cues.keeper, "accent": self.director.cues.accent_kind,
                "spread": round(self.spread, 3), "build_lift": round(self.director.cues.build_now, 2), "build_end": self.director.cues.build_end, "palette": self.palette_name,
                "section_id": self.song.section_id, "recognised": self.song.recognised,
                "parts": {k: round(v, 2) for k, v in self.parts.items()},
                "presence": {k: round(v, 2) for k, v in self.director.presence.items()}, "arrangement": self.arrangement(),
                "colour_plan": self.plan.debug(),
                "motion": {"mode": self.motion.mode, "why": self.motion.why, "depth": round(self.motion.strength, 2),
                           "dome": round(self.motion.join, 2), "phrase_bar": self.music_now.phrase_pos,
                           "carriers": self.motion.carriers}}


class Show:
    """A running show: the engine over a set of lights. The flash limit (never more than 3 flashes a second on any
    light or LED, WCAG 2.3.1) is the output stage's, over everything, on what each light really shows
    (output_stage.FlashGuard): a paler flash the show asks for goes out as asked, and is held there if it must be."""

    def __init__(self, engine: Engine, start: float):
        self.engine = engine
        self.start = start

    def output(self, light_id: str, now: float, lead: float) -> tuple[tuple, float]:
        """This light's colour and level now (the world model already moved on to this frame: Desk.begin_frame)."""
        self.engine.pale.pop(light_id, None)
        rgb, level = self.engine.output(light_id, now, lead)
        pale = self.engine.pale.pop(light_id, 0.0)
        if pale > 0.01:
            rgb = paler(rgb, pale)
        return rgb, max(0.0, level)        # unrounded: each light's driver rounds once, at its wire

    def pixels(self, light_id: str, n: int, now: float, base_rgb):
        return self.engine.pixel_shape(light_id, n, now, base_rgb)
