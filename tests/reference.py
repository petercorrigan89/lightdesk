"""The desk's reference recordings: what every light does through a stretch of the desk's life, played through the
real desk with every clock pinned, so a rebuild can be checked light by light against what the desk did before it.

Two recordings, one machinery (this file): the reference day (tests/test_reference_day.py, the house through a whole
day, nothing playing) and the reference show (tests/test_reference_show.py, a song through the house, the listener and
the show, frame by frame). Both are recorded on the real desk in a scratch folder (tests/helpers.real_desk), with the
lights' wire captured last thing before it (tests/fakelights.py), and both are compared by compare() and its report.

The reference show, light by light and send by send (each time the output tick serves a light, Outputs.send), keeps:
    intent  what the layers below safety decided (Boss.frame): before the flash limit
    stage   what the flash limit made of it (Boss.decide), kept only where the limit changed it (else None)
    wire    what went to the light (the WLED payload, the lamps' palette); None where nothing went (unchanged)
and, for the whole room, each time a show asked the flash limit for a quick retrigger (FlashLimit.retrigger: the hit
bursts, a pattern's steps on the hits) and its answer. The limit works in two places: the shows book their quick
retriggers with it while they decide (so its answers shape intent), and Boss.decide puts every light through it after.
On this song the second never changes a thing and the first refuses about 300 retriggers, so a change to the limit
shows as the retriggers' answers moving (then intent with them), or as stage and wire moving with intent still; a
change below the limit, as intent moving with the retriggers' answers still. Units: 0-255 for colour (intent and stage as the bar channels translate would light, wire as sent), 0-100
for level.

The song is made up (tools/synth_music.py: a fixed seed and nobody's copyright). Its print (its length, and each
second's loudness on each channel) is kept in the recording, so a change to the song is told apart from a change to the
desk. Not a hash of the samples: maths libraries differ in float32's last bit between computers (Windows and Linux do),
which changes every hash but no light. The listener runs in the test's own process (audio.Listener, as LIGHTDESK_LISTENER=thread runs it), fed block by
block on the pinned clock. The desk starts in a quiet room and the record goes on after SHOW_LEAD seconds, as at home:
the house believes the quiet first, then hears the music and picks Music itself (the first thing the house hears after
a start is only noted, never acted on, so a show that started with the song would stay in Living). Two acts: the song
once through as the house plays it (an evening's level, the house's vibe), then once more turned up (the master to 100,
the Hype vibe, by "test" so nothing is learned), where the flash limit has work to do: in the first act it changes
nothing, so the first act alone couldn't show what step 5's guard does differently.

    python -m tests.reference show --write        # record the reference show again (by hand, on purpose)
    python -m tests.reference show                # compare this desk with it, and print the report
    python -m tests.reference show --bench        # what each stage of the desk costs, per call (no recording)
"""
import argparse
import contextlib
import gzip
import json
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import numpy as np

from lightdesk import audio, desk as desk_mod, sun
from lightdesk.colour import rgb_many
from lightdesk.outputs import Outputs, _percentile
from tests.fakelights import FakeLights
from tests.helpers import pin_chance, pin_monotonic, pin_time_zone, pin_wall_clock, real_desk
from tools.synth_music import CYCLE, make_music

DATA = Path(__file__).parent / "data"
SHOW = DATA / "reference_show.json.gz"

