"""The colour-match test (scripts/colour-match-test.ps1): a few lights held on fixed colours so Peter can compare them
by eye (the bar's embers red beside a sconce stepping through deeper reds, then the same for the soft white), every
other light held off so nothing distracts.

It is not a second system deciding the lights: the show keeps running underneath, and the outputs (outputs.py, the one
thing that sends to the lights) mix this hold over it, through the same flash limit and drivers as everything else.
Taking over glides in (TAKE_GLIDE); a new candidate shows at once, so two can be compared; letting go glides back to
whatever the show is doing by then (RELEASE_GLIDE). Nothing is saved or learned, so the room is back exactly as it
would have been.

Each light's colour profile (colourprofile.py) applies here as everywhere: what a light is asked to show goes through
its profile on the way out, and the saved answers (wire) are the numbers actually sent, after the profile. So they
stay the device's raw inputs whatever the profiles are: a match measured with a profile in place is still a fact about
the LEDs, usable to refit the profile.

The hold ends by itself `seconds` after the last show (the desk-side timeout): a script that crashes, loses the
network or is closed can't leave the room stuck. The script refreshes it while it runs.

Calibration (scripts/calibration-capture.ps1) uses the same hold, photographing one light at a time with the rest
off: a light can be held on a Follows-the-sun hour ({"sun_step": "20:00"}: what the desk sends it then, through its
profile; with "full": true the same colour at the desk's full level, its brightest channel at 255; with
"brightness": 0-1 at that share of it, as the desk's master fader scales a show), on raw LED levels past the profile ({"raw": [...]}: the bar's red, green, blue; a bulb's red, green, blue,
warm white, cool white), or the whole room held dark ({"dark": true}).
"""
from __future__ import annotations

import time

from dataclasses import replace

from . import clock
from .drivers import Output
from .engine import white_output
from .looks import EFFECT_FADE_OUT
from .translate import dark_behind_art, desk_rows, wire_rows

TAKE_GLIDE = 1.0          # seconds the room takes to go over to the test
RELEASE_GLIDE = EFFECT_FADE_OUT   # seconds it takes to go back to the show
DEFAULT_SECONDS = 60      # the hold ends by itself this long after the last show
MAX_SECONDS = 600
OFF = Output(False, 1)
CHANNEL_WORDS = {"warm": "warm white", "cool": "cool white"}    # a channel's name in the raw ask's reason


def parse(spec, light_ids, sun=None, profiles=None) -> tuple[dict[str, Output], Output | None, float]:
    """What a show asks for: {"lights": {id: {"rgb": [r, g, b]} or {"kelvin": k}, with "brightness" 1-100; or
    {"sun_step": "HH:MM"}; or {"raw": [levels]}}, "others": "off" (every other light held off) or "show" (left to
    the show), "seconds": the hold's timeout}; or {"dark": true, "seconds": n}, every light held off.
    sun(light id, hour) gives what Follows the sun sends a light at that hour; profiles: light id -> its registry
    Profile (profiles.py), whose raw_channels say how many raw levels it takes, by name (a light not in it takes none).
    Gives (held outputs by light, what every other light shows or None, seconds). A bad ask raises ValueError with
    the reason in words."""
    if not isinstance(spec, dict):
        raise ValueError('send {"lights": {...}}')
    if spec.get("dark") is True:
        if "lights" in spec:
            raise ValueError('"dark" holds every light off: give no "lights"')
        return {}, OFF, _seconds(spec)
    lights = spec.get("lights")
    if not isinstance(lights, dict) or not lights:
        raise ValueError('"lights" must name at least one light: {"bar": {"rgb": [255, 36, 0], "brightness": 50}}')
    held = {}
    for lid, ask in lights.items():
        if lid not in light_ids:
            raise ValueError(f"no light called {lid!r}")
        held[lid] = _output(lid, ask, sun, profiles or {})
    others = spec.get("others", "off")
    if others not in ("off", "show"):
        raise ValueError('"others" must be "off" or "show"')
    return held, (OFF if others == "off" else None), _seconds(spec)


def _seconds(spec) -> float:
    seconds = spec.get("seconds", DEFAULT_SECONDS)
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 5 <= seconds <= MAX_SECONDS:
        raise ValueError(f'"seconds" must be 5-{MAX_SECONDS}')
    return float(seconds)


