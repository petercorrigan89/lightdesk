"""How a light's own LEDs show the desk's colours: its colour profile (lightdesk/colour_profiles.json, one preset per
kind of hardware, named by each light's "colour_profile" in lights.json). The presets are measured hardware data, so
they ship with the code (PROFILES): lights.json is each house's own file, which a deploy never overwrites, so presets
kept there never reached the Pi (26 Nov). The desk sends every light the same colour and white; the
LEDs differ (the bar's WS2812s against the Athom bulbs' PWM LEDs), so the same numbers look different. The bar is the
reference: what the desk means by a colour is what the bar shows, and a profile turns that into what another light's
LEDs need to look the same. A light with no profile is sent the desk's numbers as they are.

A preset has any of:
  matrix       three rows of three: the colour LEDs' red, green and blue for the desk's red, green and blue (a 3x3
               matrix on the linear values, the result kept to 0-255). The LEDs' primaries differ in colour, not only
               in strength, so it's a matrix, not three gains: the Athom bulbs' red LED is deeper than the bar's, so
               a little green goes in with red (its green row's first number above 0), and their green LED is much
               stronger, so green comes down (calibration 20261202). Small negative numbers are allowed (a colour
               past what the LEDs can show): what would go below 0 is sent as 0.
  whites       rows of [kelvin, red, green, blue]: the colour LEDs' levels that show each kelvin truly (the bar's:
               its RGB whites made from the desk's curve read colder than true kelvin, and a little pink), warmest
               first from 1900 K; whites on the desk's curve are moved onto them, nothing else, by the strip's translator
               (translate.StripTranslator.whites), which only a strip runs.
  white_near   with whites: [full, none], green to red this far off the desk's curve: full correction up to the
               first, none past the second, so the show's colours keep their own colour.
  white_fire   with whites: [none, full] in kelvin: green's correction handed over across them, so firelight is left
               as it is.
  white_leds   [warm, cool]: the kelvin of the white LEDs themselves, warmest and coldest. A white between them is
               shared out between the two in mired (1,000,000 / kelvin), the scale on which mixing two whites moves
               evenly, so the mix shows the kelvin asked for. Without it, a white's share runs straight in kelvin
               across the desk's WHITE_RANGE, as WLED's CCT is set out.
  leds         {"red": [X, Y, Z], "green": ..., "blue": ..., "warm": ..., "cool": ...}: what each LED gives at 255,
               measured (CIE XYZ, any one scale for all five: the camera's in calibration 20261125). With it, a white
               warmer than the warm white LEDs is mixed from them (warm_white below); without it, it stays at theirs.
  channels     the light's colour channels by name, in the order they go on the wire: ["red", "green", "blue"]
               for the bar, the five LED_NAMES for the bulbs, ["red", "green", "blue", "white"] for an RGBW strip.
               The light registry (profiles.py) checks them against what the light's driver can send.
  white_channel  with a "white" channel: [red, green, blue], its white LED at 255 as the colour LEDs (the levels
               giving the same light and colour, as colour() gives them). translate.StripTranslator then takes the
               least drive: as much of a colour as the white LED can carry goes to it, so long as that's less drive;
               the colour and its light stay the same. Without it the white LED stays dark.
  white_pastel with white_channel: [full, none], how far from white (1 less the share of its light the white LED
               can carry) the white LED is used: fully up to the first, none past the second, eased between. Default
               WHITE_PASTEL: whites and pastels (Peter's call, open: whites only, or wherever it saves drive).
The translators apply each light's profile, in one place: translate.py, one translator per profile kind, turning desk
colour into that light's own LED levels. The drivers only put those levels on the wire.
"""
from __future__ import annotations

import functools
import logging
import math
from bisect import bisect_left
from dataclasses import dataclass
from itertools import combinations

import numpy as np

from . import fire
from .colour import from_kelvin, times

log = logging.getLogger("lightdesk")

MATRIX_LIMIT = 4.0               # largest size of a matrix entry (a typo like 100 can't blow every colour out)
LED_KELVIN_RANGE = (1000, 10000)
LED_NAMES = ("red", "green", "blue", "warm", "cool")
CHANNEL_NAMES = (*LED_NAMES, "white")   # every colour channel a light can have (an RGBW strip's "white")
WHITE_PASTEL = (0.35, 0.6)      # an RGBW strip's white LED: whites and pastels (white_pastel; estimate, not seen)
WHITE_RANGE = (3000, 6500)       # the whites the desk sends as white LEDs, warmest to coldest, unless a light's
                                 # registry entry says otherwise (profiles.py: its "white"; "white_leds" below
                                 # say what a profile's LEDs really are)


def _mired(kelvin: float) -> float:
    return 1e6 / kelvin


