"""The virtual room's worker (tools/virtual_room/worker.py), unchanged, plus a probe: every 50 ms it says what the
show engine is thinking (section, bar, beat grid, pattern, palette, event), stamped with the song position.

    python tools/listening_check/probe_worker.py --src <folder with lightdesk/> --state <settings> --work <dir>

Read only: nothing in the desk is changed; the probe only reads the engine's attributes (a version without one of
them just leaves it out).
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(HERE.parent.parent))

from tools.virtual_room import worker as W  # noqa: E402

PROBE_EVERY = 0.05


def _get(obj, name, default=None):
    try:
        return getattr(obj, name)
    except Exception:  # noqa: BLE001
        return default


async def probe(w: W.Worker) -> None:
    fd = w.feeder
    while True:
        await asyncio.sleep(PROBE_EVERY)
        run = w.desk.run
        if run is None or not fd.playing:
            continue
        try:
            eng = run.engine
            song, f = eng.song, eng.f
            anchor = f.beat_anchor
            msg = {
                "k": "probe", "t": round(fd.stamp(), 4), "e": fd.epoch,
                "ft": round(fd.stamp(f.t), 4) if _get(f, "t") else None,
                "sec": song.section, "bar": song.bar_no, "ev": eng.event, "sev": song.event,
                "drops": song.drops, "bpm": round(f.bpm, 2), "per": round(f.beat_period, 5),
                "anc": round(fd.stamp(anchor), 4) if anchor is not None else None,
                "conf": round(f.beat_confidence, 3), "ds": f.downbeat_slot,
                "pat": _get(eng, "pattern"), "step": _get(eng, "pattern_step"),
                "pix": dict(_get(eng, "pix_name") or {}),
                "pal": _get(eng, "palette_name"),
                "cols": [list(map(int, c)) for c in (_get(eng, "colours") or [])][:8],
                "swap": _get(eng, "swap"), "turn": _get(eng, "turn"),
                "phrase": round(f.phrase, 3), "energy": round(f.energy, 3), "bass": round(f.bass, 3),
                "black": round(eng.director.cues.black, 3), "build": round(eng.director.cues.build_now, 3),
                "spread": round(_get(eng, "spread", 0.0), 3), "vibe": eng.vibe_now(),
                "auto": round(eng.auto.position(), 3), "accent": round(eng.director.cues.accent_now, 3),
                "rec": song.recognised, "sid": song.section_id,
                "ln": round(f.low_now, 3), "air": round(f.air_db, 1), "loud": round(f.loud_db, 1),
                "tens": round(_get(song, "tension", 0.0) or 0.0, 3),
                "kb": round(_get(song, "kick_beats", 0.0) or 0.0, 1),
                "thin": _get(song, "thin_from") is not None, "sbars": _get(song, "song_bars"), "song": f.song,
                "mode": _get(_get(eng, "motion"), "mode"), "why": _get(_get(eng, "motion"), "why"),
            }
        except Exception as e:  # noqa: BLE001
            msg = {"k": "log", "msg": f"probe failed: {e!r}"}
        w.out(msg)


def main() -> None:
    ap = W.argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--house", action="store_true")
    args = ap.parse_args()
    out = W.Out(os.fdopen(os.dup(1), "w", encoding="utf-8"))
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    import logging
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")
    w = W.Worker(args, out)
    w.boot()

    async def run():
        await w.start()
        asyncio.create_task(probe(w))
        while True:
            await asyncio.sleep(3600)
    asyncio.run(run())


if __name__ == "__main__":
    main()
