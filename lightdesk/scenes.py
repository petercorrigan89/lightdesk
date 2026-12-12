"""Living's levels and whites, which the engine (engine.py) builds Living and Music on.

Living follows the time of day: bright and neutral by day, warmer and lower into the evening, a low warm
glow late at night (research on light and sleep: warm and dim after dark). Through the evening the
overhead lights drop back first while the lamps at eye level carry the room, as lighting designers layer
a home at night.
"""
from dataclasses import dataclass

from . import clock, fire, sun

# Through the day: (hour, how warm 0 neutral .. 1 the warmest, where the level sits). Between points it glides
# smoothly. A level is ("day", "evening" or "night", share) for that setting, or two of them blended: the
# curve keeps its shape whatever Peter sets the three levels to.
DAY = [
    (0.0, 1.00, ("night",)), (5.0, 1.00, ("night",)), (6.5, 0.72, ("night", "day", 23 / 78)),
    (8.0, 0.40, ("night", "day", 58 / 78)), (11.0, 0.00, ("day",)), (14.0, 0.00, ("day",)),
    (17.0, 0.40, ("evening", "day", 0.5)), (19.0, 0.64, ("evening",)), (21.0, 0.80, ("night", "evening", 30 / 48)),
    (22.5, 0.92, ("night", "evening", 13 / 48)), (24.0, 1.00, ("night",)),
]
NEUTRAL = 4500            # the day's white, in kelvin
# Living through the day, as Peter sets it (0-1). These defaults are the day curve the desk always had.
DAY_DEFAULTS = {"day": 0.90, "evening": 0.60, "night": 0.12, "warmth": 0.70, "overhead": True}
# How each kind of light sits in the room by day and by night (share of the room's level).
LAYERS = {"ceiling": (1.0, 0.35), "wall": (0.8, 1.0), "floor": (0.6, 0.8), "table": (0.8, 1.0)}