def _fit(f: np.ndarray) -> np.ndarray:
    """Each colour (the last axis) kept to 0-255 with its hue: none below 0, and one whose brightest channel is past
    255 scaled down as a whole, so the correction is the same at every level (clipping each channel alone at 255
    would shift the hue of bright colours only)."""
    f = np.maximum(f, 0.0)
    return f * (255.0 / np.maximum(f.max(axis=-1, keepdims=True), 255.0))


@dataclass(frozen=True)
class ColourProfile:
    name: str | None = None
    matrix: tuple[tuple[float, float, float], ...] | None = None
    whites: tuple[tuple[float, float, float, float], ...] | None = None   # [kelvin, red, green, blue] rows
    #   (a strip's own whites: translate.StripTranslator moves the desk's whites onto them)
    white_leds: tuple[float, float] | None = None
    leds: tuple[tuple[float, float, float], ...] | None = None   # LED_NAMES' XYZ at 255
    channels: tuple[str, ...] | None = None     # the light's colour channels by name, in wire order
    white_near: tuple[float, float] | None = None   # with whites: green to red off the curve, full to no correction
    white_fire: tuple[float, float] | None = None   # with whites: kelvin over which green's correction comes in
    white_channel: tuple[float, float, float] | None = None   # a "white" channel's LED at 255 as the colour LEDs
    white_pastel: tuple[float, float] | None = None      # with white_channel: how far from white it's used, full to none

    @classmethod
    def parse(cls, name: str | None, preset: dict | None) -> "ColourProfile":
        """A preset from lightdesk/colour_profiles.json. A bad one raises ValueError with the reason in words."""
        if preset is None:
            return NONE
        if not isinstance(preset, dict):
            raise ValueError(f"colour profile {name!r} must be an object")
        unknown = [k for k in preset if not k.startswith("_") and k not in ("matrix", "whites", "white_near", "white_fire",
                                                                     "white_leds", "leds", "channels",
                                                                     "white_channel", "white_pastel")]
        if unknown:
            raise ValueError(f"colour profile {name!r}: unknown {', '.join(map(repr, unknown))}")
        matrix = preset.get("matrix")
        if matrix is not None:
            ok = (isinstance(matrix, list) and len(matrix) == 3
                  and all(isinstance(row, list) and len(row) == 3 for row in matrix)
                  and all(_number(v) and abs(v) <= MATRIX_LIMIT for row in matrix for v in row))
            if not ok:
                raise ValueError(f"colour profile {name!r}: \"matrix\" is three rows of three numbers "
                                 f"(each -{MATRIX_LIMIT:g} to {MATRIX_LIMIT:g})")
            if abs(np.linalg.det(np.asarray(matrix, dtype=float))) < 0.01:
                raise ValueError(f"colour profile {name!r}: \"matrix\" loses a colour (its rows can't be undone)")
            matrix = tuple(tuple(float(v) for v in row) for row in matrix)
        whites = preset.get("whites")
        if whites is not None:
            lo, hi = LED_KELVIN_RANGE
            if (not isinstance(whites, list) or len(whites) < 2
                    or not all(isinstance(row, list) and len(row) == 4 and all(_number(v) and v >= 0 for v in row)
                               and lo <= row[0] <= hi and row[1] > 0 for row in whites)):
                raise ValueError(f"colour profile {name!r}: \"whites\" is two or more rows of [kelvin, red, green, "
                                 f"blue] (kelvin {lo}-{hi}, none below 0, red above 0)")
            whites = tuple(tuple(float(v) for v in row) for row in whites)
            x = fire.fire_rgb_many([row[0] for row in whites])[:, 2]
            if whites[0][0] > 1900 or whites[0][3] != 0 or not (np.diff(x) > 0).all():
                raise ValueError(f"colour profile {name!r}: \"whites\" starts at 1900 K or below with no blue (firelight's "
                                 f"end, left as it is), then one row per kelvin, warmest first, all above 1900 K")
        near, fire_k = preset.get("white_near"), preset.get("white_fire")
        if (near is None) != (whites is None) or (fire_k is None) != (whites is None):
            raise ValueError(f"colour profile {name!r}: \"whites\", \"white_near\" and \"white_fire\" go together")
        if whites is not None:
            if not (isinstance(near, list) and len(near) == 2 and all(_number(v) for v in near)
                    and 0 <= near[0] < near[1]):
                raise ValueError(f"colour profile {name!r}: \"white_near\" is [full, none]: green to red this far off "
                                 f"the curve, full correction up to the first, none past the second (0 or more, rising)")
            if not (isinstance(fire_k, list) and len(fire_k) == 2 and all(_number(v) for v in fire_k)
                    and whites[0][0] <= fire_k[0] < fire_k[1]):
                raise ValueError(f"colour profile {name!r}: \"white_fire\" is [none, full] in kelvin, rising, from "
                                 f"the first row's kelvin up: green's correction handed over across them")
            near, fire_k = (float(near[0]), float(near[1])), (float(fire_k[0]), float(fire_k[1]))
        leds = preset.get("white_leds")
        if leds is not None:
            lo, hi = LED_KELVIN_RANGE
            if (not isinstance(leds, list) or len(leds) != 2 or not all(_number(k) and lo <= k <= hi for k in leds)
                    or leds[0] >= leds[1]):
                raise ValueError(f"colour profile {name!r}: \"white_leds\" is [warm, cool] in kelvin, "
                                 f"{lo}-{hi}, warm first")
            leds = (float(leds[0]), float(leds[1]))
        xyz = preset.get("leds")
        if xyz is not None:
            names = set(k for k in xyz if not k.startswith("_")) if isinstance(xyz, dict) else None
            known = LED_NAMES if names == set(LED_NAMES) else LED_NAMES[:3]
            if (names not in (set(LED_NAMES), set(LED_NAMES[:3]))
                    or not all(isinstance(xyz[k], list) and len(xyz[k]) == 3
                               and all(_number(v) and v >= 0 for v in xyz[k]) and xyz[k][1] > 0 for k in known)):
                raise ValueError(f"colour profile {name!r}: \"leds\" is {{{', '.join(map(repr, LED_NAMES))}}} (or "
                                 f"just the first three, on a light without white LEDs), each [X, Y, Z] at 255, none "
                                 f"below 0, Y above 0")
            if len(known) > 3 and leds is None:
                raise ValueError(f"colour profile {name!r}: \"leds\" needs \"white_leds\" (their kelvin)")
            xyz = tuple(tuple(float(v) for v in xyz[k]) for k in known)
            if np.linalg.cond(np.array(xyz[:3]).T) > 1e6:        # (warm_on_colour_leds solves on them)
                raise ValueError(f"colour profile {name!r}: \"leds\": red, green and blue must be different colours")
        channels = preset.get("channels")
        if channels is not None:
            if (not isinstance(channels, list) or not channels or not all(c in CHANNEL_NAMES for c in channels)
                    or len(set(channels)) != len(channels)):
                raise ValueError(f"colour profile {name!r}: \"channels\" is a list of channel names, each once, from "
                                 f"{', '.join(map(repr, CHANNEL_NAMES))}")
            channels = tuple(channels)
        white_channel, pastel = preset.get("white_channel"), preset.get("white_pastel")
        if white_channel is not None:
            if channels is None or "white" not in channels:
                raise ValueError(f"colour profile {name!r}: \"white_channel\" needs a \"white\" channel")
            if not (isinstance(white_channel, list) and len(white_channel) == 3 and all(_number(v) and v >= 0 for v in white_channel)
                    and sum(white_channel) > 0):
                raise ValueError(f"colour profile {name!r}: \"white_channel\" is [red, green, blue], the white LED at 255 "
                                 f"as the colour LEDs (none below 0, not all 0)")
            white_channel = tuple(float(v) for v in white_channel)
            if pastel is None:
                pastel = list(WHITE_PASTEL)
            if not (isinstance(pastel, list) and len(pastel) == 2 and all(_number(v) for v in pastel)
                    and 0 <= pastel[0] < pastel[1] <= 1):
                raise ValueError(f"colour profile {name!r}: \"white_pastel\" is [full, none], how far from white "
                                 f"the white LED is used (0 to 1, rising)")
            pastel = (float(pastel[0]), float(pastel[1]))
        elif pastel is not None:
            raise ValueError(f"colour profile {name!r}: \"white_pastel\" needs \"white_channel\"")
        profile = cls(name, matrix, whites, leds, xyz, channels, near, fire_k, white_channel, pastel)
        if xyz is not None and len(xyz) == len(LED_NAMES):
            _warm_whites(profile)        # (now, as lights.json is read: seconds on the Pi 3, never in a tick)
        return profile

    # --- the colour LEDs ---

    def colour(self, rgb) -> np.ndarray:
        """What the colour LEDs get for the desk's red, green and blue: one colour or a frame of them (n rows), at
        whatever level they're at: its matrix (a strip's whites come before it, translate.StripTranslator).
        Unrounded, 0-255."""
        f = np.asarray(rgb, dtype=float)
        if self.matrix is not None:
            f = _fit(times(f.reshape(-1, 3), self._to_leds).reshape(f.shape))
        return f

    def colour_one(self, r: float, g: float, b: float) -> tuple[float, float, float]:
        """colour() for one colour, as plain floats: exactly its numbers (its sums in the same order, _fit's steps)."""
        if self.matrix is None:
            return float(r), float(g), float(b)
        (a0, a1, a2), (b0, b1, b2), (c0, c1, c2) = self._to_leds_rows
        x, y, z = max(r * a0 + g * b0 + b * c0, 0.0), max(r * a1 + g * b1 + b * c1, 0.0), max(r * a2 + g * b2 + b * c2, 0.0)
        scale = 255.0 / max(max(x, y, z), 255.0)
        return x * scale, y * scale, z * scale

    @functools.cached_property
    def _to_leds(self) -> np.ndarray:
        """colour()'s matrix by input channel (row k: what the desk's channel k adds to each LED)."""
        return np.asarray(self.matrix, dtype=float).T

    @functools.cached_property
    def _to_leds_rows(self) -> tuple:
        return tuple(tuple(row) for row in self._to_leds.tolist())

    def shown(self, rgb) -> np.ndarray:
        """What the colour LEDs given `rgb` look like, in the desk's (the bar's) terms: the matrix undone (colour's
        inverse, but for its whites, which only the strip has and which is meant to change how it looks)."""
        f = np.asarray(rgb, dtype=float)
        if self.matrix is None:
            return f
        return np.clip(times(f.reshape(-1, 3), self._undo).reshape(f.shape), 0.0, 255.0)

    def shown_one(self, r: float, g: float, b: float) -> tuple[float, float, float]:
        """shown() for one colour, as plain floats: exactly its numbers."""
        if self.matrix is None:
            return float(r), float(g), float(b)
        (a0, a1, a2), (b0, b1, b2), (c0, c1, c2) = self._undo_rows
        return (min(max(r * a0 + g * b0 + b * c0, 0.0), 255.0), min(max(r * a1 + g * b1 + b * c1, 0.0), 255.0),
                min(max(r * a2 + g * b2 + b * c2, 0.0), 255.0))

    @functools.cached_property
    def _undo(self) -> np.ndarray:
        """shown()'s matrix: colour()'s inverted, worked out once (the flash guard asks shown() every send)."""
        return np.linalg.inv(np.asarray(self.matrix, dtype=float)).T

    @functools.cached_property
    def _undo_rows(self) -> tuple:
        return tuple(tuple(row) for row in self._undo.tolist())

    # --- the white LEDs ---

    @property
    def warm(self) -> float:
        """The warm white LEDs' own kelvin (a colour's warm white base is taken out as this)."""
        return self.white_leds[0] if self.white_leds is not None else WHITE_RANGE[0]

    @functools.cached_property
    def warm_on_colour_leds(self) -> np.ndarray:
        """The warm white LEDs at 255 as the colour LEDs (red, green, blue as colour() gives them, unbounded): the
        values giving the same light and the same colour, from the measured "leds" (their XYZ solved for). On the
        Athom bulbs about (16988, 2561, -84): the warm LEDs give about 51 times the colour LEDs' light, and their
        white is a touch outside what the colour LEDs can mix (a little less blue). The bulb driver makes up the warm
        LEDs' rounding on the colour LEDs by it (translate.BulbTranslator.whole_warm), so the colour and its light stay exactly
        the same. Without measured LEDs,
        the colour LEDs' own white at the warm LEDs' kelvin, taken as the same light."""
        return self._on_colour_leds(3, self.warm)

    @functools.cached_property
    def cool_on_colour_leds(self) -> np.ndarray:
        """The cool white LEDs at 255 as the colour LEDs, as warm_on_colour_leds is for the warm ones."""
        return self._on_colour_leds(4, self.white_leds[1] if self.white_leds is not None else WHITE_RANGE[1])

    def _on_colour_leds(self, i: int, kelvin: float) -> np.ndarray:
        """White LED i (3 warm, 4 cool) at 255 as the colour LEDs: solved from the measured "leds", or the colour
        LEDs' own white at its kelvin without them."""
        if self.leds is None or len(self.leds) <= i:
            return np.asarray(self.colour(from_kelvin(kelvin).to_rgb(rounded=True)), dtype=float)
        colour_leds = np.asarray(self.leds[:3], dtype=float).T          # columns: red's, green's, blue's XYZ at 255
        return 255 * np.linalg.solve(colour_leds, np.asarray(self.leds[i], dtype=float))

    def colour_light(self, rgb) -> float:
        """The light (Y) the colour LEDs give for values as colour() gives them, at 255 in units of 255: from the
        measured "leds", or Rec. 709's weights without them. The plain sum, the same on every platform: it matches
        the old numpy dot except in the last bit where Linux's BLAS fuses a multiply-add, which can only matter for a
        level sitting one ulp from a STEP or DARK edge (tests/test_colour_scalar.py)."""
        r, g, b = rgb
        y0, y1, y2 = self._colour_y_one
        return float(r * y0 + g * y1 + b * y2)

    @functools.cached_property
    def _colour_y_one(self) -> tuple[float, float, float]:
        return tuple(self._colour_y.tolist())

    @functools.cached_property
    def _colour_y(self) -> np.ndarray:
        """colour_light()'s weights: each colour LED's light at 255, in units of 255."""
        return (np.array([led[1] for led in self.leds[:3]], dtype=float) / 255 if self.leds is not None
                else np.array((0.2126, 0.7152, 0.0722)))

    def share(self, kelvin: float) -> float:
        """How much of a white is the cool white LEDs' (0 all warm, 1 all cool)."""
        if self.white_leds is None:
            lo, hi = WHITE_RANGE
            return (max(lo, min(hi, kelvin)) - lo) / (hi - lo)
        warm, cool = (_mired(k) for k in self.white_leds)
        return max(0.0, min(1.0, (warm - _mired(max(1.0, kelvin))) / (warm - cool)))

    def kelvin(self, share: float) -> float:
        """The white the LEDs show at a cool share (share's inverse)."""
        share = max(0.0, min(1.0, share))
        if self.white_leds is None:
            lo, hi = WHITE_RANGE
            return lo + share * (hi - lo)
        warm, cool = (_mired(k) for k in self.white_leds)
        return 1e6 / (warm + share * (cool - warm))

    def shown_kelvin(self, kelvin: float, level: float = 1.0) -> float:
        """The white a bulb shows when asked for `kelvin` at `level` (0-1): warmer than the warm LEDs, warm_white's
        mix's own colour temperature (McCamy's), since a bright one holds at about 2760 K; otherwise the white LEDs'
        own mix (kelvin of share), so it stops at the warm and cool LEDs (or WHITE_RANGE's ends, without
        "white_leds") just as the bulb does. Worked out when the drivers report a bulb's state, not in a frame."""
        mix = self.warm_white(kelvin, level)
        if mix is None:
            return self.kelvin(self.share(kelvin))
        x, y, z = (sum(c * led[i] for c, led in zip(mix, self.leds)) for i in range(3))
        n = (x / (x + y + z) - 0.3320) / (0.1858 - y / (x + y + z))
        return 449 * n ** 3 + 3525 * n ** 2 + 6823.3 * n + 5520.33

    def warm_white(self, kelvin: float, level: float = 1.0) -> tuple[float, float, float, float] | None:
        """A white warmer than the warm white LEDs on the bulb's LEDs at full strength: (red, green, blue, warm white),
        0-255, or None without measured white "leds" (the white then stays at the warm LEDs'). Mixed by _warm_whites; level
        (0-1, the light's own) picks between its two tables (deep_share). parse() has the tables worked out."""
        if self.leds is None or len(self.leds) < len(LED_NAMES) or kelvin >= self.warm:
            return None
        hold, deep = _warm_whites(self)
        m = min(_mired(max(1.0, kelvin)), deep.m[-1])
        held = hold.at(min(m, hold.m[-1]))
        t = deep_share(level)
        if t <= 0:
            return held
        true = deep.at(m)
        if t >= 1:
            return true
        yh, yd = (sum(c * led[1] for c, led in zip(mix, self.leds)) for mix in (held, true))
        w = (yh - yh ** (1 - t) * yd ** t) / (yh - yd) if yh > yd > 0 else t   # (its brightness glides in ratio)
        return tuple(a + (b - a) * w for a, b in zip(held, true))


