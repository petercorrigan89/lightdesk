"""One translator per light profile: the desk's colour (colour.DeskColour, CIE XYZ) to that light's own channels.

The engine and director say what the room should show as desk colour and a level. Each light kind turns that into
its own LED levels here, from its colour profile (colour_profiles.json, lights.json "colour_profile"), and nowhere
else, so a new light is a profile (data), not new code:
  StripTranslator: addressable strips (the light bar; an RGBW strip's white channel by name).
  BulbTranslator: the five-LED bulbs (athom-rgbcct): colour LEDs plus warm and cool white LEDs.
  LampTranslator: the lamps (Lamp OS on the wisp): a black box, only their light curve known.
Channels are named (the profile's "channels", LED_NAMES), never picked by position. for_light() is the one place a
light's translator is made, for its driver (an unprofiled WLED light is refused at load, profiles._colour). Each
translator's seen() is what its light really shows, after all of that (its share of its own full white, and its colour
as desk colour): the flash guard's one measure (output_stage.FlashGuard, through each driver's seen).
"""
from __future__ import annotations

import functools
import math
from typing import NamedTuple

import numpy as np

from . import fire
from .colour import WHITE_DEFAULT_KELVIN, DeskColour, from_kelvin, light_many, light_output, rgb_many, xyz_many, xyz_one
from .colourprofile import LED_NAMES, ColourProfile

WHITE = (255.0, 255.0, 255.0)

# The low warm white a light shows on its own once the desk is gone without a stop (a crash, a watchdog kill, the Pi
# down), as (level 0-100, kelvin): the bar's JSON fallback (drivers.WledStrip.state_body). The bulbs' is their warm
# white LED alone (drivers.WledE131SunBulb.BOOT, their own hardware's); the lamps keep their own saved colours. The
# level is an estimate of the bulbs' fallback, not matched by eye yet.
FALLBACK_WHITE = (20, WHITE_DEFAULT_KELVIN)

DUSK_WARM_WHITE = 0.0
"""The dusk balance: one dial (0-1) for how the bulbs hand their white over to firelight at dusk (Output.under).

The engine says how much of the bulb's light is still its white: (1 - lit) ** 3 of it (Engine.white_under), so 12.5%
half way through dusk, going to none as the fire takes over.
- 0 (Peter, 27 Nov: the default): that share is the bulb's light, measured by its profile's LEDs. The colour LEDs
  show the fire as the pixel lights do, and the white the bulb showed before dusk fades out under it. The white LEDs
  give about 50 times the colour LEDs' light, so the bulb goes much dimmer through dusk (allowed: it matches the
  bar and lamps).
- 1 (as before 27 Nov): the share is drive, so the white LEDs at their warmest (2810 K) carry most of the light till
  late in dusk: bright, but warm white rather than fire.
Between, the two mixes in that ratio. Move it toward 1 if the room gets too dark at dusk."""

BULB_CAP = 2.0           # channels' worth at full (Peter, 21 Nov): never all LEDs at full


def _share(part) -> float:
    """The share (0-1) of a white part (Output.under, Output.fade_white: (kelvin, share) or None)."""
    return 0.0 if part is None else max(0.0, min(1.0, float(part[1])))


def shares(under=None, fade_white=None) -> tuple[float, float]:
    """The one decision of how a colour blends with its whites: (under's share, fade_white's share) of the light,
    each at most what the ones before leave; the colour has the rest."""
    su = _share(under)
    return su, min(1.0 - su, _share(fade_white))


def desk_colour(rgb=None, kelvin: float | None = None, under=None, fade_white=None) -> DeskColour:
    """What a light with no profile of its own shows, as desk colour at the asked colour's brightest channel (full for
    a white): a white is its kelvin (WHITE_DEFAULT_KELVIN when none is given); a colour handing over from a white
    (under: (kelvin, share)) or with a white fading in or out (fade_white) is the three blended by their shares of
    the light, each share at most what the ones before leave."""
    if rgb is None:
        return from_kelvin(kelvin if kelvin is not None else WHITE_DEFAULT_KELVIN)
    colour = DeskColour.from_rgb(rgb)
    su, sw = shares(under, fade_white)
    if su <= 0 and sw <= 0:
        return colour
    parts = ((colour, 1.0 - su - sw), (from_kelvin(under[0]) if su > 0 else None, su),
             (from_kelvin(fade_white[0]) if sw > 0 else None, sw))
    xyz = sum((np.asarray(p.xyz) / p.light * s for p, s in parts if s > 0 and p.light > 0), np.zeros(3))
    return _at(DeskColour(xyz), max(rgb))


def desk_rows(out, n: int) -> np.ndarray:
    """An output (drivers.Output) as n rows of desk colour (XYZ) at its level, for a light of many (a strip's LEDs, the
    lamps' palette): dark when it's off. Its colour as asked (Output.rgb, which a fade has already mixed: looks.blend),
    without its white parts (under, fade_white): those are a bulb's white LEDs, its translator's. Always desk colour:
    a raw output (a colour test's settled hold) is its red, green and blue here, as a colour; its LED levels go to the
    wire by raw_rows alone."""
    if not out.on:
        return np.zeros((n, 3))
    level = out.exact if out.exact is not None else out.brightness   # unrounded: the light's wire rounds it once
    xyz = np.asarray(desk_colour(out.rgb, out.kelvin).xyz, dtype=float)
    return np.tile(xyz * max(0.0, min(1.0, level / 100)), (n, 1))


