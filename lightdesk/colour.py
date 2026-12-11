"""Colour maths and colour names shared by the drivers and the web page."""
import functools
import colorsys
import math

import numpy as np

# Hue name boundaries (degrees). Each name covers hues from its value up to the next one.
HUE_NAMES = [
    (0, "Red"), (15, "Vermilion"), (25, "Orange"), (40, "Amber"), (52, "Yellow"),
    (70, "Lime"), (95, "Green"), (140, "Mint"), (165, "Cyan"), (190, "Sky blue"),
    (215, "Blue"), (245, "Indigo"), (265, "Violet"), (285, "Purple"), (305, "Magenta"),
    (325, "Pink"), (345, "Red"),
]


# How pale a colour reads (saturation 0-100): below "white" it's a white, below "pale" Pale x, below "soft" Soft x.
SATURATION_NAMES = {"white": 8, "pale": 35, "soft": 65}
# White name boundaries (kelvin), the same way round as HUE_NAMES: each name from its value up to the next one.
WHITE_NAMES = [(0, "Candle"), (2500, "Warm white"), (3200, "Neutral white"), (4500, "Cool white"), (5800, "Daylight")]


def _named(value: float, table) -> str:
    name = table[0][1]
    for start, n in table:
        if value >= start:
            name = n
    return name


def hue_name(hue: float, sat: float) -> str:
    """A plain-English name for a hue (0–360) at a saturation (0–100)."""
    if sat < SATURATION_NAMES["white"]:
        return "White"
    name = _named(hue % 360, HUE_NAMES)
    if sat < SATURATION_NAMES["pale"]:
        return f"Pale {name.lower()}"
    if sat < SATURATION_NAMES["soft"]:
        return f"Soft {name.lower()}"
    return name


def white_name(kelvin: int) -> str:
    return _named(kelvin, WHITE_NAMES)


# A white light's colour temperature: the white a light shows when it's asked for a white without a kelvin, and the
# range the phone's white slider offers (and the desk keeps a chosen white to). One place, so a white with no kelvin
# looks the same on every light and every path.
WHITE_DEFAULT_KELVIN = 2700
WHITE_KELVIN_RANGE = (2200, 6500)
WHITE_KELVIN_STEP = 50

# The phone's quick colour buttons: name, hue (degrees), saturation (0-100).
COLOUR_PRESETS = [
    ("Red", 0, 100), ("Orange", 28, 100), ("Amber", 40, 100), ("Yellow", 55, 100),
    ("Green", 120, 100), ("Cyan", 180, 100), ("Blue", 225, 100), ("Purple", 285, 100),
    ("Magenta", 310, 100), ("Pink", 335, 60), ("Pale blue", 210, 30), ("Peach", 25, 40),
]


def clamp_white(kelvin: float) -> int:
    """A chosen white, kept to the range the phone offers."""
    lo, hi = WHITE_KELVIN_RANGE
    return max(lo, min(hi, round(float(kelvin))))


def contract(white_presets) -> dict:
    """The colour contract both phone apps read instead of keeping their own copies: the names (so a colour is
    named live while you drag), the white slider's range, and the quick buttons, each with its swatch (swatch(): the
    colour the desk drives a light with for it). white_presets: [(name, kelvin)], the desk's named whites."""
    lo, hi = WHITE_KELVIN_RANGE
    return {"hueNames": HUE_NAMES, "saturationNames": SATURATION_NAMES, "whiteNames": WHITE_NAMES,
            "white": {"min": lo, "max": hi, "step": WHITE_KELVIN_STEP, "default": WHITE_DEFAULT_KELVIN},
            "colourPresets": [[n, h, s, swatch(hs_to_rgb(h, s))] for n, h, s in COLOUR_PRESETS],
            "whitePresets": [[n, k, swatch(from_kelvin(k).to_rgb())] for n, k in white_presets]}


