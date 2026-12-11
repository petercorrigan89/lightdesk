"""The room as a floor plan: its size, a few landmarks, and where each light really is.

Drawn with the wall you face from the sofa (the TV wall) at the top, so left and right on the plan are
left and right in the room. Distances are in metres from the top-left corner. Saved in room.json next
to lights.json. The show engine uses the light positions for its patterns (sweeps travel across the
real room, mirrors are judged by real distance from the middle).

Each light on the plan has its x and y, how it's mounted, its height off the floor (z, metres) and, for a strip
laid straight (the bar), its length (metres, centred on x, along the plan's x). A plan saved before heights were
on it (27 Nov) gets them from HEIGHTS (Peter's tape, 27 Nov) and is written back with them the first time the desk
loads it. The vine isn't on the plan: its pixels' places come from its own map (space.py).
"""
from __future__ import annotations

import logging
import math
from pathlib import Path

from .files import load_json, save_json

log = logging.getLogger(__name__)

LANDMARKS = {"tv": "TV", "sofa": "Sofa", "island": "Kitchen island", "table": "Table", "bed": "Bed",
             "chair": "Chair", "shelf": "Shelves", "window": "Window", "door": "Door",
             "speaker": "Speaker", "lamp": "Lamp"}
NAME_MAX = 24                           # characters in a landmark's own name ("Geenie")
MOUNTS = {"wall": "On a wall", "ceiling": "Ceiling", "floor": "On the floor", "table": "On a table"}
MIN_SIZE, MAX_SIZE = 1.5, 20.0          # metres
MAX_HEIGHT = 5.0                        # metres
# Heights (z) and strip lengths for a plan saved before it had them (moved here from the virtual room's
# room_model.json, 27 Nov), else a height for the way the light is mounted. Bulbs measured from the floor by Peter
# (27 Nov: the sconces centred 67.5 in, 1.7145 m); the plan keeps cm.
HEIGHTS = {"sconceL": 1.71, "sconceR": 1.71, "ceiling1": 2.07, "ceiling2": 2.07, "ceiling3": 2.07,
           "island": 2.08, "island2": 2.08, "bar": 0.03}
MOUNT_HEIGHTS = {"wall": 1.7, "ceiling": 1.9, "floor": 0.03, "table": 0.75}
LENGTHS = {"bar": 1.53}                        # the LED bar, 60.25 in (Peter's tape, 27 Nov 2026), to the desk's cm

# A first guess at Peter's room, so the plan works before it's been drawn properly.
DEFAULT = {
    "width": 5.0, "depth": 4.4,
    "items": [
        {"kind": "tv", "x": 2.5, "y": 0.1, "w": 1.4, "h": 0.12},
        {"kind": "sofa", "x": 2.3, "y": 3.0, "w": 2.1, "h": 0.85},
        {"kind": "island", "x": 4.2, "y": 3.6, "w": 0.9, "h": 0.6},
        {"kind": "window", "x": 0.05, "y": 1.8, "w": 0.1, "h": 1.4},
        {"kind": "door", "x": 2.6, "y": 4.35, "w": 0.9, "h": 0.1},
    ],
    "lights": {
        "sconceL": {"x": 1.3, "y": 0.05, "mount": "wall"},
        "sconceR": {"x": 3.7, "y": 0.05, "mount": "wall"},
        "bar": {"x": 2.5, "y": 0.35, "mount": "floor"},
        "ceiling1": {"x": 1.8, "y": 1.9, "mount": "ceiling"},
        "ceiling2": {"x": 3.2, "y": 1.9, "mount": "ceiling"},
        "island": {"x": 4.2, "y": 3.6, "mount": "ceiling"},
    },
}


def _num(v, lo: float, hi: float, default: float) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    if math.isnan(v):
        return default
    return round(max(lo, min(hi, v)), 2)


