"""Measure a listening-check run (run.py) against rekordbox's own analysis of the same track.

    .venv\\Scripts\\python.exe tools/listening_check/analyse.py <run folder>/<song> [--json out.json]

Ground truth is rekordbox: its beat grid (PQTZ: every beat's time and place in the bar) and, if phrase analysis was
on, its phrases (PSSI: Intro / Up / Down / Chorus / Outro, or Intro / Verse / Chorus / Bridge / Outro). Found by the
song's file name in rekordbox's analysis folder (read only), with laptop/anlz.py.

Without rekordbox (not installed, or the song not analysed there) the grid is the file's own, worked out from the
sound the desk heard by the scorecard's grid (tools/scorecard/grid.py from_audio); there are no named phrases then, so
the section and phrase scores have nothing to measure against ("grid": "file" in the result says which it was).

What it measures (each light as the ROOM shows it: the message's song position, plus that light's delay and fade):
  timing    every visible rise of each light (its steepest point), against the nearest rekordbox beat: how early or
            late (mean, median), how scattered (jitter), drift across the song, and how many rises are on a beat
  grid      the desk's own beat grid (from the probe) against rekordbox's: tempo, phase, bar lines, time to lock
  sections  the desk's section calls against rekordbox's phrases: drops (how late, missed, false), builds, breakdowns
  phrasing  when looks change (room pattern, bar pattern, colours, phrase steps): on a bar line? on a phrase start?
  feel      level against the song's loudness, how differently the lights move, how quickly a hit rises
"""
from __future__ import annotations

import argparse
import base64
import glob
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(HERE.parent.parent))
from laptop import anlz  # noqa: E402

RB_ANLZ = Path(os.environ.get("APPDATA", "")) / "Pioneer" / "rekordbox" / "share" / "PIONEER" / "USBANLZ"
MODEL = json.loads((HERE.parent / "virtual_room" / "room_model.json").read_text(encoding="utf-8"))["kinds"]
# What the desk itself assumes (lightdesk/drivers.py latency): the real lights, delay and fade together.
REAL = {"wled_bulb": 0.03, "wled": 0.03, "wisp": 0.5}
DT = 0.002


# --- rekordbox ------------------------------------------------------------------------------------------------

def find_anlz(song_name: str) -> dict:
    want = Path(song_name).name.lower()
    for dat in glob.glob(str(RB_ANLZ / "*" / "*" / "ANLZ0000.DAT")):
        raw = open(dat, "rb").read()
        try:
            r = anlz.read(raw, None)
        except anlz.AnlzError:
            continue
        if r["path"] and r["path"].replace("\\", "/").split("/")[-1].lower() == want:
            ext = dat[:-3] + "EXT"
            return anlz.read(raw, open(ext, "rb").read() if os.path.exists(ext) else None)
    raise SystemExit(f"no rekordbox analysis for {want}")


class Grid:
    def __init__(self, rb: dict):
        g = np.array(rb["grid"], dtype=float)
        self.place = g[:, 0].astype(int)           # 1-4 in the bar
        self.t = g[:, 2] / 1000.0
        self.bpm = float(np.median(g[:, 1])) / 100
        self.period = 60 / self.bpm
        # bar starts: beats marked 1
        self.bars = self.t[self.place == 1]

    @classmethod
    def from_song_grid(cls, sg) -> Grid:
        """The same measuring stick from the scorecard's grid (tools/scorecard/grid.py SongGrid)."""
        self = cls.__new__(cls)
        self.t = np.asarray(sg.t, dtype=float)
        self.place = np.asarray(sg.place, dtype=int)
        self.bpm = float(sg.bpm)
        self.period = 60 / self.bpm
        self.bars = self.t[self.place == 1]
        return self

    def nearest(self, t):
        """Offset (s) from the nearest beat, and that beat's index."""
        i = np.clip(np.searchsorted(self.t, t), 1, len(self.t) - 1)
        lo, hi = self.t[i - 1], self.t[i]
        j = np.where(np.abs(t - lo) <= np.abs(t - hi), i - 1, i)
        return t - self.t[j], j

    def beat_no(self, t: float) -> float:
        """Continuous beat number (0 = the first grid beat)."""
        i = int(np.clip(np.searchsorted(self.t, t) - 1, 0, len(self.t) - 2))
        return i + (t - self.t[i]) / (self.t[i + 1] - self.t[i])