# The palettes that are white light (every mode; Music runs the look with the music on top). "whites" is the white that moves:
# it follows the time of day. The others are one white each, a colour temperature and a feel:
#   Living: the white stays put while the brightness still follows the day (the evening and late-night levels,
#           the ceilings dropping back), times the look's level ("level": Candle is a low glow). Bright is the
#           exception: every light at the daytime level, any time, ceilings up.
# The brightness the house sets (the master) goes on top, as always, so the house still runs the room and
# Peter can always override it. Follows the sun is the exception: it sets the brightness itself, and the house
# leaves the master at full under it (house.SUN_LEVEL); his own master still goes on top.
# From the research (docs/research/lighting-knowledge.md sections 5 and 9, light-and-colour-research.html part 4):
# - Warm when dim (Kruithof; practice at home levels, about 2400-2700 K): Candle and Soft white are the low,
#   warm ones, so they sit lower than the day curve (level 0.55 and 0.8).
# - Bright by day, dim and warm in the evening (Brown et al. 2022, the sleep consensus: from about three hours
#   before bed, little light at the eye and less blue): the cool whites (Neutral, Cool white, Daylight) ease
#   towards 3000 K late at night, as the day curve itself warms. Bright doesn't: it's for seeing.
# - "Don't make a room too dim for what you're doing" (the solid part of Kruithof): Bright keeps the daytime
#   level all evening.
# - The bulbs (Athom WLED) make these with their real white LEDs (2700 to 6500 K: their colour profile), so they're clean whites;
#   warmer whites (Candle, down to 2200 K, the range every look stays in) come from their colour LEDs plus the
#   warm white, and the light bar and lamps can only mix them from RGB, a little tinted.
WHITES_NAME = {"living": "Through the day", "music": "Through the day"}
WHITE_LOOKS = {
    "whites": {"name": None, "kelvin": None, "level": 1.0,
               "about": "Follows the time of day: bright and neutral by day, warm and low at night"},
    # Follows the real sun where the house is (sun.py, fire.py): brightness and warmth follow the sun's height by
    # day; from sunset the room becomes firelit and burns down to embers through the evening (Peter, 19 Oct 2026).
    "white-sun": {"name": "Follows the sun", "kelvin": None, "level": 1.0, "sun": True,
                  "about": "Brightest and daylight-white round midday, easing down and warmer with the sun. From "
                           "sunset the room is firelit (deep amber-orange, lit low from the lamps, ceilings low) "
                           "and slowly burns down to deep red-orange embers late at night"},
    # Firelight: the same fire Follows the sun lights in the evening (the sconces as torches, the sofa light and the
    # kitchen pair each one flame, the bar a pixel fire), at any hour, at his brightness. Chosen by hand it holds
    # steady as the fire is in the middle of the night (Peter, 24 Oct 2026: "firelight should be steady", "like
    # middle of the night setting"; fire.FIRELIGHT_BURN tunes it); burning down with the evening is a switch on it
    # (fire.set_burn_down), off unless he asks.
    "white-fire": {"name": "Firelight", "kelvin": None, "level": 1.0, "sun": True, "fire": True,
                   "about": "The room firelit at any hour, as the fire is in the middle of the night: low and "
                            "red-orange, lit from the lamps, the sconces burning like torches and the light bar a fire "
                            "on the wall. Steady until you choose another look"},
    "white-candle": {"name": "Candle", "kelvin": 2200, "level": 0.55,
                     "about": "A low, warm glow, like candlelight. Best late in the evening"},
    "white-soft": {"name": "Soft white", "kelvin": 2500, "level": 0.8,
                   "about": "Soft and relaxed, a little warmer than a bulb. Best in the evening"},
    "white-warm": {"name": "Warm white", "kelvin": 2700, "level": 1.0,
                   "about": "Like a classic warm bulb: cosy at any hour"},
    "white-neutral": {"name": "Neutral white", "kelvin": 4000, "level": 1.0, "cool": True,
                      "about": "Clean and natural, for daytime. Eases warmer late at night"},
    "white-cool": {"name": "Cool white", "kelvin": 5000, "level": 1.0, "cool": True,
                   "about": "Crisp and clear, for getting things done by day. Eases warmer late at night"},
    "white-daylight": {"name": "Daylight", "kelvin": 6500, "level": 1.0, "cool": True,
                       "about": "Like the sky on a bright, cloudy day. Eases warmer late at night"},
    "white-bright": {"name": "Bright", "kelvin": 4500, "level": 1.0, "bright": True,
                     "about": "Every light up at the daytime level, any time: for cleaning or finding things"},
}
# The named whites the phone's white picker offers, each a fixed kelvin: the white looks above, less Firelight
# (no kelvin of its own) and Bright (a level, not a colour).
NAMED_WHITES = [(look["name"], look["kelvin"]) for look in WHITE_LOOKS.values() if look["kelvin"] and not look.get("bright")]


EVENING_KELVIN = 3000     # where the cool whites ease to late at night


def late_amount(night: float) -> float:
    """How late it is, 0 until about 20:30 and 1 from 22:30 to 5:00 (from the day curve's night value)."""
    return clamp01((night - 0.7) / 0.22)


def _now_hour() -> float:
    return clock.hour()


def fire_look(pid) -> str | None:
    """The fire a white look burns (fire.look_state): "sun" for Follows the sun, "fire" for Firelight, else None."""
    w = WHITE_LOOKS.get(pid or "")
    if w is None or not w.get("sun"):
        return None
    return "fire" if w.get("fire") else "sun"


def sets_brightness(pid) -> bool:
    """Does this look set the room's brightness itself? Follows the sun does, by the sun's height and the fire
    (Peter, 24 Oct 2026): the house puts no master of its own on top of it."""
    return fire_look(pid) == "sun"


def is_white(pid) -> bool:
    """Is this palette one of the whites?"""
    return pid in WHITE_LOOKS


