"""Render a demo reel ahead of time, the same every run.

    python tools/reel_render.py --reel director-rotten-bones [--src here|git:<ref>|path:<folder>] [--pane A|B] [--check] [--force]

--pane says which of the page's two desks the render stands in for: a reel's setup message with "to": "B" (say, the
look calls on trial) reaches only pane B's render, as it reaches only desk B on the page.

A reel (tools/virtual_room/demo.json) played live in the virtual room differs a little on every run: the song reaches
the desk on a real-time thread, the desk's clocks are the wall clock, and some of its random picks are unseeded. Here
the real desk code runs instead on a virtual clock, one process, no threads: each block of the song is handed to the
listener exactly when it would have finished arriving, the event loop jumps straight to the next thing due, every
random source starts from a fixed seed, and the time of day is pinned to the reel's "hour" (23:00 when it has none).
The desk starts 90 s before the reel (its run-in: the listener and the director find the beat and the phrases), and
only what the lights were told from the reel's start to its end is kept.

The result is kept in the virtual room's cache (renders/), keyed by the desk's code, the reel and the saved settings,
so the page's Demo plays it back without rendering again. --check renders twice, in separate processes, and compares
every message frame by frame: "renders 1 and 2: N/N frames identical".

The scorecard (tools/scorecard) renders whole songs the same way: a "job" is a reel of its own (folder, song, from, to,
run_in, hour), given as a JSON file with --job instead of a reel id. A song may be a WAV or the virtual room's .npy.
"""
from __future__ import annotations

import argparse
import asyncio
import faulthandler
import gzip
import hashlib
import json
import os
import random
import selectors
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).absolute().parent
REPO = HERE.parent
DEMO = HERE / "virtual_room" / "demo.json"
RUN_IN = 90.0                  # seconds the desk hears before the reel starts (frames discarded)
DEFAULT_HOUR = 23
CLOCK_BASE = 10000.0           # the monotonic clock at the start of a render
EPOCH = 1_795_000_000.0        # the wall clock at the start of a render (a fixed November 2026 night)
FRAME_KINDS = ("b", "s", "l")  # what a light was told: bulb, strip, lamps
# A render that stops moving fails fast and says where, instead of sitting there: STALL real seconds with the song not
# moving on (a render hands the desk a block every few milliseconds of real time), and the render prints every thread's
# stack and exits STUCK. The parent's backstop, for a render too stuck even for that: SLOWEST x the song's length plus
# STALL, then it's stopped. (A 4.7 min song renders in about 4 min on the laptop with two others alongside, 1 Dec 2026.)
STALL = 300.0
STUCK = 3
SLOWEST = 4.0
if str(REPO) not in sys.path:
    sys.path.insert(1, str(REPO))


def reels() -> list:
    return json.loads(DEMO.read_text(encoding="utf-8"))["reels"]


def find_reel(rid: str, window: str | None = None) -> dict:
    """The reel; window "from,to,run_in" (seconds) renders a shorter stretch of it instead (the quick check)."""
    for r in reels():
        if r["id"] == rid:
            if window:
                a, b, c = (float(x) for x in window.split(","))
                r = {**r, "from": a, "to": b, "run_in": c}
            return r
    raise SystemExit(f"No reel {rid!r} in {DEMO}. Reels: {', '.join(r['id'] for r in reels())}")


def song_path(reel: dict) -> Path:
    return Path(os.path.expanduser(reel["folder"])) / reel["song"]


# ---------------------------------------------------------------------------------------------------------------
# The child: one render, on a virtual clock
# ---------------------------------------------------------------------------------------------------------------

class Clock:
    """Virtual seconds since the render started. Only the event loop moves it, and only when nothing is ready."""

    def __init__(self):
        self.v = 0.0

    def monotonic(self) -> float:
        return CLOCK_BASE + self.v

    def wall(self) -> float:
        return EPOCH + self.v


class VirtualSelector(selectors.BaseSelector):
    """The event loop's selector: it looks once without waiting, and if nothing is ready, the clock jumps by the time
    the loop would have slept, straight to the next thing due."""

    def __init__(self, clock: Clock):
        self.real = selectors.DefaultSelector()
        self.clock = clock

    def register(self, fileobj, events, data=None):
        return self.real.register(fileobj, events, data)

    def unregister(self, fileobj):
        return self.real.unregister(fileobj)

    def modify(self, fileobj, events, data=None):
        return self.real.modify(fileobj, events, data)

    def get_map(self):
        return self.real.get_map()

    def close(self):
        self.real.close()

    def select(self, timeout=None):
        ready = self.real.select(0)
        if ready or timeout is None or timeout <= 0:
            if not ready and timeout is None:
                raise RuntimeError("the render has nothing left to wait for")
            return ready
        self.clock.v += timeout
        return []