# --- Whites warmer than the warm white LEDs ---------------------------------------------------------------------
# The Athom bulbs' warm white LED is 2810 K and their warmest bright light: their red LED gives about 1/140th of its
# light (calibration 20261125, red rescaled by the 2 Dec hit round), so a white warmer than it is still mostly the
# warm LED, with red (and a little blue, which pulls its slightly green tint down onto black-body) mixed in. Each
# kelvin gets the mix that:
# - is as bright as the white LEDs' brightness line carried on (it runs straight in mired from the warm LED to the
#   cool, so a sweep's brightness has no step or bend at 2810 K), and
# - of those, shows the colour nearest the kelvin asked for (black-body, CIE 1976 u'v'), with the warm LED's own
#   tint (0.007 off black-body) let go over WARM_BAND_MIRED, so the mix starts as the warm LED alone at 2810 K.
# That table (the hold) stops at the warmest kelvin whose mix is still within WARM_TOLERANCE of it (about 2630 K): the
# warm LED's own error, so nothing there is less true than the white LEDs. Warmer than that the bulb can't be both
# bright and true, so there are two answers (Peter, 25 Nov: "both, with the look deciding"):
# - hold: the hold's last mix, full brightness, no warmer (it looks about 2760 K): light to see by;
# - deep: as true as the hold (within WARM_TOLERANCE of the kelvin), and as dim as that forces (about 7% of the line
#   at 2000 K); where even the truest mix is further off (below about 2100 K), the truest mix. The brightest such mix
#   falls away with a corner where the hold ends (the red LED tops out there; round 3 audit, 25 Nov: a third dimmer
#   in 28 K, a dip in a slow sunset), so the deep's brightness is that limit with its bends rounded off: in log
#   brightness against mired it bends down no more than DEEP_BEND (the rounding starts a little before the hold
#   ends, so the deep there is a touch dimmer than the hold). It starts at the warm LEDs, on the hold's rows where it
#   matches them, so a dim sunset glides through 2630 K with no bend.
# The light's own level picks (deep_share): a look dims its lights for deep, moody light (late night, quiet parts,
# firelight-type looks) and brightens them where light is needed, and that level already glides through looks'
# blends and time of day, so the choice glides with it.
WARM_BAND_MIRED = 16.0     # 2810-2690 K: the tint is let go at about black-body's own pace (0.00036 u'v' a mired):
                           # 15 on the 25 Nov LEDs, 16 on the 2 Dec hit round's brighter red (15 moved 0.000635 there)
