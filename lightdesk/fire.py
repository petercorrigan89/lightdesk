"""Follows the sun, by day and by firelight (Peter, 19 Oct 2026): "following in brightness and warmth. Then, as we
get into the evening time and the sun sets, the lights shift to being as though we are back to cave people and
having the vibe of a fire lit environment."

By day the room follows the sun's height (sun.py): brightest round midday at his daytime level, easing down
through the afternoon to his evening level at sunset, the white warming as the sun drops (sun.sun_kelvin).
From just before sunset to the end of civil twilight (about an hour, following the sun, not a clock) it glides
into firelight: deep amber-orange (about 1850 K), lit low from the lamps, sconces and the light bar, with the
ceilings dropping low. From full firelight the fire burns down: dimmer and redder, to deep red-orange embers at
his late-night level about 4.5 hours later (by 01:00 at the latest, so a late summer sunset still gets a fresh
fire and a winter one doesn't sit fresh for hours). The ceilings and kitchen pendants stay on, low (about a third
of the lamps, as an ambient layer under the accents) and firelit. The morning is the same cycle backwards, tied to
the sun: the embers are built back up into a morning fire before dawn, which gives way to daylight at sunrise.

Colours, from the research and his taste (docs/research/lighting-knowledge.md 5 and 9, light-and-colour-research.html):
- Warm when dim (Kruithof), little blue before bed (Brown et al. 2022): firelight is warmer than any white LED.
- The Athom WLED bulbs make whites with their white LEDs only down to 3000 K; below that they show the fire
  from their colour LEDs, which reach true amber, orange and red (a white LED can't).
- His late-night preference: deep reds over blues and greens, so the embers go red-orange, not dull amber.
- Layered by height, pushed further than the everyday curve: the light comes from low down, the ceilings low.

The flicker follows how film and stage electricians fake fire (notes: firelight-flicker-research.md): several
sources never in step, each with its own slow random flicker, smoothed like a big tungsten lamp on a flicker box;
dips deeper than flares; colour moving with intensity (a dip goes redder); the low lights near the fire move most,
the ceiling bounce barely. Three layers: the fire's shared breath, each light's own flicker, and its restlessness
(calm spells and wild spells that come and go with no schedule). All slow: the fastest part is under 1 a second, far from the 5-20 a second range
that bothers eyes (light-and-colour-research.html) and the 3-flashes-a-second guard.
"""
import functools
import math
from datetime import date

from . import sun

FIRE_FROM, FIRE_FULL = 2.5, -7.0   # sun's height (degrees): firelight starts just before sunset, full by dusk
FIRE_K = 1850                      # firelight (deep amber-orange), in kelvin
EMBER_K = 850                      # embers (deep red-orange), below the kelvin scale's end (see fire_rgb)
# How far the fire has burned down (0 a fresh fire, 1 embers): it starts when the room is fully firelit (the sun
# FIRE_FULL below the horizon) and takes BURN_HOURS, but is embers by EMBERS_BY (01:00) whatever the season.
BURN_HOURS = 4.5
EMBERS_BY = 25.0                   # hours from the day's start: 01:00 the next morning
# The morning: the embers are built back up over REKINDLE_HOURS to a morning fire (MORNING_BURN, between embers and
# a fresh fire) by dawn (the sun rising through FIRE_FULL), never before EARLIEST_REKINDLE, then the dawn turns it
# to daylight by sunrise.
REKINDLE_HOURS = 1.5
EARLIEST_REKINDLE = 4.5
MORNING_BURN = 0.4
OFF_BELOW = 0.1                    # percent: a fading light outside the deep set goes out here
# Each kind of light's share of the room's level in firelight: (fresh fire, embers). The lamps and sconces at eye
# level carry it, the bar on the floor is the hearth. The ceilings (and the kitchen pendants) stay on as the ambient
# layer, about a third of the lamps: designers light accents about 3 times the ambient round them
# (docs/research/lighting-knowledge.md 5), so the light still comes from low down, and the room never goes dark overhead.
FIRE_SHARE = {"ceiling": (0.30, 0.33), "wall": (1.0, 1.0), "table": (1.0, 1.0), "floor": (0.85, 0.9)}
# Flicker depth (share of the level, at a full dip) by mount: the low lights near the fire most; the ceilings are
# the bounce, a small slow breath only.
FLICKER = {"wall": 0.12, "table": 0.12, "floor": 0.10, "ceiling": 0.03}
FLARE = 0.6                        # flares reach this share of a dip's depth: the fire sits near its level and dips
# The layers (cycles a second, weight). The breath is shared by every light; each light has its own flicker (its
# own random seed); the lamps (2 palettes a second, the mesh fading between) and the ceilings take the slow set.
BREATH = ((0.05, 1.0), (0.11, 0.5))
OWN = ((0.17, 1.0), (0.37, 0.55), (0.7, 0.3))
SLOW_OWN = ((0.08, 1.0), (0.13, 0.5))


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def ease(t: float) -> float:
    t = clamp01(t)
    return t * t * (3 - 2 * t)


