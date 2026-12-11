"""How well the desk hears the separate hits (kicks, snares and claps, hats, stabs), live, as the Pi does.

    python tools/listening_check/hits.py "<song.wav>" [--start 144 --seconds 146] [--json out.json]

Runs the song block by block (~21 ms) through the real Listener and logs every hit it fires. Then checks them two ways:
  reference  an offline detector that may look ahead (finer steps of ~5 ms, a centred threshold, peaks picked with
             the whole neighbourhood in view) on the same bands: what a careful listener with hindsight would
             mark. Hit rate = reference hits the live one also fired within one light frame (25 ms); false hits =
             live hits with no reference hit near. Lateness = live time minus reference time.
  grid       rekordbox's beat grid (if it analysed the song): the share of hits on the song's 16th-note grid (a
             real drum hit lands on it; a false one from a growl or a smeared chord mostly doesn't, and a 16th
             is ~107 ms at 140 bpm so chance alone puts ~40% within the window), and where kicks and snares land
             in the bar. The reference is a check of recall, not ground truth: it is fooled by the same growl.
Counts are given per 8-bar stretch so sections show (a breakdown should go quiet in kicks, a build fill up).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(HERE.parent.parent))
from lightdesk import audio  # noqa: E402
from tools.listening_check.run import read_wav  # noqa: E402

KINDS = ("kick", "snare", "hat", "stab")
FRAME = 0.025                    # one light frame at 40 fps
BANDS = {"kick": [(40, 150)], "snare": [(1500, 6000)], "hat": [(6000, 16000)], "stab": [(400, 1500)]}


def live(x: np.ndarray, t0: float) -> dict:
    """Every hit the live Listener fires, by kind (song seconds)."""
    lst = audio.Listener()
    clock = [0.0]
    lst._audio_time = lambda: clock[0]
    d = lst.drums
    sensors = {"kick": d.kick, "snare": d.snare, "hat": d.hat, "stab": d.stab}
    seen = {k: 0 for k in KINDS}
    out = {k: [] for k in KINDS}
    B = audio.BLOCK
    for i in range(0, len(x) - B, B):
        blk = x[i:i + B].astype(np.float32) / 32768.0
        clock[0] = t0 + (i + B) / audio.RATE         # the block is heard when its last sample arrives
        lst._analyse(blk.mean(axis=1), "line in", blk)
        for k, s in sensors.items():
            if s.count != seen[k]:
                seen[k] = s.count
                out[k].append((s.t, s.strength, clock[0]))
    return out


def reference(x: np.ndarray, t0: float) -> dict:
    """Offline, looking ahead: 2048-sample windows every 256 samples, log flux per band, a threshold centred on
    each moment (1.5 x the median of the second around it, plus a tenth of the loud hits' flux), a peak only if it is the highest within 50 ms either side."""
    mono = x.mean(axis=1).astype(np.float64) / 32768.0
    n, hop = 2048, 256
    win = np.hanning(n)
    freqs = np.fft.rfftfreq(n, 1 / audio.RATE)
    frames = np.lib.stride_tricks.sliding_window_view(mono, n)[::hop]
    spec = np.abs(np.fft.rfft(frames * win, axis=1))
    times = t0 + (np.arange(len(frames)) * hop + n) / audio.RATE - (n / 2) / audio.RATE   # the window's middle
    out = {}
    for k, bands in BANDS.items():
        sel = np.zeros(len(freqs), bool)
        for lo, hi in bands:
            sel |= (freqs >= lo) & (freqs < hi)
        ls = np.log1p(100.0 * spec[:, sel] * (n / audio.BLOCK) ** -1)
        flux = np.r_[0, np.clip(np.diff(ls, axis=0), 0, None).mean(axis=1)]
        half = int(0.5 * audio.RATE / hop)
        pad = np.pad(flux, half, mode="edge")
        med = np.median(np.lib.stride_tricks.sliding_window_view(pad, 2 * half + 1), axis=1)[:len(flux)]
        w = int(0.05 * audio.RATE / hop)
        padm = np.pad(flux, w, mode="constant")
        local = np.lib.stride_tricks.sliding_window_view(padm, 2 * w + 1).max(axis=1)[:len(flux)]
        top = np.percentile(flux, 99) + 1e-9
        picked = (flux >= local) & (flux > 1.5 * med + 0.1 * top)
        gap = {"kick": 0.11, "snare": 0.09, "hat": 0.07, "stab": 0.12}[k]
        ts, last = [], -1.0
        for i in np.flatnonzero(picked):
            if times[i] - last > gap:
                ts.append(float(times[i]))
                last = times[i]
        out[k] = ts
    return out


def match(ref: list[float], got: list[float], tol: float) -> tuple[int, list[float]]:
    """Reference hits matched by a live hit within tol (each live hit used once), and the matched lateness."""
    got = sorted(got)
    used = np.zeros(len(got), bool)
    late = []
    for r in ref:
        i = np.searchsorted(got, r - tol)
        while i < len(got) and got[i] <= r + tol:
            if not used[i]:
                used[i] = True
                late.append(got[i] - r)
                break
            i += 1
    return len(late), late


def grid_of(song: Path):
    try:
        from tools.listening_check.analyse import Grid, find_anlz
        return Grid(find_anlz(song.name))
    except (SystemExit, Exception):
        return None


def report(song: Path, start: float, seconds: float) -> dict:
    pcm = read_wav(song)
    a = int(start * audio.RATE)
    b = len(pcm) if seconds <= 0 else min(len(pcm), a + int(seconds * audio.RATE))
    x = pcm[a:b]
    got, ref = live(x, start), reference(x, start)
    grid = grid_of(song)
    res = {"song": song.name, "from": start, "to": b / audio.RATE, "kinds": {}}
    for k in KINDS:
        g = [t for t, *_ in got[k]]
        said = [n - t for t, _, n in got[k]]   # how long after the sound the desk names it (its block's end)
        r = ref[k]
        # Matched within a frame each side (+ the block's own 21 ms, since a live block is heard when it ends).
        n, late = match(r, g, FRAME + audio.BLOCK_SECONDS)
        fp = len(g) - n
        row = {"live": len(g), "reference": len(r), "hit_rate": round(n / max(1, len(r)), 3),
               "false": fp, "false_share": round(fp / max(1, len(g)), 3),
               "late_ms_median": round(1000 * float(np.median(late)), 1) if late else None,
               "late_ms_p90": round(1000 * float(np.percentile(late, 90)), 1) if late else None,
               # Sound to light: named this long after the sound, then shown at the next light frame (<= 25 ms).
               "named_ms_median": round(1000 * float(np.median(said)), 1) if said else None,
               "named_ms_p90": round(1000 * float(np.percentile(said, 90)), 1) if said else None}
        if grid is not None and g:
            off, j = grid.nearest(np.array(g))
            sixteenth = np.round(off / (grid.period / 4))
            near = np.abs(off - sixteenth * grid.period / 4) <= FRAME
            row["on_16th_grid"] = round(float(near.mean()), 3)
            if k in ("kick", "snare"):
                on = np.abs(off) <= FRAME
                row["on_a_beat"] = round(float(on.mean()), 3)
                row["beat_places_1234"] = np.bincount(grid.place[j[on]], minlength=5)[1:].tolist()
        res["kinds"][k] = row
    # Per 8 bars (or 16 s): live counts, so sections show.
    span = 8 * 4 * (grid.period if grid is not None else 0.5)
    edges = np.arange(start, res["to"] + span, span)
    res["per_8_bars"] = [{"from": f"{int(e // 60)}:{int(e % 60):02d}",
                          **{k: sum(1 for t, *_ in got[k] if e <= t < e + span) for k in KINDS}} for e in edges[:-1]]
    res["live_hits"] = {k: [round(t, 3) for t, *_ in got[k]] for k in KINDS}
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("song")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--seconds", type=float, default=0.0)
    ap.add_argument("--json")
    a = ap.parse_args()
    res = report(Path(a.song), a.start, a.seconds)
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(res["song"], f"{res['from']:.0f}-{res['to']:.0f} s")
    for k, row in res["kinds"].items():
        print(f"  {k:5s} live {row['live']:4d} ref {row['reference']:4d} hit {row['hit_rate']:.2f} "
              f"false {row['false_share']:.2f} late {row['late_ms_median']} ms (p90 {row['late_ms_p90']}) "
              f"named {row['named_ms_median']} ms (p90 {row['named_ms_p90']})"
              + (f" on-16th {row['on_16th_grid']:.2f}" if "on_16th_grid" in row else "")
              + (f" on-beat {row['on_a_beat']:.2f} places {row['beat_places_1234']}" if "on_a_beat" in row else ""))
    for r in res["per_8_bars"]:
        print("   ", r["from"], " ".join(f"{k}={r[k]}" for k in KINDS))


if __name__ == "__main__":
    main()
