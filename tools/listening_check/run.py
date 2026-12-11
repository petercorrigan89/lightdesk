"""Play songs through the real desk on the virtual room's fake lights, silently, and keep everything it sent.

    .venv\\Scripts\\python.exe tools/listening_check/run.py --out <dir> [--src <folder>] [--state <dir>]
        [--control '{"type": "mode_tune", ...}'] [--seconds N] song1.wav song2.mp3 ...

One song at a time, in real time (the desk runs on the wall clock, as on the Pi). For each song it writes
<out>/<song name>/events.jsonl: every message the desk sent each light (stamped with the song position it was sent
at), the probe's look into the engine every 50 ms, and the worker's position reports. Nothing plays out loud and
nothing leaves this computer (the virtual room's fake world: see docs/reference/virtual-room.md).

Songs: a WAV is read here (16/24/32-bit PCM, resampled to 48 kHz); anything else must already be in the virtual
room's song list (it was decoded by the page), matched by file name.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).absolute().parent
REPO = HERE.parent.parent
RATE = 48000
VR_CACHE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "LightDesk" / "virtual-room"


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width == 2:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
    elif width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        v = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        x = v.astype(np.float32) / (1 << 23)
    elif width == 4:
        x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / (1 << 31)
    else:
        raise ValueError(f"{path.name}: {8 * width}-bit WAV not handled")
    x = x.reshape(-1, ch)
    if ch == 1:
        x = np.repeat(x, 2, axis=1)
    x = x[:, :2]
    if rate != RATE:
        t_new = np.arange(int(len(x) * RATE / rate)) / RATE
        t_old = np.arange(len(x)) / rate
        x = np.stack([np.interp(t_new, t_old, x[:, c]) for c in range(2)], axis=1)
    return np.clip(x * 32768, -32768, 32767).astype(np.int16)


def prepare(song: Path, cache: Path) -> Path:
    """The song as the worker takes it: int16 stereo samples at 48 kHz in a .npy."""
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / (song.stem + ".npy")
    if dest.exists():
        return dest
    if song.suffix.lower() == ".wav":
        np.save(dest, read_wav(song))
        return dest
    lst = json.loads((VR_CACHE / "songs" / "list.json").read_text(encoding="utf-8"))
    for s in lst["songs"]:
        if s["name"].lower() == song.name.lower():
            return VR_CACHE / "songs" / f"{s['id']}.npy"
    raise SystemExit(f"{song.name}: not a WAV and not in the virtual room's song list; add it there first")


def play(npy: Path, out_dir: Path, src: Path, state: Path, controls: list, seconds: float | None,
         start: float = 0.0) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / "work"
    py = sys.executable
    args = [py, "-X", "utf8", str(HERE / "probe_worker.py"), "--src", str(src), "--state", str(state),
            "--work", str(work)]
    log = open(out_dir / "worker.log", "w", encoding="utf-8")
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True,
                            encoding="utf-8", bufsize=1)
    events = open(out_dir / "events.jsonl", "w", encoding="utf-8")
    ready = threading.Event()
    ended = threading.Event()
    lines = {"n": 0}

    def reader():
        for line in proc.stdout:
            events.write(line)
            lines["n"] += 1
            if '"k":"ready"' in line:
                ready.set()
            elif '"k":"ended"' in line:
                ended.set()
    th = threading.Thread(target=reader, daemon=True)
    th.start()

    def send(cmd):
        proc.stdin.write(json.dumps(cmd) + "\n")
        proc.stdin.flush()
    if not ready.wait(60):
        proc.kill()
        raise SystemExit(f"worker didn't start; see {out_dir / 'worker.log'}")
    for c in controls:
        send({"cmd": "app", "msg": c})
    time.sleep(1.0)
    send({"cmd": "song", "path": str(npy)})
    time.sleep(1.0)
    length = np.load(npy, mmap_mode="r").shape[0] / RATE
    dur = min(length - start, seconds) if seconds else length - start
    t0 = time.monotonic()
    send({"cmd": "play", "pos": float(start)})
    while time.monotonic() - t0 < dur + 1.0 and not ended.is_set():
        time.sleep(0.5)
    time.sleep(1.0)
    send({"cmd": "quit"})
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()
    th.join(2)
    events.close()
    return {"lines": lines["n"], "seconds": dur, "wall": time.monotonic() - t0}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("songs", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--src", default=str(REPO))
    ap.add_argument("--state", default=str(VR_CACHE / "state"))
    ap.add_argument("--control", action="append", default=[], help="an app message (JSON), sent before the song")
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--start", type=float, default=0.0, help="song position to start from (s), as a Demo reel's 'from'")
    a = ap.parse_args(argv)
    out = Path(a.out)
    controls = [json.loads(c) for c in a.control]
    for s in a.songs:
        song = Path(s)
        npy = prepare(song, out / "_songs")
        name = song.stem[:60].strip()
        print(f"{name}: playing ({npy.name})", flush=True)
        r = play(npy, out / name, Path(a.src), Path(a.state), controls, a.seconds, a.start)
        (out / name / "run.json").write_text(json.dumps({"song": str(song), "npy": str(npy), "src": a.src,
                                                         "controls": controls, "start": a.start, **r}, indent=1), encoding="utf-8")
        print(f"{name}: done, {r['lines']} messages", flush=True)


if __name__ == "__main__":
    main()