@functools.lru_cache(maxsize=8)
def _noon_height(day: date, lat: float, lon: float) -> float:
    """The sun's highest point today (degrees), scanning in 10-minute steps."""
    return max(sun.elevation(sun.local_moment(i / 6, day), lat, lon) for i in range(144))


@functools.lru_cache(maxsize=8)
def _fully_lit(day: date, lat: float, lon: float) -> float | None:
    """When the room is fully firelit this evening (the sun at FIRE_FULL, going down), as a local hour; None
    where the sun never gets that low (far north in summer)."""
    prev = sun.elevation(sun.local_moment(12, day), lat, lon)
    for i in range(1, 12 * 30 + 1):                       # every 2 minutes from noon
        h = 12 + i / 30
        e = sun.elevation(sun.local_moment(h, day), lat, lon)
        if prev > FIRE_FULL >= e:
            return h - (1 / 30) * (FIRE_FULL - e) / (prev - e)
        prev = e
    return None


@functools.lru_cache(maxsize=8)
def _dawn(day: date, lat: float, lon: float) -> float | None:
    """When the dawn begins to take over from the fire this morning (the sun rising through FIRE_FULL)."""
    prev = sun.elevation(sun.local_moment(0, day), lat, lon)
    for i in range(1, 12 * 30 + 1):                       # every 2 minutes from midnight
        h = i / 30
        e = sun.elevation(sun.local_moment(h, day), lat, lon)
        if prev < FIRE_FULL <= e:
            return h - (1 / 30) * (e - FIRE_FULL) / (e - prev)
        prev = e
    return None


def burn_at(hour: float, day: date, lat: float, lon: float) -> float:
    """How far the fire has burned down at this local hour (0-1): from full firelight over BURN_HOURS, embers
    by EMBERS_BY at the latest; in the morning, built back up to a morning fire by dawn."""
    hour %= 24
    lit = _fully_lit(day, lat, lon)
    lit = 21.0 if lit is None else lit
    span = max(0.5, min(BURN_HOURS, EMBERS_BY - lit))
    evening = ease(((hour if hour >= 12 else hour + 24) - lit) / span)
    if hour >= 12:
        return evening
    dawn = _dawn(day, lat, lon)
    dawn = 5.0 if dawn is None else dawn
    start = max(EARLIEST_REKINDLE, dawn - REKINDLE_HOURS)
    end = max(dawn, start + 0.5)
    morning = lerp(1.0, MORNING_BURN, ease((hour - start) / (end - start)))
    morning *= 1 - ease((hour - end - 2.0) / 3.0)         # (by daylight it no longer shows: a fresh day by noon)
    return min(evening, morning)


@functools.lru_cache(maxsize=64)
def _state(second: int, day: date, lat: float, lon: float) -> tuple[float, float, float, float]:
    hour = second / 3600
    e = sun.elevation(sun.local_moment(hour, day), lat, lon)
    noon = max(1.0, _noon_height(day, lat, lon))
    daylight = 1 - (1 - clamp01(e / noon)) ** 2       # 0 at the horizon, 1 at midday, broad round the top
    fire = ease((FIRE_FROM - e) / (FIRE_FROM - FIRE_FULL))
    return daylight, fire, burn_at(hour, day, lat, lon), sun.sun_kelvin(hour, day)


def state(hour: float, day: date | None = None) -> tuple[float, float, float, float]:
    """(daylight 0-1, firelight 0-1, burned down 0-1, the sun's white in kelvin) at this local hour. Worked out to
    the second (the sun moves a few thousandths of a degree in one), so every light shares it in a frame."""
    p = sun.place()
    return _state(round((hour % 24) * 3600), day or date.today(), p["lat"], p["lon"])


# Firelight chosen by hand (scenes.WHITE_LOOKS "white-fire", Peter, 24 Oct 2026): the same fire at any hour, steady
# until he changes it ("firelight should be steady"), held as the evening's fire looks in the middle of the night
# ("like middle of the night setting": darker than a fresh fire). FIRELIGHT_BURN is that point: None takes the
# burn-down curve's own state at solar midnight (halfway between sunset and sunrise), so the two always match; a
# number 0-1 (0 a fresh fire, 1 embers) holds there instead. With burn_down on it burns down with the evening as
# Follows the sun's fire does (fresh until full firelight, embers late at night, rekindled in the morning); off
# unless he asks for it.
FIRELIGHT_BURN: float | None = None
_burn_down = False