def swatch(rgb) -> str:
    """The one way a colour the desk drives a light with becomes a screen swatch (#rrggbb): the page's, the phone's
    and the live view's swatches all come from here, so a swatch is exactly what the light is sent."""
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(c))) for c in rgb)


def hs_to_rgb(hue: float, sat: float) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb((hue % 360) / 360, max(0, min(100, sat)) / 100, 1.0)
    return round(r * 255), round(g * 255), round(b * 255)


def rgb_to_hs(r: float, g: float, b: float) -> tuple[float, float]:
    """A colour's hue (degrees) and saturation (0-100)."""
    h, s, _ = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    return h * 360, s * 100


# --- Desk colour: one real-world colour and brightness, before any light's translator ---------------------------
# CIE XYZ (D65), Y = 1 at full light. The desk's numbers today are the bar's RGB (0-255, as light: the bar shows them
# as they are, so they're linear), its primaries taken as sRGB's: the exact sRGB-linear matrix turns one into the
# other and back, so a desk colour is today's numbers, unchanged. A white keeps its kelvin beside its colour
# (white_k) until each light's white comes from XYZ (PR 4).

_RGB_TO_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                        [0.2126729, 0.7151522, 0.0721750],
                        [0.0193339, 0.1191920, 0.9503041]])
_XYZ_TO_RGB = np.linalg.inv(_RGB_TO_XYZ)


# Both ways as the same sums, in the same order, done the same way for one colour (plain Python floats: a light of
# one colour, DeskColour) and for many (numpy, a column at a time): each multiply and add is one IEEE double
# operation either way, so the two give exactly the same numbers (tests/test_colour_scalar.py). A matrix product
# (@) may sum in another order, or fused, and so differ in the last bit; numpy's overhead on three numbers cost
# more than the sums themselves (a Raspberry Pi 3's tick, 5 Dec).
_TO_XYZ = _RGB_TO_XYZ.T / 255.0             # row k: what input channel k adds to each output channel
_TO_RGB = _XYZ_TO_RGB.T * 255.0
(_X0, _Y0, _Z0), (_X1, _Y1, _Z1), (_X2, _Y2, _Z2) = _TO_XYZ.tolist()
(_R0, _G0, _B0), (_R1, _G1, _B1), (_R2, _G2, _B2) = _TO_RGB.tolist()
_SETTLE = 1e9                               # rgb's settling: to 1e-9 (see rgb_many)
_ROUNDABLE = 2.0 ** 52                      # past this a double is a whole number already (and inf, nan stay as is)


