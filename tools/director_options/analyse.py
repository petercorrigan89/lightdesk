"""The song as the desk reads it, sampled at the clip's frame rate: section, tension, drops, beats, bars, phrase
lines and hits. Real desk code (Listener, SongReader, Director) on a virtual clock; cached per song and window."""
from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from pathlib import Path

from lightdesk import audio
from lightdesk.director import Director
from lightdesk.song import SongReader
from tools.listening_check.run import read_wav

RUN_IN = 90.0            # seconds of the song heard before the clip starts, so the desk has its bearings
BUDGET = {"chill": 0.0, "groove": 0.6, "party": 1.0, "hype": 1.0}


@dataclass
class Frame:
    t: float             # song time (s)
    section: str
    event: str
    tension: float
    drop_env: float
    drops: int
    drop_time: float
    energy: float
    beat: float          # beats since the grid's anchor (fractional)
    beat_in_bar: float   # 0-4 within the bar (0 = beat one)
    period: float        # seconds per beat
    bar_no: int          # the director's bar count
    kick: bool           # a kick landed since the last frame
    snare: bool
    hat: bool


def analyse(song: Path, start: float, end: float, fps: int, vibe: str, cache: Path) -> tuple[list[Frame], list]:
    key = f"{song.stem[:40]}-{start:g}-{end:g}-{fps}-{vibe}.json".replace(" ", "_")
    path = cache / key
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        return [Frame(**f) for f in data["frames"]], data["lines"]
    pcm = read_wav(song)
    a = int(max(0.0, start - RUN_IN) * audio.RATE)
    b = min(len(pcm), int(end * audio.RATE))
    x = pcm[a:b]
    lst, reader, d = audio.Listener(), SongReader(), Director(seed=0)
    clock = [0.0]
    lst._audio_time = lambda: clock[0]
    frames: list[Frame] = []
    B = audio.BLOCK
    next_t = start
    seen = {"kick": 0.0, "snare": 0.0, "hat": 0.0}
    for i in range(0, len(x) - B, B):
        blk = x[i:i + B].astype("float32") / 32768.0
        clock[0] = a / audio.RATE + (i + B) / audio.RATE
        lst._analyse(blk.mean(axis=1), "line in", blk)
        f = lst.features
        reader.update(clock[0], f)
        d.update(clock[0], f, reader, BUDGET[vibe])
        while clock[0] >= next_t and next_t < end:
            hits = {}
            for k in seen:
                ht = getattr(f, f"{k}_t", 0.0) or 0.0
                hits[k] = ht > seen[k] and ht > next_t - 1.0 / fps - 0.05
                seen[k] = max(seen[k], ht)
            pos = reader.beat_position(next_t)
            frames.append(Frame(
                t=round(next_t, 4), section=reader.section, event=reader.event, tension=float(reader.tension),
                drop_env=float(reader.drop_env), drops=int(reader.drops), drop_time=float(reader.drop_time),
                energy=float(f.energy), beat=float(pos), beat_in_bar=float((pos - reader.slot()) % 4),
                period=float(reader.beat_period()), bar_no=-1 if d.bar_no is None else int(d.bar_no),
                kick=hits["kick"], snare=hits["snare"], hat=hits["hat"]))
            next_t = start + len(frames) / fps
    lines = [(float(t), int(bar), int(size), str(why)) for t, bar, size, why in d.lines if start <= t <= end]
    cache.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"frames": [asdict(fr) for fr in frames], "lines": lines}), encoding="utf-8")
    return frames, lines


def drops_in(frames: list[Frame]) -> list[float]:
    """When each drop landed in the clip."""
    out, last = [], None
    for fr in frames:
        if fr.drop_time > 0 and fr.drop_time != last and fr.drop_time >= frames[0].t - 0.5:
            out.append(fr.drop_time)
        last = fr.drop_time
    return sorted(set(round(t, 3) for t in out))