WARM_TOLERANCE = 0.0072    # u'v' from black-body: the warm white LED's own 0.0071
WARM_STEP_MIRED = 1.0      # the table's spacing
WARM_MOST_MIRED = 600.0    # (1670 K) where the tables stop
DEEP_STEP_MIRED = 4.0      # the deep table's spacing (its mixes change slowly; each row costs a search) ...
DEEP_FINE_MIRED = 24.0     # ... but WARM_STEP_MIRED for this far past the hold's end, where the limit turns fast
DEEP_BEND = 0.008          # the most the deep's log brightness bends down, per mired squared (its corner's rounding)
DEEP_LEVEL = 0.2           # a light at this level or dimmer is all deep (late-night whites run 4-29%)
HOLD_LEVEL = 0.5           # at this level or brighter, all hold (daytime whites run 58-90%)


def deep_share(level: float) -> float:
    """How much of a white warmer than the hold is the deep table's at a light's level (0-1): 1 at DEEP_LEVEL and
    dimmer, 0 at HOLD_LEVEL and brighter, smoothstep between, so it glides as the level does."""
    x = max(0.0, min(1.0, (HOLD_LEVEL - float(level)) / (HOLD_LEVEL - DEEP_LEVEL)))
    return x * x * (3 - 2 * x)