def install_clock(clock: Clock) -> None:
    import time
    time.monotonic = clock.monotonic          # asyncio's loop.time() reads this too
    time.time = clock.wall


def install_seeds() -> None:
    """Every random source starts from a fixed seed: the module's own picks, and each generator made without a seed
    gets the next of a numbered series (the same series every run, as the desk builds them in the same order)."""
    import numpy as np
    count = [1000]

    def next_seed() -> int:
        count[0] += 1
        return count[0]

    random.seed(1)
    np.random.seed(1)

    class SeededRandom(random.Random):
        def __init__(self, x=None):
            super().__init__(next_seed() if x is None else x)

        def seed(self, a=None, version=2):
            super().seed(next_seed() if a is None else a, version)

    random.Random = SeededRandom
    real_rng = np.random.default_rng

    def default_rng(seed=None):
        return real_rng(next_seed() if seed is None else seed)
    np.random.default_rng = default_rng


def pin_dates(hour: float, clock: Clock) -> None:
    """Every lightdesk module's datetime and date read the reel's hour on a fixed day (plus the virtual seconds)."""
    from datetime import date, datetime, timedelta
    start = datetime(2026, 11, 18, int(hour) % 24, int(round((hour % 1) * 60)))

    class Pinned(datetime):
        @classmethod
        def now(cls, tz=None):
            t = start + timedelta(seconds=clock.v)
            t = cls(t.year, t.month, t.day, t.hour, t.minute, t.second, t.microsecond)
            return t if tz is None else t.astimezone(tz)

        @classmethod
        def today(cls):
            return cls.now()

    class PinnedDate(date):
        @classmethod
        def today(cls):
            t = start + timedelta(seconds=clock.v)
            return cls(t.year, t.month, t.day)

    for name, mod in list(sys.modules.items()):
        if not (name == "lightdesk" or name.startswith("lightdesk.")) or mod is None:
            continue
        for attr, val in list(vars(mod).items()):
            if val is datetime:
                setattr(mod, attr, Pinned)
            elif val is date:
                setattr(mod, attr, PinnedDate)


class Watchdog:
    """Watches a render from a thread of its own, on real time (the render's clock is virtual): beat() each time the
    song moves on; STALL seconds without a beat and every thread's stack goes to stderr and the process exits STUCK."""

    def __init__(self, where, stall: float = STALL, exit=os._exit, out=None):
        self.where, self.stall, self.exit, self.out = where, stall, exit, out
        self.last = time.perf_counter()
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._watch, name="render watchdog", daemon=True)
        self.thread.start()

    def beat(self) -> None:
        self.last = time.perf_counter()

    def stop(self) -> None:
        self.done.set()

    def _watch(self) -> None:
        while not self.done.wait(min(10.0, self.stall / 4)):
            if time.perf_counter() - self.last > self.stall:
                out = self.out or sys.stderr
                out.write(f"Render stuck: the song hasn't moved on for {self.stall:.0f} s (real time), at "
                          f"{self.where()}. Every thread's stack, most recent call first:\n")
                out.flush()
                faulthandler.dump_traceback(file=out, all_threads=True)
                out.flush()
                self.exit(STUCK)
                return


