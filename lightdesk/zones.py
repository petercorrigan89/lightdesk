"""A light's zones (rebuild step 3, chunk D): the parts of one light the director plans like small lights.

A zone is a run of pixels (a strip's run, or one bulb of a fixture) and, for every zone but the first, the pixel of
an earlier zone it flows on from: the vine's runner carries on from the top of the climber, its two gallery shoots
branch off the runner. That gives every pixel a flow distance (the first pixel 0, one more per pixel along the
flow, a branch starting one past the pixel it leaves), so anything that travels the light (a chase, a swell) runs up
the climber, along the runner and out of both shoots, in the order the light is built. Pixels marked dark (behind
the art) stay dark whatever plays. A light without zones is one zone, the director's ZONE.

lights.json, on a pixel light:
    "zones": [{"name": "climber", "pixels": [0, 21]},
              {"name": "runner", "pixels": [22, 158], "from": ["climber", 21]},
              {"name": "dj-shoot", "pixels": [159, 208], "from": ["runner", 35]}, ...],
    "dark": [[163, 170], 199]
A zone's "pixels" is its first and last pixel in flow order (the first may be the higher one, for a run wired
against the flow). The zones together cover every pixel once. A fixture's bulbs (lights.json "fixtures") are zones
of the fixture, one pixel each, in its order; a ring's flow comes back round to its first bulb.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Zone:
    name: str
    first: int                            # its first pixel along the flow
    last: int                             # its last (lower than first for a run wired against the flow)
    joins: tuple[str, int] | None = None  # (zone, pixel) it flows on from; None for the light's first zone

    @property
    def pixels(self) -> range:
        step = 1 if self.last >= self.first else -1
        return range(self.first, self.last + step, step)


class Zones:
    """One light's zones: where each pixel sits along the flow, the order a chase takes, the pixels kept dark."""

    def __init__(self, zones, pixels: int, dark=(), loop: bool = False):
        self.zones: tuple[Zone, ...] = tuple(zones)
        self.pixels, self.loop = int(pixels), loop
        if not self.zones:
            raise ValueError("a light's zones need at least one zone")
        names = [z.name for z in self.zones]
        if len(set(names)) != len(names):
            raise ValueError(f"zone names repeat: {names}")
        owner: dict[int, str] = {}
        for z in self.zones:
            for px in z.pixels:
                if not 0 <= px < self.pixels:
                    raise ValueError(f"zone {z.name!r}: pixel {px} is outside the light's {self.pixels}")
                if px in owner:
                    raise ValueError(f"pixel {px} is in both {owner[px]!r} and {z.name!r}")
                owner[px] = z.name
        if len(owner) != self.pixels:
            missing = sorted(set(range(self.pixels)) - set(owner))
            raise ValueError(f"pixels in no zone: {missing[:8]}{'...' if len(missing) > 8 else ''}")
        dist = np.zeros(self.pixels, dtype=int)
        self.start: dict[str, int] = {}
        for i, z in enumerate(self.zones):
            if i == 0:
                if z.joins is not None:
                    raise ValueError(f"the first zone ({z.name!r}) starts the flow: it can't flow on from another")
                at = 0
            else:
                if z.joins is None:
                    raise ValueError(f"zone {z.name!r}: say which pixel of an earlier zone it flows on from")
                parent, px = z.joins
                if parent not in self.start or owner.get(px) != parent:
                    raise ValueError(f"zone {z.name!r}: flows on from pixel {px} of {parent!r}, which isn't an "
                                     "earlier zone's pixel")
                at = int(dist[px]) + 1
            self.start[z.name] = at
            for k, px in enumerate(z.pixels):
                dist[px] = at + k
        self.dist = dist                                  # each pixel's place along the flow
        self.length = int(dist.max()) + 1                 # how long the flow is, in pixels
        self.dark = np.array(sorted({int(p) for p in dark}), dtype=int)
        if self.dark.size and (self.dark.min() < 0 or self.dark.max() >= self.pixels):
            raise ValueError(f"dark pixels outside the light's {self.pixels}")

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(z.name for z in self.zones)

    def order(self) -> list[str]:
        """The zones in the order a chase reaches them (by where each starts along the flow; ties in build order)."""
        return sorted(self.names, key=lambda n: self.start[n])

    def place(self, name: str) -> float:
        """Where a zone starts along the flow, 0-1: a ring's k-th of n bulbs is k/n (it comes back round), a line's
        k/(n-1) (first to last)."""
        span = self.length if self.loop else max(1, self.length - 1)
        return self.start[name] / span

    def lay(self, rgb: np.ndarray, lit: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """A shape rendered along the flow (self.length rows) laid onto the light's pixels. (The dark pixels go dark
        in blank, on the way out, whatever made the frame.)"""
        return rgb[self.dist], np.asarray(lit, dtype=float)[self.dist]

    def blank(self, frame: np.ndarray) -> np.ndarray:
        """The one place the dark pixels (behind the art) go dark: every frame this light is sent comes through here,
        the show's, a glide's, a fade's or one flat colour set by hand."""
        if not self.dark.size:
            return frame
        frame = np.array(frame)
        frame[self.dark] = 0
        return frame

    @classmethod
    def parse(cls, spec, pixels: int, dark=()) -> Zones:
        """From lights.json: "zones" (a list of {"name", "pixels": [first, last], "from": [zone, pixel]}) and
        "dark" (pixels and [first, last] runs). Every entry is checked exactly as written: a malformed one is
        refused with what's wrong, never skipped or guessed at."""
        if not isinstance(spec, list):
            raise ValueError(f"\"zones\" is a list of zones, not {spec!r}")
        zones = []
        for z in spec:
            if not (isinstance(z, dict) and isinstance(z.get("name"), str) and _pair(z.get("pixels"), _whole)
                    and (z.get("from") is None or _pair(z["from"], _name, _whole))):
                raise ValueError(f"zone {z!r}: needs \"name\", \"pixels\": [first, last] (whole pixels) and (after "
                                 "the first) \"from\": [zone, pixel]")
            joins = (z["from"][0], z["from"][1]) if z.get("from") is not None else None
            zones.append(Zone(z["name"], z["pixels"][0], z["pixels"][1], joins))
        if not isinstance(dark, (list, tuple)):
            raise ValueError(f"\"dark\" is a list of pixels and [first, last] runs, not {dark!r}")
        off: set[int] = set()
        for d in dark:
            if _whole(d):
                off.add(d)
            elif _pair(d, _whole):
                a, b = sorted(d)
                off.update(range(a, b + 1))
            else:
                raise ValueError(f"dark {d!r}: a pixel or a [first, last] run of whole pixels")
        return cls(zones, pixels, off)

    @classmethod
    def of_fixture(cls, bulbs, shape: str = "ring") -> Zones:
        """A fixture's bulbs as its zones, one pixel each, in its order; a ring loops, a line doesn't."""
        if shape not in ("ring", "line"):
            raise ValueError(f"a fixture's shape is \"ring\" or \"line\", not {shape!r}")
        zones = [Zone(b, k, k, None if k == 0 else (bulbs[k - 1], k - 1)) for k, b in enumerate(bulbs)]
        return cls(zones, len(bulbs), loop=shape == "ring")

    def only(self, names) -> Zones:
        """A fixture's zones for some of its bulbs (a show that holds part of it): those bulbs, in the fixture's
        order, the same shape, their places spread over just them. All of them: this one itself."""
        if self.pixels != len(self.zones) or any(z.first != z.last for z in self.zones):
            raise ValueError("only a fixture's zones (one bulb a zone) can be cut to some of its bulbs")
        keep = set(names)
        bulbs = [b for b in self.names if b in keep]
        if len(bulbs) == len(self.zones):
            return self
        return Zones.of_fixture(bulbs, "ring" if self.loop else "line")


def _whole(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _name(v) -> bool:
    return isinstance(v, str)


def _pair(v, first, second=None) -> bool:
    """A two-item list whose items pass their checks (one check given: both items)."""
    return isinstance(v, list) and len(v) == 2 and first(v[0]) and (second or first)(v[1])


def fixture_zones(fixtures, light_ids) -> dict[str, Zones]:
    """The room's fixtures (lights.json "fixtures": {"id", "bulbs", "shape"}) as {fixture: its Zones}: the one place
    they're read and checked (the desk keeps the result; each show takes its fixtures from it). A fixture's bulbs
    are lights of the room, each once; its id is its own (by default its bulbs joined by "+"), never a light's, and
    a bulb is in one fixture at most; a fixture of fewer than two bulbs is no fixture."""
    lights, out, owner = set(light_ids), {}, {}
    for k, fx in enumerate(fixtures):
        name = fx.get("id") if isinstance(fx, dict) else None
        what = f"fixture {name!r}" if name else f"fixture {k + 1}"
        if not isinstance(fx, dict) or "bulbs" not in fx:
            raise ValueError(f"{what}: needs \"bulbs\", a list of its lights")
        if not isinstance(fx["bulbs"], list):
            raise ValueError(f"{what}: \"bulbs\" is a list of its lights, not {fx['bulbs']!r}")
        bulbs = [str(b) for b in fx["bulbs"]]
        for b in bulbs:
            if b not in lights:
                raise ValueError(f"{what}: {b!r} is not a light")
        twice = next((b for i, b in enumerate(bulbs) if b in bulbs[:i]), None)
        if twice is not None:
            raise ValueError(f"{what}: {twice!r} is in it twice")
        if len(bulbs) < 2:
            continue
        fid = fx.get("id") or "+".join(bulbs)
        if fid in lights:
            raise ValueError(f"fixture {fid!r}: its id is a light's; give it a name of its own")
        if fid in out:
            raise ValueError(f"two fixtures are both {fid!r}")
        for b in bulbs:
            if b in owner:
                raise ValueError(f"bulb {b!r} is in two fixtures, {owner[b]!r} and {fid!r}")
            owner[b] = fid
        out[fid] = Zones.of_fixture(bulbs, fx.get("shape", "ring"))
    return out