TOLERANCE = 1.0     # Claude's pick: out of 255 (or 100 for a level). Float noise between computers sits far below it
#                     (the day has run on it since Nov); one step of a light's 8 bits is about this.
DAY_RUNS = 6        # Claude's pick (the day's): a light of many LEDs as 6 runs of mean colour, to a tenth
SHOW_RUNS = 12      # Claude's pick: the show moves along the bar (chases, sweeps), so 12 runs, 9 of its 108 LEDs each:
#                     enough to see a pattern move, at about twice the day's size per send
SHOW_ZONE, SHOW_DAY, SHOW_HOUR = -8, date(2026, 11, 8), 20.5   # Claude's pick: a Saturday evening, music's usual time
SHOW_PLACE = {"lat": 40.0, "lon": -120.0}   # where it was recorded: the Pacific zone's guess (sun.guess_place)
SHOW_SECONDS = 2 * CYCLE    # the song's whole round (the groove, the breakdown with no kick, the kick back in), twice:
#                             once as the house plays it, once turned up (TURN_UP)
TURN_UP = {"master": 100, "vibe": "hype"}   # Claude's pick: the second act, the hardest built-in vibe at full level
SHOW_LEAD = 24.0        # Claude's pick: the quiet before the song. The listener calls silence after 3 s, the house
#                         believes it after house.START_QUIET (8) bars at the 120 bpm it assumes with no beat (16 s),
#                         and 5 s spare
SHOW_SEED = 0           # the desk's random picks (a show's pattern, its colours): pin_chance's


# --- what a recording keeps -----------------------------------------------------------------------

def summary(values, runs: int = DAY_RUNS) -> list | None:
    """What a light was sent, kept small: a bulb's whole packet (its 10 slots), a light of many LEDs (the bar's
    108, the lamps' 50 stops) as `runs` runs of mean red, green and blue, to a tenth."""
    if values is None:
        return None
    if len(values) <= 12:
        return list(values)
    rgb = np.asarray(values[len(values) % 3:], dtype=float).reshape(-1, 3)   # (the bar's starts with its DDP type)
    return runs_of(rgb, runs)


def runs_of(rgb: np.ndarray, runs: int) -> list:
    """rgb's rows as `runs` runs of mean colour, to a tenth (fewer rows than runs: each row whole)."""
    return [round(float(c), 1) for run in np.array_split(rgb, min(runs, len(rgb))) for c in run.mean(axis=0)]


def decided(out, frame, runs: int = SHOW_RUNS) -> list:
    """What the desk decided for a light (Boss.frame's or decide's (out, frame, raw)), kept small. A light of one colour:
    [on, level, red, green, blue, kelvin] (the colour 0-255, 0s for a white; kelvin 0 for a colour). A light of many:
    its rows as the bar channels light them (colour.rgb_many), in `runs` runs to a tenth, then on and level."""
    level = round(float(out.exact if out.exact is not None else out.brightness), 1)
    if frame is not None:
        rgb = rgb_many(np.asarray(frame, dtype=float).reshape(-1, 3))
        return runs_of(rgb, runs) + [int(out.on), level]
    rgb = [round(float(c), 1) for c in out.rgb] if out.rgb is not None else [0, 0, 0]
    return [int(out.on), level] + rgb + [int(out.kelvin or 0)]


# --- comparing two recordings ---------------------------------------------------------------------

def differs(was, now, tolerance: float = TOLERANCE) -> float | None:
    """How far apart two kept values are (the largest single difference), or None if within tolerance. A value that
    appeared, went or changed length is inf."""
    if was is None or now is None:
        return None if was is None and now is None else float("inf")
    if len(was) != len(now):
        return float("inf")
    worst = max((abs(a - b) for a, b in zip(was, now)), default=0.0)
    return worst if worst > tolerance else None


def compare_day(want: dict, got: dict) -> list[str]:
    """The reference day against a new one: every snapshot that moved, as 'time light: was …, now …'."""
    if list(want) != list(got):
        return [f"the day's snapshot times changed: {list(want)[:3]}… vs {list(got)[:3]}…"]
    moved = []
    for when, lights in want.items():
        if sorted(lights) != sorted(got[when]):
            moved.append(f"at {when} the lights changed: {sorted(lights)} vs {sorted(got[when])}")
            continue
        for lid, was in lights.items():
            if differs(was, got[when][lid]) is not None:
                moved.append(f"{when} {lid}: was {was}, now {got[when][lid]}")
    return moved


LAYERS = ("intent", "stage", "wire")