def times(rows: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Rows (n x 3) through a 3 x 3 matrix whose row k is what input channel k adds, summed in channel order: the
    order a colour worked out on its own sums in, so one colour and many give exactly the same numbers."""
    return rows[:, 0:1] * m[0] + rows[:, 1:2] * m[1] + rows[:, 2:3] * m[2]


def xyz_many(rgb) -> np.ndarray:
    """Bar RGB (n x 3, 0-255, as light) as desk colour (n x 3, XYZ)."""
    return times(np.asarray(rgb, dtype=float).reshape(-1, 3), _TO_XYZ)


def rgb_many(xyz) -> np.ndarray:
    """Desk colour (n x 3, XYZ) as bar RGB (n x 3, 0-255, as light, unrounded and unclipped). The matrices' round
    trip is exact to about 1e-13; settling it at 1e-9 gives today's numbers back exactly (255 stays 255)."""
    return np.round(times(np.asarray(xyz, dtype=float).reshape(-1, 3), _TO_RGB), 9) + 0.0


def xyz_one(r: float, g: float, b: float) -> tuple[float, float, float]:
    """xyz_many for one colour, as plain floats: exactly its numbers."""
    return (r * _X0 + g * _X1 + b * _X2, r * _Y0 + g * _Y1 + b * _Y2, r * _Z0 + g * _Z1 + b * _Z2)


def round_whole(v: float) -> float:
    """A plain float to the nearest whole, ties to even, as numpy rounds (np.round's middle step); inf, nan and
    anything already whole past 2**52 stay as they are. The one copy: _settle and engine.hundredths use it."""
    return float(round(v)) if -_ROUNDABLE < v < _ROUNDABLE else v


def _settle(v: float) -> float:
    """np.round(v, 9) + 0.0, for one float: numpy's own steps (times 1e9, to the nearest whole, ties to even, back),
    and no negative nought."""
    return round_whole(v * _SETTLE) / _SETTLE + 0.0


def rgb_one(x: float, y: float, z: float) -> tuple[float, float, float]:
    """rgb_many for one colour, as plain floats: exactly its numbers."""
    return (_settle(x * _R0 + y * _R1 + z * _R2), _settle(x * _G0 + y * _G1 + z * _G2),
            _settle(x * _B0 + y * _B1 + z * _B2))


def as_three(v) -> tuple | None:
    """v as three plain floats, if it's a tuple or list of three numbers (one colour); else None (numpy's way)."""
    if type(v) in (tuple, list) and len(v) == 3:
        a, b, c = v
        if type(a) is float and type(b) is float and type(c) is float:
            return v if type(v) is tuple else tuple(v)
        try:
            return (float(a), float(b), float(c))
        except TypeError:
            return None
    return None


class DeskColour:
    """One colour as light: XYZ (D65, Y = 1 at full), and for a white its kelvin (white_k)."""
    __slots__ = ("xyz", "white_k")

    def __init__(self, xyz, white_k: float | None = None):
        three = as_three(xyz)
        self.xyz = three if three is not None else tuple(float(v) for v in np.asarray(xyz, dtype=float).reshape(3))
        self.white_k = None if white_k is None else float(white_k)

    @classmethod
    def from_rgb(cls, rgb, white_k: float | None = None) -> "DeskColour":
        three = as_three(rgb)
        return cls(xyz_one(*three) if three is not None else xyz_many(rgb)[0], white_k)

    def to_rgb(self, rounded: bool = False) -> tuple:
        """As the bar's RGB (0-255, as light): today's numbers, unrounded, or in whole levels."""
        rgb = rgb_one(*self.xyz)
        return tuple(int(round(c)) for c in rgb) if rounded else rgb

    @property
    def light(self) -> float:
        """Its light, Y (1 = full)."""
        return self.xyz[1]

    def __eq__(self, other) -> bool:
        return isinstance(other, DeskColour) and (self.xyz, self.white_k) == (other.xyz, other.white_k)

    def __hash__(self) -> int:
        return hash((self.xyz, self.white_k))

    def __repr__(self) -> str:
        return f"DeskColour({self.xyz}, white_k={self.white_k})"


def from_kelvin(kelvin: float) -> DeskColour:
    """A white at this kelvin, at full, as desk colour (Tanner Helland's curve fit for its colour), its kelvin kept.
    Unrounded: whatever works on the colour further rounds once, at the wire, so warmer never comes out with more
    green or blue to red than cooler."""
    return DeskColour.from_rgb(_kelvin_curve(kelvin), white_k=kelvin)


@functools.lru_cache(maxsize=1024)
def white_swatch(kelvin: float) -> str:
    """The swatch of a white at this kelvin (swatch of from_kelvin), kept per kelvin: the phone's state shows one per
    light and look on every update, and there are only so many kelvins."""
    return swatch(from_kelvin(kelvin).to_rgb())


def _kelvin_curve(kelvin: float) -> tuple[float, float, float]:
    t = max(1000, min(40000, kelvin)) / 100
    if t <= 66:
        r = 255
        g = 99.4708025861 * math.log(t) - 161.1195681661
        b = 0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307
    else:
        r = 329.698727446 * ((t - 60) ** -0.1332047592)
        g = 288.1221695283 * ((t - 60) ** -0.0755148492)
        b = 255
    clamp = lambda v: float(max(0.0, min(255.0, v)))  # noqa: E731
    return clamp(r), clamp(g), clamp(b)


# --- Oklab: blending colours the way the eye sees them ------------------------------------------
# Mixing in plain RGB passes through muddy grey or brown (blue to yellow goes grey). Oklab (Björn
# Ottosson, 2020) is a perceptual colour space: a straight line in it looks like an even, clean blend.

def _lin(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _srgb(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return 255 * (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055)


def to_oklab(rgb) -> tuple[float, float, float]:
    return _to_oklab(tuple(rgb))


@functools.lru_cache(maxsize=4096)
def _to_oklab(rgb: tuple) -> tuple[float, float, float]:
    """Cached: the bar blends between the same few palette colours for every LED, 40 times a second."""
    r, g, b = (_lin(c) for c in rgb)
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def from_oklab(lab) -> tuple[float, float, float]:
    L, a, b = lab
    l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (_srgb(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
            _srgb(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
            _srgb(-0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s))


def mix(a, b, t: float) -> tuple[float, float, float]:
    """The colour t of the way (0-1) from a to b, blended in Oklab so the middle stays clean."""
    if t <= 0:
        return tuple(float(c) for c in a)
    if t >= 1:
        return tuple(float(c) for c in b)
    la, lb = to_oklab(a), to_oklab(b)
    return from_oklab(tuple(x + (y - x) * t for x, y in zip(la, lb)))


def paler(rgb, amount: float) -> tuple[float, float, float]:
    """The colour lifted towards a paler version of itself (0-1): lighter and softer, the same hue, never white.
    For a hit that flashes the colour, not the classic white strobe (Peter likes flashes when they fit, hates
    that): at full the lightness goes half way to white and the colour keeps half its strength."""
    if amount <= 0:
        return tuple(float(c) for c in rgb)
    L, a, b = to_oklab(rgb)
    return mix(rgb, from_oklab((L + (1 - L) * 0.5, a * 0.5, b * 0.5)), min(1.0, amount))


def gradient(colours, x: float, loop: bool = True):
    """A point x (0-1) along a palette treated as a smooth gradient (looping back to the start)."""
    n = len(colours)
    if n == 1:
        return tuple(float(c) for c in colours[0])
    span = n if loop else n - 1
    p = (x % 1.0 if loop else max(0.0, min(1.0, x))) * span
    i = int(p) % n
    return mix(colours[i], colours[(i + 1) % n if loop else min(i + 1, n - 1)], p - int(p))


def lightness(rgb) -> float:
    """Perceived lightness (Oklab L, 0-1)."""
    return to_oklab(rgb)[0]


_GIVES: dict = {}


def light_output(rgb, model=None) -> float:
    """How much light a colour (the desk's red, green and blue, 0-255 as light) gives at full, 0-1 (white at full is
    1). A light's light is this times its level, so two colours at levels in the inverse ratio of this look equally
    bright on it. On a light model (its translator, translate.for_light) it's that model's measured LEDs as they show
    the colour (model.gives: the bar and the bulbs differ, deep colours most); without one, the reference light's
    (profiles.reference(): the bar, whose colours are what the desk means by a colour). The one measure of a colour's
    light: the vibes, the roles, the hit and the tests all ask it."""
    if model is None:
        from .profiles import reference          # (late: profiles builds on the drivers, which build on this module)
        model = reference()
    # Worked out from the colour rounded to a thousandth (of 255), and kept by that: the answer is the rounded colour's
    # own, the same whatever ran before (keyed by the rounded colour but worked out from whichever near neighbour came
    # first, the light depended on history: two desks in one process differed by 1e-8, 5 Dec), and Living's slow
    # drift still finds what it worked out (kept by the exact colour, a Living-to-Music run missed 9.3 colours a frame,
    # not 4.4, at ~0.15 ms each on the PC). A thousandth of 255 is far under any light's step (a wire step is 1).
    q = tuple(round(float(c), 3) for c in rgb)
    key = (model.light_key, *q)
    got = _GIVES.get(key)
    if got is None:
        if len(_GIVES) > 4096:                        # (colours glide: keep the cache to the recent ones)
            _GIVES.clear()
        got = _GIVES[key] = model.gives(q)
    return got



def light_many(rgb, model=None) -> np.ndarray:
    """light_output for rows of colours (n x 3) at once: worked out together, not cached, on a model that can (a
    strip's gives_many: a palette's colours measured in one step), and colour by colour through light_output on one
    that can't (a bulb). Rounded to a thousandth (of 255) as light_output rounds, so a colour gives the same light
    whichever way it is measured."""
    if model is None:
        from .profiles import reference
        model = reference()
    rows = np.round(np.asarray(rgb, dtype=float).reshape(-1, 3), 3)
    many = getattr(model, "gives_many", None)
    if many is not None:
        return many(rows)
    return np.array([light_output(tuple(r), model) for r in rows], dtype=float)


def with_lightness(rgb, L: float) -> tuple[float, float, float]:
    """The same colour at a chosen perceived lightness (for equal-brightness shimmer).

    The colour is scaled as it is, the same mix of red, green and blue in linear light (which scales Oklab
    lightness by the cube root), so it keeps its purity: holding Oklab's a and b and raising L instead added
    white, and lifted wine went dusty pink, oxblood salmon and deep purple lilac. Only when the light's
    brightest channel is already full is white added (in Oklab) for the rest of the way."""
    L0 = to_oklab(rgb)[0]
    src = [_lin(c) for c in rgb]
    if L0 <= 1e-6 or max(src) <= 0:
        return from_oklab((L, 0.0, 0.0))
    k = min((L / L0) ** 3, 1 / max(src))
    scaled = tuple(_srgb(c * k) for c in src)
    if L <= L0 * k ** (1 / 3) + 1e-6:
        return scaled
    _, a, b = to_oklab(tuple(round(c) for c in scaled))
    lo, hi = 0.0, 1.0                     # as little white as gets there: the most colour that fits at L
    for _ in range(12):
        t = (lo + hi) / 2
        lo, hi = (t, hi) if _fits((L, a * t, b * t)) else (lo, t)
    return from_oklab((L, a * lo, b * lo))


def _fits(lab) -> bool:
    """Whether an Oklab colour is one an RGB light can show (no channel below 0 or above full)."""
    L, a, b = lab
    l, m, s = ((L + 0.3963377774 * a + 0.2158037573 * b) ** 3, (L - 0.1055613458 * a - 0.0638541728 * b) ** 3,
               (L - 0.0894841775 * a - 1.2914855480 * b) ** 3)
    return all(-1e-4 <= c <= 1 + 1e-4 for c in (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
                                                -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
                                                -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s))


# --- The same maths for many colours at once (numpy) ------------------------------------------------
# The light bar draws 108 LEDs 40 times a second: one at a time in plain Python that filled a Raspberry Pi 3's
# core. These do the whole bar in one go with the same formulas, step for step, so the colours come out the
# same (to the last bit, or a hair's breadth from a different rounding inside the maths library). Each takes
# and gives arrays of shape (n, 3).

def lin_many(rgb: np.ndarray) -> np.ndarray:
    c = np.asarray(rgb, dtype=float) / 255
    return np.where(c <= 0.04045, c / 12.92, ((np.maximum(c, 0.04045) + 0.055) / 1.055) ** 2.4)


def srgb_many(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0.0, 1.0)
    return 255 * np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)


# Oklab's four matrices (the same numbers as to_oklab and from_oklab above), for whole arrays of colours.
_RGB_TO_LMS = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
                        [0.0883024619, 0.2817188376, 0.6299787005]])
_LMS_TO_LAB = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
                        [0.0259040371, 0.7827717662, -0.8086757660]])