def phrases(rb: dict, grid: Grid) -> list[dict]:
    p = rb.get("phrases")
    if not p:
        return []
    out = []
    lst = p["list"]
    for k, e in enumerate(lst):
        b0 = e["beat"] - 1
        b1 = (lst[k + 1]["beat"] - 1) if k + 1 < len(lst) else p["end_beat"] - 1
        b0, b1 = min(b0, len(grid.t) - 1), min(b1, len(grid.t) - 1)
        out.append({"name": e["name"], "mood": p["mood"], "beat": b0, "t0": float(grid.t[b0]),
                    "t1": float(grid.t[b1]), "bars": (b1 - b0) / 4})
    return out


def expected(ph: dict) -> str:
    n = ph["name"]
    if n == "Intro":
        return "quiet"
    if n == "Outro":
        return "quiet"
    if n == "Up":
        return "build"
    if n == "Down":
        return "breakdown"
    if n == "Chorus":
        return "peak"
    if n == "Bridge":
        return "breakdown"
    return "groove"                                   # Verse 1-6


def drops(phs: list[dict]) -> list[dict]:
    """rekordbox's drops: a Chorus straight after something that isn't one (High mood: after Up or Down)."""
    out = []
    for a, b in zip(phs, phs[1:]):
        if b["name"] == "Chorus" and a["name"] != "Chorus":
            out.append(b)
    return out


# --- the run ------------------------------------------------------------------------------------------------

def frame_pixels(m: dict) -> np.ndarray | None:
    """A strip's LEDs ("s") or a lamp's stops ("l") as an (n, 3) array of 0-255; None for a bulb ("b")."""
    if m["k"] == "s":
        return np.frombuffer(base64.b64decode(m["px"]), dtype=np.uint8).reshape(-1, 3)
    if m["k"] == "l":
        return np.frombuffer(base64.b64decode(m["st"]), dtype=np.uint8).reshape(-1, 3)
    return None


def frame_level(m: dict) -> float:
    """How bright a light frame says the light is, 0-100: a bulb's own percent, a strip's or lamp's brightest channel
    per LED, averaged."""
    px = frame_pixels(m)
    if px is None:
        return float(m["pc"])
    return float(px.max(axis=1).mean()) / 255 * 100


def load(folder: Path):
    lights, series, probes, kinds = {}, {}, [], {}
    epoch = None
    for line in open(folder / "events.jsonl", encoding="utf-8"):
        m = json.loads(line)
        k = m.get("k")
        if k == "ready":
            kinds = {lid: v["kind"] for lid, v in m["lights"].items()}
            lights = m["lights"]
        elif k == "ack" and m.get("cmd") == "play":
            epoch = m["e"]
        elif k in ("b", "s", "l"):
            if epoch is None or m.get("e") != epoch:
                continue
            series.setdefault(m["id"], []).append((m["t"], frame_level(m)))
        elif k == "probe" and (epoch is None or m.get("e") == epoch):
            probes.append(m)
    return lights, kinds, {k: np.array(v) for k, v in series.items()}, probes


