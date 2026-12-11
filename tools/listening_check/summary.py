"""Analyse every song of a listening-check run and print one compact table per measure.

    .venv\\Scripts\\python.exe tools/listening_check/summary.py <run folder> [--save]

--save also writes analysis.json next to each song's events.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).absolute().parent.parent.parent))
from tools.listening_check.analyse import analyse  # noqa: E402

BEAT_LIGHTS = ("bar", "ceiling1", "ceiling2", "ceiling3", "sconceL", "sconceR", "island", "island2")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args(argv)
    rows = []
    for folder in sorted(Path(a.run).iterdir()):
        if not (folder / "run.json").exists():
            continue
        r = analyse(folder)
        if a.save:
            (folder / "analysis.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
        rows.append(r)
    print("\n## Timing: each light's visible rises against rekordbox's beats (median ms, + = late; jitter = sd)")
    for r in rows:
        print(f"\n{r['song'][:50]}  ({r.get('rekordbox_bpm', r.get('file_bpm')):.0f} bpm, audio vs grid {r['audio_vs_grid_ms']} ms, "
              f"analysis lag {r['analysis_lag_ms']} ms)")
        for lid in BEAT_LIGHTS:
            v = r["lights"].get(lid)
            if not v:
                continue
            parts = []
            for lab in ("sent", "room", "real"):
                x = v.get(lab, {})
                if "median_ms" in x:
                    parts.append(f"{lab} {x['median_ms']:+6.0f} sd {x['jitter_ms']:3.0f} on-beat {x['on_beat_share']:.2f}")
            per = v.get("room", {}).get("per_beat")
            bf = v.get("beat_fold") or {}
            print(f"  {lid:9s} {v['kind']:5s} {v['messages_per_s']:5.1f}/s rises/beat {per}  pulse depth on the beat "
                  f"{bf.get('depth')} (top {bf.get('top_ms')} ms)  " + " | ".join(parts))
    print("\n## The desk's beat grid against rekordbox's")
    for r in rows:
        print(f"  {r['song'][:40]:40s} {json.dumps(r['desk_grid'])}")
    print("\n## Sections against rekordbox's phrases")
    for r in rows:
        s = r["sections"]
        if not s:
            print(f"  {r['song'][:40]:40s} (no phrases)")
            continue
        print(f"  {r['song'][:40]:40s} agree {s['agree_share']}  changes/min {s['section_changes_per_min']}  "
              f"within a bar of a phrase {s['changes_within_1_bar_of_phrase_share']}  median bars off "
              f"{s['median_bars_from_phrase_boundary']}")
        print(f"      drops: {s['drops']}  false: {s['false_drops_at_s']}")
        print(f"      builds: {s['builds']}")
        print(f"      breakdowns: {s['breakdowns']}")
    print("\n## Phrasing: when looks change")
    for r in rows:
        print(f"  {r['song'][:40]:40s} {json.dumps(r['phrasing'])}")
    print("\n## Feel")
    for r in rows:
        f = r["feel"]
        print(f"  {r['song'][:40]:40s} room~loudness r {f.get('room_vs_loudness_r')}  by phrase r "
              f"{f.get('phrase_level_vs_loudness_r')}  level range {f.get('phrase_room_level_range')}  "
              f"lights move together r {f.get('lights_move_together_r')}")
        for x in f.get("by_phrase", []):
            print(f"      {x['t0']:6.1f}s {x['phrase']:8s} {x['bars']:5.1f} bars  desk {x['desk']:9s} room "
                  f"{x['room_level']:5.1f}%  loud {x['loud_db']:6.1f} dB")
    # one line across songs
    allr = [v["room"] for r in rows for lid, v in r["lights"].items() if lid in BEAT_LIGHTS and "median_ms" in v.get("room", {})]
    if allr:
        print("\nAcross songs (room): median of medians", np.median([x["median_ms"] for x in allr]),
              "ms; median jitter", np.median([x["jitter_ms"] for x in allr]), "ms; on-beat share",
              np.median([x["on_beat_share"] for x in allr]))


if __name__ == "__main__":
    main()