def level_look(mode: str | None, pid) -> str | None:
    """How the phone shows the brightness with this palette in this mode: "sun" (Follows the sun) or "fire"
    (Firelight), whose levels come from the fire; "level", any other look whose levels are fixed per light (Living
    with any palette, Music over a white): the bar is the lights' real level, and runs past the look's own to
    100% (Peter, 25 Oct and 8 Nov 2026). None: no mode, or Music with colours, whose levels the music sets from moment
    to moment, so the bar is the master."""
    if mode not in ("living", "music") or (mode == "music" and not is_white(pid)):
        return None
    return fire_look(pid) or "level"


def white_name(pid: str, mode: str = "living") -> str:
    look = WHITE_LOOKS.get(pid)
    if look is None:
        return ""
    return look["name"] or WHITES_NAME.get(mode, "Whites")


# Firelight's "about" with its burn-down switch on (fire.set_burn_down), in place of "steady".
FIRE_BURNS_ABOUT = ("The room firelit at any hour, burning down with the evening: a fresh fire after sunset, dimmer and "
                    "redder to embers late at night, rekindled in the morning. Lit from the lamps, the sconces burning "
                    "like torches and the light bar a fire on the wall")


def describe_whites(mode: str) -> list[dict]:
    """The white looks for the phone, in order: id, name, kelvin (None for the one that moves), about, swatches."""
    from .colour import from_kelvin
    out = []
    for pid, w in WHITE_LOOKS.items():
        about = w["about"]
        if w.get("sun"):
            kind = fire_look(pid)
            if kind == "fire" and fire.burn_down():
                about = FIRE_BURNS_ABOUT
            kelvins = ([sun.SUN_WHITES[-1][1], 3400, fire.FIRE_K, 1300, fire.EMBER_K] if kind == "sun"   # day .. embers
                       else [fire.fire_kelvin(fire.firelight_burn())])
            now = round(fire.living(_now_hour(), "wall", DAY_DEFAULTS, look=kind)[1])
            out.append({"id": pid, "name": w["name"], "kelvin": None, "now": now, "about": about,
                        "swatches": ["#%02x%02x%02x" % tuple(round(c) for c in fire.fire_rgb(k)) for k in kelvins]})
            continue
        if w["kelvin"] is None:
            kelvins = [2200, 3200, 4500, 3200]
        else:
            kelvins = [w["kelvin"]]
        out.append({"id": pid, "name": white_name(pid, mode), "kelvin": w["kelvin"], "about": about,
                    "swatches": ["#%02x%02x%02x" % from_kelvin(k).to_rgb(rounded=True) for k in kelvins]})
    return out


@dataclass(frozen=True)                 # read-only: one Target can stand for every light on a mount
class Target:
    on: bool
    brightness: int
    kelvin: int                  # under 2200: a fire colour (fire.fire_rgb), shown from the colour LEDs
    exact: float | None = None   # the unrounded level, where it glides finer than whole percent (the fire)


def clean_day(d: dict | None) -> dict:
    """Living's day settings from the phone or the saved file, each checked."""
    out = dict(DAY_DEFAULTS)
    for k, v in (d or {}).items():
        if k == "overhead":
            out[k] = bool(v)
        elif k in DAY_DEFAULTS and isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = round(clamp01(float(v)), 3)
    return out


def _warmth_span(warmth: float) -> float:
    """How far below the day's neutral white the warmest point goes: 500 K at Neutral, 2500 K (2000 K, candle-warm)
    at the usual 70%, 2700 K (1800 K) at the most."""
    w = clamp01(warmth)
    return lerp(500, 2500, w / 0.7) if w <= 0.7 else lerp(2500, 2700, (w - 0.7) / 0.3)


def day_curve(hour: float, day: dict | None = None) -> tuple[float, float, float]:
    """The room's white (kelvin), level (0-100) and how far into the night it is (0 day .. 1 late night), at
    this hour, for Peter's day settings. Glides between the points of the day."""
    day = clean_day(day) if day is not None else DAY_DEFAULTS
    hour %= 24

    def level(spec):
        if len(spec) == 1:
            return 100 * day[spec[0]]
        lo, hi, t = spec
        return 100 * lerp(day[lo], day[hi], t)

    for (h1, w1, s1), (h2, w2, s2) in zip(DAY, DAY[1:]):
        if h1 <= hour <= h2:
            t = (hour - h1) / (h2 - h1) if h2 > h1 else 0
            t = t * t * (3 - 2 * t)                   # ease in and out, no corners
            warm = lerp(w1, w2, t)
            return NEUTRAL - warm * _warmth_span(day["warmth"]), lerp(level(s1), level(s2), t), warm
    return NEUTRAL - _warmth_span(day["warmth"]), level(DAY[0][2]), 1.0


