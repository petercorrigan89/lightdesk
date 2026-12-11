"""Where each wall photo sits on its wall, fitted to measured points (wall_anchors.json), and the room model with it.

Each photo gets a scale and an offset per axis, no perspective: the photos are straightened already, and a straight
fit keeps every point's error in plain view. An axis is fitted to Peter's tape alone when the tape fixes it well (two
or more taped points far enough apart that a 1 px misread moves the photo's far edge less than the tolerance);
otherwise the assumed points join in. Every taped point must land within the tolerance (1.5 cm) of the fit, or
load_model() refuses and this script exits non-zero.

room_model.json keeps the frames on a photographed wall as boxes in that photo (`wall`, `px` [left, top, right,
bottom]); load_model() turns them into metres with the fit, so moving a photo's anchors moves its frames with it.
Every reader of the model's walls and frames (server.py for the page, vinemap.py, vine/housing) goes through
load_model().

Run it to see the residuals: python tools/virtual_room/wallfit.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANCHORS = HERE / "wall_anchors.json"
MODEL = HERE / "room_model.json"
SAME = 1e-4                                       # m: placements this close are the same (vine.json's `placed`)


class FitError(ValueError):
    """A taped point misses its wall's fit by more than the tolerance."""


def wall_run(model: dict) -> list[dict]:
    """The walls as one strip round the room (vinekit.js wallRun): each wall's start corner, length, start s,
    direction and inward normal."""
    ring = model["outline"]["walls"]
    segs, s0 = [], 0.0
    for i, (wid, a) in enumerate(ring):
        b = ring[(i + 1) % len(ring)][1]
        dx, dz = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dz)
        segs.append({"id": wid, "a": a, "len": ln, "s0": s0, "dir": (dx / ln, dz / ln), "n": (-dz / ln, dx / ln)})
        s0 += ln
    return segs


def _line(pts: list[tuple[float, float]]) -> tuple[float, float]:
    """Least-squares scale and offset through (pixel, metres) points; two points give the line through both."""
    n = len(pts)
    mp = sum(p for p, _ in pts) / n
    mm = sum(m for _, m in pts) / n
    spp = sum((p - mp) ** 2 for p, _ in pts)
    if spp == 0:
        raise FitError(f"its points all sit at pixel {mp:g}: they need to be apart to give a scale")
    scale = sum((p - mp) * (m - mm) for p, m in pts) / spp
    return scale, mm - scale * mp


def fit_axis(anchors: list[dict], pk: str, mk: str, extent: float, tol: float, misread: float) -> dict:
    """One axis of one photo: pixel key pk ('px' or 'py') to metres key mk ('u' or 'h') over extent pixels."""
    every = [a for a in anchors if pk in a]
    tape = [a for a in every if a["source"] == "tape"]
    spread = None
    if len(tape) >= 2:
        ps = [a[pk] for a in tape]
        scale, _ = _line([(a[pk], a[mk]) for a in tape])
        # how far the photo's far edge moves if one taped point is misread by `misread` pixels
        spread = misread * abs(scale) * extent / (max(ps) - min(ps))
    alone = spread is not None and spread <= tol
    use = tape if alone else every
    if len(use) < 2:
        raise FitError(f"needs two points on {pk}, has {len(use)}")
    scale, offset = _line([(a[pk], a[mk]) for a in use])
    rows = [{"what": a["what"], "source": a["source"], "pixel": a[pk], "real": a[mk],
             "fitted": scale * a[pk] + offset, "used": a in use} for a in every]
    for r in rows:
        r["off"] = r["fitted"] - r["real"]
    return {"scale": scale, "offset": offset, "status": ("checked" if len(tape) >= 3 else "exact") if alone else "assumed",
            "spread": spread, "rows": rows}


def fit_wall(wall: dict, tol: float, misread: float) -> dict:
    """A photo's fit: its place on the wall (left, width along it; bottom, height up it, in metres) and each axis."""
    w, h = wall["size_px"]
    across = fit_axis(wall["anchors"], "px", "u", w, tol, misread)
    up = fit_axis(wall["anchors"], "py", "h", h, tol, misread)
    return {"across": across, "up": up,
            "place": {"photo_left": across["offset"], "width": across["scale"] * w,
                      "bottom": up["offset"] + up["scale"] * h, "height": -up["scale"] * h}}


def _fit_each(path: Path) -> tuple[dict, dict]:
    """Every photo's fit, unchecked, and the anchors file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {wid: fit_wall(w, data["tolerance_m"], data["misread_px"]) for wid, w in data["walls"].items()}, data


def fit_all(path: Path = ANCHORS) -> tuple[dict, dict]:
    """Every photo's fit, and the anchors file. Raises FitError when a taped point misses its fit."""
    fits, data = _fit_each(path)
    tol = data["tolerance_m"]
    bad = [f"{wid} {r['what']}: {r['off'] * 100:+.1f} cm" for wid, f in fits.items() for ax in ("across", "up")
           for r in f[ax]["rows"] if r["source"] == "tape" and abs(r["off"]) > tol]
    if bad:
        raise FitError(f"taped points more than {tol * 100:g} cm off their wall's fit: " + "; ".join(bad))
    return fits, data