def raw_rows(out, n: int) -> np.ndarray:
    """A raw output's LED levels (a colour test's settled hold: Output.raw, one a channel in the light's wire order) as
    n rows, for the send path alone (wire_rows: outputs.Outputs.send, colourtest.wire): never desk colour, never kept as a frame."""
    return np.tile(np.asarray(out.raw, dtype=float), (n, 1))


def wire_rows(profile, out, frame: np.ndarray, raw: bool) -> np.ndarray:
    """What a light of many is sent for a frame (outputs.Outputs.send) and measured on (output_stage.FlashGuard): the
    frame of desk colour, or a raw output's LED levels (raw_rows) dark behind the art."""
    return dark_behind_art(profile, raw_rows(out, len(frame))) if raw else frame


class Recent:
    """The last few results of a costly translation, by what they were worked out from: a send works its light out
    once, though the flash guard measures it first (its seen() and its full-scale lit, output_stage.FlashGuard), then
    the driver sends it. Results are shared, so they're read-only. Not locked: a lookup reads one list, and a new
    result replaces the whole list, so a race can only cost a recompute, never give another key's result."""

    def __init__(self, size: int = 2):
        self.size = size
        self._items: list[tuple] = []

    def get(self, key, work):
        """The result kept for key, or work() worked out and kept (dropping the oldest past size)."""
        items = self._items
        for k, v in items:
            if k == key:
                return v
        v = work()
        self._items = [(key, v)] + items[:self.size - 1]
        return v


def _frozen(*arrays):
    for a in arrays:
        a.setflags(write=False)
    return arrays


def seen_colour(rgb) -> np.ndarray:
    """Rows of the colour LEDs' equivalent (n x 3, bar RGB as light, any scale) as desk colour (XYZ) at their
    brightest channel 255: how a light's seen() gives its colour (zeros where dark)."""
    rgb = np.clip(np.asarray(rgb, dtype=float).reshape(-1, 3), 0.0, None)
    top = rgb.max(axis=1)
    lit = top > 1e-9
    out = np.zeros_like(rgb)
    out[lit] = rgb[lit] * (255.0 / top[lit, None])
    return xyz_many(out)


def seen_colour_one(r: float, g: float, b: float) -> tuple[float, float, float]:
    """seen_colour for one colour, as plain floats: exactly its numbers for finite inputs (the only kind a light's
    output holds). A nan or inf can differ (Python's max skips a nan numpy's keeps); no check, so the hot path stays
    lean."""
    r, g, b = max(r, 0.0), max(g, 0.0), max(b, 0.0)
    top = max(r, g, b)
    if not top > 1e-9:
        return 0.0, 0.0, 0.0
    s = 255.0 / top
    return xyz_one(r * s, g * s, b * s)


def desk_seen(out, frame) -> tuple[np.ndarray, np.ndarray]:
    """seen() for a light with no translator (drivers.Driver.seen): its desk colour as it is, each row's light its
    brightest bar channel's share of 255 (frame: rows of desk colour; None, a light of one colour: out's, its white
    parts, under and fade_white, blended in by desk_colour as such a light shows them)."""
    if frame is None:
        level = (out.exact if out.exact is not None else out.brightness) if out.on else 0.0
        xyz = np.asarray(desk_colour(out.rgb, out.kelvin, out.under, out.fade_white).xyz, dtype=float)
        rows = (xyz * max(0.0, min(1.0, level / 100))).reshape(1, 3)
    else:
        rows = np.asarray(frame, dtype=float).reshape(-1, 3)
    rgb = np.clip(rgb_many(rows), 0.0, None)
    return rgb.max(axis=1) / 255.0, seen_colour(rgb)


def dark_behind_art(profile, frame: np.ndarray) -> np.ndarray:
    """A strip's frame with its zones' dark pixels (behind the art) dark: the one way out for every strip frame, desk
    colour or raw (boss.Boss.decide, outputs.Outputs.send, colourtest.wire)."""
    zones = profile.zones
    return frame if zones is None else zones.blank(frame)


def _at(desk: DeskColour, top: float) -> DeskColour:
    """desk scaled so its brightest bar channel is top (0-255)."""
    have = max(desk.to_rgb())
    return DeskColour(np.asarray(desk.xyz) * (top / have)) if have > 0 else DeskColour(np.zeros(3))


# --- strips ---------------------------------------------------------------------------------------------------------

