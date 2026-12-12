"""Living's levels and whites, which the engine (engine.py) builds Living and Music on.

Living follows the sun where the house is (fire.py): bright by day, lower into the evening, a low glow late at
night (research on light and sleep: warm and dim after dark), at the hours the sun sets and rises in each season. Through the evening the
overhead lights drop back first while the lamps at eye level carry the room, as lighting designers layer
a home at night.
"""
from dataclasses import dataclass

from . import clock, fire, sun

# The palettes that are white light (every mode; Music runs the look with the music on top). Follows the sun and
# Firelight move with the sun and the fire; the others are one white each, a colour temperature and a feel:
#   Living: the white stays put while the brightness still follows the sun (fire.room_level: the evening and
#           late-night levels, the ceilings dropping back), times the look's level ("level": Candle is a low glow). Bright is the
#           exception: every light at the daytime level, any time, ceilings up.
# The brightness the house sets (the master) goes on top, as always, so the house still runs the room and
# Peter can always override it. Follows the sun is the exception: it sets the brightness itself, and the house
# leaves the master at full under it (house.SUN_LEVEL); his own master still goes on top.
# From the research (docs/research/lighting-knowledge.md sections 5 and 9, light-and-colour-research.html part 4):
# - Warm when dim (Kruithof; practice at home levels, about 2400-2700 K): Candle and Soft white are the low,
#   warm ones, so they sit lower than the room's level (0.55 and 0.8).
# - Bright by day, dim and warm in the evening (Brown et al. 2022, the sleep consensus: from about three hours
#   before bed, little light at the eye and less blue): the cool whites (Neutral, Cool white, Daylight) ease
#   towards 3000 K as it gets late (fire.lateness), as the fire itself warms the room. Bright doesn't: it's for seeing.
# - "Don't make a room too dim for what you're doing" (the solid part of Kruithof): Bright keeps the daytime
#   level all evening.
# - The bulbs (Athom WLED) make these with their real white LEDs (2700 to 6500 K: their colour profile), so they're clean whites;
#   warmer whites (Candle, down to 2200 K, the range every look stays in) come from their colour LEDs plus the
#   warm white, and the light bar and lamps can only mix them from RGB, a little tinted.
WHITE_LOOKS = {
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


def white_name(pid) -> str:
    look = WHITE_LOOKS.get(pid or "")
    return "" if look is None else look["name"]


# White looks since folded into another (Peter, 11 Dec 2026: "Through the day" is now Follows the sun). A saved
# palette or habit that names one loads as the look it became.
FOLDED_LOOKS = {"whites": "white-sun"}


def saved_look(pid):
    """A palette id from a saved file, with a folded white look as the look it became."""
    return FOLDED_LOOKS.get(pid, pid) if isinstance(pid, str) else pid


# Firelight's "about" with its burn-down switch on (fire.set_burn_down), in place of "steady".
FIRE_BURNS_ABOUT = ("The room firelit at any hour, burning down with the evening: a fresh fire after sunset, dimmer and "
                    "redder to embers late at night, rekindled in the morning. Lit from the lamps, the sconces burning "
                    "like torches and the light bar a fire on the wall")


def describe_whites() -> list[dict]:
    """The white looks for the phone, in order: id, name, kelvin (None for the sun's looks), about, swatches."""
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
            now = round(fire.living(_now_hour(), "wall", fire.LEVELS, look=kind)[1])
            out.append({"id": pid, "name": w["name"], "kelvin": None, "now": now, "about": about,
                        "swatches": ["#%02x%02x%02x" % tuple(round(c) for c in fire.fire_rgb(k)) for k in kelvins]})
            continue
        out.append({"id": pid, "name": w["name"], "kelvin": w["kelvin"], "about": about,
                    "swatches": ["#%02x%02x%02x" % from_kelvin(w["kelvin"]).to_rgb(rounded=True)]})
    return out


@dataclass(frozen=True)                 # read-only: one Target can stand for every light on a mount
class Target:
    on: bool
    brightness: int
    kelvin: int                  # under 2200: a fire colour (fire.fire_rgb), shown from the colour LEDs
    exact: float | None = None   # the unrounded level, where it glides finer than whole percent (the fire)


def living_white(hour: float, day: dict | None = None, look: str | None = None) -> tuple[float, float, float]:
    """Living's white (kelvin), level (0-100, before each light's share) and how late it is (0-1: how far the lights
    are layered into the night), for a white look; None: no white look (Living's colours), at the sun's white."""
    day = fire.clean_levels(day)
    w = WHITE_LOOKS.get(look or "")
    if w is not None and w.get("bright"):
        return float(w["kelvin"]), 100 * day["day"], 0.0     # the daytime level all day, every light up
    if w is not None and w.get("sun"):
        kind = fire_look(look)
        lv, kelvin = fire.living(hour, "wall", day, look=kind)  # the lamps at eye level, which carry the room
        return kelvin, lv, fire.look_state(hour, kind)[1]
    late, level = fire.lateness(hour), fire.room_level(hour, day)
    if w is None:
        return fire.state(hour)[3], level, late
    kelvin = float(w["kelvin"])
    if w.get("cool"):
        kelvin = lerp(kelvin, EVENING_KELVIN, late)          # less blue before bed (Brown et al. 2022)
    return kelvin, level * w["level"], late


def living_targets(lights: dict[str, str], hour: float, day: dict | None = None,
                   look: str | None = None) -> dict[str, Target]:
    """lights: id -> how it's mounted (ceiling, wall, floor, table). Returns each light's white and level. With
    "overhead" on, the ceilings drop back as it gets late and the lamps at eye level carry the room. look: a white
    look (WHITE_LOOKS) when one is chosen."""
    day = fire.clean_levels(day)
    kind = fire_look(look)
    if kind is not None:
        by_mount = {}                                        # the fire's look is per mount: once for each
        for mount in set(lights.values()):
            lv, k = fire.living(hour, mount, day, day["overhead"], look=kind)
            by_mount[mount] = Target(lv > 0, max(1, round(lv)), round(k), lv)
        return {lid: by_mount[mount] for lid, mount in lights.items()}
    kelvin, level, late = living_white(hour, day, look)
    if not day["overhead"]:
        late = 0.0                                           # every light keeps its daytime share
    out = {}
    for lid, mount in lights.items():
        day_share, night_share = fire.LAYERS.get(mount, fire.LAYERS["wall"])
        lv = level * (day_share + (night_share - day_share) * late)
        out[lid] = Target(lv >= 4, max(1, round(lv)), round(kelvin))
    return out


def describe_living(hour: float, day: dict | None = None, look: str | None = None) -> str:
    w = WHITE_LOOKS.get(look or "")
    if w is None:
        return "Your colours, the brightness following the sun."
    if w.get("sun"):
        return fire.describe(hour, look=fire_look(look))
    if w.get("bright"):
        return f"{w['name']} at {w['kelvin']} K: every light up, whatever the time."
    kelvin = round(living_white(hour, day, look)[0])
    if kelvin != w["kelvin"]:
        return f"{w['name']}, eased to {kelvin} K as it gets late: brightness follows the sun."
    return f"{w['name']} at {w['kelvin']} K: brightness follows the sun."


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t