@functools.lru_cache(maxsize=8)
def _midnight_burn(day: date, lat: float, lon: float) -> float:
    """How far the evening's fire has burned down at solar midnight (halfway from sunset to sunrise)."""
    rise, set_ = sun._sun_times(day, lat, lon)
    mid = 1.0 if rise is None or set_ is None else ((set_ + rise + 24) / 2) % 24
    return burn_at(mid, day, lat, lon)


def firelight_burn(day: date | None = None) -> float:
    """Where Firelight's steady fire sits (0 fresh .. 1 embers)."""
    if FIRELIGHT_BURN is not None:
        return clamp01(FIRELIGHT_BURN)
    p = sun.place()
    return _midnight_burn(day or date.today(), p["lat"], p["lon"])


def set_burn_down(on) -> bool:
    global _burn_down
    _burn_down = bool(on)
    return _burn_down


def burn_down() -> bool:
    return _burn_down


def look_state(hour: float, look: str = "sun", day: date | None = None) -> tuple[float, float, float, float]:
    """state() for a fire look: "sun" (Follows the sun) as the sun has it; "fire" (Firelight) fully firelit
    whatever the hour, held steady at firelight_burn() (or burning down with the evening, with burn_down on)."""
    daylight, lit, burn, k_sun = state(hour, day)
    if look != "fire":
        return daylight, lit, burn, k_sun
    return 0.0, 1.0, burn if _burn_down else firelight_burn(day), k_sun


def fire_kelvin(burn: float) -> float:
    """The fire's colour (kelvin) as it burns down: one colour for every light, whatever its mount. Each light's
    own profile (lightdesk/colour_profiles.json) then makes it look that colour; a per-mount shift here would hand
    lights different targets and undo that matching."""
    return lerp(FIRE_K, EMBER_K, ease(burn))


# Living's levels as Peter sets them (0-1): by day, in the evening (at sunset), late at night (the fire burned down
# to embers), and whether the ceilings drop back after dark ("overhead"). Saved as the desk's "day" settings.
LEVELS = {"day": 0.90, "evening": 0.60, "night": 0.12, "overhead": True}
# How each kind of light sits in the room by day and late at night (share of the room's level): the lamps at eye
# level carry the room after dark, as lighting designers layer a home at night.
LAYERS = {"ceiling": (1.0, 0.35), "wall": (0.8, 1.0), "floor": (0.6, 0.8), "table": (0.8, 1.0)}


def clean_levels(d: dict | None) -> dict:
    """His levels from the phone or the saved file, each checked; anything else (the old evening warmth dial) is let go."""
    out = dict(LEVELS)
    for k, v in (d or {}).items():
        if k == "overhead":
            out[k] = bool(v)
        elif k in LEVELS and isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = round(clamp01(float(v)), 3)
    return out


def lateness(hour: float, when: date | None = None) -> float:
    """How late it is (0-1), by the sun where the house is: 0 by day, rising to 0.5 from just before sunset to dusk
    as the fire comes in, on to 1 as it burns down to embers; in the morning back down through the rekindled fire
    (0.7) to 0 as the sun comes up. The one measure of "late" (the layering, the path lights, the cool whites, the
    palettes): it moves with the seasons, as the sun does."""
    _, fire, burn, _ = state(hour, when)
    return fire * (1 + burn) / 2


def _levels(day: dict, daylight: float, burn: float) -> tuple[float, float]:
    """The room's level (0-100, before each light's share) by daylight, and by firelight as it burns down."""
    return 100 * lerp(day["evening"], day["day"], daylight), 100 * lerp(day["evening"], day["night"], ease(burn))


def room_level(hour: float, day: dict, when: date | None = None) -> float:
    """The room's level (0-100, before each light's share) at this hour, for his levels: his daytime level round
    midday, easing to his evening level at sunset, then down to his late-night level as the fire burns down."""
    daylight, fire, burn, _ = state(hour, when)
    lit, firelit = _levels(day, daylight, burn)
    return lerp(lit, firelit, fire)


def living(hour: float, mount: str, day: dict, overhead: bool = True, when: date | None = None,
           look: str = "sun") -> tuple[float, float]:
    """A light's level (0-100) and colour (kelvin; under 2200 a fire colour, fire_rgb) in Living, for his day
    settings (levels 0-1: day, evening, night). look: "sun" or "fire" (look_state)."""
    daylight, fire, burn, k_sun = look_state(hour, look, when)
    day_share = LAYERS.get(mount, LAYERS["wall"])[0]
    lit, firelit = _levels(day, daylight, burn)
    fresh, embers = FIRE_SHARE.get(mount, FIRE_SHARE["wall"])
    share = lerp(fresh, embers, ease(burn)) if overhead else day_share
    return lerp(lit * day_share, firelit * share, fire), lerp(k_sun, fire_kelvin(burn), fire)


