"""Where every light's points are in the room, in metres: x and y as on the room plan (room.json: x across from the
plan's left, y back from the TV wall), z the height off the floor. The one place it's worked out, so the desk and the
virtual room agree.

- A bulb: one point, its spot on the plan at its height.
- A strip laid straight (the bar: a light with pixels and a length on the plan): its pixels spread evenly along that
  length, centred on its spot and running along the plan's x, pixel 0 at the left unless the light is "reverse".
- A light with a pixel map (the vine: "map" in lights.json names a file next to this one, written by
  tools/virtual_room/vinemap.py from the vine design): each pixel's place from the map.

A light with a map also takes its pixel count, zones and dark pixels from it (apply_maps, when lights.json is read),
so lights.json can't disagree with the strip as designed: rerunning the generator is the only step after a design
change.
"""
from __future__ import annotations

import json
from pathlib import Path

MAPS = Path(__file__).absolute().parent
PLANNED = MAPS.parent / "planned-lights.json"     # lights designed but not installed yet (the vine)


def load_map(name: str) -> dict:
    """A pixel map by its file name (next to this file): {"pixels": [[x, y, z], ...] in the desk's order, "zones",
    "dark", ...}. A name with a folder in it, a missing file or a map without pixels raises ValueError."""
    if not isinstance(name, str) or Path(name).name != name or not name.endswith(".json"):
        raise ValueError(f"a pixel map is named by its file next to lightdesk/space.py, not {name!r}")
    path = MAPS / name
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"the pixel map {name} can't be read: {e}") from None
    pixels = m.get("pixels")
    if not isinstance(pixels, list) or not pixels or not all(isinstance(p, list) and len(p) == 3 for p in pixels):
        raise ValueError(f"the pixel map {name} has no pixels")
    return m


MAPPED = ("pixels", "zones", "dark")             # what a light with a map takes from it


def with_planned(cfg: dict, planned: Path = PLANNED) -> dict:
    """lights.json (changed in place, and returned) with each light from planned-lights.json that it doesn't have
    yet, still marked "planned". A light lights.json already has wins: it's what the house runs. The one exception
    is a bare entry with no pixel map where the planned light has one (the Pi's file can hold an old, map-less vine):
    the planned light replaces it, or the vine would draw with no pixels. For the virtual room, tools and tests only:
    the desk itself never reads planned-lights.json (and leaves a planned light out)."""
    if not planned.exists():
        return cfg
    extra = {lc.get("id"): lc for lc in json.loads(planned.read_text(encoding="utf-8")).get("lights", [])}
    lights = cfg.setdefault("lights", [])
    for i, lc in enumerate(lights):
        plan = extra.pop(lc.get("id"), None)
        if plan is not None and "map" not in lc and "map" in plan:
            lights[i] = plan
    lights.extend(extra.values())
    return cfg


def apply_maps(cfg: dict) -> dict:
    """lights.json (changed in place, and returned) with each mapped light's pixel count, zones and dark pixels
    taken from its map. The map stays named on the light (for points). A value lights.json gives by hand that
    differs from the map raises ValueError: the map decides them, so a stale copy can't quietly win. Running it
    again on its own result changes nothing."""
    for lc in cfg.get("lights", []):
        if "map" not in lc:
            continue
        m = load_map(lc["map"])
        want = {"pixels": len(m["pixels"]), "zones": m.get("zones", []), "dark": m.get("dark", [])}
        for k in MAPPED:
            if k in lc and lc[k] != want[k]:
                raise ValueError(f"lights.json: {lc.get('name', lc.get('id'))}'s \"{k}\" come from its pixel map "
                                 f"({lc['map']}); delete \"{k}\" from lights.json, or rerun the map's generator")
        lc.update(want)
    return cfg


def points(plan: dict, lights: list[dict]) -> dict[str, list[list[float]]]:
    """Each light's points in the room, by id: [[x, y, z], ...], one per pixel (a bulb's one). `plan` is the room
    plan as room.clean leaves it (every light on it has its z, a straight strip its length); `lights` the lights.json
    entries (a mapped light's map is read here). A light on neither the plan nor a map is left out."""
    on_plan = plan.get("lights") or {}
    out = {}
    for lc in lights:
        lid = lc.get("id")
        if "map" in lc:
            out[lid] = [list(map(float, p)) for p in load_map(lc["map"])["pixels"]]
            continue
        p = on_plan.get(lid)
        if p is None:
            continue
        n = int(lc.get("pixels") or 0)
        if n > 1 and "length" in p:
            length = float(p["length"])
            order = range(n - 1, -1, -1) if lc.get("reverse") else range(n)
            out[lid] = [[round(p["x"] - length / 2 + (k + 0.5) * length / n, 4), p["y"], p["z"]] for k in order]
        else:
            out[lid] = [[p["x"], p["y"], p["z"]]]
    return out
