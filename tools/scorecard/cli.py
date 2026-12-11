"""The scorecard, from the command line (python -m tools.scorecard ...). Silent: songs are decoded to memory and fed
to the desk on a virtual clock (tools/reel_render.py); nothing is played and no window opens.

  run [songs...] [--list FILE] [--src here|git:REF|path:DIR] [--hour 21] [--out scores.json] [--force]
        every song (default: the scorecard set, SONG_LIST) rendered by that desk and scored; a short report per
        song, a total, and the scores saved as json
  compare A.json B.json
        two runs side by side, song by song
  replay LOGS_FOLDER [--src ...] [--hour 23] [--stamps] [--around N]
        a night recorded with "record tonight" (lightdesk/recording.py), pulled from the Pi: the line input cut
        into pieces at its gaps, each piece played through the desk here and scored. The "that bit was bad"
        stamps are listed first; --stamps only lists them, --around N scores just the bit around stamp N
        (BEFORE s before it to AFTER s after)

Songs are read where they are (mp3, flac, wav, ...); a decoded copy goes in the render cache, never the repo.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from pathlib import Path

import numpy as np

from tools.scorecard import grid as grid_mod
from tools.scorecard import score as score_mod

RATE = grid_mod.RATE
SONG_LIST = Path(os.environ.get("SCORECARD_SONGS", Path(__file__).with_name("songs.txt")))  # the test songs, read in place (this computer's own: gitignored; songs.example.txt shows the form)
PARALLEL = 3                  # renders at once
GAP = 10.0                    # a gap this long (s) in a recorded night starts a new piece
PIECE = 600.0                 # pieces at most this long (s)
BEFORE, AFTER = 45.0, 15.0    # around a stamp: mostly before it (it's pressed once the bad bit has happened)
CHECKS = ("on the line", "dark & still", "drop punch", "variety", "fighting", "flash guard", "peak flashes")


# --- songs -----------------------------------------------------------------------------------------------------

def read_list(path: Path) -> list[Path]:
    if not Path(path).is_file():
        raise SystemExit(f"No song list at {path}. Copy {Path(__file__).with_name('songs.example.txt')} to "
                         f"{Path(__file__).with_name('songs.txt')} and put your own songs in it (one path per line), "
                         "or give --list or SCORECARD_SONGS.")
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    return [Path(s.strip().strip('"')) for s in lines if s.strip() and not s.strip().startswith("#")]


def to_pcm(x: np.ndarray, rate: int) -> np.ndarray:
    """float samples [n, ch] at rate -> int16 stereo at the desk's rate."""
    x = np.asarray(x, np.float32)
    if x.ndim == 1:
        x = x[:, None]
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    x = x[:, :2]
    if rate != RATE and len(x):
        t_new = np.arange(int(len(x) * RATE / rate)) / RATE
        t_old = np.arange(len(x)) / rate
        x = np.stack([np.interp(t_new, t_old, x[:, c]) for c in range(2)], axis=1)
    return np.clip(x * 32768, -32768, 32767).astype(np.int16)


def read_song(path: Path) -> np.ndarray:
    """Any song file as the desk hears it: int16 stereo, 48 kHz."""
    path = Path(path)
    if path.suffix.lower() == ".npy":
        return np.load(path)
    if path.suffix.lower() == ".wav":
        from tools.listening_check.run import read_wav
        try:
            return read_wav(path)
        except Exception:  # noqa: BLE001 — a WAV Python's wave can't read (float, extensible): Windows can
            pass
    from tools.listening_check.decode import decode
    return to_pcm(*decode(path))