def child(a) -> None:
    os.environ["LIGHTDESK_LISTENER"] = "thread"
    reel = json.loads(Path(a.job).read_text(encoding="utf-8")) if a.job else find_reel(a.reel, a.window)
    clock = Clock()
    song_at = [0.0]
    dog = Watchdog(lambda: f"{song_at[0]:.1f} s of the song (desk clock {clock.v:.1f} s)")
    install_clock(clock)
    install_seeds()
    src = Path(a.src).absolute()
    sys.path[:0] = [str(src), str(REPO)]
    import importlib
    for py in sorted((src / "lightdesk").glob("*.py")):
        try:
            importlib.import_module(f"lightdesk.{py.stem}")
        except Exception:  # noqa: BLE001 — a module this computer can't load (a Pi-only one) isn't the desk's
            pass
    pin_dates(float(reel.get("hour", DEFAULT_HOUR)), clock)

    from tools.listening_check.run import read_wav
    from tools.virtual_room import worker

    kept: list = []
    window = {"open": False}
    last_snap: list = []
    w_ref: list = []

    def out(msg: dict) -> None:
        k = msg.get("k")
        if k in ("ready", "log", "ended"):
            if k == "ready":
                kept.append(msg)
            return
        t = msg.get("t")
        if t is None:                          # a snapshot: stamped with where the song is
            if not w_ref:
                return
            msg = {**msg, "t": round(w_ref[0].feeder.stamp(), 4)}
            t = msg["t"]
        if t < reel["from"]:
            if k == "snap":
                last_snap[:] = [msg]
            return
        if t > reel["to"]:
            return
        if not window["open"]:
            window["open"] = True
            kept.extend(last_snap)
        kept.append(msg)

    work = Path(tempfile.mkdtemp(prefix="reel-", dir=a.workroot))
    args = argparse.Namespace(src=str(src), state=a.state, work=str(work), house=False)
    w = worker.Worker(args, out)
    w.hour = float(reel.get("hour", DEFAULT_HOUR))
    w.boot()
    w_ref.append(w)

    from lightdesk import audio, drivers
    lst = audio.listener

    def listen() -> None:                       # the listener hears what the render hands it (no capture thread)
        lst._stop.clear()
        lst._reset()
    lst.start = listen

    wisp = getattr(drivers, "WispDriver", None)
    if wisp is not None and hasattr(wisp, "_take_pending"):
        async def wisp_start(self) -> None:      # no writer thread: each palette goes to the port as it's handed over
            self._task = asyncio.create_task(self._keep_connected())
        real_write = wisp._write

        def wisp_write(self, palette) -> None:
            real_write(self, palette)
            frame = self._take_pending()
            if frame is not None and self.ser is not None:
                self.ser.write(frame)
        wisp.start, wisp._write = wisp_start, wisp_write

    if reel.get("count_guards"):              # the scorecard: how often the flash guards held something back
        from tools.scorecard.guards import count_guards
        guards = count_guards(lambda: w.feeder.stamp())
        from lightdesk import engine as desk_engine
        if hasattr(desk_engine, "ROOM_LOG"):  # the room pattern's turns, so the fighting score skips them (older desks: none)
            desk_engine.ROOM_LOG.append(lambda pattern, ids: kept.append(
                {"k": "room", "t": round(w.feeder.stamp(), 4), "pattern": pattern, "ids": ids}))
    path = song_path(reel)
    if path.suffix.lower() == ".npy":
        import numpy as np
        pcm = np.load(path)
    else:
        pcm = read_wav(path)
    start = max(0.0, float(reel["from"]) - float(reel.get("run_in", RUN_IN)))
    end = float(reel["to"])
    bar = 4 * 60.0 / float(reel.get("bpm") or 120)

    loop = asyncio.SelectorEventLoop(VirtualSelector(clock))

    def run_in_executor(executor, func, *args):
        fut = loop.create_future()
        if getattr(func, "__name__", "") == "_read_log":      # the wisp's log reader runs forever: never started
            return fut
        try:
            fut.set_result(func(*args))
        except BaseException as e:  # noqa: BLE001
            fut.set_exception(e)
        return fut
    loop.run_in_executor = run_in_executor
    asyncio.set_event_loop(loop)

    async def main() -> None:
        w.loop = loop
        await w.desk.start()
        w.desk.listeners.append(w._snap_soon)
        w.desk.all_on()
        names = {li.id: li.name for li in w.desk.lights.values()}
        out({"k": "ready", "lights": {lid: {"kind": k, "pixels": px, "name": names.get(lid, lid),
                                            "room": w.desk.lights[lid].room}
                                      for lid, (k, _, px) in w.lights.items()}, "src": a.label})
        loop.create_task(w._status())
        for m in setup_for(reel, a.pane):
            w._app(m)
        w.feeder.song = pcm
        w.feeder.play(start)
        t0 = loop.time()
        for s in reel.get("scenes") or []:
            if s.get("cue") and s["at"] - 0.5 * bar >= start:
                loop.call_at(t0 + s["at"] - 0.5 * bar - start, w._app, {"type": "demo_cue", **s["cue"]})
        rate, block = audio.RATE, audio.BLOCK
        dt = block / rate
        first = int(round(start * rate))
        k = 0
        while start + (k + 1) * dt <= end:
            due = t0 + (k + 1) * dt
            if due > loop.time():
                fut = loop.create_future()
                loop.call_at(due, fut.set_result, None)
                await fut
            chunk = pcm[first + k * block:first + (k + 1) * block]
            if len(chunk) < block:
                break
            if not lst._stop.is_set():
                x = chunk.astype("float32") / 32768.0
                lst._analyse(x.mean(axis=1), "line in", x)
            k += 1
            song_at[0] = start + k * dt
            dog.beat()

    try:
        loop.run_until_complete(main())
    finally:
        dog.stop()
        os.chdir(REPO)
        shutil.rmtree(work, ignore_errors=True)
    if reel.get("count_guards"):
        kept.append(guards.summary())
    with gzip.GzipFile(a.out, "wb", mtime=0) as f:
        for m in kept:
            f.write((json.dumps(m, sort_keys=True, separators=(",", ":")) + "\n").encode())