def black_body_uv(kelvin: float) -> np.ndarray:
    """Black-body's colour at a kelvin, CIE 1976 u'v' (Krystek's fit, good to 1e-4 from 1000 K to 15000 K)."""
    t = float(kelvin)
    u = (0.860117757 + 1.54118254e-4 * t + 1.28641212e-7 * t * t) / (1 + 8.42420235e-4 * t + 7.08145163e-7 * t * t)
    v = (0.317398726 + 4.22806245e-5 * t + 4.20481691e-8 * t * t) / (1 - 2.89741816e-5 * t + 1.61456053e-7 * t * t)
    return np.array([u, 1.5 * v])


def uv(xyz) -> np.ndarray:
    """CIE XYZ's colour, u'v'."""
    x, y, z = (float(c) for c in xyz)
    d = x + 15 * y + 3 * z
    return np.array([4 * x / d, 9 * y / d])


def _nearest_mix(leds: np.ndarray, y: float, target: np.ndarray) -> np.ndarray:
    """The red, green, blue and warm white (0-255, two channels' worth at most) giving brightness y with the colour
    nearest `target` (u'v'): a small quadratic programme, solved by trying each set of limits the answer can sit on.
    Near the target, u'v' is linear in (X/Y, Z/Y), which is linear in the LEDs at a fixed y. A faint pull towards the
    warm LED alone settles ties (the colour LEDs only go in where they move the colour)."""
    a = leds / 255.0                                         # rows: each LED's XYZ a step
    p = np.vstack([a[:, 0], a[:, 2]]) / y                    # (X/Y, Z/Y) of a mix
    u0, v0 = target
    xt, zt = 9 * u0 / (4 * v0), (12 - 3 * u0 - 20 * v0) / (4 * v0)
    d = xt + 15 + 3 * zt                                     # u' = 4X/D, v' = 9Y/D with D = X + 15Y + 3Z (per Y)
    jac = np.array([[4 / d - 4 * xt / d ** 2, -12 * xt / d ** 2], [-9 / d ** 2, -27 / d ** 2]])
    jp = jac @ p
    q = 2 * (jp.T @ jp) + 2e-12 * np.eye(4)
    c = -2 * jp.T @ (jac @ np.array([xt, zt])) - 2e-12 * np.array([0.0, 0.0, 0.0, 255.0])
    g, h = _LIMITS
    best, best_f = None, np.inf
    for act in _ACTIVE:                                      # every set of limits of one size at once
        n = 1 + act.shape[1]
        ea = np.concatenate([np.broadcast_to(a[:, 1], (len(act), 1, 4)), g[act]], axis=1)
        eb = np.concatenate([np.full((len(act), 1), y), h[act]], axis=1)
        kkt = np.zeros((len(act), 4 + n, 4 + n))
        kkt[:, :4, :4] = q
        kkt[:, :4, 4:] = ea.transpose(0, 2, 1)
        kkt[:, 4:, :4] = ea
        rhs = np.concatenate([np.broadcast_to(-c, (len(act), 4)), eb], axis=1)
        x = np.linalg.solve(kkt, rhs[..., None])[:, :4, 0]
        x = x[(x @ g.T <= h + 1e-6).all(axis=1)]
        if len(x):
            f = 0.5 * np.einsum("ni,ij,nj->n", x, q, x) + x @ c
            i = int(np.argmin(f))
            if f[i] < best_f:
                best, best_f = x[i], f[i]
    if best is None:
        raise ValueError("no mix of the LEDs is that bright")
    return np.clip(best, 0.0, 255.0)