def fire_rgb(kelvin: float) -> tuple[float, float, float]:
    """The colour of a white or a fire (full brightness), unrounded. Down to 1000 K, the usual white curve (1850 K
    is deep amber-orange, about 255/129/0); below, on towards deep red-orange embers (850: 255/49/0)."""
    from .colour import from_kelvin
    if kelvin >= 1000:
        return from_kelvin(kelvin).to_rgb()
    return 255.0, 68.0 - (1000.0 - max(600.0, kelvin)) * 19 / 150, 0.0     # green out further: redder


@functools.lru_cache(maxsize=1)
def _rgb_table():
    """fire_rgb() every 5 K from 600 to 6600 K, unrounded (the light bar looks colours up in it)."""
    import numpy as np
    k = np.arange(600.0, 6605.0, 5.0)
    t = np.maximum(k, 1000.0) / 100
    g = np.where(k >= 1000, 99.4708025861 * np.log(t) - 161.1195681661, 68.0 - (1000.0 - k) * 19 / 150)
    b = np.where(t <= 19, 0.0, 138.5177312231 * np.log(np.maximum(t - 10, 1.0)) - 305.0447927307)
    return k, np.clip(g, 0, 255), np.clip(b, 0, 255)


def fire_rgb_many(kelvins):
    """fire_rgb() for many colours at once (the light bar), unrounded."""
    import numpy as np
    k, g, b = _rgb_table()
    x = np.asarray(kelvins, dtype=float)
    return np.stack((np.full(len(x), 255.0), np.interp(x, k, g), np.interp(x, k, b)), axis=-1)


def colour_name(kelvin: float) -> str:
    """A plain name for a white or fire colour (Peter is colour blind: always name colours)."""
    for top, name in ((1000, "deep red-orange (embers)"), (1250, "red-orange"), (1600, "orange"),
                      (2000, "deep amber-orange (firelight)"), (2250, "amber, candle-warm"),
                      (2900, "warm white"), (3600, "soft white"), (4600, "neutral white")):
        if kelvin < top:
            return name
    return "daylight white"


# --- the flicker ---------------------------------------------------------------------------------

LATTICE = 4096                     # the noise repeats after this many steps (over two hours at its slowest)


@functools.lru_cache(maxsize=8192)
def _hash(i: int, seed: int) -> float:
    """A fixed random value in -1..1 for each whole number (and seed)."""
    x = ((i % LATTICE) * 374761393 + seed * 668265263) & 0xFFFFFFFF
    x = ((x ^ (x >> 13)) * 1274126177) & 0xFFFFFFFF
    x ^= x >> 16
    return (x & 0xFFFF) / 32767.5 - 1.0


@functools.lru_cache(maxsize=16)
def _hash_table(seed: int):
    import numpy as np
    return np.array([_hash(i, seed) for i in range(LATTICE)])


def hash_many(i, seed: int):
    """_hash() for an array of whole numbers."""
    import numpy as np
    return _hash_table(seed)[np.asarray(i, dtype=np.int64) % LATTICE]


def noise(t: float, seed: int = 0) -> float:
    """Smooth value noise (-1..1): random values a unit apart, joined by a curve with no corners (quintic)."""
    i = math.floor(t)
    f = t - i
    s = f * f * f * (f * (f * 6 - 15) + 10)
    return lerp(_hash(i, seed), _hash(i + 1, seed), s)


def layered(t: float, seed: int, octaves) -> float:
    """Several octaves of noise added, -1..1."""
    total = sum(w for _, w in octaves)
    return sum(w * noise(t * f + 17.3 * k, seed + 101 * k) for k, (f, w) in enumerate(octaves)) / total


@functools.lru_cache(maxsize=4)
def _breath(t: float) -> float:
    """The fire's shared breath (every light asks for it at the same moment in a frame)."""
    return layered(t, 0, BREATH)


def flicker_depth(fire: float, burn: float, mount: str) -> float:
    """How deep a full dip goes (a share of the level): subtle as the fire is lit at dusk, livelier when it's
    burning, softer in the embers."""
    return FLICKER.get(mount, 0.0) * fire * fire * lerp(1.0, 0.6, ease(burn))


def flicker_speed(burn: float) -> float:
    """How fast the fire's clock runs: slower as it burns down to embers."""
    return lerp(1.0, 0.55, ease(burn))