# ---------------------------------------------------------------------------------------------------------------
# The parent: which desk, which settings, cached renders, and the check
# ---------------------------------------------------------------------------------------------------------------

def cache_root() -> Path:
    from tools.virtual_room.server import cache_root as root
    return root()


def resolve(spec: str) -> tuple[Path, str]:
    from tools.virtual_room.server import resolve_version
    return resolve_version(spec, cache_root())


def tree_hash(paths) -> str:
    h = hashlib.sha256()
    for p in paths:
        p = Path(p)
        files = sorted(p.rglob("*")) if p.is_dir() else [p]
        for f in files:
            if f.is_file() and "__pycache__" not in f.parts:
                h.update(f.name.encode())
                h.update(f.read_bytes())
    return h.hexdigest()


def setup_for(reel: dict, pane: str) -> list[dict]:
    """The reel's setup messages for one pane: those without a "to", and those sent "to" this pane (or "both")."""
    return [{k: v for k, v in m.items() if k != "to"} for m in reel.get("setup") or []
            if m.get("to") in (None, "both", pane)]


def render_key(src: Path, reel: dict, state: Path, pane: str = "A") -> str:
    vr = REPO / "tools" / "virtual_room"
    code = tree_hash([src / "lightdesk", vr / "worker.py", vr / "capture.py", Path(__file__),
                      REPO / "tools" / "scorecard" / "guards.py"])
    st = tree_hash([state])
    return hashlib.sha256((code + st + json.dumps(reel, sort_keys=True) + pane).encode()).hexdigest()[:16]


def run_child(src: Path, label: str, reel_id: str | None, state: Path, out: Path,
              window: str | None = None, job: Path | None = None, pane: str = "A") -> subprocess.Popen:
    """One render in its own process: the reel reel_id, or the job file (a reel of its own) when given. Its stderr
    goes to a file beside out, never a pipe: renders run side by side and are waited for in turn, and a pipe nobody is
    reading yet fills and stops the render mid-write. wait() reads it, and holds the render to limit_for its reel."""
    env = {**os.environ, "PYTHONHASHSEED": "0", "LIGHTDESK_LISTENER": "thread"}
    workroot = cache_root() / "work"
    workroot.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(Path(__file__)), "--one", "--src", str(src), "--label", label, "--state", str(state),
           "--out", str(out), "--workroot", str(workroot), "--pane", pane] + (["--job", str(job)] if job else ["--reel", reel_id])         + (["--window", window] if window else [])
    reel = json.loads(Path(job).read_text(encoding="utf-8")) if job else find_reel(reel_id, window)
    errlog = open(out.with_name(out.name + ".err"), "w+b")
    p = subprocess.Popen(cmd, env=env, cwd=str(REPO), stdout=subprocess.DEVNULL, stderr=errlog)
    p.errlog, p.limit, p.started = errlog, limit_for(reel), time.perf_counter()   # real time: a render's clock is virtual
    return p


def stop(p: subprocess.Popen) -> None:
    """A render no longer wanted (another one failed): stopped, and its stderr file cleared, so nothing runs on alone."""
    if p.poll() is None:
        p.kill()
    p.wait()
    _clear(p)


def _clear(p: subprocess.Popen) -> None:
    p.errlog.close()
    try:
        Path(p.errlog.name).unlink(missing_ok=True)
    except OSError:      # still held open (Windows): left behind rather than hiding why the render failed
        pass


def limit_for(reel: dict) -> float:
    """The parent's backstop for one render (real seconds): SLOWEST x the stretch of song it hears, plus STALL."""
    heard = float(reel["to"]) - max(0.0, float(reel["from"]) - float(reel.get("run_in", RUN_IN)))
    return SLOWEST * heard + STALL


