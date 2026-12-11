"""The vine's pixel map, generated from the vine's design (never typed): where each of the desk's vine pixels really is.

    python tools/virtual_room/vinemap.py            rebuild lightdesk/vinemap.json from the design
    python tools/virtual_room/vinemap.py --check    say whether it is up to date (exit 1 if not)

Rerunning it is the only step after the design changes (a path redrawn, Out 4 moved) or once the strip is cut and the
real pixel counts are known (WIRING below). It reads:
  - the design, vine.json (design.design_root()): each output's path as the editor laid it out, its LEDs in the order
    the data runs ("leds", room metres [plan x, plan y, height], LED 0 where the data goes in: the path's Reverse
    setting says which end that is);
  - the room's walls and framed art (room_model.json outline and extras, through wallfit.load_model), to know which pixels run behind a frame.

The strip is cut every 62.5 mm (16 px/m), so pixel k of an output has its centre (k + 0.5) x 62.5 mm from the end the
data goes in, along the path. The desk's pixels are the outputs one after another in WIRING's order. The flow (the
order anything travelling the vine takes) starts at the free end of the first output, and every other output flows
on from the pixel of an output already placed that its end touches (the fork), all found from the geometry. A pixel
whose centre lies on a stretch the design runs behind a frame (the default; a path's "art" choice "over" lays it on
the front) is dark: counted, wired, never lit.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
from design import Design, design_root            # noqa: E402  (this folder's own module)
import wallfit                                    # noqa: E402

OUT = REPO / "lightdesk" / "vinemap.json"
PER_METRE = 16
PITCH = 1 / PER_METRE                             # 62.5 mm between pixel centres
TOUCH = 0.1                                       # m: an output's end this close to another output's path joins it

# The wiring, in the desk's pixel order: the controller's output, its path in the design, which end of the path as
# drawn the data goes in at ("start" or "end"), the zone the director plans it as, and its real pixel count once the
# strip is cut (None: as many as the path's length holds). Out 1 is drawn up from the cabinet but fed at the top, where
# it meets Out 2.
WIRING = (
    (1, "Out 1", "end", "Climber and DJ runner", None),
    (2, "Out 2", "start", "Runner round the corner", None),
    (3, "Out 3", "start", "DJ gallery shoot", None),
    (4, "Out 4", "start", "Dining gallery shoot", None),
)


# --- the walls and the art on them (as the editor has them: vinekit.js wallRun, artOf, crossings) -------------------

def _slug(t: str) -> str:
    return re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", t.lower()))[:40] or "art"


def _art_name(what) -> str:
    t = re.sub(r"\s*\(photo\)\s*$", "", str(what or "art"))
    t = re.sub(r"^(DJ|dining) wall:\s*", "", t, flags=re.I)
    return re.sub(r",\s*(yellow top|black bottom)$", "", t, flags=re.I)


def art_of(segs: list[dict], extras: list[dict]) -> list[dict]:
    """The flat art on the walls as rectangles on the unrolled walls (s0, s1, h0, h1), touching boxes as one, each
    with its id: vinekit.js artOf, so a path's "art" choices name the same pieces."""
    boxes = []
    for b in extras or []:
        if min(b["w"], b["d"]) > 0.05:
            continue
        for g in segs:
            dist = (b["x"] - g["a"][0]) * g["n"][0] + (b["y"] - g["a"][1]) * g["n"][1]
            if dist < -0.01 or dist > 0.08:
                continue
            u = (b["x"] - g["a"][0]) * g["dir"][0] + (b["y"] - g["a"][1]) * g["dir"][1]
            half = (b["w"] if abs(g["dir"][0]) > 0.5 else b["d"]) / 2
            h0 = b.get("from") or 0
            boxes.append({"what": _art_name(b.get("what")), "s0": g["s0"] + u - half, "s1": g["s0"] + u + half,
                          "h0": h0, "h1": h0 + b["h"], "seg": g["id"]})
            break
    art: list[dict] = []
    for b in boxes:
        touch = next((a for a in art if a["seg"] == b["seg"] and b["s0"] <= a["s1"] + 0.02 and b["s1"] >= a["s0"] - 0.02
                      and b["h0"] <= a["h1"] + 0.02 and b["h1"] >= a["h0"] - 0.02), None)
        if touch:
            touch.update(s0=min(touch["s0"], b["s0"]), s1=max(touch["s1"], b["s1"]),
                         h0=min(touch["h0"], b["h0"]), h1=max(touch["h1"], b["h1"]))
            continue
        aid, k = _slug(b["what"]), 2
        while any(x["id"] == aid for x in art):
            aid, k = f"{_slug(b['what'])[:36]}-{k}", k + 1
        art.append({"id": aid, **b})
    return art