def flicker(t: float, seed: int, slow: bool = False) -> float:
    """-1 (a full dip) .. FLARE (a flare) at the fire's clock t (seconds, run at flicker_speed): a faint shared
    breath and this light's own flicker. Quick lights also take a touch of the flame's restlessness and its deeper
    dips (_unrest, _skew), then ease into the full dip and the flare top (_knee) instead of sitting flat on them:
    continuous, nothing scheduled. Slow lights (the lamps) and the bounce (ceilings) stay calm."""
    v = 0.08 * _breath(t) + 0.92 * layered(t, seed, SLOW_OWN if slow else OWN)   # (a faint shared trace only)
    if not slow:
        v = _skew(QUICK_GAIN * _unrest(t, seed) ** QUICK_UNREST * v, QUICK_SKEW)
        return FLARE * _knee(QUICK_RISE * v, FLARE_KNEE) if v > 0 else -_knee(-v, QUICK_KNEE)
    v = max(-1.0, min(1.0, v))                          # (slow lights never come near the edges)
    return FLARE * v if v > 0 else v


def _knee(m: float, k: float) -> float:
    """A size m >= 0 eased toward 1: unchanged up to the knee k, then bent smoothly (no corner, tanh) so it nears
    1 but never sits flat on it."""
    return m if m <= k else k + (1 - k) * math.tanh((m - k) / (1 - k))


# --- flames (v2, deepened in v3, rebuilt as continuous noise in v4) -------------------------------------------
# Peter, 19 Oct: "I want the sconces to feel like they are lit torches". v2 swung the bulbs about +/-5%, which the
# eye doesn't read as flicker ("I don't see any animation or movement"). Real flame light swings a lot: dips of
# 30-50% with licks above. v3 got there with scheduled licks, gusts and gutters, which read as countable events.
# v4 (25 Nov): no events at all. A bulb blends several flame voices of its own (_voices: which leads wanders
# slowly, and they mostly sit near the middle and only now and then swing far: PEAK), scaled by a slowly wandering restlessness (_unrest: calm spells and agitated spells, a heavy tail with
# no schedule), dips deeper than rises (_skew) and soft limits (_soft: the floor and ceiling are approached with no
# corner). The flash guard (a flash: a rise and fall of 9 points; at most 3 a second, WCAG 2.3.1) holds: the big
# swings stay under about one a second, and the fast shimmer is far smaller than a flash.

# A torch (the sconces): shares of the light's level.
TORCH_SWELL = ((0.17, 1.0), (0.41, 0.6), (0.83, 0.35))   # deep, irregular swells, under about one a second
SHIMMER_RATES = (5.0, 6.3)                     # the small fast shimmer's noise rates (two, so they beat)
SWELL, SHIMMER, BREATHE = 1.2, 0.035, 0.02     # BREATHE: a faint shared trace only
VOICE_RATES = (1.0, 0.79, 1.17)                # a bulb's flame voices, each at its own pace (top octave <= 1 Hz)
VOICE_LEAD = 0.6                               # how far each voice's share wanders (1 +/- this)
VOICE_GAIN = 1.55                              # blending voices averages them down; this restores the swing
PEAK = 2.0                                     # mostly near the middle, now and then far out: the heavy tail
UNREST, UNREST_RATES = 0.6, ((0.045, 1.0), (0.11, 0.5))   # restlessness: x e^(+/-0.6), over tens of seconds
SKEW = 0.3                                     # dips deeper than rises: x(1 - SKEW tanh x), see _skew
# flicker()'s quick lights: dips ease to about -0.99 (1% below about -0.96), mean about -0.11 and flares to about
# 0.52 as in v3, but never flat on -1. A touch of restlessness only: the full amount held them at the floor for
# seconds on end. QUICK_KNEE/FLARE_KNEE: where the dips and the flares start easing toward their limits.
QUICK_GAIN, QUICK_SKEW, QUICK_UNREST, QUICK_RISE = 1.8, 0.6, 0.15, 1.6
QUICK_KNEE, FLARE_KNEE = 0.2, 0.3
FLAME_LOW, FLAME_TOP = 0.45, 1.35              # a flame never dips below 45% or licks above 135% of its level
FLAME_KELVIN, FLAME_KELVIN_MAX = 450, 220      # colour per share of level, dips only: redder (capped, K)
# A fixture as one flame (the sofa light's ring of three, the kitchen pair): the heat moves between the bulbs.
SPOT = ((0.07, 1.0), (0.19, 0.5))              # how the hot spot wanders round the ring / along the line
SWING = 0.40                                   # the hot bulb this much above the fixture's level, the cool below
RING_FLAME = 0.50                              # the ring's own flame (its voices), under the moving hot spot
# 0.9 keeps fc6cff6's +/-0.572 hot-spot travel with the ring's biggest frame jump at 0.037 (limit 0.04); lower bends
# sooner and loses travel (0.7: +/-0.55), nearer 1 is a hard clip with a corner
RING_KNEE = 0.9                                # each bulb eases into its own room from this share of it
LINE_SWING, LINE_SLOW = 0.26, 0.85             # the kitchen pair: calmer than the torches, slower
LINE_LIMIT = 0.30                              # ... and never more than this either way, its peaks rounded off


