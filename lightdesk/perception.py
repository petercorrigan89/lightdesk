"""The perception stage: how the eye sees the room's colours, decided here and nowhere else, before each light's
translator (translate.py) turns desk colour into its own LEDs.

- Deep palettes (Deep reds and purples, Velvet night, UV night) stay deep: no soft white tint in quiet parts, no
  paler flash on a hit (a lift in level instead), a lower lightness floor on the strips (deep_amount, Perception).
- The soft tint and the major key's warm tint (SOFT_TINT, MOOD_TINT).
- Lightness floors: a strip's patterns' and the home bar's (LIGHTNESS_FLOOR, HOME_LIGHTNESS_FLOOR). Which floor a
  light takes is the light's own registry flag (the engine's home bar), never its kind.
- Purkinje: saturated reds fade first in dim light, so a dim red is lifted; blues and greens look brighter in dim
  light, so evening out never lifts them when it's dim or late.
- Evening out (Perception.even): a colour's level moved so it gives the palette's average light (EVEN_GAIN).

Colour follows energy (colourplan) decides how even the room is (its amount); this decides what evening out does.
Everything here works in sRGB (0-255) as it always has, so the room's numbers don't move.
"""
from __future__ import annotations

import colorsys
import functools

from .colour import light_output, lightness, mix, paler, to_oklab

SOFT_TINT = (255, 238, 220)      # quiet parts lean towards this soft, slightly warm white (Perception.soft)
MOOD_TINT = (255, 214, 160)      # major keys lean a little warm (Perception.mood)
LIGHTNESS_FLOOR = (0.5, 0.35)    # a strip's patterns' lowest lightness (OKLab): any palette, a deep one
HOME_LIGHTNESS_FLOOR = (0.45, 0.35)   # the home bar's (Living's look along the bar): any palette, a deep one
PURKINJE_BELOW = 25              # Purkinje: a saturated red under this level (0-100) ...
PURKINJE_LIFT = 0.25             # ... is lifted up to this much more, most at the bottom
EVEN_GAIN = (0.4, 2.0)           # even: how far a colour's level may be lowered or raised to give the palette's average light
TINT_STEP = 0.05                 # the soft and warm tints, in steps this size, for the palette's average under them
HIT_STRENGTH = 0.35              # how much of the paler flash's light a deep hit gives, as a power (hit(); PR 4, 3 Dec:
#                                  the strength that puts deep favez's Chill light among the other palettes')
DIM_BELOW = 40.0                 # the room's level (0-100) under which it counts as dim (cool colours not lifted)


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


# --- deep palettes ----------------------------------------------------------------------------------------

def depth(rgbs) -> float:
    """How deep (dark and rich) a palette is, 0-1, from its colours' average Oklab lightness."""
    light = sum(lightness(rgb) for rgb in rgbs) / len(rgbs) if rgbs else 1.0
    return clamp01((0.75 - light) / 0.35)


@functools.lru_cache(maxsize=256)
def _deep(rgbs: tuple) -> float:
    return clamp01((depth(rgbs) - 0.5) / 0.35)


def deep_amount(rgbs) -> float:
    """How far a palette is a deep one (0-1), for keeping it deep: 0 for every palette with depth under 0.5
    (most of them, so they look as before), 1 for Deep reds and purples, Velvet night and UV night."""
    return _deep_of(tuple(map(tuple, rgbs)))


@functools.lru_cache(maxsize=1024)
def _deep_of(rgbs: tuple) -> float:
    """Asked for by every light, many times a second: the palette as it is is the key (quick to make), and the
    answer is the same as before, from the colours rounded to whole steps."""
    return _deep(tuple(tuple(round(c) for c in rgb) for rgb in rgbs))


# --- evening out ------------------------------------------------------------------------------------------

def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def harmonic_mean(xs) -> float:
    """The average light evening out aims at: the one at which raising the darker colours and lowering the brighter ones
    leaves the room's average brightness setting where it was (the mean of the gains is 1). At or under the colours'
    plain and geometric means, so evening out never lifts the room's light."""
    xs = [max(1e-4, x) for x in xs] or [1.0]
    return len(xs) / sum(1 / x for x in xs)


def coolness(rgb) -> float:
    """How much a colour is a blue or a green, 0-1: inside that band of hues (soft at the edges), and clearly coloured
    (full from half saturation; a pale blue counts less)."""
    h, s, _ = colorsys.rgb_to_hsv(*(clamp01(c / 255) for c in rgb))
    band = clamp01((h - 0.17) / 0.06) * clamp01((0.75 - h) / 0.06)       # yellow-green .. blue-violet
    return clamp01(s / 0.5) * band