def cached_song(path: Path, cache: Path) -> Path:
    """The song decoded once into the cache (keyed by its path, size and date), as the .npy the renderer reads."""
    st = Path(path).stat()
    key = hashlib.sha256(f"{Path(path).absolute()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]
    npy = cache / f"{key}.npy"
    if not npy.exists():
        cache.mkdir(parents=True, exist_ok=True)
        tmp = npy.with_suffix(".part.npy")
        np.save(tmp, read_song(path))
        tmp.replace(npy)
    return npy


# --- rendering -------------------------------------------------------------------------------------------------

# Music with colours, as the demo reels play it (tools/virtual_room/demo.json). The scorecard's state is a copy of
# the Pi's, whose Music palette may be one of the whites; Music over a white is Living's look moved by the music
# (engine._over_look), so the director's level plan (build, drop lift, breath) would never be judged.
MUSIC_TUNE = {"type": "mode_tune", "mode": "music", "vibe": "hype", "palette": "mine-deep-favez"}


def job_for(npy: Path, seconds: float, hour: float) -> dict:
    return {"folder": str(npy.parent), "song": npy.name, "from": 0.0, "to": round(seconds, 2), "run_in": 0.0,
            "hour": hour, "count_guards": True,
            "setup": [{"type": "mode_set", "mode": "music"}, dict(MUSIC_TUNE)]}     # the scorecard marks the director


def render_all(jobs: list[tuple[str, dict]], spec: str, state: Path | None, force: bool, say=print) -> dict:
    """{name: frames} for each (name, job), rendered by the desk at spec, PARALLEL at a time, cached."""
    from tools import reel_render as rr
    src, label = rr.resolve(spec)
    state = Path(state) if state else rr.cache_root() / "state"
    renders = rr.cache_root() / "scorecard" / "renders"
    work = rr.cache_root() / "scorecard" / "jobs"
    renders.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    say(f"Desk: {label}")
    todo, paths = [], {}
    for name, job in jobs:
        key = rr.render_key(src, job, state)
        path = renders / f"{key}.jsonl.gz"
        paths[name] = path
        if force or not path.exists():
            jf = work / f"{key}.json"
            jf.write_text(json.dumps(job), encoding="utf-8")
            todo.append((name, jf, path))
    running: list = []
    while todo or running:
        while todo and len(running) < PARALLEL:
            name, jf, path = todo.pop(0)
            tmp = path.with_suffix(".part")
            say(f"  rendering {name} ({jobs_seconds(jobs, name):.0f} s of song)...")
            running.append((name, rr.run_child(src, label, None, state, tmp, job=jf), tmp, path, time.time()))
        name, p, tmp, path, t0 = running.pop(0)
        try:
            rr.wait(p, name)
        except BaseException:          # one render failed or got stuck: the ones beside it stop too
            for _, other, *_ in running:
                rr.stop(other)
            raise
        tmp.replace(path)
        say(f"  rendered {name} in {time.time() - t0:.0f} s")
    return {name: rr.load(path) for name, path in paths.items()}


def jobs_seconds(jobs, name) -> float:
    return next(j["to"] for n, j in jobs if n == name)


# --- reports ---------------------------------------------------------------------------------------------------

def mark(v) -> str:
    return "n/a" if v is None else ("pass" if v else "FAIL")


def numbers(s: dict) -> dict:
    """The one number behind each check."""
    line, dark, pu, va, gu, fi, fl = (s.get(k) or {} for k in ("line", "dark", "punch", "variety", "guard",
                                                              "fighting", "flashes"))
    return {"on the line": line.get("on_bar"), "dark & still": dark.get("longest_bars", dark.get("longest_s")),
            "drop punch": pu.get("punch"), "variety": va.get("repeat"), "fighting": fi.get("per_min"),
            "flash guard": gu.get("per_min") if gu else None, "peak flashes": fl.get("peak_per_s")}


UNITS = {"on the line": "of changes on a bar line", "dark & still": "bars longest dark-and-still",
         "drop punch": "x a typical bar change, weakest drop", "variety": "of bars repeat the one 8 back",
         "fighting": "beats a minute that go and come straight back", "flash guard": "flash-guard holds a minute",
         "peak flashes": "most flashes in a second, any LED"}


def song_report(name: str, s: dict) -> str:
    g = s.get("grid")
    head = f"{name}  ({s['seconds'] / 60:.1f} min, " + (f"{g['bpm']:.0f} bpm from the {g['source']}, "
                                                        f"{len(g['drops'])} drop(s))" if g else "no steady beat)")
    nums = numbers(s)
    rows = [f"    {mark(s['pass'].get(c)):4}  {c:13} {'-' if nums[c] is None else nums[c]}  {UNITS[c]}" for c in CHECKS]
    return "\n".join([head] + rows)


def total(scores: dict) -> dict:
    """Per check: songs passed / marked, and the median number."""
    out = {}
    for c in CHECKS:
        marks = [s["pass"].get(c) for s in scores.values() if s["pass"].get(c) is not None]
        nums = [numbers(s)[c] for s in scores.values() if numbers(s)[c] is not None]
        out[c] = {"passed": sum(marks), "marked": len(marks),
                  "median": round(statistics.median(nums), 2) if nums else None}
    return out


def total_report(t: dict) -> str:
    rows = [f"    {c:13} {v['passed']}/{v['marked']} pass   median {'-' if v['median'] is None else v['median']}"
            for c, v in t.items()]
    return "\n".join(["Total"] + rows)


def compare_report(a: dict, b: dict) -> str:
    sa, sb = a["songs"], b["songs"]
    out = [f"A: {a.get('desk', '?')}", f"B: {b.get('desk', '?')}"]
    for name in [n for n in sa if n in sb]:
        na, nb = numbers(sa[name]), numbers(sb[name])
        out.append(name)
        for c in CHECKS:
            out.append(f"    {c:13} {mark(sa[name]['pass'].get(c)):4} -> {mark(sb[name]['pass'].get(c)):4}   "
                       f"{'-' if na[c] is None else na[c]} -> {'-' if nb[c] is None else nb[c]}")
    ta, tb = total(sa), total(sb)
    out.append("Total (passes)")
    out += [f"    {c:13} {ta[c]['passed']}/{ta[c]['marked']} -> {tb[c]['passed']}/{tb[c]['marked']}" for c in CHECKS]
    only = sorted(set(sa) ^ set(sb))
    if only:
        out.append("In one run only: " + ", ".join(only))
    return "\n".join(out)


# --- a recorded night ------------------------------------------------------------------------------------------

def pieces(blocks, gap: float = GAP, longest: float = PIECE):
    """The recorded line input (read_line's (time, samples) blocks) cut at gaps, where the clock goes backwards (the
    Pi restarted: its monotonic clock starts again) and at `longest` seconds. Yields (start time, int16 stereo samples)."""
    cur, start, last, n = [], None, None, 0
    for t, x in blocks:
        if cur and (t - last > gap or t < last - 1.0 or n / RATE >= longest):
            yield start, np.concatenate(cur)
            cur, n = [], 0
        if not cur:
            start = t
        cur.append(np.asarray(x))
        n += len(x)
        last = t + len(x) / RATE
    if cur:
        yield start, np.concatenate(cur)


def night_pieces(folder: Path):
    """The recorded night's pieces, one at a time (a whole night is ~2 GB): (start on the desk's clock, samples)."""
    from lightdesk.recording import LINE_OUT, read_line
    line = Path(folder) / LINE_OUT.name
    if not line.exists():
        raise SystemExit(f"No recorded line input in {folder} (looked for {LINE_OUT.name})")
    yield from pieces(read_line(line))


def span(start: float, pcm: np.ndarray) -> tuple[float, float]:
    return start, start + len(pcm) / RATE


def saved(pcm: np.ndarray, cache: Path) -> Path:
    cache.mkdir(parents=True, exist_ok=True)
    npy = cache / f"piece-{hashlib.sha256(pcm.tobytes()).hexdigest()[:16]}.npy"   # named by its sound: renders are
    if not npy.exists():                                                        # cached by file name
        np.save(npy, pcm)
    return npy


def night_songs(folder: Path, cache: Path) -> tuple[list[tuple[str, Path, Path]], list[tuple[float, float]]]:
    """(name, piece .npy, piece .npy) for each piece of a recorded night of at least a minute, saved as it's read;
    and every piece's span on the desk's clock (for placing stamps)."""
    out, spans = [], []
    for k, (start, pcm) in enumerate(night_pieces(folder)):
        spans.append(span(start, pcm))
        if len(pcm) < 60 * RATE:
            continue
        npy = saved(pcm, cache)
        out.append((f"piece {k + 1} (clock {start:.0f} s, {len(pcm) / RATE / 60:.1f} min)", npy, npy))
    return out, spans


def read_stamps(folder: Path) -> list[dict]:
    """The night's "that bit was bad" stamps (lightdesk/recording.py stamp()), oldest first."""
    from lightdesk.recording import STAMP_OUT
    path = Path(folder) / STAMP_OUT.name
    out = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
                out.append({"t": float(e["t"]), "wall": float(e.get("wall", 0.0)), "from": str(e.get("from", ""))})
            except (ValueError, KeyError, TypeError):
                continue                                    # a half-written last line (power cut)
    return out


def stamp_places(stamps: list[dict], spans: list[tuple[float, float]]) -> list[list[tuple[int, float]]]:
    """For each stamp, the pieces it falls in: (piece index, seconds into it). The desk's clock starts again when
    the Pi restarts, so after a restart one stamp can fit more than one piece; then every fit is given."""
    return [[(k, st["t"] - a) for k, (a, b) in enumerate(spans) if a <= st["t"] <= b + 1.0] for st in stamps]


def mmss(s: float) -> str:
    return f"{int(s // 60)}:{int(s % 60):02d}"


def stamps_report(stamps: list[dict], places: list[list[tuple[int, float]]]) -> str:
    if not stamps:
        return 'No "that bit was bad" stamps in this recording.'
    out = [f'{len(stamps)} "that bit was bad" stamp{"s" if len(stamps) != 1 else ""}:']
    for n, (st, where) in enumerate(zip(stamps, places), 1):
        when = time.strftime("%a %H:%M:%S", time.localtime(st["wall"])) if st["wall"] else "?"
        src = f" from the {st['from']}" if st["from"] else ""
        if not where:
            at = "outside the recorded sound (record tonight was off, or the line was quiet)"
        else:
            at = " or ".join(f"piece {k + 1}, {mmss(s)} in" for k, s in where)
            if len(where) > 1:
                at += " (the Pi restarted in between: the clock alone can't tell which; --around takes the last)"
        out.append(f"  {n}. {when}{src}: {at}")
    return "\n".join(out)


def around(folder: Path, where: list[tuple[int, float]]) -> tuple[int, float, np.ndarray]:
    """The bit around a stamp: BEFORE s before it to AFTER s after, inside its piece (the last fit if several).
    Reads the night up to that piece only."""
    k, s = where[-1]
    pcm = next(x for i, (_, x) in enumerate(night_pieces(folder)) if i == k)
    a = max(0, int((s - BEFORE) * RATE))
    b = min(len(pcm), int((s + AFTER) * RATE))
    return k, a / RATE, np.ascontiguousarray(pcm[a:b])


# --- the commands ----------------------------------------------------------------------------------------------

def score_songs(songs: list[tuple[str, Path, Path]], a, say=print) -> dict:
    """songs: (name, original file for the grid, .npy for the desk). Renders, scores and reports them."""
    from tools import reel_render as rr
    pcm = {name: np.load(npy, mmap_mode="r") for name, _, npy in songs}
    jobs = [(name, job_for(npy, len(pcm[name]) / RATE, a.hour)) for name, _, npy in songs]
    frames = render_all(jobs, a.src, a.state, a.force, say)
    scores = {}
    for name, original, _ in songs:
        g = grid_mod.for_song(original, np.asarray(pcm[name]))
        scores[name] = score_mod.score(frames[name], g, len(pcm[name]) / RATE)
        say(song_report(name, scores[name]))
    t = total(scores)
    say(total_report(t))
    result = {"desk": rr.resolve(a.src)[1], "hour": a.hour, "pass_marks": score_mod.PASS, "songs": scores, "total": t}
    if a.out:
        Path(a.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
        say(f"Saved {a.out}")
    return result


def cmd_run(a, say=print) -> dict:
    from tools import reel_render as rr
    paths = [Path(p) for p in a.songs] or read_list(Path(a.list))
    missing = [p for p in paths if not p.exists()]
    for p in missing:
        say(f"Missing, skipped: {p}")
    cache = rr.cache_root() / "scorecard" / "songs"
    songs = []
    for p in paths:
        if p.exists():
            say(f"Reading {p.name}...")
            songs.append((p.stem, p, cached_song(p, cache)))
    if not songs:
        raise SystemExit("No songs to score")
    return score_songs(songs, a, say)


def cmd_replay(a, say=print) -> dict:
    from tools import reel_render as rr
    folder = Path(a.folder)
    cache = rr.cache_root() / "scorecard" / "night"
    stamps = read_stamps(folder)
    if a.stamps or a.around is not None:
        places = stamp_places(stamps, [span(t0, x) for t0, x in night_pieces(folder)])   # one piece at a time
        say(stamps_report(stamps, places))
        if a.stamps:
            return {"stamps": stamps, "places": places}
        if a.around is not None:
            n = a.around
            if not 1 <= n <= len(stamps):
                raise SystemExit(f"No stamp {n}: this recording has {len(stamps)}")
            if not places[n - 1]:
                raise SystemExit(f"Stamp {n} is outside the recorded sound: nothing to score around it")
            k, start, pcm = around(folder, places[n - 1])
            if len(pcm) < 10 * RATE:
                raise SystemExit(f"Only {len(pcm) / RATE:.0f} s of sound around stamp {n}: too little to score")
            name = f"stamp {n} (piece {k + 1}, from {mmss(start)}, {len(pcm) / RATE:.0f} s)"
            npy = saved(pcm, cache)
            return score_songs([(name, npy, npy)], a, say)
    songs, spans = night_songs(folder, cache)
    if stamps:
        say(stamps_report(stamps, stamp_places(stamps, spans)))
    if not songs:
        raise SystemExit("The recording has no piece a minute or longer")
    return score_songs(songs, a, say)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m tools.scorecard", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "replay"):
        p = sub.add_parser(name)
        if name == "run":
            p.add_argument("songs", nargs="*")
            p.add_argument("--list", default=str(SONG_LIST), help="a text file of song paths, one per line")
        else:
            p.add_argument("folder", help="the logs folder pulled from the Pi")
            p.add_argument("--stamps", action="store_true", help='only list the "that bit was bad" stamps')
            p.add_argument("--around", type=int, default=None, metavar="N",
                           help=f"score only the bit around stamp N ({BEFORE:.0f} s before to {AFTER:.0f} s after)")
        p.add_argument("--src", default="here")
        p.add_argument("--state", default=None)
        p.add_argument("--hour", type=float, default=21.0 if name == "run" else 23.0)
        p.add_argument("--out", default=None)
        p.add_argument("--force", action="store_true")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)        # each line shows as it's said, in a log file too
    if a.cmd == "compare":
        load = [json.loads(Path(x).read_text(encoding="utf-8")) for x in (a.a, a.b)]
        print(compare_report(*load))
    elif a.cmd == "run":
        cmd_run(a)
    else:
        cmd_replay(a)
    sys.stdout.flush()