def _voices(t: float, seed: int, octaves) -> float:
    """Several flame voices blended (about -1..1): each its own noise and pace, their shares wandering slowly so
    which one leads keeps changing. One bulb, many tongues of flame."""
    total = weight = 0.0
    for k in range(len(VOICE_RATES)):
        w = 1.0 + VOICE_LEAD * noise(t * 0.09 + 3.1 * k, seed + 211 + 7 * k)
        total += w * _voice(t, seed, k, octaves)
        weight += w
    v = VOICE_GAIN * total / weight
    return math.copysign(abs(v) ** PEAK, v)        # (PEAK: most of the time calm, now and then deep)


def _voice(t: float, seed: int, k: int, octaves) -> float:
    """A bulb's flame voice k (-1..1): its own noise at its own pace."""
    return layered(t * VOICE_RATES[k] + 11.7 * k, seed + 1009 * k, octaves)


def _unrest(t: float, seed: int) -> float:
    """How restless this flame is just now (a multiplier around 1): it wanders slowly, so calm spells and wild
    spells come and go with no schedule. This is what gives the torches and the ring their heavy tail; the quick
    lights take only a trace of it (unrest ** QUICK_UNREST), as in full it held them on the floor for seconds."""
    return math.exp(UNREST * layered(t, seed + 307, UNREST_RATES))


def _skew(x: float, skew: float = SKEW) -> float:
    """Dips go deeper than rises: x(1 - skew tanh x), about x - skew x^2 near 0, a rise far out kept to 1 - skew of
    itself and a dip deepened to 1 + skew. Smooth, and always rising (for skew up to about 0.83): a bigger push never folds
    back into a smaller one, however restless the flame."""
    return x * (1 - skew * math.tanh(x))


def _soft(f: float, low: float = FLAME_LOW - 1, top: float = FLAME_TOP - 1) -> float:
    """f eased into low..top: unchanged near 0, the limits approached smoothly with no corner (a very deep dip
    rests just above the floor rather than stopping on it)."""
    return top * math.tanh(f / top) if f >= 0 else -low * math.tanh(f / -low)


def torch(t: float, seed: int) -> float:
    """A torch's flame, as a share of its level (FLAME_LOW-1 .. FLAME_TOP-1) at the fire's clock t: the room's
    faint breath, the bulb's own voices swelling and dipping, as restless as the flame is just now, and a small
    fast shimmer. Continuous: nothing in it is scheduled."""
    calm = _unrest(t, seed)
    shimmer = 0.5 * (noise(t * SHIMMER_RATES[0], seed + 37) + noise(t * SHIMMER_RATES[1] + 5.1, seed + 41))
    f = BREATHE * _breath(t) + SWELL * _skew(calm * _voices(t, seed, TORCH_SWELL)) + SHIMMER * calm * shimmer
    return _soft(f)