SONG_TOLERANCE = 1e-6   # Claude's pick, measured: the last-bit differences between computers' maths move a second's
# loudness by about 1e-9; a different noise seed moves it by 2e-4, the song 1% louder by 9e-4. 1e-6 is far from both.


def song_print(music: np.ndarray) -> dict:
    """The song's print: its length in samples, and the loudness (RMS, full scale 1) of each whole second on each
    channel. The same song on any computer gives the same print within SONG_TOLERANCE."""
    n = len(music) // audio.RATE
    x = music[:n * audio.RATE].astype(np.float64).reshape(n, audio.RATE, music.shape[1])
    return {"samples": len(music), "rms": np.round(np.sqrt((x ** 2).mean(axis=1)), 9).tolist()}


def _song_moved(a, b) -> str | None:
    """How the song moved between two prints, or None if it is the same song."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return "recorded with another kind of print"
    if a["samples"] != b["samples"]:
        return f"{a['samples']} samples then, {b['samples']} now"
    worst = float(np.abs(np.array(a["rms"]) - np.array(b["rms"])).max(initial=0.0))
    return None if worst <= SONG_TOLERANCE else f"a second's loudness moved by up to {worst:.2g}"


def compare_show(want: dict, got: dict) -> dict:
    """The reference show against a new one, light by light and layer by layer: {light: {layer: moved}}, moved being
    {"sends": how many, "moved": how many differ, "first": (seconds, was, now), "worst": largest difference}. Only
    lights and layers that moved are in it, so an empty dict is a match. A light whose sends came at other times
    (its rate, its slots) is reported as such, not compared send by send."""
    out = {}
    song = _song_moved(want["about"]["song"], got["about"]["song"])
    if song:
        out["(the song)"] = {"song": {"note": f"the song changed: {song}"}}
    a, b = want["retriggers"], got["retriggers"]
    if a != b:
        apart = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        when = (a[apart] if apart < len(a) else b[apart])[0] / 1000
        out["(the room)"] = {"retriggers": {"note": f"the flash limit's answers to the shows' quick retriggers moved: "
                                                    f"{sum(x[1] for x in a)} of {len(a)} allowed then, "
                                                    f"{sum(x[1] for x in b)} of {len(b)} now; first apart at {when:.3f} s"}}
    if want["about"]["modes"] != got["about"]["modes"]:
        out["(the desk)"] = {"modes": {"note": f"its modes changed: {want['about']['modes']} -> {got['about']['modes']}"}}
    for lid in sorted(set(want["lights"]) | set(got["lights"])):
        a, b = want["lights"].get(lid), got["lights"].get(lid)
        if a is None or b is None:
            out[lid] = {"light": {"note": "new in this desk" if a is None else "gone from this desk"}}
            continue
        if a["t"] != b["t"]:
            out[lid] = {"slots": {"note": f"sent at other times: {len(a['t'])} sends then, {len(b['t'])} now, first "
                                          f"apart at {_first_apart(a['t'], b['t'])} s"}}
            continue
        for layer in LAYERS:
            hits = [(t, x, y, d) for t, x, y in zip(a["t"], a[layer], b[layer]) if (d := differs(x, y)) is not None]
            if hits:
                t, x, y, _ = hits[0]
                out.setdefault(lid, {})[layer] = {"sends": len(a["t"]), "moved": len(hits), "first": (t / 1000, x, y),
                                                  "worst": max(h[3] for h in hits)}
    return out


def _first_apart(a: list, b: list) -> float | None:
    for x, y in zip(a, b):
        if x != y:
            return min(x, y) / 1000
    return (a[len(b)] if len(a) > len(b) else b[len(a)]) / 1000 if len(a) != len(b) else None


def report_show(moved: dict) -> str:
    """compare_show's answer to read: a line a light and layer, worst first within each light. intent moving is a
    change below safety (the show, the looks); stage or wire moving with intent still is the limit or the wire."""
    if not moved:
        return "The show matches the reference: every light, every send, intent, stage and wire."
    lines = [f"{len(moved)} lights differ from the reference show (intent: before the flash limit; stage: the limit's "
             f"change; wire: what was sent). Tolerance {TOLERANCE}."]
    for lid, layers in moved.items():
        for layer, m in layers.items():
            if "note" in m:
                lines.append(f"  {lid:<12} {layer:<6} {m['note']}")
            else:
                t, was, now = m["first"]
                lines.append(f"  {lid:<12} {layer:<6} {m['moved']} of {m['sends']} sends moved, worst by {m['worst']:.1f}; "
                             f"first at {t:.3f} s: was {was}, now {now}")
    return "\n".join(lines)


# --- the reference show ---------------------------------------------------------------------------

class _Stages:
    """Each stage's cost, per call, on perf_counter: the listener's block, the house's tick, the output tick (all of
    it), and inside the output tick the layers (Boss.frame), the flash limit (the rest of Boss.decide) and the driver
    (the rest of Outputs.send). Reported as ms per call (p50, p95, max) and the share of the run each took."""

    def __init__(self):
        self.mode = "off"                                  # the desk's mode now: each cost is kept under it
        self.since = 0.0
        self.seconds: dict[str, float] = {}                # show seconds spent in each mode
        self.ms: dict[str, dict[str, list[float]]] = {}

    def at(self, now: float, mode: str | None) -> None:
        self.seconds[self.mode] = self.seconds.get(self.mode, 0.0) + now - self.since
        self.mode, self.since = mode or "off", now

    def add(self, stage: str, seconds: float) -> None:
        self.ms.setdefault(self.mode, {}).setdefault(stage, []).append(seconds * 1000)

    def report(self, wall: float) -> dict:
        show = sum(self.seconds.values())
        out = {"showSeconds": round(show, 1), "wallSeconds": round(wall, 2),
               "realTimeFactor": round(show / wall, 2) if wall else None, "modes": {}}
        for mode, stages in self.ms.items():
            secs = self.seconds.get(mode) or 1e-9
            out["modes"][mode] = {"showSeconds": round(secs, 1), "stages": {}}
            for stage, ms in stages.items():
                s = sorted(ms)
                out["modes"][mode]["stages"][stage] = {
                    "calls": len(s), "p50": round(_percentile(s, 0.5), 3), "p95": round(_percentile(s, 0.95), 3),
                    "max": round(s[-1], 3), "msPerShowSecond": round(sum(s) / secs, 2)}
        return out


def play_show(seconds: float = SHOW_SECONDS, record: bool = True) -> tuple[dict | None, dict]:
    """Play the song through the real desk: the house on in its own look, every light on, the song on the line in.
    The house hears it and starts the music as it would at home; the listener and the frames each run when their own
    moment comes, on one pinned clock (blocks every audio.BLOCK_SECONDS, the frames on the desk's own frame clock,
    which runs the house on its turn: frames.py), so the order of things is the desk's. Returns
    (the recording or None when not recording, the stages' costs)."""
    with contextlib.ExitStack() as stack:
        add = stack.callback
        folder = tempfile.TemporaryDirectory()
        add(folder.cleanup)
        listener = audio.Listener()                        # in this process, fed below (as LIGHTDESK_LISTENER=thread)
        stack.enter_context(_patched(desk_mod, "listener", listener))
        desk = real_desk(add, folder.name)
        sun.set_place(SHOW_PLACE)                          # the same sun on any computer (real_desk clears it after)
        pin_time_zone(add, SHOW_ZONE)
        wall = pin_wall_clock(add, SHOW_HOUR, SHOW_DAY)
        mono = pin_monotonic(add, 1000.0)
        pin_chance(add, SHOW_SEED)
        lights = FakeLights(desk)
        assert not lights.unknown, f"lights the recording can't see: {lights.unknown}"
        outputs = Outputs(desk, clock=lambda: mono.t)
        stages = _Stages()
        rec = {lid: {"t": [], "intent": [], "stage": [], "wire": []} for lid in sorted(lights.sends)}
        retriggers: list = []                              # [ms, 1 allowed / 0 refused], each time a show asked
        _watch(desk, outputs, lights, stages, rec if record else None, retriggers, start=mono.t)

        desk.house_auto(True)
        desk.house.home(desk, "the reference show")
        desk.all_on()
        music = np.concatenate([np.zeros((round(SHOW_LEAD * audio.RATE), 2), np.float32), make_music(seconds)])
        block, start = audio.BLOCK, mono.t
        stages.since = start
        modes = []                                         # [seconds, mode] each time the desk's mode changes
        turned = False
        n_blocks = len(music) // block
        next_block, next_frame, i = start + audio.BLOCK_SECONDS, start, 0
        began = time.perf_counter()
        while i < n_blocks:
            now = min(next_block, next_frame)
            mono.t = now
            wall.hour = SHOW_HOUR + (now - start) / 3600
            mode = desk.run.engine.mode if desk.run is not None else None
            if not modes or modes[-1][1] != mode:
                modes.append([round(now - start, 3), mode])
                stages.at(now, mode)
            if not turned and now - start >= SHOW_LEAD + CYCLE:
                desk.set_master(TURN_UP["master"], by="test")
                desk.tune_mode("music", vibe=TURN_UP["vibe"], by="test")
                turned = True
            if now == next_block:
                x = music[i * block:(i + 1) * block]
                t0 = time.perf_counter()
                listener._analyse(x.mean(axis=1), "line in", x)
                stages.add("listener block", time.perf_counter() - t0)
                i += 1
                next_block = start + (i + 1) * audio.BLOCK_SECONDS
            if now == next_frame:
                outputs.tick(now)
                next_frame = outputs.frames.next_at(now)
        spent = time.perf_counter() - began
        stages.at(mono.t, None)
        costs = stages.report(spent)
        if not record:
            return None, costs
        song = song_print(music)
        return {"about": {"song": song, "lead": SHOW_LEAD, "seconds": round(seconds, 3),
                          "seed": SHOW_SEED, "runs": SHOW_RUNS, "modes": modes, "tolerance": TOLERANCE,
                          "turnUp": {"at": round(SHOW_LEAD + CYCLE, 3), **TURN_UP}},
                "retriggers": retriggers, "lights": rec}, costs


@contextlib.contextmanager
def _patched(module, name, value):
    old = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, old)