def _whole(v, lo: int, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _output(lid: str, ask, sun, profiles: dict) -> Output:
    if not isinstance(ask, dict):
        raise ValueError(f"{lid}: give rgb or kelvin, and brightness")
    if "sun_step" in ask:
        return _sun_step(lid, ask["sun_step"], sun, ask.get("full", False), ask.get("brightness"))
    if "raw" in ask:
        return _raw(lid, ask["raw"], profiles.get(lid))
    b = ask.get("brightness")
    if isinstance(b, bool) or not isinstance(b, int) or not 1 <= b <= 100:
        raise ValueError(f"{lid}: brightness must be a whole number 1-100")
    rgb, kelvin = ask.get("rgb"), ask.get("kelvin")
    if (rgb is None) == (kelvin is None):
        raise ValueError(f"{lid}: give rgb or kelvin (one of them)")
    if rgb is not None:
        if (not isinstance(rgb, list) or len(rgb) != 3
                or not all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in rgb)):
            raise ValueError(f"{lid}: rgb must be three whole numbers 0-255")
        return Output(True, b, rgb=tuple(rgb))
    if isinstance(kelvin, bool) or not isinstance(kelvin, int) or not 1000 <= kelvin <= 6500:
        raise ValueError(f"{lid}: kelvin must be a whole number 1000-6500")
    return white_output(True, b, kelvin)


def _sun_step(lid: str, when, sun, full=False, brightness=None) -> Output:
    """What Follows the sun sends this light at an hour ("HH:MM"). Full: the same colour at full level (brightness
    100, as the desk sets any level), so the brightest channel on the wire is 255 and the others are fine enough to
    measure. Brightness (0-1, above 0): the step at that share, the way the master fader scales a show (the desk's
    gain, sun(..., gain)), so it goes out as any dimmed show does."""
    if not isinstance(full, bool):
        raise ValueError(f"{lid}: full must be true or false")
    if brightness is not None:
        if isinstance(brightness, bool) or not isinstance(brightness, (int, float)) or not 0 < brightness <= 1:
            raise ValueError(f"{lid}: brightness must be a number above 0, up to 1")
        if full:
            raise ValueError(f"{lid}: give full or brightness, not both")
    if sun is None:
        raise ValueError(f"{lid}: sun_step isn't available here")
    hour = clock.parse_clock(when)
    if hour is None:
        raise ValueError(f'{lid}: sun_step must be a time "HH:MM", like "20:00"')
    out = sun(lid, hour, 1.0 if brightness is None else float(brightness))
    if not full:
        return out
    if not out.on:
        raise ValueError(f"{lid}: is off at {when}, so there is no colour to show at full")
    return replace(out, brightness=100, exact=100.0)


def _raw(lid: str, levels, profile) -> Output:
    """The LEDs' own levels, past the colour profile, one per channel in the light's own order (profile.channels):
    the bar's red, green, blue; a bulb's red, green, blue, warm white, cool white (never past its raw_cap: a bulb's
    two channels' worth at full, BULB_CAP, as everywhere)."""
    if profile is None or profile.raw_channels is None:
        raise ValueError(f"{lid}: raw levels are for the bar and the WLED bulbs only")
    n = profile.raw_channels
    names = ", ".join(CHANNEL_WORDS.get(c, c) for c in profile.channels)
    if not isinstance(levels, list) or len(levels) != n or not all(_whole(c, 0, 255) for c in levels):
        raise ValueError(f"{lid}: raw must be {n} whole numbers 0-255 ({names})")
    cap = profile.raw_cap
    if cap is not None and sum(levels) > cap * 255:
        raise ValueError(f"{lid}: raw adds up past {round(cap * 255)} ({cap:g} LEDs' worth at full, its cap)")
    rgb = tuple(levels[profile.channels.index(c)] for c in ("red", "green", "blue"))
    return Output(True, 100, rgb=rgb, exact=100.0, raw=tuple(levels))


