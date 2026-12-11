"""The scores for one song: what the lights did (the desk's frames, as tools/reel_render writes them or a night's
recording replays them), marked against the song's grid (grid.py).

Five things, each with a provisional pass mark (PASS below) so a run reads at a glance; the numbers matter more
than the ticks, and the marks are there to be tuned once Peter's test songs have been through:
  on the line   the big changes of look (BIG_CHANGE or more) land on bar lines, and how many of them on phrase
                lines; the beat-scale shimmer underneath isn't judged here
  dark & still  no long stretch where the room is both nearly dark and not moving (blackouts are welcome, about a
                phrase at most)
  drop punch    the look changes when the drop lands: colour and brightness of the bar after the drop against the
                bar before, as a multiple of a typical bar-to-bar change
  variety       the bars don't just loop: how many different looks per 8 and per 32 bars, how often a bar is the
                same as the one 8 bars back
  fighting      how often a part of a light reverses within a beat: lifts on one beat and drops straight back on the
                next (or dips and comes back), the mark of two deciders pulling one light different ways. Measured on
                whole beats, so a light pulsing on every beat doesn't count
  flash guard   how often the flash guard had to hold a light back, per minute (should be never)
  peak flashes  the most flashes any LED made in the rule's window (1.15 s), by the flash rule's own measure (lightdesk/safety.py:
                a rise of STEP from the low point, or a change into or out of saturated red while lit); at most 3
"""
from __future__ import annotations

import numpy as np

from lightdesk.colour import xyz_many
from lightdesk.safety import MAX_FLASHES, WINDOW, FlashLimit
from tools.listening_check.analyse import frame_level, frame_pixels
from tools.scorecard.grid import PHRASE_BARS, SongGrid

FPS = 20                     # the lights are looked at 20 times a second
DARK = 8.0                   # room level (0-100) under this is "nearly dark"
STILL = 3.0                  # no light's level moves more than this over a second: "still"
CHANGE_MIN = 0.08            # a change of look smaller than this (0-1 of the room) doesn't count
BIG_CHANGE = 0.3             # a change this big or more is a change of look; smaller ones are the beat's shimmer
ON_LINE = 1 / 8              # within an eighth of a bar of the bar line is "on the line"
SEGMENTS = 6                 # a strip is looked at as this many parts (its shape, not its pixels)
HOLD_GAP = 0.5                # guard frames closer than this on one light are one hold
ONSET = 0.1                  # a change starts where the look has moved this share of the way to the new one
FIGHT = 15.0                 # a beat's level (0-100) moving this much, then this much back the next beat, is a fight
PASS = {"on_bar": 0.70, "dark_bars": 8, "punch": 2.0, "repeat": 0.50, "guard_per_min": 0.0, "fights_per_min": 2.0,
        "flashes_per_s": MAX_FLASHES}


# --- the lights, sampled ---------------------------------------------------------------------------------------