# _nearest_mix's limits: each LED at 0 and at 255, and two channels' worth (510) in all; and every set of up to
# three of them, no LED at both its limits (the answer sits on one of these sets)
_LIMITS = (np.vstack([*(s * np.eye(4)[i] for i in range(4) for s in (-1, 1)), np.ones(4)]),
           np.array([0.0, 255.0] * 4 + [510.0]))
_ACTIVE = [np.array(sets, dtype=int).reshape(len(sets), k) for k in range(4)
           for sets in [[c for c in combinations(range(9), k) if len({i // 2 for i in c if i < 8}) == sum(i < 8 for i in c)]]]


_WARM_CACHE: dict = {}


def _warm_whites(profile: "ColourProfile") -> tuple["_Table", "_Table"]:
    """ColourProfile.warm_white's tables (_Table: each from (mired, mix) rows; the notes above). The hold: from the warm white LEDs
    (their mix: the warm LED alone) every WARM_STEP_MIRED warmer, to the last within WARM_TOLERANCE of black-body.
    The deep: from the warm white LEDs to WARM_MOST_MIRED, on the hold's rows then every DEEP_STEP_MIRED (finer
    just past the hold's end). Worked out once."""
    key = (profile.leds, profile.white_leds)
    if key in _WARM_CACHE:
        return _WARM_CACHE[key]
    leds = np.asarray(profile.leds, dtype=float)
    colour_leds = leds[:4]
    warm_k, cool_k = profile.white_leds
    mw, mc = _mired(warm_k), _mired(cool_k)
    yw, yc = leds[3][1], leds[4][1]

    def line(m):                                             # the brightness line, carried on
        return yw - (yc - yw) * (m - mw) / (mw - mc)

    tint = uv(leds[3]) - black_body_uv(warm_k)
    rows = [(mw, (0.0, 0.0, 0.0, 255.0))]
    m = mw
    while m + WARM_STEP_MIRED <= WARM_MOST_MIRED:
        m += WARM_STEP_MIRED
        let_go = max(0.0, 1 - (m - mw) / WARM_BAND_MIRED)
        try:
            x = _nearest_mix(colour_leds, line(m), black_body_uv(1e6 / m) + tint * let_go)
        except ValueError:
            break
        if _off(colour_leds, x, m) > WARM_TOLERANCE:
            break
        rows.append((m, tuple(float(v) for v in x)))
    hold = _Table(rows)
    end = hold.m[-1]
    ms, most = list(hold.m), [0.0] * len(hold)              # most: the brightest true mix's brightness, log of the line's
    m = end
    while m + DEEP_STEP_MIRED <= WARM_MOST_MIRED:
        m += WARM_STEP_MIRED if m < end + DEEP_FINE_MIRED else DEEP_STEP_MIRED
        x = _truest(colour_leds, m, line(m))
        ms.append(m)
        most.append(min(0.0, math.log(float(x @ colour_leds[:, 1]) / 255 / line(m))))
    deep = []
    for i, (m, f) in enumerate(zip(ms, _rounded(ms, most, DEEP_BEND))):
        if i < len(hold) and f > -1e-9:
            deep.append(hold[i])
            continue
        let_go = max(0.0, 1 - (m - mw) / WARM_BAND_MIRED)
        x = _nearest_mix(colour_leds, line(m) * math.exp(f), black_body_uv(1e6 / m) + tint * let_go)
        deep.append((m, tuple(float(v) for v in x)))
    _WARM_CACHE[key] = (hold, _Table(deep))
    return _WARM_CACHE[key]


def _rounded(ms: list, most: list, bend: float) -> list:
    """The highest curve at or under `most` (at mireds ms) that bends down no more than `bend` per mired squared: the
    lower convex hull of most + bend m^2/2, less bend m^2/2 again (it keeps under, so every deep row stays true)."""
    pts = [(m, f + bend * m * m / 2) for m, f in zip(ms, most)]
    hull: list = []
    for p in pts:
        while len(hull) >= 2 and ((hull[-1][0] - hull[-2][0]) * (p[1] - hull[-2][1])
                                  <= (hull[-1][1] - hull[-2][1]) * (p[0] - hull[-2][0])):
            hull.pop()
        hull.append(p)
    under = np.interp(ms, [p[0] for p in hull], [p[1] for p in hull])
    return [min(f, float(u) - bend * m * m / 2) for m, f, u in zip(ms, most, under)]


def _off(colour_leds: np.ndarray, x: np.ndarray, m: float) -> float:
    """How far a mix's colour is from black-body at mired m (u'v')."""
    return float(np.hypot(*(uv(x @ colour_leds / 255) - black_body_uv(1e6 / m))))


def _truest(colour_leds: np.ndarray, m: float, top: float) -> np.ndarray:
    """The deep table's mix at mired m: the brightest (up to top) within WARM_TOLERANCE of black-body, found in log
    brightness (how far off the nearest mix is only grows with brightness); if none is, the truest mix (how far off
    stops changing once it's dim enough that no LED is at a limit) as bright as the LEDs allow."""
    target = black_body_uv(1e6 / m)

    def miss(y):
        x = _nearest_mix(colour_leds, y, target)
        return _off(colour_leds, x, m) - WARM_TOLERANCE, x

    hi_miss, x = miss(top)
    if hi_miss <= 0:
        return x
    lo_miss, x = miss(top * 1e-3)
    if lo_miss >= 0:
        return x * min(255 / x.max(), 510 / x.sum())
    a, fa, b, fb, side = math.log(top * 1e-3), lo_miss, math.log(top), hi_miss, 0
    for _ in range(40):                                      # (Illinois: false position that doesn't stall)
        c = (a * fb - b * fa) / (fb - fa)
        fc, x = miss(math.exp(c))
        if abs(fc) < 2e-6:
            break
        if fc * fb > 0:
            b, fb = c, fc
            fa, side = (fa / 2 if side == -1 else fa), -1
        else:
            a, fa = c, fc
            fb, side = (fb / 2 if side == 1 else fb), 1
    if fc > 0:                                               # (never a row further off than the tolerance)
        x = miss(math.exp(a))[1]
    return x


class _Table:
    """A warm-white table: rows of (mired, mix), kept as mireds (m) and mixes (x) apart, with each row's slope (d)
    worked out once, so a frame's lookup is a bisect and a few sums."""

    def __init__(self, rows: list):
        self.m = [r[0] for r in rows]
        self.x = [r[1] for r in rows]
        secant = [tuple((b - a) / (m1 - m0) for a, b in zip(x0, x1))
                  for m0, m1, x0, x1 in zip(self.m, self.m[1:], self.x, self.x[1:])]
        self.d = [secant[0]] if secant else [(0.0,) * 4]
        for i in range(1, len(secant)):         # Fritsch-Butland: no overshoot between rows, so no channel leaves 0-255
            h0, h1 = self.m[i] - self.m[i - 1], self.m[i + 1] - self.m[i]
            self.d.append(tuple(3 * (h0 + h1) / ((2 * h1 + h0) / s0 + (h1 + 2 * h0) / s1) if s0 * s1 > 0 else 0.0
                                for s0, s1 in zip(secant[i - 1], secant[i])))
        if secant:
            self.d.append(secant[-1])

    def __len__(self) -> int:
        return len(self.m)

    def __getitem__(self, i):
        return self.m[i], self.x[i]

    def at(self, m: float) -> tuple[float, float, float, float]:
        """The mix at mired m (within the table), on a curve through its rows that keeps its slope across them (a
        straight line between rows bends at each one: a sunset's brightness would tick at every row; round 3 audit,
        25 Nov). (A hold can be one row, the warm LED alone: one already further off black-body than WARM_TOLERANCE.)"""
        if len(self.m) == 1:
            return self.x[0]
        i = max(1, min(len(self.m) - 1, bisect_left(self.m, m)))
        m0, h = self.m[i - 1], self.m[i] - self.m[i - 1]
        t = min(1.0, max(0.0, (m - m0) / h))
        u = 1 - t
        a, b, c, e = (1 + 2 * t) * u * u, t * u * u * h, t * t * (3 - 2 * t), -t * t * u * h
        return tuple(a * x0 + b * d0 + c * x1 + e * d1
                     for x0, d0, x1, d1 in zip(self.x[i - 1], self.d[i - 1], self.x[i], self.d[i]))


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


NONE = ColourProfile()           # no profile: the desk's numbers as they are
