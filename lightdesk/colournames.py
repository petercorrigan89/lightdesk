"""Colour names: every name the desk knows a colour by, and the one way a name becomes a colour (resolve).

A name is looked up in the colour library (COLOURS: theatre gels and plain names, with gels.py's fuller range),
then Peter's own colours (custom: name -> RGB, from palettes.json), then the white looks (scenes.WHITE_LOOKS, as
their kelvin). A name none of them knows raises UnknownColour: the caller logs it and shows NIGHT_SAFE, never a
silent white.
"""
from __future__ import annotations

from .colour import DeskColour, from_kelvin
from .gels import MORE_COLOURS
from .scenes import NAMED_WHITES

# --- colour library --------------------------------------------------------------------------
# Theatre-gel names (Lee Filters numbers) where they fit; RGB values are our approximations for
# RGB LEDs, not measured matches. Others are plain descriptive names.
COLOURS: dict[str, tuple[int, int, int]] = {
    "Primary Red (L106)": (255, 20, 20),
    "Medium Red (L027)": (220, 0, 30),
    "Dark Magenta (L046)": (190, 0, 90),
    "Orange (L105)": (255, 140, 0),
    "Golden Amber (L134)": (255, 160, 60),
    "Rust (L777)": (200, 70, 10),
    "Just Blue (L079)": (40, 90, 255),
    "Berry Blue (L721)": (40, 60, 220),
    "Deep Blue (L120)": (20, 30, 200),
    "Congo Blue (L181)": (60, 0, 160),
    "Dark Lavender (L180)": (120, 60, 255),
    "Pale Violet (L142)": (170, 140, 255),
    "Mauve (L126)": (230, 40, 140),
    "Follies Pink (L328)": (255, 40, 170),
    "Bright Pink (L128)": (255, 60, 150),
    "Medium Blue-Green (L116)": (0, 160, 140),
    "Dark Green (L124)": (0, 140, 60),
    "Moss Green (L089)": (110, 160, 30),
    "Candle": from_kelvin(2200).to_rgb(rounded=True),
    "Warm white": from_kelvin(2700).to_rgb(rounded=True),
    "Daylight": from_kelvin(6500).to_rgb(rounded=True),
    "Moonlight": (190, 210, 255),
    "Ice blue": (170, 210, 255),
    "Peach": (255, 170, 120),
    "Ember": (255, 60, 0),
    "Gold": (255, 190, 40),
    "Coral": (255, 100, 80),
    "Teal": (0, 200, 180),
    "Violet": (140, 60, 255),
    "Yellow": (255, 230, 0),
    "Green": (0, 255, 60),
    "Cyan": (0, 230, 255),
    "Rose": (255, 70, 110),
    "Plum": (140, 20, 90),
    # Designed in Oklab for the "Light and colour" palettes: sets of different hues at the same perceived
    # lightness (equal-lightness colour shimmers; see docs/research/light-and-colour-research.html).
    "Apricot": (246, 171, 107),      # lightness 0.80
    "Aqua": (68, 214, 214),          # 0.80
    "Salmon": (241, 159, 145),       # 0.78
    "Sage": (157, 196, 148),         # 0.78
    "Glow orange": (246, 127, 47),   # 0.72
    "Ochre": (207, 154, 53),         # 0.72
    "Azure": (75, 174, 237),         # 0.72
    "Magenta glow": (215, 47, 146),  # 0.60
    "Soft coral": (241, 114, 96),    # 0.70
    "Honey": (244, 164, 55),         # 0.78
    "Pale gold": (241, 213, 137),    # 0.88
    "Deep amber": (218, 114, 13),    # 0.66
    "Night teal": (0, 99, 104),      # 0.45
    "Deep teal": (0, 132, 126),      # 0.55
    "Warm umber": (168, 90, 40),     # 0.55
    # Purples and deep reds. Purples on LEDs are red plus blue with no green; "deep" means pure (the third
    # channel at or near zero) with the values held lower, so they stay rich rather than black. Named so
    # each can be told apart by name alone, darkest to lightest: Deep Purple, Grape, Medium Purple,
    # Amethyst (lighter, softer) and Orchid (light, pinkish); then the red-purples Fuchsia and Wine; then
    # the deep reds Burgundy, Deep rose, Crimson, Blood Red and Oxblood (the darkest, a little brown).
    "Deep Purple (L797)": (95, 0, 190),     # hue 270, lightness 0.43
    "Grape": (110, 0, 140),                 # hue 287, 0.40
    "Medium Purple (L049)": (150, 0, 230),  # hue 279, 0.53
    "Amethyst": (160, 70, 235),             # hue 273, 0.59
    "Orchid": (215, 70, 215),               # hue 300, 0.65
    "Fuchsia": (210, 0, 175),               # hue 310, 0.59
    "Wine": (120, 0, 80),                   # hue 320, 0.38
    "Burgundy": (125, 0, 45),               # hue 338, 0.38
    "Deep rose": (185, 15, 75),             # hue 339, 0.51
    "Crimson": (195, 0, 40),                # hue 348, 0.52
    "Blood Red (L789)": (150, 0, 8),        # hue 357, 0.42
    "Oxblood": (105, 10, 12),               # hue 359, 0.33
}
COLOURS.update(MORE_COLOURS)       # the fuller gel range, tints and deep shades round the wheel (gels.py)

WHITE_LOOK_KELVIN = dict(NAMED_WHITES)     # the white looks' names -> kelvin

# The night-safe default: a dim, warm amber and a soft warm white (never a bright or cool white), for a name or a
# palette the desk can't find.
NIGHT_SAFE = ((255, 170, 90), (255, 214, 160))


class UnknownColour(KeyError):
    """A colour name the desk doesn't know."""


def _rgb(name, custom) -> tuple | None:
    if not isinstance(name, str):
        return None
    return COLOURS.get(name) or (custom or {}).get(name)


def known(name, custom=None) -> bool:
    """Whether resolve() knows this name."""
    return _rgb(name, custom) is not None or (isinstance(name, str) and name in WHITE_LOOK_KELVIN)


def resolve(name, custom=None) -> DeskColour:
    """A colour by its name, as desk colour: the library's, then Peter's own (custom: name -> RGB), then a white
    look's (by its kelvin). UnknownColour if none has it."""
    rgb = _rgb(name, custom)
    if rgb is not None:
        return DeskColour.from_rgb(rgb)
    if isinstance(name, str) and name in WHITE_LOOK_KELVIN:
        return from_kelvin(WHITE_LOOK_KELVIN[name])
    raise UnknownColour(name)