def tracks(msgs: list, t_end: float) -> tuple[list, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Each light held at what it was last told, 20 times a second: (ids, times, level 0-100 [n, lights],
    colour as shares of r/g/b [n, lights, 3], strip shape [n, strips*SEGMENTS] in 0-100)."""
    frames = [m for m in msgs if m.get("k") in ("b", "s", "l")]
    ids = sorted({m["id"] for m in frames})
    strips = sorted({m["id"] for m in frames if m["k"] in ("s", "l")})
    t = np.arange(0.0, max(t_end, 0.0), 1 / FPS)
    level = np.zeros((len(t), len(ids)))
    colour = np.zeros((len(t), len(ids), 3))
    shape = np.zeros((len(t), len(strips) * SEGMENTS))
    by_id: dict = {}
    for m in frames:
        by_id.setdefault(m["id"], []).append(m)
    for j, lid in enumerate(ids):
        ms = sorted(by_id[lid], key=lambda m: m["t"])
        times = np.array([m["t"] for m in ms])
        at = np.searchsorted(times, t, side="right") - 1          # the last message at or before each sample
        lv, col, shp = [], [], []
        for m in ms:
            px = frame_pixels(m)
            lv.append(frame_level(m))
            rgb = np.asarray(m["d"], float) if px is None else px.astype(float).mean(axis=0) / 255
            col.append(rgb / rgb.sum() if rgb.sum() > 1e-6 else np.zeros(3))
            if px is not None:
                parts = np.array_split(px.max(axis=1).astype(float) / 255 * 100, SEGMENTS)
                shp.append([p.mean() if len(p) else 0.0 for p in parts])
        ok = at >= 0
        level[ok, j] = np.asarray(lv)[at[ok]]
        colour[ok, j] = np.asarray(col)[at[ok]]
        if lid in strips:
            k = strips.index(lid)
            shape[ok, k * SEGMENTS:(k + 1) * SEGMENTS] = np.asarray(shp)[at[ok]]
    return ids, t, level, colour, shape


def features(level: np.ndarray, colour: np.ndarray, shape: np.ndarray) -> np.ndarray:
    """What the room looks like at each sample, as one row of numbers: each light's level, its colour scaled by its
    level, and the strips' shapes (all 0-1). Distances between rows, divided by the lights, are look changes."""
    lv = level / 100
    return np.concatenate([lv, (colour * lv[:, :, None]).reshape(len(lv), -1), shape / 100], axis=1)


def distance(a: np.ndarray, b: np.ndarray, lights: int) -> float:
    return float(np.abs(a - b).sum() / max(1, lights))


def trailing(feat: np.ndarray, w: int) -> np.ndarray:
    """The mean of the w samples before each point (row i = mean of rows i-w .. i-1; the first rows are partial)."""
    c = np.concatenate([np.zeros((1, feat.shape[1])), np.cumsum(feat, axis=0)])
    i = np.arange(len(feat) + 1)
    lo = np.maximum(0, i - w)
    return (c[i] - c[lo]) / np.maximum(1, i - lo)[:, None]


def change(feat: np.ndarray, lights: int, w: int) -> np.ndarray:
    """How different the next w samples look from the last w, at each sample (0 = same, ~1 = a whole new room).
    A beat-long window on each side, so a light pulsing on every beat looks the same either side."""
    n = len(feat)
    out = np.zeros(n)
    if n <= 2 * w or w < 1:
        return out
    m = trailing(feat, w)
    i = np.arange(w, n - w + 1)
    out[i] = np.abs(m[i + w] - m[i]).sum(axis=1) / max(1, lights)
    return out


def onset(feat: np.ndarray, p: int, w: int) -> int:
    """Where the change that peaks at p started. The change runs from the look of the beat before p-w to the look
    of the beat before p+w; the onset is the first point where the room (smoothed over an eighth of a bar) has gone
    ONSET of the way along it. Only movement in the change's own direction counts, so a light pulsing on the beat
    elsewhere doesn't pull it early. A glide is counted where it set off, not half-way through; a cut lands on itself.
    """
    m = trailing(feat, w)
    a, b = max(0, p - w), min(len(feat), p + w)
    whole = m[b] - m[a]
    size = float(whole @ whole)
    if size <= 0:
        return p
    near = trailing(feat, max(1, w // 4))[a:b + 1]
    along = (near - m[a]) @ whole / size
    k = int(np.argmax(along >= ONSET))
    return max(0, a + k - 1) if along[k] >= ONSET else p      # row i covers up to i-1: the move began at i-1


def events(d: np.ndarray, gap: int, feat: np.ndarray | None = None, w: int = 1) -> list[tuple[int, float]]:
    """The moments the look changed: peaks of d above CHANGE_MIN, at least `gap` samples apart, each placed where
    its change started (onset) when the features are given."""
    peaks = [i for i in range(1, len(d) - 1) if d[i] >= CHANGE_MIN and d[i] >= d[i - 1] and d[i] > d[i + 1]]
    keep: list = []
    for i in sorted(peaks, key=lambda i: -d[i]):
        if all(abs(i - j) >= gap for j, _ in keep):
            keep.append((i, float(d[i])))
    if feat is not None:
        keep = [(onset(feat, i, w), size) for i, size in keep]
    return sorted(keep)


# --- the scores ------------------------------------------------------------------------------------------------

def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """(start, length) of each stretch where mask is true."""
    out, start = [], None
    for i, v in enumerate(np.append(mask, False)):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i - start))
            start = None
    return out


def on_the_line(ev: list, t: np.ndarray, grid: SongGrid) -> dict:
    if not ev:
        return {"changes": 0, "big": 0, "per_bar": 0.0, "on_bar": None, "big_on_phrase": None}
    times = np.array([t[i] for i, s in ev if s >= BIG_CHANGE])
    bars, phrases = grid.bars, grid.phrases
    heard = int(((bars >= t[0]) & (bars <= t[-1])).sum()) if len(t) else 0
    out = {"changes": len(ev), "big": len(times), "per_bar": round(len(times) / max(1, heard), 2)}
    if not len(times):
        return {**out, "on_bar": None, "big_on_phrase": None}

    def near(x, lines):
        j = np.clip(np.searchsorted(lines, x), 1, len(lines) - 1)
        return np.minimum(np.abs(x - lines[j - 1]), np.abs(x - lines[j])) <= ON_LINE * grid.bar
    on_bar = near(times, bars) if len(bars) >= 2 else np.zeros(len(times), bool)
    on_phrase = near(times, phrases) if len(phrases) >= 2 else np.zeros(len(times), bool)
    return {**out, "on_bar": round(float(on_bar.mean()), 2), "big_on_phrase": round(float(on_phrase.mean()), 2)}


def dark_and_still(level: np.ndarray, t0: int, t1: int, grid: SongGrid | None) -> dict:
    room = level.mean(axis=1) if level.shape[1] else np.zeros(len(level))
    moved = np.zeros(len(level))
    moved[FPS:] = np.abs(level[FPS:] - level[:-FPS]).max(axis=1) if level.shape[1] else 0.0
    mask = (room < DARK) & (moved < STILL)
    mask[:t0] = False
    mask[t1:] = False
    stretches = runs(mask)
    longest = max((n for _, n in stretches), default=0) / FPS
    out = {"longest_s": round(longest, 1), "dark_share": round(float((room[t0:t1] < DARK).mean()), 2) if t1 > t0 else 0.0}
    if grid is not None:
        out["longest_bars"] = round(longest / grid.bar, 1)
        out["over_a_phrase"] = sum(n / FPS > PHRASE_BARS * grid.bar for _, n in stretches)
    return out


def punch(feat: np.ndarray, lights: int, t: np.ndarray, grid: SongGrid) -> dict:
    """Each drop: how far the look of the bar after it is from the bar before (colour and brightness, every light),
    as a multiple of the song's typical change from one bar to the next. The song's punch is its weakest drop."""
    def look(a, b):
        k = (t >= a) & (t < b)
        return feat[k].mean(axis=0) if k.any() else None
    bars = list(grid.bars)
    looks = [look(a, b) for a, b in zip(bars[:-1], bars[1:])]
    steps = [distance(x, y, lights) for x, y in zip(looks, looks[1:]) if x is not None and y is not None]
    typical = max(float(np.median(steps)) if steps else 0.0, 0.01)
    each = []
    for d in grid.drops:
        before, after = look(d - grid.bar, d), look(d, d + grid.bar)
        if before is not None and after is not None:
            each.append(round(distance(after, before, lights) / typical, 1))
    return {"drops": len(grid.drops), "typical": round(typical, 3), "each": each,
            "punch": min(each) if each else None}


def signature(level: np.ndarray, colour: np.ndarray) -> tuple:
    """A bar's look in a few words: which lights are on, which leads, the leading colour, roughly how bright."""
    lv = level.mean(axis=0)
    if not len(lv) or lv.max() < DARK:
        return ("dark",)
    lead = int(np.argmax(lv))
    c = colour[:, lead].mean(axis=0)
    hue = int(np.argmax(c)) * 3 + int(np.argsort(c)[-2]) if c.max() - c.min() > 0.08 else -1
    return (tuple((lv >= 10).tolist()), lead, hue, int(lv.mean() // 25))


def variety(level: np.ndarray, colour: np.ndarray, t: np.ndarray, grid: SongGrid) -> dict:
    bars = grid.bars
    sig = []
    for a, b in zip(bars[:-1], bars[1:]):
        k = (t >= a) & (t < b)
        if k.any():
            sig.append(signature(level[k], colour[k]))
    if len(sig) < 9:
        return {"bars": len(sig)}

    def per(n):
        return round(float(np.mean([len(set(sig[i:i + n])) for i in range(0, len(sig) - n + 1, n)])), 1) \
            if len(sig) >= n else None
    repeat = np.mean([sig[i] == sig[i - PHRASE_BARS] for i in range(PHRASE_BARS, len(sig))])
    return {"bars": len(sig), "looks_per_8": per(8), "looks_per_32": per(32), "repeat": round(float(repeat), 2),
            "looks_total": len(set(sig))}


def turning(msgs: list, t: np.ndarray) -> np.ndarray:
    """Where the desk's room pattern was dipping a part on purpose (ping-pong, a chase: its "room" messages, from
    lightdesk.engine.ROOM_LOG), as True per sample and part, the parts in tracks() order (bulbs, then strip sixths)."""
    frames = [m for m in msgs if m.get("k") in ("b", "s", "l")]
    ids = sorted({m["id"] for m in frames})
    strips = sorted({m["id"] for m in frames if m["k"] in ("s", "l")})
    cols = {lid: [j] for j, lid in enumerate(ids)}
    for k, lid in enumerate(strips):
        cols[lid] += range(len(ids) + k * SEGMENTS, len(ids) + (k + 1) * SEGMENTS)
    on = np.zeros((len(t), len(ids) + len(strips) * SEGMENTS), dtype=bool)
    said = sorted((m for m in msgs if m.get("k") == "room"), key=lambda m: m["t"])
    for m, nxt in zip(said, said[1:] + [None]):
        a = np.searchsorted(t, m["t"])
        b = len(t) if nxt is None else np.searchsorted(t, nxt["t"])
        for lid in m["ids"]:
            on[a:b, cols.get(lid, [])] = True
    return on


def fighting(level: np.ndarray, shape: np.ndarray, t: np.ndarray, grid: SongGrid,
             turns: np.ndarray | None = None) -> dict:
    """Beats where some part (a bulb, or a sixth of a strip) moved FIGHT or more against the beat before, and the beat
    after moved FIGHT or more the other way. Whole beats on the grid, so a pulse on every beat cancels out.
    A part the room pattern was dipping on purpose (`turns`, from turning()) in any of those three beats isn't counted."""
    parts = np.concatenate([level, shape], axis=1)
    beats = grid.t[(grid.t >= t[0]) & (grid.t <= t[-1])] if len(t) else np.zeros(0)
    if len(beats) < 4 or not parts.shape[1]:
        return {"beats": max(0, len(beats) - 1), "fights": 0, "per_min": 0.0}
    cut = np.searchsorted(t, beats)
    empty = np.full(parts.shape[1], np.nan)                      # a beat with no samples, kept so beat i stays beat i
    mean = np.array([parts[a:b].mean(axis=0) if b > a else empty for a, b in zip(cut[:-1], cut[1:])])
    d = np.diff(mean, axis=0)
    with np.errstate(invalid="ignore"):                          # (NaN next to an empty beat: never a fight)
        rev = ((d[:-1] >= FIGHT) & (d[1:] <= -FIGHT)) | ((d[:-1] <= -FIGHT) & (d[1:] >= FIGHT))
    if turns is not None and turns.any():
        busy = np.array([turns[a:b].any(axis=0) if b > a else np.zeros(parts.shape[1], bool)
                         for a, b in zip(cut[:-1], cut[1:])])
        rev &= ~(busy[:-2] | busy[1:-1] | busy[2:])
    at = np.flatnonzero(rev.any(axis=1)) + 1                     # the beat that went and came straight back
    minutes = max(float(beats[-1] - beats[0]) / 60, 1 / 60)
    return {"beats": int((cut[1:] > cut[:-1]).sum()), "fights": len(at), "per_min": round(len(at) / minutes, 2),
            "at": [round(float(beats[i]), 1) for i in at[:20]]}


def flashes(msgs: list, window: float = WINDOW) -> dict:
    """Every LED's flashes as the flash rule counts them, from the frames the lights were sent (each frame, not the
    20-a-second samples): the most in any `window` seconds (the rule's own window), where, and how many in all.
    The counting is lightdesk/safety.py's own guard, measuring only: it holds nothing back."""
    by_id: dict = {}
    for m in msgs:
        if m.get("k") in ("b", "s", "l"):
            by_id.setdefault(m["id"], []).append(m)
    peak, peak_at, total = 0, None, 0
    for lid, ms in by_id.items():
        ms.sort(key=lambda m: m["t"])
        rule = FlashLimit(hold=False)
        times, rows = [], []
        for m in ms:
            px = frame_pixels(m)
            if px is None:
                rgb = np.asarray(m["d"], float).reshape(1, 3) * 255     # a bulb frame says 0-1 of full
                level = np.array([float(m["pc"])])
            else:
                rgb = px.astype(float)
                level = rgb.max(axis=1) / 255 * 100
            rule(lid, m["t"], xyz_many(rgb), level)
            if rule.flashed.any():
                times.append(m["t"])
                rows.append(rule.flashed)
        if not times:
            continue
        width = max(len(r) for r in rows)                            # (a light whose LED count changed mid-song)
        rows = [np.pad(r, (0, width - len(r))) for r in rows]
        tt = np.array(times)
        cum = np.vstack([np.zeros(width, int), np.cumsum(np.array(rows, int), axis=0)])
        lo = np.searchsorted(tt, tt - window + 1e-6, side="right")     # flashes in (t - window, t]
        counts = cum[np.arange(1, len(tt) + 1)] - cum[lo]
        i, _ = np.unravel_index(int(np.argmax(counts)), counts.shape)
        total += int(cum[-1].sum())
        if counts[i].max() > peak:
            peak, peak_at = int(counts[i].max()), (round(float(tt[i]), 1), lid)
    return {"peak_per_s": peak, "at": peak_at, "total": total}


def guard(msgs: list, seconds: float) -> dict | None:
    g = next((m for m in msgs if m.get("k") == "guard"), None)
    if g is None:
        return None
    held = g.get("held", [])
    holds = 0                                   # one hold = a light held back in frames under HOLD_GAP s apart
    for lid in {h[1] for h in held}:
        tt = sorted(h[0] for h in held if h[1] == lid)
        holds += 1 + sum(1 for a, b in zip(tt, tt[1:]) if b - a > HOLD_GAP)
    return {"calls": g.get("calls", 0), "holds": holds, "per_min": round(holds / max(seconds / 60, 1 / 60), 2),
            "frames": len(held), "seconds": len({int(h[0]) for h in held})}


def score(msgs: list, grid: SongGrid | None, duration: float) -> dict:
    """Every score for one song's frames. With no grid (no steady beat) the bar-line scores are left out."""
    ids, t, level, colour, shape = tracks(msgs, duration)
    out: dict = {"lights": len(ids), "seconds": round(duration, 1)}
    if grid is not None:
        out["grid"] = {"source": grid.source, "bpm": round(grid.bpm, 2), "confidence": grid.confidence,
                       "drops": [round(d, 1) for d in grid.drops]}
        w = max(1, int(round(grid.period * FPS)))
        feat = features(level, colour, shape)
        ev = events(change(feat, len(ids), w), max(1, w // 2), feat, w)
        out["line"] = on_the_line(ev, t, grid)
        t0 = int(max(0.0, grid.t[0]) * FPS)
        t1 = int(min(duration, grid.t[-1]) * FPS)
        out["punch"] = punch(feat, len(ids), t, grid)
        out["variety"] = variety(level, colour, t, grid)
        out["fighting"] = fighting(level, shape, t, grid, turning(msgs, t))
    else:
        out["grid"] = None
        t0, t1 = 0, len(t)
    out["dark"] = dark_and_still(level, t0, t1, grid)
    out["guard"] = guard(msgs, duration)
    out["flashes"] = flashes(msgs)
    out["pass"] = passes(out)
    return out


def passes(s: dict) -> dict:
    """The provisional pass marks: True, False, or None where there is nothing to mark (plain bools, for JSON)."""
    line, dark, pu, va, gu, fi, fl = (s.get(k) or {} for k in ("line", "dark", "punch", "variety", "guard",
                                                              "fighting", "flashes"))
    return {
        "on the line": None if line.get("on_bar") is None else bool(line["on_bar"] >= PASS["on_bar"]),
        "dark & still": None if dark.get("longest_bars") is None else bool(dark["longest_bars"] <= PASS["dark_bars"]),
        "drop punch": None if pu.get("punch") is None else bool(pu["punch"] >= PASS["punch"]),
        "variety": None if va.get("repeat") is None else bool(va["repeat"] <= PASS["repeat"]),
        "fighting": None if fi.get("per_min") is None else bool(fi["per_min"] <= PASS["fights_per_min"]),
        "flash guard": None if not gu else bool(gu["per_min"] <= PASS["guard_per_min"]),
        "peak flashes": None if fl.get("peak_per_s") is None else bool(fl["peak_per_s"] <= PASS["flashes_per_s"]),
    }