_LAB_TO_LMS = np.array([[1.0, 0.3963377774, 0.2158037573], [1.0, -0.1055613458, -0.0638541728],
                        [1.0, -0.0894841775, -1.2914855480]])
_LMS_TO_RGB = np.array([[4.0767416621, -3.3077115913, 0.2309699292], [-1.2684380046, 2.6097574011, -0.3413193965],
                        [-0.0041960863, -0.7034186147, 1.7076147010]])


def to_oklab_many(rgb) -> np.ndarray:
    return np.cbrt(lin_many(rgb) @ _RGB_TO_LMS.T) @ _LMS_TO_LAB.T


def _linear_many(lab: np.ndarray) -> np.ndarray:
    lms = lab @ _LAB_TO_LMS.T
    return (lms * lms * lms) @ _LMS_TO_RGB.T


def from_oklab_many(lab: np.ndarray) -> np.ndarray:
    return srgb_many(_linear_many(np.asarray(lab, dtype=float)))


def mix_many(la: np.ndarray, lb: np.ndarray, a: np.ndarray, b: np.ndarray, t: np.ndarray) -> np.ndarray:
    """mix() for many pairs: la/lb are the colours a/b already in Oklab. t at or below 0 gives a exactly, at or
    above 1 gives b exactly, as mix() does."""
    t = np.asarray(t, dtype=float)
    out = from_oklab_many(la + (lb - la) * t[:, None])
    out = np.where((t <= 0)[:, None], a, out)
    return np.where((t >= 1)[:, None], b, out)