def on_wall(segs: list[dict], p) -> tuple[float, float]:
    """A point in the room ([plan x, plan y, height]) as (s, h) on the unrolled walls: the wall it sits against."""
    best = None
    for g in segs:
        dx, dy = p[0] - g["a"][0], p[1] - g["a"][1]
        u = dx * g["dir"][0] + dy * g["dir"][1]
        off = dx * g["n"][0] + dy * g["n"][1]
        if -0.005 <= u <= g["len"] + 0.005 and -0.02 <= off <= 0.2 and (best is None or abs(off) < best[0]):
            best = (abs(off), g["s0"] + min(g["len"], max(0.0, u)))
    if best is None:
        raise ValueError(f"the vine point {p} is on no wall")
    return best[1], p[2]


def crossings(wall_pts: list[tuple[float, float]], art: list[dict]) -> list[dict]:
    """Where a run of points (in the path's drawn order) crosses art: [{key, i0, i1}], key the art's id with .2, .3
    for a second or third crossing of the same piece (vinekit.js crossings)."""
    out, seen, cur = [], {}, None
    for i, (s, h) in enumerate(wall_pts):
        a = next((x for x in art if x["s0"] <= s <= x["s1"] and x["h0"] <= h <= x["h1"]), None)
        if cur and a is cur["art"]:
            cur["i1"] = i
            continue
        if cur:
            out.append(cur)
            cur = None
        if a:
            seen[a["id"]] = seen.get(a["id"], 0) + 1
            cur = {"key": a["id"] if seen[a["id"]] == 1 else f"{a['id']}.{seen[a['id']]}", "art": a, "i0": i, "i1": i}
    if cur:
        out.append(cur)
    return out


# --- one output ------------------------------------------------------------------------------------------------------

def _along(leds: list, length: float, a: float) -> list[float]:
    """The place `a` metres along a path from its LED 0 end: the design's LEDs sit at (i + 0.5) x length / n."""
    n = len(leds)
    f = min(max(a, 0.0), length) * n / length - 0.5
    i = min(max(int(math.floor(f)), 0), n - 2)
    t = f - i                                     # below 0 or above 1 only in the half LED at either end
    return [round(leds[i][c] + (leds[i + 1][c] - leds[i][c]) * t, 4) for c in range(3)]


def output_pixels(path: dict, fed: str, segs: list[dict], art: list[dict], count: int | None) -> dict:
    """One output's pixels from its path: their places from the end the data goes in at (`fed`, "start" or "end" of
    the path as drawn), and which are dark (behind a frame)."""
    leds, length = path.get("leds") or [], float(path.get("length") or 0)
    if len(leds) < 2 or length <= 0:
        raise ValueError(f"{path.get('name')}: the design has no LEDs laid out on it")
    if fed not in ("start", "end"):
        raise ValueError(f"{path.get('name')}: fed must be 'start' or 'end', not {fed!r}")
    n = count if count is not None else max(1, round(length * PER_METRE))
    if n > length * PER_METRE + 1:                # more pixels than the path holds would pile up on its far end
        raise ValueError(f"{path.get('name')}: {n} pixels don't fit its {length:.2f} m at {PER_METRE}/m")
    # The design saves its LEDs after its own Reverse setting (the editor's preview); undo that to get the path as
    # drawn, the order the editor finds the art crossings in, then take the wiring's feed end.
    drawn = leds[::-1] if (path.get("settings") or {}).get("reverse") else leds
    reverse = fed == "end"
    leds = drawn[::-1] if reverse else drawn
    wall = [on_wall(segs, p) for p in drawn]
    modes = path.get("art") or {}
    behind = [x for x in crossings(wall, art) if modes.get(x["key"]) != "over"]
    pts, dark = [], []
    for k in range(n):
        a = (k + 0.5) * PITCH
        pts.append(_along(leds, length, a))
        j = min(len(leds) - 1, max(0, round(min(a, length) * len(leds) / length - 0.5)))   # the design LED there
        j = len(leds) - 1 - j if reverse else j
        dark.append(any(x["i0"] <= j <= x["i1"] for x in behind))
    return {"pixels": pts, "dark": dark, "length": length, "line": leds}