class StripTranslator:
    """A strip's frame of desk colour (n x 3 XYZ, colour.xyz_many) to the LED levels that go on the wire.

    In order, each decided here and nowhere else:
      1. its profile at `level` (WledStrip.LEVEL), each LED clipped to 0-255: its own whites (whites, below), then
         its matrix;
      2. no LED brighter than the strip's own white at the same level (the asked colour's brightest channel), judged
         in light by its profile (colour_light: its measured LEDs, or Rec. 709's weights without them);
      3. the whole-frame power cap: the frame's current worked out as WLED does (mA = sum of the levels * led_ma /
         765, plus 1 mA a LED), and only when that's over the budget (power_ma less esp_ma and spare_ma), one current
         ceiling a LED, as high as the budget allows: the LEDs drawing most (pale colours, whites) are trimmed down to
         it, every LED under it keeps exactly what it had. A chase, a sparkle or a deep colour is never cut.
      Between 2 and 3, an RGBW strip's white LED (its profile's white_channel) takes the least drive (least_drive()).
    Raw frames (the calibration hold) skip 1 and 2: they're the LED levels themselves, one per channel. 3 always
    holds. The levels come out one column per channel in the strip's own order (channels, by name): the profile's
    red, green and blue in theirs, a white channel as least_drive() gives it (dark without the profile's white_channel)."""

    def __init__(self, profile: ColourProfile, level: float, led_ma: float, power_ma: float, esp_ma: float,
                 spare_ma: float, channels: tuple[str, ...] = ("red", "green", "blue")):
        self.profile, self.level = profile, level
        self.channels = tuple(channels)
        self._rgb = [self.channels.index(c) for c in ("red", "green", "blue")]   # where red, green, blue go
        self.led_ma, self.power_ma, self.esp_ma, self.spare_ma = led_ma, power_ma, esp_ma, spare_ma
        self.light = np.array([profile.colour_light(c) for c in np.eye(3)])    # each LED's light at 1 (profile)
        self._recent = Recent()                 # leds()' last frames
        # The white LED (as the colour LEDs at 255), where it goes, and only where it means less drive: at 255 it
        # stands in for more than 255 of the colour LEDs' levels.
        w = profile.white_channel
        self._white = (None if w is None or "white" not in self.channels or sum(w) <= 255
                       else (np.asarray(w, dtype=float), self.channels.index("white")))
        self._curve = None
        if profile.whites is not None:          # its rows against the desk's curve, by the curve's blue to red
            k = np.array([r[0] for r in profile.whites])
            want = np.array([r[1:] for r in profile.whites])
            desk = fire.fire_rgb_many(k)
            x = desk[:, 2] / desk[:, 0]
            self._curve = (x, k, desk[:, 1] / desk[:, 0], want[:, 2] / want[:, 0] - x,
                           (want[:, 1] / want[:, 0]) / (desk[:, 1] / desk[:, 0]))

    # The strip's own whites. Its LEDs (WS2812-style) make white from red, green and blue, while the bulbs have white
    # LEDs and show true kelvin (black-body: Peter's call, 26 Nov). The desk's white curve (fire.fire_rgb, made for a
    # screen) reads much colder on the bar and drifts as it goes: calibration photos on 25 Nov measured nominal 2810 K
    # at about 3630 K and 3461 K at about 4030 K with a pink tint. The error isn't one share of blue: below 3000 K the
    # bar wants no blue at all, and from about 3500 K up green at full with red under it and much less blue than the
    # curve. So its profile carries its own white for each kelvin ("whites": rows of [kelvin, red, green, blue], the
    # LED levels that match the bulbs' white on camera, 26 Nov), and a white on the desk's curve is moved onto it:
    # - which kelvin a white is comes from its blue to red (the curve's blue rises all the way, so warmer settings
    #   keep less blue on the bar too: the rows' blue rises with them);
    # - blue goes to the row's share of red; green is scaled by the row's green over the curve's, handed over from
    #   none at "white_fire"'s first kelvin to full at its second, so firelight (no blue, 1900 K and below) is left as
    #   it is and the warm end has no step (the handover ends about where the bar's green stops wanting to be below
    #   the curve's, 2550 K: ending sooner, green to red would dip below firelight's as it warms);
    # - a colour off the curve (green away from the curve's at its blue to red) gets less, none past "white_near"'s
    #   second, so the show's colours keep their own colour;
    # - where green has to go past red (above about 3300 K) the whole colour is scaled to its brightest channel's
    #   level, and it's all worked out from the mix, not the level, so dimming never shifts the colour.

    def whites(self, frame) -> np.ndarray:
        """The frame (n x 3, the desk's red, green and blue) with its whites moved onto the strip's own (the notes
        above); as it is without profile whites."""
        f = np.asarray(frame, dtype=float).reshape(-1, 3)
        if self._curve is None:
            return f
        x_rows, k_rows, green_rows, blue_off, green_gain = self._curve
        near, fire_k = self.profile.white_near, self.profile.white_fire
        r, g, b = f[:, 0], f[:, 1], f[:, 2]
        lit = r > 0
        red = np.where(lit, r, 1.0)
        x = b / red
        # Off the curve: green away from the curve's, or blue past the coolest row's (np.interp would hold that row,
        # so a pale blue would be taken for the coolest white and lose its blue).
        off = np.maximum(np.abs(g / red - np.interp(x, x_rows, green_rows)), x - x_rows[-1])
        t = np.clip((off - near[0]) / (near[1] - near[0]), 0.0, 1.0)
        w = np.where(lit, 1.0 - t * t * (3 - 2 * t), 0.0)   # eased, so nothing turns a corner
        h = np.clip((np.interp(x, x_rows, k_rows) - fire_k[0]) / (fire_k[1] - fire_k[0]), 0.0, 1.0)
        h = h * h * (3 - 2 * h)
        out = np.stack((r, g * (1.0 + w * h * (np.interp(x, x_rows, green_gain) - 1.0)),
                        np.maximum(0.0, b + w * r * np.interp(x, x_rows, blue_off))), axis=1)
        top, was = out.max(axis=1), f.max(axis=1)
        return out * np.where(top > was, was / np.where(top > 0, top, 1.0), 1.0)[:, None]

    def white(self) -> np.ndarray:
        """The strip's own white at full (its LED levels), the light no colour goes past."""
        return np.clip(np.asarray(self.profile.colour(self.whites([WHITE])), dtype=float)[0] * self.level, 0, 255)

    @functools.cached_property
    def _white_light(self) -> float:
        """The light of the strip's own white at full (white(), judged by its profile): seen()'s 1."""
        return float(self.white() @ self.light)

    def leds(self, desk, raw: bool = False) -> tuple[np.ndarray, np.ndarray]:
        """Steps 1 and 2: the LED levels (n x channels, 0-255, unrounded) for a frame of desk colour (n x 3 XYZ; raw:
        the LED levels, n x channels) before the power cap, and each LED's factor from the white cap (n). The last
        frames' are kept (Recent, read-only), so a send works its frame out once: the flash guard measures it (seen,
        and its frame at full for how lit it is), then the bar sends it (drive)."""
        width = len(self.channels) if raw else 3
        frame = np.asarray(desk, dtype=float).reshape(-1, width)
        return self._recent.get((raw, frame.shape, frame.tobytes()), lambda: _frozen(*self._leds(frame, raw)))

    def _leds(self, frame: np.ndarray, raw: bool) -> tuple[np.ndarray, np.ndarray]:
        """leds(), worked out."""
        frame = np.nan_to_num(frame, nan=0.0)
        frame = np.clip(frame if raw else rgb_many(frame), 0, 255)
        if raw:
            return frame, np.ones(len(frame))
        led, k = self._capped(frame)
        out = np.zeros((len(led), len(self.channels)))
        out[:, self._rgb] = led
        if self._white is not None:
            out[:, self._rgb], out[:, self._white[1]] = self.least_drive(out[:, self._rgb])
        return out, k

    def _capped(self, frame: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Steps 1 and 2 on the colour LEDs for a frame of bar RGB (n x 3, 0-255): their levels (n x 3, the white cap
        taken) and each LED's factor from the white cap (n)."""
        led = np.clip(np.asarray(self.profile.colour(self.whites(frame)), dtype=float).reshape(-1, 3) * self.level,
                      0, 255)
        shine = led @ self.light
        most = frame.max(axis=1) / 255.0 * self._white_light
        k = np.minimum(1.0, np.divide(most, shine, out=np.ones(len(led)), where=shine > most))
        return led * k[:, None], k

    @functools.cached_property
    def light_key(self) -> tuple:
        """What gives() depends on: two strips with the same key give the same light for every colour."""
        return ("strip", self.profile.name, self.level)

    def gives(self, rgb) -> float:
        """The light a colour (the desk's red, green and blue, 0-255 as light) gives on this strip at full, as a share
        of the strip's own white's (255, 255, 255: 1): its LEDs as steps 1 and 2 have them, judged in light by its
        profile (colour_light). The power cap is left out: it trims a whole frame, not a colour. colour.light_output
        asks this."""
        return float(self.gives_many(rgb)[0])

    def gives_many(self, rgb) -> np.ndarray:
        """gives() for rows of colours (n x 3) at once (colour.light_many asks this)."""
        rows = np.clip(np.asarray(rgb, dtype=float).reshape(-1, 3), 0, 255)
        white = self._white_light
        if white <= 0:
            return np.zeros(len(rows))
        led, _ = self._capped(rows)
        return (led @ self.light) / white

    def least_drive(self, led: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """An RGBW strip's least drive: the colour LEDs' levels (n x 3) split into colour LEDs and the white LED (n),
        giving the same light and colour. The white LED carries as much as it can, up to 255, eased off from whites
        and pastels to none for a colour further from white than the profile's white_pastel (how far: 1 less the
        share of its light the white LED could carry). Worked out from the mix, so dimming never shifts the split."""
        w, _ = self._white
        led = np.asarray(led, dtype=float)
        has = w > 0
        ratio = np.min(led[:, has] / w[has], axis=1)                      # of the white LED at 255, the most it fits
        light = led @ self.light
        share = np.divide(ratio * float(w @ self.light), light, out=np.zeros(len(led)), where=light > 0)
        full, none = self.profile.white_pastel
        t = np.clip((1.0 - share - full) / (none - full), 0.0, 1.0)
        s = 255.0 * np.minimum(ratio, 1.0) * (1.0 - t * t * (3 - 2 * t))
        return np.maximum(0.0, led - s[:, None] * w / 255.0), s

    def budget(self, pixels: int) -> float:
        """The current (mA) the LEDs' colours may draw: WLED's limit less the ESP's share, the spare and 1 mA a LED;
        infinite when WLED has no limiter (power_ma or led_ma 0)."""
        if self.power_ma <= 0 or self.led_ma <= 0:
            return np.inf
        return max(0.0, self.power_ma - self.esp_ma - self.spare_ma - pixels)

    def cap(self, led: np.ndarray) -> np.ndarray:
        """Step 3: each LED's factor (n, 0..1). 1 for every LED when the frame is under budget; otherwise the one
        ceiling on a LED's summed levels that brings the frame to the budget (water-filled: LEDs under it untouched)."""
        sums = np.asarray(led, dtype=float).reshape(-1, len(self.channels)).sum(axis=1)
        allowed = self.budget(len(sums)) * 765.0 / self.led_ma if np.isfinite(self.budget(len(sums))) else np.inf
        if sums.sum() <= allowed:
            return np.ones(len(sums))
        ordered = np.sort(sums)
        below = np.concatenate(([0.0], np.cumsum(ordered)))[:-1]          # what the LEDs under each one draw
        above = len(ordered) - np.arange(len(ordered))                     # it and the LEDs over it
        fits = below + above * ordered <= allowed                         # the ceiling can be at least this one
        i = int(np.count_nonzero(fits))                                    # LEDs whose own level fits under it
        ceiling = (allowed - below[i]) / above[i]
        return np.minimum(1.0, np.divide(ceiling, sums, out=np.ones(len(sums)), where=sums > 0))

    def drive(self, desk, raw: bool = False) -> tuple[np.ndarray, np.ndarray]:
        """The LED levels for a frame of desk colour (n x channels, unrounded, 0-255), and each LED's factor (n) from
        the white cap and the power cap together (the light it shows as a share of what was asked: the app's frame)."""
        led, white = self.leds(desk, raw)
        k = self.cap(led)
        return led * k[:, None], white * k

    def seen(self, desk, raw: bool = False, capped: bool = True) -> tuple[np.ndarray, np.ndarray]:
        """What the strip really shows for a frame (as drive() takes it, its LEDs in the frame's order): each LED's
        light as a share of the strip's own white at full (n), after the white cap, the white LED and the power cap
        (capped False: without the power cap, each LED as it shows on its own, as gives() has a colour),
        judged in light by its profile (colour_light); and its colour (n x 3, desk colour at its brightest channel
        255, zeros where dark), the white LED counted as the colour LEDs giving its light (white_channel; without
        one, as each colour LED at its level) and the profile undone (shown). The flash guard's measure."""
        led, _ = self.leds(desk, raw)
        if capped:                              # the wire: drive()'s levels in whole steps, as the driver sends them
            led = np.clip(np.rint(np.nan_to_num(led * self.cap(led)[:, None], nan=0.0)), 0, 255)
        colour = led[:, self._rgb]
        if "white" in self.channels:
            w = self.profile.white_channel
            lit = led[:, [self.channels.index("white")]]
            colour = colour + (lit / 255.0 * np.asarray(w, dtype=float) if w is not None else lit)
        white = self._white_light
        y = colour @ self.light / white if white > 0 else np.zeros(len(colour))
        top = colour.max(axis=1)
        shown = np.zeros_like(colour)
        lit = top > 1e-9
        shown[lit] = self.profile.shown(colour[lit] * (100.0 / top[lit, None]))   # (at 100: shown clips at 255)
        return np.clip(y, 0.0, None), seen_colour(shown)

    def describe(self) -> str:
        return (f"strip: {', '.join(self.channels)} at level {self.level:g}; profile whites "
                f"{'yes' if self.profile.whites is not None else 'no'}, matrix "
                f"{'yes' if self.profile.matrix is not None else 'no'}; white cap"
                f"{', white LED least drive' if self._white is not None else ''} and power cap")


# --- bulbs ----------------------------------------------------------------------------------------------------------

class BulbLeds(NamedTuple):
    """A five-LED bulb's LEDs (LED_NAMES), 0-255 each."""
    red: float = 0.0
    green: float = 0.0
    blue: float = 0.0
    warm: float = 0.0
    cool: float = 0.0

    @property
    def colour(self) -> tuple[float, float, float]:
        return self.red, self.green, self.blue

    def scaled(self, k: float) -> BulbLeds:
        return BulbLeds(*(k * v for v in self))

    def plus(self, other: BulbLeds) -> BulbLeds:
        return BulbLeds(*(a + b for a, b in zip(self, other)))


assert BulbLeds._fields == LED_NAMES


def two_channels_exact(leds: BulbLeds) -> BulbLeds:
    """A bulb's LEDs (0-255) kept to at most BULB_CAP channels' worth at full: a brighter mix is scaled down as a
    whole, so its colour stays the same. Left unrounded (the driver rounds them as it packs the frame)."""
    v = BulbLeds(*(max(0.0, min(255.0, float(c))) for c in leds))
    total = sum(v)
    return v.scaled(BULB_CAP * 255 / total) if total > BULB_CAP * 255 else v


class BulbTranslator:
    """Desk colour on a five-LED bulb's LEDs (BulbLeds), from its profile alone. Each decided here and nowhere else:
    - A white as warm as the warm white LEDs or colder is the white LEDs alone, warm and cool split by the profile
      (ColourProfile.share), so a sweep through whites glides. A warmer white is the profile's warm_white mix at the
      output's level (the warm LEDs with red and blue), or the warm LEDs' white without measured LEDs.
    - A colour is the colour LEDs alone, through the profile: the same colour the pixel lights show (they're the
      reference), its white LEDs dark.
    - Handing over to firelight (under), its white fades out under the colour by the dusk balance (DUSK_WARM_WHITE,
      handover()).
    - A white fading into or out of a colour (fade_white, looks.blend) is that share of the mix, the white shown as a
      white is (above), so a fade's first frame is the white, whatever its kelvin.
    - The colour keeps the rest. No more than BULB_CAP channels' worth at once (drive).
    seen() is what all that really gives, as light and desk colour: the flash guard's measure."""

    def __init__(self, profile: ColourProfile, dusk_warm_white: float | None = None):
        self.profile = profile
        self.dusk = max(0.0, min(1.0, DUSK_WARM_WHITE if dusk_warm_white is None else float(dusk_warm_white)))
        self._outputs = Recent()                # output()'s last
        self._seen = Recent()                   # seen()'s last, by LED levels

    def desk(self, rgb=None, kelvin: float | None = None) -> DeskColour:
        """An output's colour (Output.rgb, or its white Output.kelvin) as desk colour: a white without a kelvin is the
        warm white LEDs' own."""
        if rgb is not None:
            return DeskColour.from_rgb(rgb)
        return from_kelvin(kelvin if kelvin is not None else self.profile.warm)

    def leds(self, desk: DeskColour, level: float, under=None, fade_white=None) -> BulbLeds:
        """Desk colour on the LEDs at full strength, before its level (0-1, the output's own, for the warm whites).
        A white (desk.white_k) is shown as a white; under and fade_white are (kelvin, share) or None."""
        if desk.white_k is not None:
            return self.white(desk.white_k, level)
        su, sw = shares(under, fade_white)
        colour = BulbLeds(*self.profile.colour_one(*desk.to_rgb()))
        mix = BulbLeds()
        if sw < 1:
            mix = self.handover(colour, under[0] if su > 0 else 0.0, su / (1 - sw), level).scaled(1 - sw)
        if sw > 0:
            mix = mix.plus(self.white(fade_white[0], level).scaled(sw))
        return mix

    def drive(self, desk: DeskColour, level: float, under=None, fade_white=None) -> BulbLeds:
        """The light each LED gives (0-255 each, unrounded, two channels' worth at most): leds() at its level."""
        return two_channels_exact(self.leds(desk, level, under, fade_white).scaled(level))

    def output(self, rgb, kelvin: float | None, level: float, under=None, fade_white=None) -> BulbLeds:
        """drive() for an output's colour (desk()): what the bulb's driver sends (mix) and seen() measures. The last
        are kept (Recent), so a send works it out once: the flash guard measures it (and it at full, for how lit it
        is), then the bulb sends it."""
        return self._outputs.get((rgb, kelvin, level, under, fade_white),
                                 lambda: self.drive(self.desk(rgb, kelvin), level, under, fade_white))

    def white(self, k: float, level: float = 1.0) -> BulbLeds:
        """A white at k on the bulb's LEDs at full strength (leds())."""
        warm = self.profile.warm_white(k, level)
        if warm is None:
            return self.white_leds(k)
        return BulbLeds(*(float(c) for c in warm))

    def white_leds(self, k: float) -> BulbLeds:
        """The white LEDs alone at full strength for a white at k, or at their warmest if k is warmer, warm and cool
        split by the profile (ColourProfile.share)."""
        share = self.profile.share(max(k, self.profile.warm))
        return BulbLeds(warm=(1 - share) * 255, cool=share * 255)

    @functools.cached_property
    def light_key(self) -> tuple:
        """What gives() depends on: two bulbs with the same key give the same light for every colour."""
        return ("bulb", self.profile.name)

    def gives(self, rgb) -> float:
        """The light a colour (the desk's red, green and blue, 0-255 as light) gives on this bulb at full, as a share
        of 255, 255, 255's: its LEDs as drive() has them (BULB_CAP included), judged in light by the profile's
        measured LEDs (light(), or colour_light without them). colour.light_output asks this."""
        def y(c):
            v = self.drive(DeskColour.from_rgb(c), 1.0)
            got = self.light(v)
            return self.profile.colour_light(v.colour) if got is None else got
        white = y((255.0, 255.0, 255.0))
        return y(tuple(max(0.0, min(255.0, float(c))) for c in rgb)) / white if white > 0 else 0.0

    def light(self, v: BulbLeds) -> float | None:
        """The light (Y) LEDs at these levels give, from the profile's measured LEDs; None without them."""
        y = self._white_y
        return None if y is None else self.profile.colour_light(v.colour) + (v.warm * y[0] + v.cool * y[1]) / 255

    @functools.cached_property
    def _white_y(self) -> tuple[float, float] | None:
        """light()'s warm and cool white LEDs' light at 255, from the profile's measured LEDs; None without them."""
        measured = self.profile.leds
        if measured is None or len(measured) < len(LED_NAMES):
            return None
        y = dict(zip(LED_NAMES, (led_y for _, led_y, _ in measured)))
        return y["warm"], y["cool"]

    def _on_colour(self, v: BulbLeds) -> tuple[float, float, float]:
        """LEDs at these levels as the colour LEDs alone giving the same light and colour (unbounded): the white LEDs
        by ColourProfile.warm_on_colour_leds and cool_on_colour_leds."""
        (w0, w1, w2), (c0, c1, c2) = self._whites_on_colour
        warm, cool = v.warm, v.cool
        return (v.red + (warm * w0 + cool * c0) / 255, v.green + (warm * w1 + cool * c1) / 255,
                v.blue + (warm * w2 + cool * c2) / 255)

    @functools.cached_property
    def _whites_on_colour(self) -> tuple:
        """_on_colour's warm and cool white LEDs at 255 as the colour LEDs, as plain floats."""
        return tuple(self.profile.warm_on_colour_leds.tolist()), tuple(self.profile.cool_on_colour_leds.tolist())

    def _light_of(self, v: BulbLeds) -> float:
        """The light LEDs at these levels give: from the measured LEDs (light()), or as the colour LEDs giving it."""
        got = self.light(v)
        return self.profile.colour_light(self._on_colour(v)) if got is None else got

    @functools.cached_property
    def _full(self) -> float:
        """The light of the bulb's own white at full (its warm white LEDs' white, drive()): seen()'s 1."""
        return self._light_of(self.drive(self.desk(), 1.0))

    def seen(self, v: BulbLeds) -> tuple[np.ndarray, np.ndarray]:
        """What the bulb really shows with its LEDs giving this light (0-255 each, as light: its driver's wire, the
        bytes through the bulb's dimmer, drivers.WledE131SunBulb.seen): its light as a share of its own white at full
        (one row), and its colour (one row of desk colour at its brightest channel 255, zeros when dark). The white
        LEDs counted as the colour LEDs giving the same light and colour, the profile undone (shown). So a fire
        handing over by light is seen as the fire it mostly is, and a strobe on the white LEDs alone is seen. The
        flash guard's measure."""
        v = BulbLeds(*(max(0.0, min(255.0, float(c))) for c in v))
        return self._seen.get(tuple(v), lambda: _frozen(*self._seen_leds(v)))

    def _seen_leds(self, v: BulbLeds) -> tuple[np.ndarray, np.ndarray]:
        """seen() for LEDs at these levels, worked out."""
        y = max(0.0, self._light_of(v) / self._full) if self._full > 0 else 0.0
        on = tuple(max(c, 0.0) for c in self._on_colour(v))
        top = max(on)
        rgb = self.profile.shown_one(*(c * 100 / top for c in on)) if top > 1e-9 else (0.0, 0.0, 0.0)
        return np.array([y]), np.array([seen_colour_one(*rgb)])

    def handover(self, colour: BulbLeds, k: float, s: float, level: float) -> BulbLeds:
        """The colour (white LEDs dark) with the white at k it hands over from, s (0-1) of the bulb's light still the
        white's, by the dusk balance (DUSK_WARM_WHITE):
        - its 0 end, s is a share of the light the LEDs give (measured by the profile): the white shown as before
          dusk (white()) and the colour, as bright as both can be with exactly that share, so the colour LEDs run
          full while the white is under s and the white fades out as the fire comes in, and at s = 1 it's the white
          before dusk, with no step. Without measured LEDs, the 1 end.
        - its 1 end, s is a share of drive, on the white LEDs at k or their warmest (white_leds)."""
        s = max(0.0, min(1.0, s))
        if s <= 0:
            return colour
        today = colour.scaled(1 - s).plus(self.white_leds(k).scaled(s))
        under = self.white(k, level)
        lc, lu = self.light(colour), self.light(under)
        if self.dusk >= 1 or lu is None or lu <= 0:
            return today
        if s >= 1:
            match = under
        elif lc <= 0:
            match = under.scaled(s)
        else:
            if s * lc <= (1 - s) * lu:
                a, b = 1.0, s * lc / ((1 - s) * lu)
            else:
                a, b = (1 - s) * lu / (s * lc), 1.0
            match = colour.scaled(a).plus(under.scaled(b))
            top = max(match.colour)
            if top > 255:
                match = match.scaled(255 / top)
        return match.scaled(1 - self.dusk).plus(today.scaled(self.dusk))

    def whole_warm(self, warm: float, colour: tuple, top: float, cool: float) -> tuple[int, tuple[float, float, float]]:
        """The warm white LEDs' byte for a frame (lifted to 255 as the driver's frame is), and the colour LEDs with its
        rounding made up. The warm LEDs give about 51 times the colour LEDs' light, so a small warm share (a white
        fading into a colour, the end of a handover) is only 1 to 3 of their steps: rounded alone, it was up to a
        fifth off and jumped a step at a time in a glide. What rounding takes or adds is given back on the colour LEDs
        as the same warm white (ColourProfile.warm_on_colour_leds), at their fine steps. Rounded down instead of to
        the nearest when making it up would push a colour LED past 255 or the mix past BULB_CAP (a light frame's:
        top / 255 of full; the cool white LEDs count too, lit while a white fades into a colour), so neither is ever
        crossed. A white on the white LEDs alone keeps the colour LEDs dark."""
        step = self.profile.warm_on_colour_leds / 255         # the colour LEDs' warm white for one warm step
        cap = BULB_CAP * 255 * 255 / top                      # the frame's two channels' worth, in its bytes
        whole = max(0, min(255, round(warm)))
        if max(colour) <= 0:
            return whole, colour
        for w in dict.fromkeys((whole, max(0, min(255, math.ceil(warm - 1e-9))))):
            made = tuple(c + (warm - w) * s for c, s in zip(colour, step))
            if min(made) < -0.5:                              # would take a colour LED below 0 by more than rounding
                continue
            made = tuple(max(0.0, c) for c in made)           # the values sent: the cap is checked on these
            if max(made) <= 255 and sum(made) + w + cool <= cap + 1e-6:
                return w, made
        return whole, colour

    def describe(self) -> str:
        return (f"bulb: {', '.join(LED_NAMES)}; measured LEDs {'yes' if self.profile.leds is not None else 'no'}; "
                f"warm white {self.profile.warm:g} K; dusk balance {self.dusk:g}; at most {BULB_CAP:g} channels' worth")


# --- lamps ----------------------------------------------------------------------------------------------------------

# The lamps' gamma table: Lamp OS shows a colour's 0-255 through it (the LEDs as sent are not what the lamps show; it
# shows them as they are), so the lamps showed far less than the room: 128/255 gave 16% of their light, not
# half, and anything 23/255 or less gave none (Peter, 19 Oct: "pretty dim, or seemingly off"). Theatre's
# Bright scene at master 14% sent the lamps 14/255: off.
LAMP_GAMMA_TABLE = (
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1,
    1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 5, 6,
    6, 6, 6, 7, 7, 7, 8, 8, 8, 9, 9, 9, 10, 10, 10, 11, 11, 11, 12, 12, 13, 13, 13, 14, 14, 15, 15, 16, 16, 17,
    17, 18, 18, 19, 19, 20, 20, 21, 21, 22, 22, 23, 24, 24, 25, 25, 26, 27, 27, 28, 29, 29, 30, 31, 31, 32, 33, 34, 34, 35,
    36, 37, 38, 38, 39, 40, 41, 42, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63,
    64, 65, 66, 68, 69, 70, 71, 72, 73, 75, 76, 77, 78, 80, 81, 82, 84, 85, 86, 88, 89, 90, 92, 93, 94, 96, 97, 99, 100, 102,
    103, 105, 106, 108, 109, 111, 112, 114, 115, 117, 119, 120, 122, 124, 125, 127, 129, 130, 132, 134, 136, 137, 139, 141, 143, 145, 146, 148, 150, 152,
    154, 156, 158, 160, 162, 164, 166, 168, 170, 172, 174, 176, 178, 180, 182, 184, 186, 188, 191, 193, 195, 197, 199, 202, 204, 206, 209, 211, 213, 215,
    218, 220, 223, 225, 227, 230, 232, 235, 237, 240, 242, 245, 247, 250, 252, 255)
LAMP_GAMMA = 2.6
LAMP_FLOOR = 44       # the least a lit lamp is sent: 3 after the gamma table, so its LEDs stay on (at 1-2/255)
                      # even with the lamp's own brightness setting down to about 40%
LAMP_DARK = 0.1       # a colour fainter than this (0-255) is black: the wisp lets the lamps go (see WispDriver)


class LampTranslator:
    """Desk colour on the lamps: a black box, only their light curve known (LAMP_GAMMA, LAMP_FLOOR, LAMP_DARK)."""

    def __init__(self, gain: float = 1.0):
        self.gain = gain      # the lamps' trim (lights.json "level"): light times this, before the curve

    light_key = ("lamps",)

    def gives(self, rgb) -> float:
        """The light a colour (0-255 as light) gives on the lamps at full, of white's: unmeasured, so the reference
        light's (colour.light_output without a model: the bar's). colour.light_output asks this."""
        return light_output(rgb)

    def drive(self, desk: DeskColour) -> tuple[float, float, float]:
        """Desk colour (as light, like every other light gets it) as the lamps must be sent it (0-255 red, green,
        blue) to give that much light. The brightness is undone from the lamps' gamma, so a colour at 5% gives 5% of
        the lamps' light, as the bar does; the hue is left as the lamps have always shown it (the colour's channels
        keep their proportions as sent). Above LAMP_DARK a lamp never drops below LAMP_FLOOR, the least it can show.
        No steps on the way: the floor takes over from the curve where they meet. The one step is the last one,
        floor to off, and the lamps can show nothing between."""
        rgb = [max(0.0, min(255.0, float(c))) for c in desk.to_rgb()]
        top = max(rgb, default=0.0)
        if top < LAMP_DARK:
            return (0, 0, 0)
        light = min(1.0, self.gain * top / 255)
        sent = max(LAMP_FLOOR, 255 * light ** (1 / LAMP_GAMMA))
        return tuple(c * sent / top for c in rgb)

    def sent(self, desk: DeskColour) -> tuple[int, int, int]:
        """A colour as the wisp is sent it: drive() in whole values (it takes them in 8 bits)."""
        return tuple(int(round(c)) for c in self.drive(desk))

    def seen(self, frame) -> tuple[np.ndarray, np.ndarray]:
        """What the lamps really show for a palette (rows of desk colour, XYZ): each colour as it's sent (sent()),
        its light as a share of the lamps' white at full (the top sent value back through the lamps' gamma, its
        colour by the reference light: gives()), and its colour (desk colour at its brightest channel 255, zeros
        where dark). The flash guard's measure."""
        rgb = np.clip(rgb_many(frame), 0.0, 255.0)            # drive() and sent(), every row at once
        top = rgb.max(axis=1)
        lit = top >= LAMP_DARK
        shown = np.zeros_like(rgb)
        if lit.any():
            sent = np.maximum(LAMP_FLOOR, 255 * np.minimum(1.0, self.gain * top[lit] / 255) ** (1 / LAMP_GAMMA))
            shown[lit] = np.round(rgb[lit] * sent[:, None] / top[lit, None])
        y = np.zeros(len(rgb))
        most = shown.max(axis=1)
        on = most > 0
        if on.any():
            y[on] = (most[on] / 255) ** LAMP_GAMMA * light_many(shown[on] * 255 / most[on, None])
        return y, seen_colour(shown)

    def describe(self) -> str:
        return f"lamps: red, green, blue through gamma {LAMP_GAMMA:g}, floor {LAMP_FLOOR}, trim {self.gain:g}"


# --- which translator a light gets ------------------------------------------------------------------------------------

def for_light(driver, profile: ColourProfile, channels: tuple[str, ...] | None = None, gain: float = 1.0,
              model: tuple[float, float] | None = None):
    """The translator a light gets, by its driver class's kind (driver.KIND: "strip", "bulb", "lamps"): the one place
    one is made (each driver makes its own here; --dry-run describes one). A strip's runs its profile at the driver's
    LEVEL in its channels, under model: its LEDs' mA at full and its power limit, as WLED last reported them (data
    the driver passes in; None: the driver's own figures, before WLED has said). None for a kind with no colour."""
    kind = driver.KIND
    if kind == "strip":
        led_ma, power_ma = model if model is not None else (driver.LED_MA, driver.POWER_MA)
        return StripTranslator(profile, driver.LEVEL, led_ma, power_ma, driver.ESP_MA, driver.SPARE_MA,
                               tuple(channels or driver.CHANNELS))
    if kind == "bulb":
        return BulbTranslator(profile)
    if kind == "lamps":
        return LampTranslator(gain)
    return None