def wait(p: subprocess.Popen, what: str) -> None:
    """The render's end. A render stuck (its own watchdog fired) fails with its whole report: where it was, and every
    thread's stack. One still going past its limit is stopped and fails too."""
    try:
        try:
            p.wait(timeout=max(1.0, p.limit - (time.perf_counter() - p.started)))
            late = False
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            late = True
        p.errlog.seek(0)
        text = p.errlog.read().decode(errors="replace").strip()
    finally:
        _clear(p)
    tail = "\n  ".join(text.splitlines()[-15:])
    if late:
        raise SystemExit(f"Render of {what} stopped: still going after {p.limit:.0f} s, and its own watchdog didn't "
                         f"catch it (stuck where Python can't report). Its last words:\n  {tail}")
    if p.returncode == STUCK and "Render stuck:" in text:
        raise SystemExit(f"Render of {what} failed, stuck:\n" + text[text.index("Render stuck:"):])
    if p.returncode:
        raise SystemExit(f"Render of {what} failed:\n  {tail}")


def load(path: Path) -> list:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def compare(one: list, two: list) -> tuple[int, int, str]:
    """(frames identical, frames in render 1, the first difference or "")."""
    f1 = [m for m in one if m.get("k") in FRAME_KINDS]
    f2 = [m for m in two if m.get("k") in FRAME_KINDS]
    same = sum(x == y for x, y in zip(f1, f2))
    first = ""
    if len(f1) != len(f2):
        first = f"render 1 has {len(f1)} frames, render 2 has {len(f2)}"
    for x, y in zip(f1, f2):
        if x != y:
            first = f"first difference at song time {x.get('t')} ({x.get('id')})"
            break
    if not first and one != two:
        first = "the light frames match; another message differs"
    return same, len(f1), first


def render(reel_id: str, spec: str = "here", state: Path | None = None, check: bool = False, force: bool = False,
           say=print, pane: str = "A") -> Path:
    """The reel rendered by the desk at `spec` (cached). With check, rendered twice and compared."""
    reel = find_reel(reel_id)
    if not song_path(reel).exists():
        raise SystemExit(f"The reel's song isn't here: {song_path(reel)}")
    src, label = resolve(spec)
    state = Path(state) if state else cache_root() / "state"
    key = render_key(src, reel, state, pane)
    renders = cache_root() / "renders"
    renders.mkdir(parents=True, exist_ok=True)
    path = renders / f"{reel_id}{'-B' if pane == 'B' else ''}-{key}.jsonl.gz"
    if path.exists() and not force and not check:
        say(f"{reel_id} by {label}: already rendered ({path.name})")
        return path
    say(f"Rendering {reel_id} by {label} ({reel['from']:.0f}-{reel['to']:.0f} s, after a {RUN_IN:.0f} s run-in)...")
    if not check:
        tmp = path.with_suffix(".part")
        wait(run_child(src, label, reel_id, state, tmp, pane=pane), reel_id)
        tmp.replace(path)
        return path
    tmp1, tmp2 = path.with_name(path.name + ".1"), path.with_name(path.name + ".2")
    p1 = run_child(src, label, reel_id, state, tmp1, pane=pane)
    p2 = run_child(src, label, reel_id, state, tmp2, pane=pane)
    try:
        wait(p1, reel_id + " (render 1)")
    except BaseException:
        stop(p2)
        raise
    wait(p2, reel_id + " (render 2)")
    same, n, first = compare(load(tmp1), load(tmp2))
    say(f"{reel_id} by {label}: renders 1 and 2: {same}/{n} frames identical" + (f" ({first})" if first else ""))
    tmp2.unlink(missing_ok=True)
    tmp1.replace(path)
    if first:
        raise SystemExit(1)
    return path


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--reel")
    ap.add_argument("--src", default="here", help="here, git:<branch or commit> or path:<folder>")
    ap.add_argument("--state", default=None, help="the desk's settings (default: the virtual room's copy)")
    ap.add_argument("--pane", default="A", choices=("A", "B"), help="which desk on the page the render is (default A)")
    ap.add_argument("--check", action="store_true", help="render twice and compare every frame")
    ap.add_argument("--force", action="store_true", help="render again even if it's cached")
    ap.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--out", help=argparse.SUPPRESS)
    ap.add_argument("--label", default="", help=argparse.SUPPRESS)
    ap.add_argument("--workroot", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--window", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--job", default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.one:
        child(a)
        return
    if not a.reel:
        ap.error("--reel is needed")
    print(render(a.reel, a.src, Path(a.state) if a.state else None, a.check, a.force, pane=a.pane))


if __name__ == "__main__":
    main()