def with_lightness_many(rgb: np.ndarray, L: float) -> np.ndarray:
    """with_lightness() for many colours at once, the same steps (including the 12-step search for how much
    white to add when a colour is already at full)."""
    rgb = np.asarray(rgb, dtype=float)
    lab0 = to_oklab_many(rgb)
    L0 = lab0[:, 0]
    src = lin_many(rgb)
    top = src.max(axis=1)
    dark = (L0 <= 1e-6) | (top <= 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        k = np.minimum((L / np.where(dark, 1.0, L0)) ** 3, 1 / np.where(dark, 1.0, top))
        reach = L0 * k ** (1 / 3) + 1e-6
    scaled = srgb_many(src * k[:, None])
    out = scaled
    more = ~dark & (L > reach)
    if more.any():
        lab = to_oklab_many(np.round(scaled[more]))
        # The search for the most colour that fits at L, all these colours at once: t of the way from grey at L
        # to the colour, halving the step 12 times (as _fits does it, one colour at a time).
        chroma = lab[:, 1:] @ _LAB_TO_LMS[:, 1:].T          # each cone's share from the colour, at t = 1
        lo, step = np.zeros(len(lab)), 0.5
        for _ in range(12):
            t = lo + step
            lms = L + t[:, None] * chroma
            lin = (lms * lms * lms) @ _LMS_TO_RGB.T
            lo = np.where((np.abs(lin - 0.5) <= 0.5 + 1e-4).all(axis=1), t, lo)
            step /= 2
        out = out.copy()
        out[more] = from_oklab_many(np.stack((np.full(len(lab), L), lab[:, 1] * lo, lab[:, 2] * lo), axis=-1))
    if dark.any():
        out = np.where(dark[:, None], np.asarray(from_oklab((L, 0.0, 0.0))), out)
    return out


def gradient_many(colours, x: np.ndarray) -> np.ndarray:
    """gradient() (looping) at many points at once."""
    n = len(colours)
    x = np.asarray(x, dtype=float)
    if n == 1:
        return np.tile(np.asarray(colours[0], dtype=float), (len(x), 1))
    cols = np.asarray(colours, dtype=float)
    labs = to_oklab_many(cols)
    p = np.mod(x, 1.0) * n
    whole = np.floor(p)
    i = whole.astype(int) % n
    j = (i + 1) % n
    return mix_many(labs[i], labs[j], cols[i], cols[j], p - whole)
