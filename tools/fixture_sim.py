"""Fixtures on a simulated two-song set, through the real listener and engine (no lights contacted): do the bulbs in a
fixture differ in level and colour, share a role, and stay slow enough for bulbs?

Song 1: long vocals-and-piano verse, build, heavy drop, quiet, drop (bass music).
Song 2 (after a 3 s gap): a mellow acoustic tune, minor key, light percussion, hats panned right.

Run:  .venv/Scripts/python.exe tools/fixture_sim.py <vibe>     (ambient, chill, groove, party or hype)

It runs the show the way the desk does: once a frame the engine hears the frame (Engine.update, as
Desk.begin_frame does), then every light asks the show for its output.
"""
import json
import math
import statistics
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # (the repo, wherever it is run from)
from lightdesk import audio, housefiles  # noqa: E402
from lightdesk.colour import to_oklab  # noqa: E402
from lightdesk.engine import Engine, Show  # noqa: E402
from lightdesk.palettes import PaletteStore  # noqa: E402
from lightdesk.zones import fixture_zones  # noqa: E402

RATE, BLOCK = audio.RATE, audio.BLOCK
rng = np.random.default_rng(1)        # (reseeded by run, which seeds the engine too, so every run is the same)
PARTS = [("quiet", 0, 80), ("build", 80, 96), ("drop", 96, 140), ("quiet2", 140, 190), ("drop2", 190, 225),
         ("gap", 225, 228), ("song2", 228, 330)]
END = PARTS[-1][2]


def part_at(t):
    return next(p for p in PARTS if p[1] <= t < p[2])


def tone(freq, t, dur, amp, decay=2.5):
    return amp * np.sin(2 * np.pi * freq * t) * np.exp(-decay * (t % dur))


def block_audio(t0):
    t = t0 + np.arange(BLOCK) / RATE
    name, a, b = part_at(t0)
    L = np.zeros(BLOCK)
    R = np.zeros(BLOCK)
    if name == "gap":
        return np.stack([L, R], axis=1).astype(np.float32)
    if name == "song2":                      # mellow, A minor, 92 BPM, brushed hats on the right
        P2 = 60 / 92
        chords = [[220.0, 261.6, 329.6], [174.6, 220.0, 261.6], [196.0, 246.9, 293.7], [164.8, 207.7, 246.9]]
        ch = chords[int((t0 - a) / (4 * P2)) % 4]
        for f in ch:
            x = tone(f, t, 2 * P2, 0.04, 1.2) + tone(2 * f, t, 2 * P2, 0.015, 1.2)
            L += x
            R += x
        vf = 330 * (1 + 0.01 * np.sin(2 * np.pi * 5 * t))
        v = 0.03 * np.sin(2 * np.pi * vf * t)
        L += v
        R += v
        hats = 0.015 * rng.standard_normal(BLOCK) * np.exp(-25 * ((t % (P2 / 2)) / (P2 / 2)))
        R += hats
        L += 0.2 * hats
        kick = np.sin(2 * np.pi * 70 * t) * np.exp(-40 * ((t % (2 * P2)) / (2 * P2))) * 0.05
        L += kick
        R += kick
        return np.stack([L, R], axis=1).astype(np.float32)
    P = 60 / 124
    beat_pos = (t % P) / P
    chord = [261.6, 329.6, 392.0] if int(t0 / (8 * P)) % 2 == 0 else [220.0, 261.6, 329.6]
    x = np.zeros(BLOCK)
    for f in chord:
        x += tone(f, t, 2 * P, 0.03) + tone(2 * f, t, 2 * P, 0.012)
    vf = 440 * (1 + 0.01 * np.sin(2 * np.pi * 5.5 * t))
    x += 0.035 * np.sin(2 * np.pi * vf * t) + 0.015 * np.sin(4 * np.pi * vf * t)
    x += 0.004 * rng.standard_normal(BLOCK)
    L += x
    R += x
    if name == "build":
        k = (t0 - a) / (b - a)
        roll = 1.0 if k < 0.5 else 2.0 if k < 0.8 else 4.0
        n = (0.02 + 0.10 * k) * rng.standard_normal(BLOCK) * np.exp(-12 * ((t * roll / P) % 1)) + 0.03 * k * rng.standard_normal(BLOCK)
        L += n
        R += n
    if name.startswith("drop"):
        kick = np.sin(2 * np.pi * 55 * t) * np.exp(-9 * beat_pos) * 0.55
        sub = 0.18 * np.sin(2 * np.pi * 55 * t) * (0.5 + 0.5 * np.exp(-4 * beat_pos))
        slot = (np.floor(t / P) % 4).astype(int)
        snare = 0.18 * rng.standard_normal(BLOCK) * np.exp(-14 * beat_pos) * np.isin(slot, [1, 3])
        hats = 0.05 * rng.standard_normal(BLOCK) * np.exp(-30 * ((t % (P / 2)) / (P / 2)))
        synth = 0.06 * np.sign(np.sin(2 * np.pi * 110 * t))
        L += kick + sub + snare + 0.3 * hats + synth
        R += kick + sub + snare + hats + synth
    return np.stack([L, R], axis=1).astype(np.float32)