def fixture_flame(t: float, seed: int, place: float, count: int, loop: bool, own: int) -> float:
    """A bulb of a fixture as part of one flame (share of its level), at its place along the fixture (0-1, its zone's
    zones.place; count: how many bulbs it has): a hot spot wandering round the ring (or along the line) so the heat passes from bulb to bulb while
    the fixture's total holds, the whole fixture's own flame voices (seed: the fixture's), and a small shimmer of the
    bulb's own (own: its seed). A line runs slower (a calmer pair)."""
    line = not loop
    t, shared = t * (LINE_SLOW if line else 1.0), _fixture_flame(t, seed, loop)
    shimmer = 0.5 * (noise(t * SHIMMER_RATES[0], own + 37) + noise(t * SHIMMER_RATES[1] + 2.7, own + 41))
    if line:                                            # the kitchen pair: calmer, its peaks rounded off
        at, body = shared
        near = 1 - abs(place - at)                    # the two add to one: the light moves, the total holds
        f = body + LINE_SWING * 2 * (near - 0.5) + 0.4 * SHIMMER * shimmer
        return LINE_LIMIT * math.tanh(f / LINE_LIMIT)
    # The ring: the fixture's own flame, then the hot spot moved round (each bulb swings calm * SWING times its cosine),
    # then the shimmer. Each bulb eases (_knee, as the quick lights do) into its own room under the top or over the
    # floor, so only a bulb near an edge is held back, and only on that side. What that holds back is handed to the
    # other bulbs in proportion to the room they have that way, so the bulbs still add to nothing (the fixture's total
    # is its flame, however restless) and none is pushed past an edge. Nothing here hangs on how close the bulbs sit
    # to an edge this frame: one swing scaled to fit the closest bulb raced the turn and swung the far bulb up to 3x as
    # fast as the flame (jumps of 0.06 a frame).
    turn, calm, flame = shared
    sh = 0.6 * SHIMMER
    if count < 2:                                       # a lone bulb: no ring for the heat to move round
        return flame + sh * shimmer
    ring = [math.cos(2 * math.pi * (place + j / count - turn)) for j in range(count)]  # this bulb first: adds to 0
    up = max(FLAME_TOP - 1 - sh - flame, 1e-9)          # room over the flame, and under it
    down = max(flame - (FLAME_LOW - 1 + sh), 1e-9)
    swing = [up * _knee(calm * SWING * c / up, RING_KNEE) if c >= 0 else -down * _knee(-calm * SWING * c / down, RING_KNEE)
             for c in ring]
    held = sum(swing)                                   # > 0: the floor held some back, so the rest come down
    room = [s + down for s in swing] if held > 0 else [up - s for s in swing]
    return flame + swing[0] - held * room[0] / sum(room) + sh * shimmer


# Kept: Claude's pick, 4 Dec. One entry per fixture (seed and shape) at this frame's clock, asked for by each of its
# bulbs: 8 holds a frame's worth for up to 8 fixtures. A size, not a behaviour: past that a call only misses and works
# the flame out again (same value, more time).
@functools.lru_cache(maxsize=8)
def _fixture_flame(t: float, seed: int, loop: bool) -> tuple:
    """What a fixture's bulbs share at the fire's clock t (one flame: worked out once a frame for the fixture, not
    again for each of its bulbs, step 3): a line's hot spot and its body; a ring's turn, restlessness and flame."""
    t = t * (1.0 if loop else LINE_SLOW)
    if not loop:
        return 0.5 + 0.5 * layered(t, seed, SPOT), 0.12 * layered(t, seed + 11, TORCH_SWELL)
    turn = 1.2 * layered(t, seed, SPOT) + 0.15 * layered(t * 2.3, seed + 3, SPOT)   # wanders both ways round
    calm, sh = _unrest(t, seed), 0.6 * SHIMMER
    flame = _soft(BREATHE * _breath(t) + RING_FLAME * _skew(calm * _voices(t, seed + 11, TORCH_SWELL)),
                  FLAME_LOW - 1 + sh, FLAME_TOP - 1 - sh)
    return turn, calm, flame


def flame_kelvin(share: float) -> float:
    """The colour shift (kelvin) for a flame at this share of its level: dips redder, never anything yellower or
    whiter than the base (rises keep the base colour)."""
    return max(-FLAME_KELVIN_MAX, min(0.0, FLAME_KELVIN * share))


def flame_amount(fire_lit: float, burn: float) -> float:
    """How much the flames move: in as the fire is lit at dusk, softer in the embers."""
    return fire_lit * fire_lit * lerp(1.0, 0.6, ease(burn))


HEARTH_LEDS = 108   # the light bar the fire was made on: tongues and sparks come as often for every LED on any strip


