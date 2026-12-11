"""Where the director hears phrase lines, and what it hands the lead to, run offline as the Pi would hear it live.

    python tools/listening_check/phrase_lines.py "<song.wav>" [--start 144 --seconds 146] [--vibe hype]

Runs the song block by block through the real Listener, SongReader and Director, and prints each phrase line it
marks (song time, bar, 8/16/32, why) and each change of lead. If rekordbox analysed the song, its PHRASE starts are
listed next to them, with how far the nearest director line is from each (in bars). It is a check only: the desk
never reads rekordbox.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(HERE.parent.parent))
from lightdesk import audio  # noqa: E402
from lightdesk.director import Director  # noqa: E402
from lightdesk.song import SongReader  # noqa: E402
from tools.listening_check.run import read_wav  # noqa: E402

BUDGET = {"chill": 0.0, "groove": 0.6, "party": 1.0, "hype": 1.0}


def mmss(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def run(song: Path, start: float, seconds: float, vibe: str) -> tuple[Director, list]:
    pcm = read_wav(song)
    a = int(start * audio.RATE)
    b = len(pcm) if seconds <= 0 else min(len(pcm), a + int(seconds * audio.RATE))
    x = pcm[a:b]
    lst, reader, d = audio.Listener(), SongReader(), Director(seed=0)
    clock = [0.0]
    lst._audio_time = lambda: clock[0]
    leads, last = [], None
    B = audio.BLOCK
    for i in range(0, len(x) - B, B):
        blk = x[i:i + B].astype("float32") / 32768.0
        clock[0] = start + (i + B) / audio.RATE
        lst._analyse(blk.mean(axis=1), "line in", blk)
        f = lst.features
        reader.update(clock[0], f)
        d.update(clock[0], f, reader, BUDGET[vibe])
        now = (d.lead, d.support)
        if now != last:
            leads.append((clock[0], d.bar_no, d.lead, d.support, d.why))
            last = now
    return d, leads


def rekordbox(song: Path):
    try:
        from tools.listening_check.analyse import Grid, find_anlz, phrases
        rb = find_anlz(song.name)
        g = Grid(rb)
        return phrases(rb, g), 4 * g.period
    except (SystemExit, Exception):
        return [], None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("song")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--seconds", type=float, default=0.0)
    ap.add_argument("--vibe", default="hype", choices=sorted(BUDGET))
    a = ap.parse_args()
    song = Path(a.song)
    d, leads = run(song, a.start, a.seconds, a.vibe)
    print(f"Phrase lines the director marked ({len(d.lines)}):")
    for t, bar, size, why in d.lines:
        print(f"  {mmss(t):>7}  bar {bar:>4}  {size:>2}-bar line  {why}")
    print("Lead changes:")
    for t, bar, lead, sup, why in leads:
        print(f"  {mmss(t):>7}  bar {bar!s:>4}  {lead}{' + ' + sup if sup else ''}  ({why})")
    rb, bar_s = rekordbox(song)
    end = a.start + a.seconds if a.seconds > 0 else 1e9
    rb = [p for p in rb if a.start <= p["t0"] <= end]
    if not rb:
        print("rekordbox PHRASE: none for this song (check skipped)")
        return
    times = [t for t, *_ in d.lines]
    print("rekordbox PHRASE starts vs the nearest director line:")
    near = []
    for p in rb:
        if not times:
            print(f"  {mmss(p['t0']):>7}  {p['name']:<8}  no director line yet")
            continue
        gap = min(times, key=lambda t: abs(t - p["t0"])) - p["t0"]
        near.append(abs(gap))
        extra = f" (~{gap / bar_s:+.1f} bars)" if bar_s else ""
        print(f"  {mmss(p['t0']):>7}  {p['name']:<8}  nearest line {gap:+6.2f} s{extra}")
    if near:
        hit = sum(g <= 1.0 for g in near)
        print(f"  {hit}/{len(near)} rekordbox phrase starts have a director line within 1 s")


if __name__ == "__main__":
    main()
