"""Movement score for a rendered reel (tools/reel_render.py): per bar, how much the bar strip's light travels, how much
of its change is brightness pulsing in place, and how varied the shapes are.

    python -m tools.movement_score --reel director-rotten-bones --src git:8d56be1 --src here

Per bar (bars counted from the reel's start at its bpm):
- travel: LEDs the lit shapes on the bar strip move, summed over the bar. Each frame's lit pixels split into blobs;
  each blob is matched to the nearest blob of the frame before (within MATCH LEDs) and its centre's move is counted.
  Shapes that appear or vanish don't count as travel, nor do jumps further than MATCH (a cut, not a move).
- pulse: the share of the bar's brightness change that happens on pixels lit in both frames (in place) rather than
  on pixels switching on or off (edges moving). A block flashing in place is ~1; a comet running along is low.
- variety: distinct shapes in the last 8 bars, a shape being (main direction, how many blobs, how wide, how far it
  travels), each bucketed.
- hops: how often the brightest bulb in the room changes in the bar (movement across the room).
"""
from __future__ import annotations

import argparse
import base64
import statistics
from collections import deque

LIT = 0.12          # a pixel counts as lit at this share of full brightness...
LIT_REL = 0.25      # ...and of the frame's brightest pixel
MATCH = 8           # LEDs: the furthest a blob centre may move between frames and still count as the same blob


def brightness(px: bytes) -> list[float]:
    return [max(px[i], px[i + 1], px[i + 2]) / 255.0 for i in range(0, len(px), 3)]


def blobs(lv: list[float]) -> list[tuple[float, int]]:
    """(centre, width) of each run of lit pixels."""
    top = max(lv, default=0.0)
    cut = max(LIT, LIT_REL * top)
    out, start = [], None
    for i, v in enumerate(lv + [0.0]):
        if v >= cut and start is None:
            start = i
        elif v < cut and start is not None:
            seg = range(start, i)
            w = sum(lv[j] for j in seg)
            out.append((sum(j * lv[j] for j in seg) / w, i - start))
            start = None
    return out


def frame_step(prev: list[float], cur: list[float]) -> tuple[float, float, float, float]:
    """(travel, signed travel, in-place change, edge change) from one strip frame to the next."""
    cut_p = max(LIT, LIT_REL * max(prev, default=0.0))
    cut_c = max(LIT, LIT_REL * max(cur, default=0.0))
    inplace = edge = 0.0
    for a, b in zip(prev, cur):
        d = abs(b - a)
        if a >= cut_p and b >= cut_c:
            inplace += d
        else:
            edge += d
    bp, bc = blobs(prev), blobs(cur)
    travel = signed = 0.0
    for c, _w in bc:
        if not bp:
            break
        near = min(bp, key=lambda x: abs(x[0] - c))
        d = c - near[0]
        if 0.25 <= abs(d) <= MATCH:      # (under a quarter LED is jitter from fading, not a move)
            travel += abs(d)
            signed += d
    return travel, signed, inplace, edge


def bucket(v: float, edges: tuple) -> int:
    return sum(v >= e for e in edges)


def score(msgs: list, reel: dict) -> list[dict]:
    """One dict per bar: t (bar start), travel, pulse, variety, hops, move (the desk's own words)."""
    bar = 4 * 60.0 / float(reel.get("bpm") or 120)
    t0, t1 = float(reel["from"]), float(reel["to"])
    n = int((t1 - t0) // bar)
    rows = [{"t": t0 + i * bar, "travel": 0.0, "signed": 0.0, "inplace": 0.0, "edge": 0.0, "hops": 0,
             "blobs": [], "widths": [], "moves": []} for i in range(n)]

    def row(t):
        i = int((t - t0) // bar)
        return rows[i] if 0 <= i < n else None

    prev = None
    bulbs: dict = {}
    top = None
    for m in msgs:
        k, t = m.get("k"), m.get("t")
        if t is None:
            continue
        r = row(t)
        if k == "s" and m.get("id") == "bar":
            cur = brightness(base64.b64decode(m["px"]))
            if prev is not None and r is not None:
                tr, sg, ip, ed = frame_step(prev, cur)
                r["travel"] += tr
                r["signed"] += sg
                r["inplace"] += ip
                r["edge"] += ed
                bl = blobs(cur)
                r["blobs"].append(len(bl))
                r["widths"].extend(w for _c, w in bl)
            prev = cur
        elif k == "b":
            bulbs[m["id"]] = max(m.get("d") or [0.0])          # ("e" is the feed's epoch, not on/off)
            lead = max(bulbs, key=bulbs.get) if bulbs and max(bulbs.values()) > 0.05 else None
            if lead != top:
                if r is not None and top is not None:
                    r["hops"] += 1
                top = lead
        elif k == "pos" and r is not None and m.get("move"):
            r["moves"].append(m["move"])
    shapes: deque = deque(maxlen=8)
    out = []
    for r in rows:
        ch = r["inplace"] + r["edge"]
        pulse = r["inplace"] / ch if ch > 1e-6 else 0.0
        way = 0 if r["travel"] < 2 else (1 if r["signed"] > 0.4 * r["travel"]
                                         else -1 if r["signed"] < -0.4 * r["travel"] else 2)
        nb = statistics.median(r["blobs"]) if r["blobs"] else 0
        wd = statistics.median(r["widths"]) if r["widths"] else 0
        shapes.append((way, bucket(nb, (1, 2, 4)), bucket(wd, (3, 8, 20, 50)), bucket(r["travel"], (2, 20, 60, 150))))
        out.append({"t": r["t"], "travel": r["travel"], "pulse": pulse, "variety": len(set(shapes)),
                    "hops": r["hops"], "move": max(set(r["moves"]), key=r["moves"].count) if r["moves"] else ""})
    return out


def summary(bars: list[dict]) -> dict:
    if not bars:
        return {"bars": 0, "travel": 0.0, "pulse": 0.0, "variety": 0.0, "hops": 0.0, "still": 0.0}
    return {"bars": len(bars),
            "travel": statistics.mean(b["travel"] for b in bars),
            "pulse": statistics.mean(b["pulse"] for b in bars),
            "variety": statistics.mean(b["variety"] for b in bars),
            "hops": statistics.mean(b["hops"] for b in bars),
            "still": sum(b["travel"] < 2 for b in bars) / len(bars)}


def line(label: str, s: dict) -> str:
    return (f"{label:<28} travel {s['travel']:6.1f} LEDs/bar   pulse {s['pulse']:4.2f}   variety {s['variety']:4.2f}/8"
            f"   bulb hops {s['hops']:4.1f}/bar   still bars {s['still']:4.0%}   ({s['bars']} bars)")


def main(argv=None) -> None:
    from tools import reel_render
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--reel", action="append", required=True)
    ap.add_argument("--src", action="append", default=None, help="here, git:<branch or commit> (repeatable)")
    ap.add_argument("--bars", action="store_true", help="print every bar too")
    a = ap.parse_args(argv)
    for rid in a.reel:
        reel = reel_render.find_reel(rid)
        print(rid)
        for spec in a.src or ["here"]:
            bars = score(reel_render.load(reel_render.render(rid, spec, say=lambda _t: None)), reel)
            print("  " + line(spec, summary(bars)))
            if a.bars:
                for b in bars:
                    m, s = divmod(int(b["t"]), 60)
                    print(f"    {m}:{s:02d}  travel {b['travel']:6.1f}  pulse {b['pulse']:4.2f}  variety {b['variety']}"
                          f"  hops {b['hops']:2d}  {b['move']}")


if __name__ == "__main__":
    main()