def _frame(b: dict, seg: dict, wall: dict, place: dict) -> dict:
    """A frame kept as a box in its wall's photo, in metres: its centre in the plan (off: out from the wall), its
    width along the wall and its thickness (t) across, its height and its bottom."""
    w, h = wall["size_px"]
    l, t, r, btm = b["px"]
    u0 = place["photo_left"] + l / w * place["width"]
    u1 = place["photo_left"] + r / w * place["width"]
    top = place["bottom"] + (h - t) / h * place["height"]
    low = place["bottom"] + (h - btm) / h * place["height"]
    u = (u0 + u1) / 2
    x = seg["a"][0] + u * seg["dir"][0] + b["off"] * seg["n"][0]
    y = seg["a"][1] + u * seg["dir"][1] + b["off"] * seg["n"][1]
    along, across = u1 - u0, b["t"]
    flat_x = abs(seg["dir"][0]) > 0.5
    out = {k: v for k, v in b.items() if k not in ("off", "t")}
    out.update(x=round(x, 4), y=round(y, 4), w=round(along if flat_x else across, 4),
               d=round(across if flat_x else along, 4), h=round(top - low, 4), **{"from": round(low, 4)})
    return out


def load_model(model_path: Path = MODEL, anchors_path: Path = ANCHORS) -> dict:
    """room_model.json with each photographed wall's place from its fit (walls: photo_left, width, bottom, height and
    fit, how each axis is fixed; size_px, the photo's pixels) and its frames in metres (each keeps its wall and its box
    in the photo, px)."""
    model = json.loads(model_path.read_text(encoding="utf-8"))
    fits, data = fit_all(anchors_path)
    for wid, f in fits.items():
        model["walls"].setdefault(wid, {}).update(
            {k: round(v, 5) for k, v in f["place"].items()},
            fit={"across": f["across"]["status"], "up": f["up"]["status"]}, size_px=data["walls"][wid]["size_px"])
    segs = {g["id"]: g for g in wall_run(model)}
    for b in model["extras"]["list"]:
        if "px" in b and b.get("wall") not in fits:
            raise FitError(f"frame {b.get('what')!r} is a box in the {b.get('wall')!r} photo, which has no anchors "
                           f"in {anchors_path.name}")
    model["extras"]["list"] = [
        _frame(b, segs[b["wall"]], data["walls"][b["wall"]],
               {k: fits[b["wall"]]["place"][k] for k in ("photo_left", "width", "bottom", "height")})
        if "px" in b else b for b in model["extras"]["list"]]
    return model


def placement(model: dict, photos: dict) -> dict:
    """Each photographed wall's place as the virtual room draws it (vine.js photoPlace): the design's own setting
    (vine.json photos) where it has one, else the fit."""
    out = {}
    for wid, m in model["walls"].items():
        if not isinstance(m, dict) or "width" not in m:
            continue
        s = photos.get(wid) or {}
        out[wid] = {"left": s.get("left", m["photo_left"]), "width": s.get("width", m["width"]),
                    "bottom": s.get("bottom", m["bottom"]), "height": s.get("height", m["height"])}
    return out


def stale(design: dict, model: dict) -> list[str]:
    """The walls whose photo has moved since the design's points were placed on it (vine.json `placed`, written by
    the virtual room): their points still sit where the old photo had them. Empty when the design is current."""
    placed = design.get("placed") or {}
    now = placement(model, design.get("photos") or {})
    return [wid for wid, p in now.items()
            if wid not in placed or any(abs(placed[wid].get(k, math.inf) - v) > SAME for k, v in p.items())]


def main() -> int:
    try:
        fits, data = _fit_each(ANCHORS)
        tol = data["tolerance_m"]
    except (OSError, ValueError, KeyError) as e:
        print(f"wallfit: {e}")
        return 2
    worst = 0.0
    for wid, f in fits.items():
        p = f["place"]
        print(f"\n{wid}: photo from {p['photo_left']:.4f} m, {p['width']:.4f} m wide; from {p['bottom']:.4f} m up, "
              f"{p['height']:.4f} m tall")
        for ax, name in (("across", "along the wall"), ("up", "up the wall")):
            a = f[ax]
            spread = "" if a["spread"] is None else f", 1 px misread moves the far edge {a['spread'] * 100:.1f} cm"
            print(f"  {name}: {a['status']} ({abs(a['scale']) * 1000:.4f} mm a pixel{spread})")
            for r in a["rows"]:
                flag = ""
                if r["source"] == "tape":
                    worst = max(worst, abs(r["off"]))
                    flag = "  <-- OFF" if abs(r["off"]) > tol else ""
                print(f"    {r['source']:7} {'fit ' if r['used'] else 'info'} {r['pixel']:7.1f} px -> "
                      f"{r['real']:.4f} m, fit {r['fitted']:.4f} m, {r['off'] * 100:+5.2f} cm  {r['what']}{flag}")
    print(f"\nworst taped point {worst * 100:.2f} cm (tolerance {tol * 100:g} cm)")
    return 1 if worst > tol else 0


if __name__ == "__main__":
    sys.exit(main())