class Hearth:
    """The light bar as a pixel fire, uplighting the wall: a heat simulation along the bar, after Fire2012
    (FastLED) but frame-rate free and shaped for a wall wash. Flame tongues catch at random places (a few LEDs
    wide, the wall blurs anything finer), rise over a moment, cool and spread sideways; a glowing bed lies
    underneath; now and then a spark. Heat runs deep red -> orange -> amber-yellow. As the fire burns down the
    tongues come less often and lower and the bed reddens: embers, with the odd flare."""

    def __init__(self, n: int, seed: int):
        import numpy as np
        self.n = n
        self.rng = np.random.default_rng(seed)
        self.heat = np.zeros(n)
        self.feed = np.zeros(n)       # heat on its way in (a tongue rising)
        self.spark = np.zeros(n)
        self.x = np.arange(n, dtype=float)
        self.t = None

    def step(self, t: float, burn: float) -> None:
        """Move the fire on to the fire's clock t."""
        import numpy as np
        if self.t is None:
            self.t = t
            self.heat = 0.35 * self.rng.random(self.n)
            return
        dt = max(0.0, min(0.1, t - self.t))
        self.t = t
        if dt <= 0:
            return
        b = ease(burn)
        # Tongues: on average lerp(5, 1.2) a second across the bar's 108 LEDs, as often for every LED on a longer strip.
        per = self.n / HEARTH_LEDS
        rate = lerp(5.0, 1.2, b) * per
        for _ in range(self.rng.poisson(rate * dt)):
            c = self.rng.uniform(-3, self.n + 3)
            w = self.rng.uniform(2.5, 6.0)
            a = self.rng.uniform(0.45, 1.0) * lerp(1.0, 0.65, b)
            self.feed += a * np.exp(-0.5 * ((self.x - c) / w) ** 2)
        chance = lerp(0.5, 0.12, b) * dt * per                                 # sparks (the bar: at most one a frame)
        for _ in range(self.rng.poisson(chance) if per > 1 else int(self.rng.random() < chance)):
            self.spark[self.rng.integers(self.n)] += self.rng.uniform(0.4, 0.7)
        rise = 1 - math.exp(-dt / 0.12)
        moved = self.feed * rise
        self.feed -= moved
        self.heat += moved
        tau = lerp(0.5, 0.9, b)                               # embers hold their heat longer
        self.heat *= np.exp(-dt / tau * self.rng.uniform(0.8, 1.2, self.n))
        blur = 0.25 * np.roll(self.heat, 1) + 0.5 * self.heat + 0.25 * np.roll(self.heat, -1)
        blur[0], blur[-1] = self.heat[0], self.heat[-1]
        self.heat += (blur - self.heat) * (1 - math.exp(-dt / 0.2))
        self.spark *= math.exp(-dt / 0.12)

    def frame(self, t: float, base_kelvin: float, burn: float):
        """Each LED's colour (rows of red, green, blue) and how lit it is (0-1)."""
        import numpy as np
        b = ease(burn)
        bed = lerp(0.28, 0.22, b) + 0.08 * _noise_bed(self.x / 9.0 + t * 0.05)
        h = np.clip(bed + self.heat, 0.0, 1.0)
        hot = np.clip(h + self.spark, 0.0, 1.3)
        kelvin = base_kelvin - 380 + 760 * np.clip(hot, 0.0, 1.15)    # the bed redder, the tongues amber-yellow
        lit = np.clip(0.42 + 0.58 * hot ** 0.8, 0.0, 1.0)
        return fire_rgb_many(kelvin), lit


def _noise_bed(x):
    import numpy as np
    i = np.floor(x).astype(np.int64)
    f = x - i
    s = f * f * f * (f * (f * 6 - 15) + 10)
    lo, hi = hash_many(i, 61), hash_many(i + 1, 61)
    return lo + (hi - lo) * s


def describe(hour: float, when: date | None = None, look: str = "sun") -> str:
    """What the room is doing, and why, for the phone."""
    if look == "fire":
        burn = look_state(hour, look, when)[2]
        where = "lit low from the lamps"
        if not _burn_down:
            glow = "low embers (deep red-orange)" if burn >= 0.9 else "a low fire, as late at night"
            return f"Firelight: {glow}, {where}, steady until you choose another look."
        if burn < 0.15:
            return f"Firelight: a fresh fire (deep amber-orange), {where}; it burns down to embers late at night."
        if burn < 0.9 and hour % 24 < 12:
            return f"Firelight: rekindling for the morning (brighter and more amber), {where}."
        if burn < 0.9:
            return f"Firelight: burning down (dimmer and redder) through the evening, {where}."
        return f"Firelight: burned down to embers (deep red-orange), {where}; it rekindles in the morning."
    daylight, fire, burn, k_sun = state(hour, when)
    rise, set_ = sun.sun_times(when)
    rise_s, set_s = sun.clock(rise), sun.clock(set_)
    if fire <= 0.02:
        if daylight > 0.9:
            return f"Follows the sun: daylight, near its brightest round midday; firelight from sunset at {set_s}."
        return f"Follows the sun: easing down with the sun, {round(k_sun)} K; firelight from sunset at {set_s}."
    if fire < 0.98:
        if hour < 12:
            return f"Follows the sun: the fire giving way to daylight as the sun rises ({rise_s})."
        return (f"Follows the sun: turning to firelight as the sun sets ({set_s}),"
                " the lamps taking over and the ceilings dropping low.")
    if hour < 12 and burn < 0.98:
        return f"Follows the sun: a low morning fire (amber-orange) until sunrise at {rise_s}."
    where = "lit low from the lamps"
    if burn < 0.15:
        return f"Follows the sun: firelight since sunset at {set_s} (deep amber-orange), {where}."
    if burn < 0.9:
        return f"Follows the sun: firelight since sunset at {set_s}, burning down (dimmer and redder)."
    return f"Follows the sun: the fire has burned down to embers (deep red-orange), {where}."
