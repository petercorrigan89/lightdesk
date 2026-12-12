"""Saved looks (stage "cues") and the maths for fading between two outputs."""
import math
import re
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

from .colour import DeskColour
from .drivers import Output
from .engine import white_output
from .files import load_json, save_json
from .translate import desk_colour

EFFECT_FADE_OUT = 2.5     # seconds the room glides back from a show or a colour test (desk, colourtest)


@dataclass
class Look:
    id: str
    name: str
    fade: float                                   # seconds
    lights: dict[str, dict] = field(default_factory=dict)   # light id -> saved LightState fields


class LookStore:
    """Looks live in looks.json next to lights.json, written atomically so a crash can't corrupt it."""

    def __init__(self, path: Path):
        self.path = path
        self.looks: list[Look] = []
        data = load_json(path, "looks.json") or {}
        for l in data.get("looks", []) if isinstance(data.get("looks"), list) else []:
            # A look that can't be used is skipped, not allowed to stop the desk starting.
            if isinstance(l, dict) and isinstance(l.get("id"), str) and isinstance(l.get("name"), str):
                fade = l.get("fade")
                lights = l.get("lights")
                self.looks.append(Look(l["id"], l["name"],
                                       float(fade) if isinstance(fade, (int, float)) and math.isfinite(fade) else 3.0,
                                       lights if isinstance(lights, dict) else {}))

    def save(self) -> None:
        save_json(self.path, {"looks": [asdict(l) for l in self.looks]}, indent=2)

    def get(self, look_id: str) -> Look | None:
        return next((l for l in self.looks if l.id == look_id), None)

    def new_id(self, name: str) -> str:
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "look"
        taken = {l.id for l in self.looks}
        n, candidate = 1, base
        while candidate in taken:
            n += 1
            candidate = f"{base}-{n}"
        return candidate


@dataclass
class Fade:
    start: float
    duration: float
    frm: Output

    def progress(self) -> float:
        return 1.0 if self.duration <= 0 else min(1.0, (time.monotonic() - self.start) / self.duration)


def blend(a: Output, b: Output, t: float) -> Output:
    """The output t of the way (0-1) from a to b, every field carried, so t = 0 shows a and t near 1 shows b:
    - whites stay true whites when both ends are white;
    - a white fading to or from a colour goes across as its share (fade_white): a white end is all white (share 1),
      a colour none, unless it's part way through a fade itself; a handover to firelight's white LEDs' share (under)
      goes across the same way, its own share at a handover end, 0 at any other;
    - the exact level and the flame (how far a colour is a flame, 0-1) ease like the level;
    - only b at t >= 1 keeps raw (calibration levels aren't a colour to mix).
    An end that's off, or has no colour at all (the colour test's "others off"), holds the other end's look."""
    if t >= 1:
        return b
    ease = t * t * (3 - 2 * t)   # smoothstep: gentle start and finish, like a stage crossfade
    # Fading from or to "off" means fading brightness from or to the dimmest level.
    a_level = a.brightness if a.on else 1
    b_level = b.brightness if b.on else 1
    level = max(1, round(a_level + (b_level - a_level) * ease))
    exact = None
    if a.exact is not None or b.exact is not None:
        ea = a.exact if a.exact is not None else a.brightness
        eb = b.exact if b.exact is not None else b.brightness
        # An off end is the dimmest level, as for brightness, or the on end's own if that's dimmer still.
        ea, eb = (ea if a.on else min(1.0, eb)), (eb if b.on else min(1.0, ea))
        exact = ea + (eb - ea) * ease
    on = a.on or b.on
    # An end that's off (or has nothing to show) takes the other end's look: a white fading up from off (a light
    # switched back on) or down to off stays the same true white all the way, and a colour doesn't drift through a
    # random one.
    if not a.on or (a.rgb is None and a.kelvin is None):
        a = replace(b, on=a.on)
    if not b.on or (b.rgb is None and b.kelvin is None):
        b = replace(a, on=b.on)
    if a.rgb is None and b.rgb is None:
        if a.kelvin is None or b.kelvin is None:
            return Output(on, level, exact=exact)            # (neither end has anything to show)
        return white_output(on, level, a.kelvin + (b.kelvin - a.kelvin) * ease, exact)
    # A colour and a white (or two colours) mix as desk colour, by their light (XYZ).
    xa, xb = (np.asarray(desk_colour(o.rgb, o.kelvin).xyz) for o in (a, b))
    rgb = DeskColour(xa + (xb - xa) * ease).to_rgb()   # unrounded: the driver rounds once, at its wire
    under = _share_across(a.under if a.rgb is not None else None, b.under if b.rgb is not None else None, ease)
    fade_white = _share_across(_fade_white(a), _fade_white(b), ease)
    flame = float(a.flame) + (float(b.flame) - float(a.flame)) * ease
    return Output(on, level, rgb=rgb, exact=exact, flame=flame, under=under, fade_white=fade_white)


def _fade_white(o: Output) -> tuple[float, float] | None:
    """An end's white part, as Output.fade_white: a white all of it, a colour its own (none, or a fade's)."""
    if o.rgb is None:
        return float(o.kelvin), 1.0
    return o.fade_white


def _share_across(pa, pb, ease: float) -> tuple[float, float] | None:
    """A (kelvin, share) part ease of the way from one end's to the other's; an end without one is share 0 at the
    other's kelvin."""
    if pa is None and pb is None:
        return None
    ka, sa = pa if pa is not None else (pb[0], 0.0)
    kb, sb = pb if pb is not None else (ka, 0.0)
    return ka + (kb - ka) * ease, sa + (sb - sa) * ease
