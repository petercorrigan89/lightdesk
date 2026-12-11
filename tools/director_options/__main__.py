"""python -m tools.director_options [d1 d2 d3 dblend f1 f2 f3 fblend]

Renders the director option sketches as silent, captioned virtual-room clips into Documents/LightDesk/director-options.
Opens no windows, makes no sound. The first run analyses the song (about a minute); later runs reuse it."""
from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

from tools.director_options.analyse import BUDGET, analyse, drops_in
from tools.director_options.options import OPTIONS, Song
from tools.director_options.render import render

SONG = Path.home() / "Music/PioneerDJ/Collection/DUPLOCLP001 - 8. BunZer0 - Rotten Bones [MASTER].wav"
OUT = Path.home() / "Documents/LightDesk/director-options"
CACHE = Path(tempfile.gettempdir()) / "director-options-cache"
WINDOWS = {"d": (184.0, 240.0), "f": (160.0, 250.0)}
FPS = 25
D_LEGEND = "colours: key Burgundy on walls and bar, fill Plum on ceilings, accent Magenta glow, flash warm white"
F_LEGEND = ("pool: his deep pool (mine-deep-favez, 29 colours); names describe each colour, the number is its "
            "place in his pool")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("names", nargs="*", default=list(OPTIONS), help="which options (default: all)")
    ap.add_argument("--vibe", default="hype", choices=sorted(BUDGET))
    args = ap.parse_args(argv)
    bad = [n for n in args.names if n not in OPTIONS]
    if bad:
        sys.exit(f"unknown option(s): {', '.join(bad)}; pick from {', '.join(OPTIONS)}")
    print(f"Reading the song as the desk hears it ({SONG.stem[:40]})...", flush=True)
    lo, hi = min(w[0] for w in WINDOWS.values()), max(w[1] for w in WINDOWS.values())
    frames, lines = analyse(SONG, lo, hi, FPS, args.vibe, CACHE)
    for name in args.names:
        t = time.time()
        a, b = WINDOWS[name[0]]
        fr = [f for f in frames if a <= f.t < b]
        ln = [l for l in lines if a <= l[0] < b]
        if len(fr) < 2:
            sys.exit(f"{name}: the song has no audio in {a:.0f}-{b:.0f} s (is it shorter than that?)")
        song = Song(fr, ln, drops_in(fr))
        opt = OPTIONS[name](song)
        results = [opt.step(i, f, 1.0 / FPS) for i, f in enumerate(fr)]
        sub = (f"sketch on Rotten Bones (BunZer0), {int(a // 60)}:{int(a % 60):02d} to {int(b // 60)}:{int(b % 60):02d}, "
               f"vibe {args.vibe} - the song as the desk reads it, the lights drawn by this sketch, not the desk")
        out = OUT / f"{name}.mp4"
        render(out, opt.title, sub, fr, results, song.build, song.drops, FPS, D_LEGEND if name[0] == "d" else F_LEGEND)
        print(f"  {name}: {out}  ({time.time() - t:.0f} s)", flush=True)
    print(f"Done. Clips are in {OUT}")


if __name__ == "__main__":
    main()