class Perception:
    """How the eye sees one palette (made once a palette: Engine.perception)."""

    def __init__(self, colours):
        self.colours = tuple(map(tuple, colours))
        self.deep = deep_amount(self.colours)
        self._means: dict = {}       # the palette's average light under the tints (in TINT_STEP steps)

    def soft(self, colour: float, soft: float, tone: float) -> float:
        """How far a quiet part leans to SOFT_TINT (0-1): the vibe's colour dial (0-1), the soft setting and the
        music's tone; none for a deep palette."""
        return (0.65 + (0.35 - 0.65) * colour) * soft * (0.75 + 0.25 * tone) * (1 - self.deep)

    @staticmethod
    def tint(rgb, amount: float):
        """A colour leaning `amount` (soft()) to the soft tint."""
        return mix(rgb, SOFT_TINT, amount)

    @staticmethod
    def mood(rgb, amount: float):
        """A colour leaning `amount` to the major key's warm tint."""
        return mix(rgb, MOOD_TINT, amount)

    def pale(self, flash: float) -> float:
        """An accent's paler flash (0-1), none for a deep palette: it lifts the level instead (hit())."""
        return flash * (1 - self.deep)

    def hit(self, level: float, top: float, flash: float, rgb, model=None) -> float:
        """A deep palette's accent: the colour stays deep and the level gives the hit instead. The paler flash (pale())
        would lift that colour's light on that light model by a ratio, measured (light_output; the 2 Dec hit round
        matched the models' paler lift within 4% on the bar and the bulbs); the hit lifts the level by that ratio to
        the power HIT_STRENGTH, never over top (the room's level). The full ratio overshot (deep favez's Chill came out
        brighter than the other palettes'); HIT_STRENGTH is set from the vibe-on-any-palette measurements so the calm
        vibes give the same light on every palette (Peter's 8%)."""
        share = flash * self.deep
        if share <= 0 or level >= top:
            return level
        light = light_output(rgb, model)
        if light <= 0:
            return level
        return min(top, level * (light_output(paler(rgb, share), model) / light) ** HIT_STRENGTH)

    def lightness(self, rgb, floor=LIGHTNESS_FLOOR) -> float:
        """The OKLab lightness a strip runs its colours at: the colour's own (at most 0.8), not under the floor
        (LIGHTNESS_FLOOR for the patterns, HOME_LIGHTNESS_FLOOR for the home bar; lower for a deep palette)."""
        lo, deep_lo = floor
        return max(lo + (deep_lo - lo) * self.deep, min(0.8, to_oklab(rgb)[0]))

    @staticmethod
    def purkinje(rgb, level: float, lifted: float = 1.0) -> float:
        """A light's level (0-100) with a dim saturated red lifted (Purkinje), less `lifted`, the lift evening out
        has given it already (so never twice)."""
        h, s, _ = colorsys.rgb_to_hsv(*(max(0.0, min(1.0, c / 255)) for c in rgb))
        if 0 < level < PURKINJE_BELOW and s > 0.5 and (h < 0.08 or h > 0.92):
            return level * max(1.0, (1 + PURKINJE_LIFT * (1 - level / PURKINJE_BELOW)) / max(1.0, lifted))
        return level

    def even(self, rgb, evenness: float, tints: tuple[float, float], room_level: float, late: float | None,
             model=None) -> float:
        """How much this colour's level is raised or lowered to give the palette's average light, as far as the room
        is even (evenness: 1 - colour follows energy's contrast); 1 when it's all contrast. rgb is the colour as
        sent, after the soft and warm tints (tints: how far, each); the average is the palette's under the same tints
        (in steps), so a tint that already lightens the darker colours isn't made up for twice. A blue or green is
        never lifted when the room is dim (its level under DIM_BELOW) or it was late when the show started (late:
        how late, latched by the plan; None before it starts). model: the light's output stage, so light is judged as
        that light gives it (colour.light_output); the average is its own too."""
        if evenness <= 0.001 or len(self.colours) < 2:
            return 1.0
        soft = round(float(tints[0] / TINT_STEP)) * TINT_STEP      # (float: the same whole, ties to even, quicker)
        warm = round(float(tints[1] / TINT_STEP)) * TINT_STEP
        key = (soft, warm, getattr(model, "light_key", None))
        mean = self._means.get(key)
        if mean is None:
            light = [light_output(mix(mix(c, SOFT_TINT, soft), MOOD_TINT, warm) if soft or warm else c, model)
                     for c in self.colours]
            mean = self._means[key] = harmonic_mean(light)
        dim = max(late or 0.0, clamp01((DIM_BELOW - room_level) / 30))
        up = lerp(EVEN_GAIN[1], 1.0, coolness(rgb) * dim)
        gain = max(EVEN_GAIN[0], min(up, mean / max(1e-4, light_output(rgb, model))))
        return gain ** evenness