def clean(data: dict, light_ids: list[str], before: dict | None = None) -> dict:
    """A plan with only sensible values, so a bad message can never break the show. A light's height or length the
    plan doesn't give is kept from `before` (the plan it replaces), else HEIGHTS / LENGTHS, else the mount's height."""
    w = _num(data.get("width"), MIN_SIZE, MAX_SIZE, DEFAULT["width"])
    d = _num(data.get("depth"), MIN_SIZE, MAX_SIZE, DEFAULT["depth"])
    items = []
    for it in (data.get("items") if isinstance(data.get("items"), list) else [])[:40]:
        if not isinstance(it, dict) or it.get("kind") not in LANDMARKS:
            continue
        item = {"kind": it["kind"],
                "x": _num(it.get("x"), 0, w, w / 2), "y": _num(it.get("y"), 0, d, d / 2),
                "w": _num(it.get("w"), 0.05, w, 1.0), "h": _num(it.get("h"), 0.05, d, 0.5)}
        name = it.get("name")
        if isinstance(name, str) and name.strip():
            item["name"] = name.strip()[:NAME_MAX]     # a lamp's own name, shown on the plan
        items.append(item)
    given = data.get("lights") if isinstance(data.get("lights"), dict) else {}
    had = (before or {}).get("lights") or {}
    lights = {}
    for i, lid in enumerate(light_ids):
        g = given.get(lid) if isinstance(given.get(lid), dict) else None
        g = g or DEFAULT["lights"].get(lid) or {"x": w * (i + 0.5) / len(light_ids), "y": d / 2}
        mount = g.get("mount") if g.get("mount") in MOUNTS else "ceiling"
        h = had.get(lid) or {}
        z = HEIGHTS.get(lid, MOUNT_HEIGHTS[mount])
        if h.get("mount", mount) == mount:             # the height it had, unless it has moved to another mount
            z = h.get("z", z)
        lights[lid] = {"x": _num(g.get("x"), 0, w, w / 2), "y": _num(g.get("y"), 0, d, d / 2), "mount": mount,
                       "z": _num(g.get("z", z), 0, MAX_HEIGHT, z)}
        length = g.get("length", h.get("length", LENGTHS.get(lid)))
        if length is not None:
            lights[lid]["length"] = _num(length, 0.05, MAX_SIZE, LENGTHS.get(lid, 1.0))
    return {"width": w, "depth": d, "items": items, "lights": lights}


def _with_heights(saved: dict, data: dict) -> dict | None:
    """The saved file with the heights (and, for a straight strip, lengths) the cleaned plan gave the lights it already
    holds but without them, or None when none is missing. Only those keys are added: every other light, position and
    key in the file stays as it was (the cleaned plan keeps only the lights on the plan now, and guesses the rest)."""
    given = saved.get("lights") if isinstance(saved.get("lights"), dict) else {}
    lights, added = dict(given), False
    for lid, g in given.items():
        l = data["lights"].get(lid)
        if not isinstance(g, dict) or l is None:
            continue
        extra = {k: l[k] for k in ("z", "length") if k in l and k not in g}
        if extra:
            lights[lid] = {**g, **extra}
            added = True
    return {**saved, "lights": lights} if added else None


class Room:
    def __init__(self, path: Path, light_ids: list[str]):
        self.path = path
        self.light_ids = list(light_ids)
        saved = load_json(path, "the room plan (room.json)")
        self.data = clean(saved or DEFAULT, self.light_ids)
        filled = _with_heights(saved, self.data) if isinstance(saved, dict) else None
        if filled:
            # A plan from before heights (27 Nov) is written back once with them, so from then on the plan holds
            # every light's height and length and is the only place they come from.
            save_json(self.path, filled)
            log.info("Room plan: heights and lengths added to %s", path.name)

    def set(self, data: dict) -> None:
        self.data = clean(data if isinstance(data, dict) else {}, self.light_ids, self.data)
        save_json(self.path, self.data)

    def layout(self, ids) -> dict[str, tuple[float, float]]:
        """Light positions as fractions of the room (0–1 across, 0–1 front to back)."""
        w, d = self.data["width"], self.data["depth"]
        return {i: (self.data["lights"][i]["x"] / w, self.data["lights"][i]["y"] / d)
                for i in ids if i in self.data["lights"]}

    def centre(self) -> float:
        """Where left meets right across the room, 0-1: between the speakers if they're on the plan, else the TV,
        else the room's middle. The show's left/right, mirror and stereo beat are judged from here: in Peter's
        room the speakers flank the TV at 3.5 of 4.5 m, and the room's middle (2.25 m) is left of all of it."""
        items = self.data["items"]
        xs = [it["x"] for it in items if it["kind"] == "speaker"] or [it["x"] for it in items if it["kind"] == "tv"][:1]
        if not xs:
            return 0.5
        return round(sum(xs) / len(xs) / self.data["width"], 4)

    def describe(self) -> dict:
        return {**self.data, "landmarks": LANDMARKS, "mounts": MOUNTS, "centre": self.centre()}