def day_point(hour: float, day: dict | None = None) -> tuple[float, float]:
    """The room's white (kelvin) and level at this hour."""
    kelvin, lv, _ = day_curve(hour, day)
    return kelvin, lv


def living_white(hour: float, day: dict | None = None, look: str | None = None) -> tuple[float, float, float]:
    """Living's white (kelvin), level (0-100) and how far into the night the lights are layered (0-1), for a white
    look (None or "whites": the day curve as it is)."""
    kelvin, level, night = day_curve(hour, day)
    w = WHITE_LOOKS.get(look or "whites", WHITE_LOOKS["whites"])
    if w.get("bright"):
        day = clean_day(day) if day is not None else DAY_DEFAULTS
        return float(w["kelvin"]), 100 * day["day"], 0.0     # the daytime level all day, every light up
    if w.get("sun"):
        kind = fire_look(look)
        lv, kelvin = fire.living(hour, "wall", day, look=kind)  # the lamps at eye level, which carry the room
        return kelvin, lv, fire.look_state(hour, kind)[1]
    if w["kelvin"] is not None:
        kelvin = float(w["kelvin"])
        if w.get("cool"):
            kelvin = lerp(kelvin, EVENING_KELVIN, late_amount(night))   # less blue before bed (Brown et al. 2022)
    return kelvin, level * w["level"], night


def living_targets(lights: dict[str, str], hour: float, day: dict | None = None,
                   look: str | None = None) -> dict[str, Target]:
    """lights: id -> how it's mounted (ceiling, wall, floor, table). Returns each light's white and level. With
    "overhead" on, the ceilings drop back through the evening and the lamps at eye level carry the room. look:
    a white look (WHITE_LOOKS) when one is chosen."""
    day = clean_day(day) if day is not None else DAY_DEFAULTS
    kind = fire_look(look)
    if kind is not None:
        by_mount = {}                                        # the fire's look is per mount: once for each
        for mount in set(lights.values()):
            lv, k = fire.living(hour, mount, day, day["overhead"], look=kind)
            by_mount[mount] = Target(lv > 0, max(1, round(lv)), round(k), lv)
        return {lid: by_mount[mount] for lid, mount in lights.items()}
    kelvin, level, night = living_white(hour, day, look)
    if not day["overhead"]:
        night = 0.0                                          # every light keeps its daytime share
    out = {}
    for lid, mount in lights.items():
        day_share, night_share = LAYERS.get(mount, (0.8, 1.0))
        lv = level * (day_share + (night_share - day_share) * night)
        out[lid] = Target(lv >= 4, max(1, round(lv)), round(kelvin))
    return out


def describe_living(hour: float, day: dict | None = None, look: str | None = None) -> str:
    w = WHITE_LOOKS.get(look or "")
    if w is not None and w.get("sun"):
        return fire.describe(hour, look=fire_look(look))
    if w is not None and w["kelvin"] is not None:
        if w.get("bright"):
            return f"{w['name']} at {w['kelvin']} K: every light up, whatever the time."
        kelvin = round(living_white(hour, day, look)[0])
        if kelvin != w["kelvin"]:
            return f"{w['name']}, eased to {kelvin} K for late at night: brightness follows the day."
        return f"{w['name']} at {w['kelvin']} K: brightness follows the day."
    kelvin, level = day_point(hour, day)
    feel = ("candle-warm and low" if kelvin < 2300 else "warm and soft" if kelvin < 2800
            else "warm" if kelvin < 3300 else "bright and neutral" if kelvin > 4000 else "bright")
    return f"Following the time of day: {feel} now."


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t