def _watch(desk, outputs, lights, stages: _Stages, rec: dict | None, retriggers: list, start: float) -> None:
    """Time each stage, and (rec given) keep each send's intent, stage and wire, and each retrigger's answer. On this
    desk's own objects only (its boss, its flash limit, its output tick): the code under test is the desk's, unchanged."""
    boss = desk.boss
    frame, decide, send, tick, house = boss.frame, boss.decide, outputs.send, outputs.tick, desk.house_frame
    retrigger = boss.limit.retrigger                      # (the one limit: the engine's shows are handed this one)
    seen: dict = {}     # this send's intent and stage, summarised the moment each is made: a later in-place change
                        # (the limit, the translator, the driver) can't reach back and turn intent into wire values

    def kept_retrigger(now, *a, **k):
        ok = retrigger(now, *a, **k)
        retriggers.append([round((now - start) * 1000), int(bool(ok))])
        return ok

    def timed_frame(light, now):
        t0 = time.perf_counter()
        got = frame(light, now)
        stages.add("layers (Boss.frame)", time.perf_counter() - t0)
        if rec is not None:
            out, fr, _ = got
            seen["intent"] = decided(out, fr)
        return got

    def timed_decide(light, now):
        t0 = time.perf_counter()
        got = decide(light, now)
        stages.add("decide (frame + limit)", time.perf_counter() - t0)
        if rec is not None:
            out, fr, _ = got
            seen["stage"] = decided(out, fr)
        return got

    def timed_send(light, now):
        before = len(lights.sends[light.id]) if light.id in lights.sends else 0
        seen.clear()                                      # nothing carried over from another light's send
        t0 = time.perf_counter()
        send(light, now)
        stages.add("send (decide + driver)", time.perf_counter() - t0)
        if rec is None or light.id not in rec:
            return
        r = rec[light.id]
        intent, stage = seen["intent"], seen["stage"]
        went = lights.sends[light.id]
        r["t"].append(round((now - start) * 1000))
        r["intent"].append(intent)
        r["stage"].append(None if stage == intent else stage)
        r["wire"].append(summary(went[-1].values, SHOW_RUNS) if len(went) > before else None)

    def timed_tick(now):
        t0 = time.perf_counter()
        tick(now)
        stages.add("output tick", time.perf_counter() - t0)

    def timed_house(now):
        t0 = time.perf_counter()
        house(now)
        stages.add("house tick", time.perf_counter() - t0)

    boss.frame, boss.decide, outputs.send, outputs.tick = timed_frame, timed_decide, timed_send, timed_tick
    desk.house_frame = timed_house
    boss.limit.retrigger = kept_retrigger