def shown(s: np.ndarray, delay: float, fade: float, t_end: float, smooth: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """The level as the room shows it on a 2 ms clock: held between messages, delay later, eased by the fade.
    smooth: a centred moving average this long (s), so a rise sent as several steps reads as one rise without moving
    its middle (used for finding rises, not for levels)."""
    t = np.arange(0.0, t_end, DT)
    idx = np.searchsorted(s[:, 0] + delay, t, side="right") - 1
    held = np.where(idx >= 0, s[np.clip(idx, 0, None), 1], 0.0)
    w = int(round(smooth / DT))
    if w > 1:
        held = np.convolve(held, np.ones(w) / w, mode="same")
    if fade > 0:
        a = 1 - math.exp(-DT / (fade / 3))
        out = np.empty_like(held)
        y = held[0]
        for i, x in enumerate(held):           # (a simple loop is fast enough at 2 ms for a few minutes)
            y += a * (x - y)
            out[i] = y
        held = out
    return t, held


def rises(t: np.ndarray, y: np.ndarray, min_amp: float) -> list[tuple[float, float, float]]:
    """Each visible rise: (time of its steepest point, how far it rose, 10-90% rise time)."""
    d = np.diff(y)
    up = d > 1e-6
    out = []
    i, n = 0, len(d)
    while i < n:
        if not up[i]:
            i += 1
            continue
        j = i
        while j < n and (up[j] or (j + 3 < n and up[j + 1:j + 4].any())):    # bridge tiny flats (held frames)
            j += 1
        lo, hi = y[i], y[j]
        amp = hi - lo
        if amp >= min_amp:
            k = i + int(np.argmax(d[i:j])) if j > i else i
            seg = y[i:j + 1]
            a10 = i + int(np.argmax(seg >= lo + 0.1 * amp))
            a90 = i + int(np.argmax(seg >= lo + 0.9 * amp))
            out.append((float(t[k]), float(amp), float((a90 - a10) * DT)))
        i = j + 1
    return out


def timing(grid: Grid, rs, t_from: float, t_to: float) -> dict:
    tt = np.array([r[0] for r in rs if t_from <= r[0] <= t_to])
    if len(tt) < 8:
        return {"rises": int(len(tt))}
    off, _ = grid.nearest(tt)
    P = grid.period
    on = np.abs(off) <= P / 4
    o = off[on]
    # drift: offset against time, seconds per minute
    slope = float(np.polyfit(tt[on], o, 1)[0] * 60) if on.sum() > 8 else float("nan")
    half = len(o) // 2
    return {"rises": int(len(tt)), "per_beat": round(len(tt) / max(1, (t_to - t_from) / P), 2),
            "on_beat_share": round(float(on.mean()), 2),
            "tight_share": round(float((np.abs(off) <= 0.06).mean()), 2),
            "mean_ms": round(1000 * float(o.mean()), 1), "median_ms": round(1000 * float(np.median(o)), 1),
            "jitter_ms": round(1000 * float(np.std(o)), 1),
            "iqr_ms": round(1000 * float(np.subtract(*np.percentile(o, [75, 25]))), 1),
            "first_half_ms": round(1000 * float(np.median(o[:half])), 1) if half else None,
            "second_half_ms": round(1000 * float(np.median(o[half:])), 1) if half else None,
            "drift_ms_per_min": round(1000 * slope, 1),
            "late_over_75ms_share": round(float((o > 0.075).mean()), 2)}


def beat_fold(grid: Grid, t: np.ndarray, y: np.ndarray, spans: list[tuple[float, float]], bins: int = 16) -> dict:
    """The light's level averaged by where it is in the beat (rekordbox's), over the given stretches (the choruses):
    how deep the pulse is (top to bottom over the average) and where its top lands (ms after the beat)."""
    m = np.zeros(len(t), dtype=bool)
    for a, b in spans:
        m |= (t >= a) & (t < b)
    if m.sum() < 1000:
        return {}
    bn = np.array([grid.beat_no(x) for x in t[m][::5]])
    ph = np.mod(bn, 1.0)
    yy = y[m][::5]
    idx = (ph * bins).astype(int) % bins
    prof = np.bincount(idx, weights=yy, minlength=bins) / np.maximum(1, np.bincount(idx, minlength=bins))
    top = int(np.argmax(prof))
    # the same over the bar (4 beats): does the light know beat 1?
    bar_ph = np.mod(bn - (int(np.argmax(grid.place == 1)) if (grid.place == 1).any() else 0), 4.0) / 4
    bidx = (bar_ph * 4).astype(int) % 4
    bprof = np.bincount(bidx, weights=yy, minlength=4) / np.maximum(1, np.bincount(bidx, minlength=4))
    return {"depth": round(float((prof.max() - prof.min()) / max(1e-6, prof.mean())), 2),
            "top_ms": round(1000 * ((top + 0.5) / bins if top < bins / 2 else (top + 0.5) / bins - 1) * grid.period, 0),
            "mean": round(float(prof.mean()), 1),
            "by_beat_of_bar": [round(float(v), 1) for v in bprof]}


def audio_offset(npy: Path, grid: Grid) -> float | None:
    """Where the kicks really are against rekordbox's grid (s, + = audio later), from the low band's onsets: a
    check that the grid lines up with the samples the desk heard (an MP3 decoder's delay shows here)."""
    try:
        x = np.load(npy, mmap_mode="r")
    except OSError:
        return None
    mono = x[:, 0].astype(np.float32) + x[:, 1].astype(np.float32)
    hop, n = 240, 2048
    frames = (len(mono) - n) // hop
    if frames < 100:
        return None
    win = np.hanning(n).astype(np.float32)
    freqs = np.fft.rfftfreq(n, 1 / 48000)
    band = (freqs >= 40) & (freqs <= 200)
    env = np.empty(frames, dtype=np.float32)
    for i in range(0, frames, 2000):
        idx = np.arange(i, min(frames, i + 2000))[:, None] * hop + np.arange(n)[None, :]
        spec = np.abs(np.fft.rfft(mono[idx] * win, axis=1))[:, band]
        env[i:i + len(idx)] = np.log1p(spec.sum(axis=1))
    flux = np.clip(np.diff(env, prepend=env[0]), 0, None)
    ft = (np.arange(frames) * hop + n / 2) / 48000
    best, score = None, -1
    for off in np.arange(-0.12, 0.12, 0.002):
        s = np.interp(grid.t + off, ft, flux).mean()
        if s > score:
            best, score = off, s
    return float(best)


def desk_grid(probes: list[dict], grid: Grid) -> dict:
    """The desk's beat clock against rekordbox's: phase error of its beats, tempo, its bar lines' place."""
    pe, tempo_ok, bar_ok, t_lock = [], [], [], None
    for p in probes:
        if p.get("anc") is None or p["conf"] < 0.25 or p["t"] < grid.t[0] or p["t"] > grid.t[-1]:
            continue
        per = p["per"]
        ratio = per / grid.period
        ok = min(abs(ratio - r) for r in (0.5, 1, 2)) < 0.03
        tempo_ok.append(abs(ratio - 1) < 0.03)
        # the desk's beat nearest now
        k = round((p["t"] - p["anc"]) / per)
        tb = p["anc"] + k * per
        off, j = grid.nearest(np.array([tb]))
        pe.append((p["t"], float(off[0]), ok))
        if ok and abs(off[0]) < 0.05 and t_lock is None:
            t_lock = p["t"]
        # its bar line: beats where (k - ds) % 4 == 0 against rekordbox's place 1
        kb = k - p["ds"]
        desk_place = kb % 4
        rb_place = int(grid.place[j[0]]) - 1
        bar_ok.append(((desk_place - rb_place) % 4) if abs(ratio - 1) < 0.03 else None)
    arr = np.array([(t, o) for t, o, ok in pe if ok]) if pe else np.zeros((0, 2))
    bars = [b for b in bar_ok if b is not None]
    return {"tempo_right_share": round(float(np.mean(tempo_ok)), 2) if tempo_ok else None,
            "phase_median_ms": round(1000 * float(np.median(arr[:, 1])), 1) if len(arr) else None,
            "phase_abs_p90_ms": round(1000 * float(np.percentile(np.abs(arr[:, 1]), 90)), 1) if len(arr) else None,
            "phase_within_40ms_share": round(float((np.abs(arr[:, 1]) <= 0.04).mean()), 2) if len(arr) else None,
            "locked_at_s": round(t_lock, 1) if t_lock else None,
            "bar_line_right_share": round(float(np.mean([b == 0 for b in bars])), 2) if bars else None,
            "bar_line_offsets": {str(k): round(float(np.mean([b == k for b in bars])), 2) for k in range(4)} if bars else None,
            "desk_bpm_median": round(float(np.median([60 / p["per"] for p in probes if p["conf"] >= 0.25])), 1)
            if probes else None}


def changes(probes: list[dict], key, name: str) -> list[tuple[float, str]]:
    out, last = [], object()
    for p in probes:
        v = key(p)
        if v != last:
            if last is not object() and out is not None and p is not probes[0]:
                out.append((p["t"], name))
            last = v
    return out


def where_in_bar(grid: Grid, t: float, phs: list[dict]) -> dict:
    b = grid.beat_no(t)
    i = int(round(b))
    on_beat = abs(b - i) <= 0.15
    i = int(np.clip(i, 0, len(grid.place) - 1))
    on_bar = on_beat and grid.place[i] == 1
    # phrase start: rekordbox phrase boundary, or every 8 bars counted from it
    near_phrase = False
    for ph in phs:
        if ph["t0"] - 0.5 * grid.period <= t <= ph["t1"]:
            bars_in = (b - ph["beat"]) / 4
            near_phrase = abs(bars_in - 8 * round(bars_in / 8)) <= 0.0625     # within a quarter of a beat
            break
    return {"on_beat": on_beat, "on_bar": on_bar, "phrase_start": near_phrase}


def sections(probes, phs, grid: Grid) -> dict:
    if not phs:
        return {}
    sec = [(p["t"], p["sec"]) for p in probes]
    drop_events = []
    last = None
    for p in probes:
        if last is not None and p["drops"] != last:
            drop_events.append(p["t"])
        last = p["drops"]
    # agreement: share of time the desk's section is what rekordbox's phrase suggests
    agree, total, confusion = 0.0, 0.0, {}
    for (t0, s), (t1, _) in zip(sec, sec[1:]):
        ph = next((x for x in phs if x["t0"] <= t0 < x["t1"]), None)
        if ph is None:
            continue
        e = expected(ph)
        dt = t1 - t0
        total += dt
        same = s == e or (e == "quiet" and s in ("quiet", "groove")) or (e == "groove" and s in ("groove", "reset"))\
            or (e == "breakdown" and s in ("breakdown", "quiet"))
        agree += dt * same
        confusion.setdefault(ph["name"], {}).setdefault(s, 0.0)
        confusion[ph["name"]][s] += dt
    bar = grid.period * 4
    out_drops = []
    for d in drops(phs):
        later = [t for t in drop_events if d["t0"] - bar <= t <= d["t0"] + 8 * bar]
        peak_at = next((t for t, s in sec if t >= d["t0"] - bar and s == "peak"), None)
        out_drops.append({"at_s": round(d["t0"], 2), "after": next(x["name"] for x in phs if x["t1"] == d["t0"]) if
                          any(x["t1"] == d["t0"] for x in phs) else "?",
                          "desk_drop_late_s": round(later[0] - d["t0"], 2) if later else None,
                          "desk_peak_late_s": round(peak_at - d["t0"], 2) if peak_at is not None and peak_at < d["t0"] + 16 * bar else None})
    false_drops = [round(t, 1) for t in drop_events if not any(d["t0"] - bar <= t <= d["t0"] + 8 * bar for d in drops(phs))]
    builds = []
    for ph in phs:
        if ph["name"] != "Up":
            continue
        start = next((t for t, s in sec if ph["t0"] - bar <= t <= ph["t1"] and s == "build"), None)
        builds.append({"at_s": round(ph["t0"], 1), "bars": ph["bars"],
                       "desk_build_after_bars": round((start - ph["t0"]) / bar, 1) if start is not None else None})
    downs = []
    for ph in phs:
        if ph["name"] not in ("Down", "Bridge"):
            continue
        start = next((t for t, s in sec if ph["t0"] - bar <= t <= ph["t1"] and s in ("breakdown", "quiet")), None)
        downs.append({"at_s": round(ph["t0"], 1), "kind": ph["name"], "bars": ph["bars"],
                      "desk_after_bars": round((start - ph["t0"]) / bar, 1) if start is not None else None})
    # every section change: does it land on a rekordbox phrase boundary (within a beat)?
    sc = [(t1, s1) for (t0, s0), (t1, s1) in zip(sec, sec[1:]) if s1 != s0]
    bounds = np.array([p["t0"] for p in phs])
    near = [float(np.min(np.abs(bounds - t))) for t, _ in sc]
    return {"agree_share": round(agree / total, 2) if total else None,
            "time_by_phrase": {k: {s: round(v, 1) for s, v in d.items()} for k, d in confusion.items()},
            "drops": out_drops, "false_drops_at_s": false_drops, "builds": builds, "breakdowns": downs,
            "section_changes": len(sc),
            "section_changes_per_min": round(60 * len(sc) / max(1, sec[-1][0] - sec[0][0]), 1),
            "changes_within_1_beat_of_phrase_share": round(float(np.mean([n <= grid.period for n in near])), 2) if near else None,
            "changes_within_1_bar_of_phrase_share": round(float(np.mean([n <= bar for n in near])), 2) if near else None,
            "median_bars_from_phrase_boundary": round(float(np.median(near)) / bar, 2) if near else None}


def phrasing(probes, phs, grid: Grid) -> dict:
    keys = {"room pattern": lambda p: p.get("pat"), "bar pattern": lambda p: json.dumps(p.get("pix"), sort_keys=True),
            "colours": lambda p: json.dumps(p.get("cols")), "jobs swap": lambda p: (p.get("swap"), p.get("turn")),
            "movement mode": lambda p: p.get("mode")}
    out = {}
    dur = probes[-1]["t"] - probes[0]["t"] if probes else 1
    for name, key in keys.items():
        ch = changes(probes, key, name)
        ch = [c for c in ch if c[0] > probes[0]["t"] + 0.2]
        if not ch:
            out[name] = {"count": 0}
            continue
        w = [where_in_bar(grid, t, phs) for t, _ in ch]
        out[name] = {"count": len(ch), "per_min": round(60 * len(ch) / dur, 1),
                     "on_bar_share": round(float(np.mean([x["on_bar"] for x in w])), 2),
                     "on_beat_share": round(float(np.mean([x["on_beat"] for x in w])), 2),
                     "on_phrase_start_share": round(float(np.mean([x["phrase_start"] for x in w])), 2)}
    # the room pattern's chase steps: where the steps land against the beat
    steps = [p["t"] for a, p in zip(probes, probes[1:]) if p.get("step") != a.get("step") and p.get("pat") == a.get("pat")]
    if steps:
        off, _ = grid.nearest(np.array(steps))
        out["chase steps"] = {"count": len(steps), "per_beat": round(len(steps) / (dur / grid.period), 2),
                              "median_offset_ms (probe, 50 ms steps)": round(1000 * float(np.median(off)), 0),
                              "within_100ms_share": round(float((np.abs(off) <= 0.1).mean()), 2)}
    return out


def feel(series_shown: dict, npy: Path, phs, grid: Grid, probes) -> dict:
    out = {}
    if not series_shown:
        return out
    t = next(iter(series_shown.values()))[0]
    room = np.mean([v[1] for v in series_shown.values()], axis=0)
    # loudness of the song, 0.5 s windows
    try:
        x = np.load(npy, mmap_mode="r")
        hop = 24000
        n = len(x) // hop
        rms = np.array([float(np.sqrt(np.mean((x[i * hop:(i + 1) * hop].astype(np.float32) / 32768) ** 2)))
                        for i in range(n)])
        loud_db = 20 * np.log10(rms + 1e-6)
        tl = (np.arange(n) + 0.5) * 0.5
        rl = np.interp(tl, t, room)
        ok = loud_db > -50
        out["room_vs_loudness_r"] = round(float(np.corrcoef(rl[ok], loud_db[ok])[0, 1]), 2)
        # per phrase: room level and loudness
        rows = []
        for ph in phs:
            m = (tl >= ph["t0"]) & (tl < ph["t1"])
            if m.sum() < 2:
                continue
            rows.append({"phrase": ph["name"], "t0": round(ph["t0"], 1), "bars": ph["bars"],
                         "room_level": round(float(rl[m].mean()), 1), "loud_db": round(float(loud_db[m].mean()), 1),
                         "desk": max(set(s for p in probes if ph["t0"] <= p["t"] < ph["t1"] for s in [p["sec"]]),
                                     key=lambda s: sum(1 for p in probes if ph["t0"] <= p["t"] < ph["t1"] and p["sec"] == s),
                                     default="?")})
        out["by_phrase"] = rows
        if rows:
            lv = np.array([r["room_level"] for r in rows])
            ld = np.array([r["loud_db"] for r in rows])
            out["phrase_level_vs_loudness_r"] = round(float(np.corrcoef(lv, ld)[0, 1]), 2) if len(rows) > 2 else None
            out["phrase_room_level_range"] = [round(float(lv.min()), 1), round(float(lv.max()), 1)]
    except OSError:
        pass
    # how alike the lights move (beat-scale): correlation of their 0.25 s level changes
    ids = [k for k in series_shown if k not in ("lamps", "hall1", "hall2")]
    step = int(0.05 / DT)
    mats = np.array([series_shown[k][1][::step] for k in ids])
    dm = np.diff(mats, axis=1)
    c = np.corrcoef(dm)
    iu = np.triu_indices(len(ids), 1)
    out["lights_move_together_r"] = round(float(np.nanmean(c[iu])), 2)
    out["pairs"] = {f"{ids[a]}~{ids[b]}": round(float(c[a, b]), 2) for a, b in zip(*iu)}
    return out


def analyse(folder: Path) -> dict:
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    npy = Path(run["npy"])
    try:
        rb = find_anlz(run["song"])
    except SystemExit:
        rb = None
    if rb is not None:
        grid = Grid(rb)
        phs = phrases(rb, grid)
    else:                                          # no rekordbox: the file's own grid, from the sound the desk heard
        from tools.scorecard.grid import from_audio
        sg = from_audio(np.load(npy, mmap_mode="r"))
        if sg is None:
            raise SystemExit(f"no rekordbox analysis for {Path(run['song']).name}, and no steady beat in the file")
        grid = Grid.from_song_grid(sg)
        phs = []
    lights, kinds, series, probes = load(folder)
    t_end = max(s[-1, 0] for s in series.values()) + 1.0
    res = {"song": Path(run["song"]).name, "grid": "rekordbox" if rb is not None else "file",
           ("rekordbox_bpm" if rb is not None else "file_bpm"): grid.bpm, "seconds": round(t_end, 1),
           "phrases": [(p["name"], round(p["t0"], 1), p["bars"]) for p in phs],
           "audio_vs_grid_ms": None, "lights": {}}
    # Only rekordbox's grid can be off from the audio: the file's own grid comes from that audio.
    ao = audio_offset(npy, grid) if rb is not None else None
    res["audio_vs_grid_ms"] = round(1000 * ao, 1) if ao is not None else None
    # Correct the ground truth for the decoder: rekordbox's beats where the desk heard them.
    if ao is not None and abs(ao) > 0.008 and not str(run["song"]).lower().endswith(".wav"):
        grid.t = grid.t + ao
        grid.bars = grid.bars + ao
        for p in phs:
            p["t0"] += ao
            p["t1"] += ao
    t_from = float(grid.t[0]) + 20.0               # after the desk has had time to find the beat
    sh = {}
    for lid, s in series.items():
        kind = kinds.get(lid, "?")
        if kind not in MODEL:
            continue
        mk = MODEL[kind]
        sends = np.diff(s[:, 0])
        gap = float(np.median(sends)) if len(sends) else 0.05
        entry = {"kind": kind, "messages_per_s": round(len(s) / max(1.0, s[-1, 0] - s[0, 0]), 1),
                 "gap_p99_ms": round(1000 * float(np.percentile(sends, 99)), 0) if len(sends) > 10 else None}
        if kind == "wisp":
            res["lights"][lid] = entry
            continue
        span = float(np.percentile(s[:, 1], 95) - np.percentile(s[:, 1], 5))
        min_amp = max(2.0, 0.15 * span)
        # as sent (no light delay), as the virtual room draws it, and as the real light (the desk's own figure)
        for label, delay, fade in (("sent", 0.0, 0.0), ("room", mk["delay"], mk.get("fade", 0.0)),
                                   ("real", REAL[kind], 0.0)):
            t, y = shown(s, delay, fade, t_end, smooth=1.5 * gap)
            if label == "room":
                sh[lid] = shown(s, delay, fade, t_end)
            rs = rises(t, y, min_amp)
            entry[label] = timing(grid, rs, t_from, float(grid.t[-1]))
            if label == "room":
                choruses = [(p["t0"], p["t1"]) for p in phs if p["name"] == "Chorus"] or [(t_from, float(grid.t[-1]))]
                entry["beat_fold"] = beat_fold(grid, *sh[lid], choruses)
            if label == "room" and rs:
                entry["rise_10_90_ms_median"] = round(1000 * float(np.median([r[2] for r in rs])), 0)
        res["lights"][lid] = entry
    res["desk_grid"] = desk_grid(probes, grid)
    res["analysis_lag_ms"] = round(1000 * float(np.median([p["t"] - p["ft"] for p in probes if p.get("ft")])), 1) \
        if probes else None
    res["sections"] = sections(probes, phs, grid)
    res["phrasing"] = phrasing(probes, phs, grid)
    res["feel"] = feel(sh, npy, phs, grid, probes)
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    r = analyse(Path(a.folder))
    txt = json.dumps(r, indent=1)
    if a.json:
        Path(a.json).write_text(txt, encoding="utf-8")
    print(txt)


if __name__ == "__main__":
    main()