def run(vibe: str, end: float = END, root: Path | None = None, palettes: Path | None = None) -> dict:
    """Run the two-song set through the listener and the show up to `end` seconds. root holds room.json and
    lights.json (default: the house's, lightdesk/housefiles.py); palettes.json is read from root (default: the repo)
    unless given. The show runs on the lights in lights.json's order (a
    Music run, so no bias light: that is Theatre's). Returns the per-fixture figures."""
    global rng
    rng = np.random.default_rng(1)
    lst = audio.Listener()
    sim_t = [0.0]
    lst._audio_time = lambda: sim_t[0]
    house = root or housefiles.folder()
    room = json.loads((house / "room.json").read_text("utf-8"))
    cfg = json.loads((house / "lights.json").read_text("utf-8"))
    ids = [k for group in cfg["order"] for k in group]
    layout = {k: (room["lights"][k]["x"] / room["width"], room["lights"][k]["y"] / room["depth"]) for k in ids}
    mounts = {k: room["lights"][k]["mount"] for k in ids}
    store = PaletteStore(palettes or (root or housefiles.DESK) / "palettes.json")
    eng = Engine({k: i for i, k in enumerate(ids)}, layout, mounts, None, lambda: 20.0, 0.0, pool=store.pool(), seed=1)
    eng.configure(mode="music", vibe=vibe, lean="groove", freedom=0.25, colours=store.rgbs("velvet-bloom"),
                  palette_name="Velvet bloom", excitement=0.5, background=0.0, flow=True,
                  fixtures=fixture_zones(cfg["fixtures"], [lc["id"] for lc in cfg["lights"]]))
    eng.set_layout(layout, path=cfg["order"])
    show = Show(eng, 0.0)
    fx = {f["id"]: f["bulbs"] for f in cfg["fixtures"]}
    lvdiff = {k: [] for k in fx}
    huediff = {k: [] for k in fx}
    samerole = {k: 0 for k in fx}
    n = 0
    prev = {}
    maxstep = {}
    STEP = BLOCK / RATE
    t = 0.0
    while t < end:
        x = block_audio(t)
        lst._analyse(x.mean(axis=1), "line in", x)
        sim_t[0] = t
        f = lst.features
        eng.update(t, f)                       # (once a frame, as Desk.begin_frame does)
        outs = {k: show.output(k, t, 0.15) for k in ids}
        if int(t / STEP) % 5 == 0:
            n += 1
            for name, bulbs in fx.items():
                lv = [outs[b][1] for b in bulbs]
                if max(lv) > 5:
                    lvdiff[name].append(max(lv) - min(lv))
                    labs = [to_oklab(outs[b][0]) for b in bulbs]
                    hues = [math.degrees(math.atan2(lb[2], lb[1])) for lb in labs]
                    huediff[name].append(max(min(abs(a - b), 360 - abs(a - b)) for a in hues for b in hues))
                samerole[name] += len({eng.patch_of(b)[0] for b in bulbs}) == 1
            for k in ids:
                if k in prev:
                    dt = t - prev[k][0]
                    maxstep[k] = max(maxstep.get(k, 0), abs(outs[k][1] - prev[k][1]) / dt)
                prev[k] = (t, outs[k][1])
        t += STEP
    return {"frames": n, "lights": ids, "fixtures": fx, "lvdiff": lvdiff, "huediff": huediff, "samerole": samerole, "maxstep": maxstep}


if __name__ == "__main__":
    vibe = sys.argv[1]
    r = run(vibe)
    n = max(1, r["frames"])
    for name in r["fixtures"]:
        print(f"{vibe:7s} {name:12s} level spread median {statistics.median(r['lvdiff'][name] or [0]):4.1f}  "
              f"hue spread median {statistics.median(r['huediff'][name] or [0]):4.1f} deg  "
              f"same role {100 * r['samerole'][name] / n:3.0f}%")
    print(f"{vibe:7s} fastest change (points/s): " + ", ".join(
        f"{k} {r['maxstep'].get(k, 0):.0f}" for k in ("sconceL", "ceiling1", "ceiling3", "island", "island2")))