def _nearest(pts: list, p) -> tuple[int, float]:
    d = [math.dist(q, p) for q in pts]
    i = min(range(len(d)), key=d.__getitem__)
    return i, d[i]


# --- the whole map --------------------------------------------------------------------------------------------------

def build(design: dict, model: dict, wiring=WIRING) -> dict:
    segs = wallfit.wall_run(model)
    art = art_of(segs, (model.get("extras") or {}).get("list"))
    by_name = {p.get("name"): p for p in design.get("paths", [])}
    outs, start = [], 0
    for out, name, fed, zone, count in wiring:
        if name not in by_name:
            raise ValueError(f"the design has no path called {name!r} (output {out})")
        o = output_pixels(by_name[name], fed, segs, art, count)
        o.update(output=out, path=name, fed=fed, zone=zone, start=start, count=len(o["pixels"]))
        outs.append(o)
        start += o["count"]

    def touching(o, p) -> tuple[dict, int] | None:
        """The placed output whose path passes within TOUCH of p, and its pixel nearest p."""
        best = None
        for q in placed:
            if q is o:
                continue
            _, d = _nearest(q["line"], p)
            if d <= TOUCH and (best is None or d < best[0]):
                best = (d, q)
        return (best[1], best[1]["start"] + _nearest(best[1]["pixels"], p)[0]) if best else None

    # The first output flows from its free end (the one touching no other output); the rest grow from whichever
    # placed output one of their ends touches, from that end.
    root = outs[0]
    ends = [root["line"][0], root["line"][-1]]
    gaps = [min(_nearest(q["line"], e)[1] for q in outs if q is not root) if len(outs) > 1 else 0 for e in ends]
    root_from_far = gaps[1] > gaps[0]
    first, last = root["start"], root["start"] + root["count"] - 1
    zones = [{"name": root["zone"], "pixels": [last, first] if root_from_far else [first, last]}]
    placed, waiting = [root], outs[1:]
    while waiting:
        for o in waiting:
            a, b = o["start"], o["start"] + o["count"] - 1
            hit = touching(o, o["line"][0])
            span = [a, b]
            if hit is None:
                hit, span = touching(o, o["line"][-1]), [b, a]
            if hit is not None:
                zones.append({"name": o["zone"], "pixels": span, "from": [hit[0]["zone"], hit[1]]})
                placed.append(o)
                waiting.remove(o)
                break
        else:
            raise ValueError(f"{waiting[0]['path']} touches no other output: the vine's outputs must join up")

    pixels = [p for o in outs for p in o["pixels"]]
    dark_px = [o["start"] + k for o in outs for k, d in enumerate(o["dark"]) if d]
    dark = []
    for px in dark_px:
        if dark and dark[-1][1] == px - 1:
            dark[-1][1] = px
        else:
            dark.append([px, px])
    return {
        "_about": "Generated by tools/virtual_room/vinemap.py from the vine's design; don't edit, rerun it. Each "
                  "pixel's centre in room metres [x, y, z] (room.json's plan x and y, z the height), in the desk's "
                  "pixel order.",
        "per_metre": PER_METRE,
        "outputs": [{"output": o["output"], "path": o["path"], "fed": o["fed"], "zone": o["zone"],
                     "start": o["start"], "count": o["count"], "length": round(o["length"], 4)} for o in outs],
        "zones": zones,
        "dark": [d[0] if d[0] == d[1] else d for d in dark],
        "pixels": pixels,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="only say whether lightdesk/vinemap.json is up to date")
    args = ap.parse_args(argv)
    design = Design(design_root()).load()
    if not design.get("paths"):
        print(f"No vine design on this machine ({design_root()}), so there's no map to make or check.")
        return 0 if args.check else 1
    model = wallfit.load_model()
    moved = wallfit.stale(design, model)
    if moved:
        print(f"The {', '.join(moved)} wall photo has moved since the vine was drawn on it: open the virtual room once so "
              "it re-flows the vine onto the fitted photos, then run this again.")
        return 1
    text = json.dumps(build(design, model), indent=1) + "\n"
    if args.check:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == text
        print("The vine map is up to date." if same else "The vine map is out of date: rerun tools/virtual_room/vinemap.py.")
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8")
    m = json.loads(text)
    print("Vine map written: " + ", ".join(f"output {o['output']} {o['count']} px" for o in m["outputs"])
          + f"; {len(m['pixels'])} in all, {sum(1 if isinstance(d, int) else d[1] - d[0] + 1 for d in m['dark'])} dark.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