def wire(light, out: Output | None = None) -> dict:
    """The numbers that go on the wire to this light, so the saved answers say exactly what he saw: a bulb's dimmer
    and LEDs (red, green, blue, warm white, cool white), the bar's first lit LED (red, green, blue, after its
    translator: colour profile, LEVEL and white cap, or past them for a raw hold, then the whole bar's power cap) and
    which LED it is. Always after the light's colour profile: the device's raw inputs.
    out None: what the light was last really sent (Outputs.send's last_sent and frame, after the flash guard: a hold
    it held back shows as held); {} if nothing yet. out given: what it would be sent for that hold, before any send
    (a dry run, or the answer to a show). Both go out the send path's own way (translate.wire_rows)."""
    drv = light.driver
    if out is None:
        out, frame = light.last_sent, light.frame
        if out is None:
            return {}
    elif light.profile.frame:                    # the held frame, as Boss.frame makes it for a settled hold
        frame = dark_behind_art(light.profile, desk_rows(out, light.profile.pixels))
    if light.profile.frame:
        if frame is None:
            return {}
        raw = out.on and out.raw is not None     # calibration: the levels as asked, past the profile and LEVEL
        sent = wire_rows(light.profile, out, frame, raw)
        lit = [i for i, row in enumerate(sent) if row.any()]
        i = lit[0] if lit else 0
        led = drv.corrected(sent, raw)[i]        # the whole frame: the power cap is the whole bar's
        return {"led": [int(c) for c in led], "index": i, **({"raw": True} if raw else {})}
    if hasattr(drv, "frame"):             # E1.31: a dimmer and the LEDs at full (WledE131SunBulb.frame)
        dim, leds = drv.frame(out)
        return {"dimmer": int(dim), "channels": [int(c) for c in leds]}
    return {}


class ColourTest:
    """The hold: which lights show what, and how much of the room it has (share). clock is swappable for tests.

    The share moves on from where it is, never jumps: up towards 1 (TAKE_GLIDE for the whole way) until the hold
    ends, then down to 0 from wherever it got to (RELEASE_GLIDE for the whole way). A show part way through either
    glide carries on up from where the share is; a stop part way through the glide in turns straight back."""

    def __init__(self, clock=None):
        self.clock = clock or (lambda: time.monotonic())   # (looked up each time, so a test's clock reaches it)
        self.held: dict[str, Output] = {}
        self.others: Output | None = None
        self.mark = (0.0, 0.0)         # (when, share then): the last show, from which the share rises
        self.until = 0.0               # when it ends by itself (the timeout), unless shown again
        self.ended: float | None = None  # when it was stopped

    def show(self, held: dict[str, Output], others: Output | None, seconds: float) -> None:
        """Hold these; a new show while one is on changes the held colours at once (no glide in again)."""
        now = self.clock()
        self.mark = (now, self.share(now))
        self.held, self.others, self.until, self.ended = dict(held), others, now + seconds, None

    def stop(self) -> None:
        now = self.clock()
        if self.ended is None and self.running(now):
            self.ended = min(now, self.until)

    def running(self, now: float | None = None) -> bool:
        """Holding the room (letting go counts until the glide back is done)."""
        now = self.clock() if now is None else now
        return self._holding() and (now < self._end() or self.share(now) > 0)

    def _holding(self) -> bool:
        """Something is held: named lights, or every light (a dark frame holds no light by name)."""
        return bool(self.held) or self.others is not None

    def _end(self) -> float:
        return self.until if self.ended is None else min(self.ended, self.until)

    def seconds_left(self, now: float | None = None) -> float:
        now = self.clock() if now is None else now
        return 0.0 if self.ended is not None else max(0.0, self.until - now)

    def share(self, now: float) -> float:
        """How much of the room the test has, 0-1 (eased where it is mixed in)."""
        if not self._holding():
            return 0.0
        t0, s0 = self.mark
        end = self._end()
        top = min(1.0, s0 + max(0.0, min(now, end) - t0) / TAKE_GLIDE)   # risen to by now, or by the end
        return top if now < end else max(0.0, top - (now - end) / RELEASE_GLIDE)

    def output(self, light_id: str, now: float) -> tuple[float, Output] | None:
        """(share, what the test holds this light on), or None when the test leaves it to the show."""
        if self._holding() and not self.running(now):
            self.held, self.others, self.ended = {}, None, None       # over: nothing held any more
        return self.holds(light_id, now)

    def holds(self, light_id: str, now: float) -> tuple[float, Output] | None:
        """output's answer, only read: nothing is let go (for a look from outside the tick, such as the flash log's,
        which must never move the test on). Over, the share is 0, so the answer is output's."""
        share = self.share(now)
        if share <= 0:
            return None
        out = self.held.get(light_id, self.others)
        return None if out is None else (share, out)