def load_show() -> dict:
    with gzip.open(SHOW, "rt", encoding="utf-8") as f:
        return json.load(f)


def write_show(show: dict) -> None:
    """Kept as gzip'd JSON, one line a light and layer (so a diff of the text, unzipped, reads by light)."""
    lines = ["{", f' "about": {json.dumps(show["about"])},',
             f' "retriggers": {json.dumps(show["retriggers"], separators=(",", ":"))},', ' "lights": {']
    ids = list(show["lights"])
    for n, lid in enumerate(ids):
        r = show["lights"][lid]
        body = ",\n".join(f'   "{k}": {json.dumps(r[k], separators=(",", ":"))}' for k in ("t",) + LAYERS)
        lines.append(f'  "{lid}": {{\n{body}\n  }}' + ("," if n < len(ids) - 1 else ""))
    lines += [" }", "}"]
    with gzip.GzipFile(SHOW, "wb", mtime=0) as f:          # (mtime 0: the same show writes the same bytes)
        f.write(("\n".join(lines) + "\n").encode("utf-8"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("which", choices=["show"])
    ap.add_argument("--write", action="store_true", help="record the reference show again (by hand, never in CI)")
    ap.add_argument("--bench", action="store_true", help="time each stage, recording nothing")
    ap.add_argument("--seconds", type=float, default=None, help="a shorter song (benchmarks only; the quiet lead stays)")
    ap.add_argument("--json", action="store_true", help="the benchmark as JSON")
    a = ap.parse_args(argv)
    if a.bench:
        _, costs = play_show(a.seconds or SHOW_SECONDS, record=False)
        if a.json:
            print(json.dumps(costs, indent=1))
        else:
            print(f"{costs['showSeconds']} s of show in {costs['wallSeconds']} s: {costs['realTimeFactor']}x real time")
            for mode, m in costs["modes"].items():
                print(f" {mode} ({m['showSeconds']} s of show)")
                for stage, c in m["stages"].items():
                    print(f"  {stage:<24} {c['calls']:>6} calls  p50 {c['p50']:7.3f} ms  p95 {c['p95']:7.3f} ms  "
                          f"max {c['max']:7.2f} ms  {c['msPerShowSecond']:7.1f} ms per show second")
        return 0
    if a.seconds:
        ap.error("--seconds is for --bench: the reference is the whole show")
    show, costs = play_show()
    if a.write:
        if os.environ.get("CI"):
            ap.error("the reference show is only written by hand, never in CI")
        write_show(show)
        print(f"Wrote {SHOW.relative_to(DATA.parent.parent)} ({SHOW.stat().st_size // 1024} KB): "
              f"{sum(len(r['t']) for r in show['lights'].values())} sends; modes {show['about']['modes']}")
        return 0
    moved = compare_show(load_show(), show)
    print(report_show(moved))
    return 1 if moved else 0


if __name__ == "__main__":
    sys.exit(main())
