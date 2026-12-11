"""The song's beat grid, bar lines, phrase lines (8 bars) and drops, for scoring: the measuring stick, not the desk.

rekordbox's own grid is used when this computer has the song's analysis (tools/listening_check/hits.grid_of);
otherwise the grid is worked out from the file itself, with the whole song in hand (the desk only ever hears it as
it plays, so this is not a second copy of what the desk decides: it's the answer sheet the lights are marked
against). A song with no steady beat (a pad, an ambient intro track) gets no grid, and the scores that need bar
lines say "n/a".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

RATE = 48000                 # the desk's sample rate (lightdesk.audio.RATE)
HOP = 480                    # 10 ms steps
WIN = 2048
FPS = RATE / HOP
LAG = WIN / 2 / RATE         # a step's spectrum is centred half a window after the step starts
BPM_LO, BPM_HI, BPM_LIKELY = 80.0, 180.0, 125.0
PHRASE_BARS = 8
MIN_CONFIDENCE = 0.12        # tempo strength under this: no steady beat
MIN_HITS = 0.1               # the strongest hits (99th percentile of the onset envelope) against the sound's usual
                             # spectrum total: a pad or a held tone is far under this (~0.02), a kick far over (~5)


@dataclass
class SongGrid:
    t: np.ndarray            # beat times (s)
    place: np.ndarray        # 1-4 in the bar
    bpm: float
    source: str              # "rekordbox" or "file"
    phrase_offset: int = 0   # which bar (0-7) the 8-bar phrases start on
    drops: list = field(default_factory=list)   # drop times (s)
    confidence: float = 1.0

    @property
    def period(self) -> float:
        return 60.0 / self.bpm

    @property
    def bar(self) -> float:
        return 4 * self.period

    @property
    def bars(self) -> np.ndarray:
        return self.t[self.place == 1]

    @property
    def phrases(self) -> np.ndarray:
        return self.bars[self.phrase_offset::PHRASE_BARS]


# --- the sound, step by step ---------------------------------------------------------------------------------

def mono(pcm: np.ndarray) -> np.ndarray:
    x = pcm.astype(np.float32)
    if x.ndim == 2:
        x = x.mean(axis=1)
    if pcm.dtype == np.int16:
        x /= 32768.0
    return x


def spectra(x: np.ndarray) -> np.ndarray:
    """Magnitude spectrum every 10 ms (frames x bins), in chunks to keep memory small."""
    n = max(0, (len(x) - WIN) // HOP + 1)
    win = np.hanning(WIN).astype(np.float32)
    out = np.empty((n, WIN // 2 + 1), dtype=np.float32)
    step = 2000
    for a in range(0, n, step):
        b = min(n, a + step)
        idx = (np.arange(a, b) * HOP)[:, None] + np.arange(WIN)[None, :]
        out[a:b] = np.abs(np.fft.rfft(x[idx] * win, axis=1))
    return out


def band(spec: np.ndarray, lo: float, hi: float) -> np.ndarray:
    f = np.fft.rfftfreq(WIN, 1 / RATE)
    return spec[:, (f >= lo) & (f < hi)].sum(axis=1)


def onset_envelope(spec: np.ndarray) -> np.ndarray:
    lg = np.log1p(100 * spec)
    flux = np.maximum(0.0, np.diff(lg, axis=0)).sum(axis=1)
    flux = np.concatenate([[0.0], flux])
    flux -= np.convolve(flux, np.ones(41) / 41, mode="same")   # take away the slow swell: only the hits
    return np.maximum(flux, 0.0)


def tempo(env: np.ndarray) -> tuple[float, float]:
    """(bpm, confidence 0-1) from the onset envelope's self-similarity, leaning toward house tempos."""
    e = env - env.mean()
    n = len(e)
    if n < 4 * FPS:
        return 0.0, 0.0
    size = 1 << int(np.ceil(np.log2(2 * n)))
    f = np.fft.rfft(e, size)
    ac = np.fft.irfft(f * np.conj(f), size)[:n]
    if ac[0] <= 0:
        return 0.0, 0.0
    ac /= ac[0]
    lags = np.arange(int(FPS * 60 / BPM_HI), int(FPS * 60 / BPM_LO) + 1)
    bpms = 60 * FPS / lags
    weight = np.exp(-0.5 * (np.log2(bpms / BPM_LIKELY) / 0.5) ** 2)
    i = int(np.argmax(ac[lags] * weight))
    lag = float(lags[i])
    if 0 < i < len(lags) - 1:                      # between two steps
        y0, y1, y2 = ac[lags[i] - 1], ac[lags[i]], ac[lags[i] + 1]
        d = y0 - 2 * y1 + y2
        if d < 0:
            lag += 0.5 * (y0 - y2) / d
    return 60 * FPS / lag, float(max(0.0, ac[lags[i]]))


def beats(env: np.ndarray, bpm: float) -> np.ndarray:
    """Beat times: the steady pulse (fine-tuned tempo and phase) that lands on the most hits across the song."""
    n = len(env)
    best = (-1.0, 0.0, 0.0)
    for b in bpm * (1 + np.arange(-0.01, 0.0101, 0.0005)):
        p = 60 * FPS / b
        k = np.arange(int(n / p))
        for phase in np.arange(0, p, 0.5):
            idx = np.round(phase + k * p).astype(int)
            idx = idx[idx < n]
            s = env[idx].mean()
            if s > best[0]:
                best = (s, phase, p)
    _, phase, p = best
    return (phase + np.arange(int((n - phase) / p) + 1) * p) / FPS + LAG


def per_beat(feat: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Mean of each feature row between one beat and the next."""
    idx = np.clip(np.round((t - LAG) * FPS).astype(int), 0, len(feat))
    out = np.zeros((len(t) - 1, feat.shape[1]))
    for i in range(len(t) - 1):
        a, b = idx[i], max(idx[i] + 1, idx[i + 1])
        out[i] = feat[a:b].mean(axis=0) if b <= len(feat) else 0.0
    return out


def novelty(f: np.ndarray, span: int) -> np.ndarray:
    """How different the next `span` steps are from the last `span`, at each step (log energies)."""
    out = np.zeros(len(f))
    for i in range(span, len(f) - span + 1):
        out[i] = np.abs(f[i:i + span].mean(axis=0) - f[i - span:i].mean(axis=0)).sum()
    return out


def downbeat_weight(spec: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Bass energy in the first 100 ms of each beat: dance music lands its biggest kick on the 1."""
    low = band(spec, 40, 150)
    idx = np.round((t - LAG) * FPS).astype(int)
    return np.array([low[i:i + 10].mean() if 0 <= i < len(low) - 10 else 0.0 for i in idx])


def downbeat(kick: np.ndarray, change: np.ndarray) -> int:
    """Which of the 4 beat places is the 1: the bass kick and where the sound changes, each scaled to 0-1 across
    the four places and added, so neither alone decides."""
    def by_place(x):
        m = np.array([x[o::4].mean() if len(x[o::4]) else 0.0 for o in range(4)])
        span = m.max() - m.min()
        return (m - m.min()) / span if span > 0 else np.zeros(4)
    return int(np.argmax(by_place(kick) + by_place(change)))


def best_offset(score: np.ndarray, every: int) -> int:
    return int(np.argmax([score[o::every].mean() if len(score[o::every]) else 0 for o in range(every)]))


def phrase_offset(nov: np.ndarray, drop_bars: list) -> int:
    """Which bar (0-7) the 8-bar phrases start on. A drop is the surest phrase line there is, so the drops decide:
    the place most of them land on (where they split evenly, the one of those where the sound changes most). With
    no drop, the place where the sound changes most. Change alone can't tell a drop from the bar before it: the
    4-bar windows either side score the cut or riser bar before a drop nearly as high as the drop, and on songs
    like that every phrase line came out a bar early."""
    def change(o):
        return nov[o::PHRASE_BARS].mean() if len(nov[o::PHRASE_BARS]) else 0.0
    if not drop_bars:
        return best_offset(nov, PHRASE_BARS)
    votes = np.bincount(np.asarray(drop_bars) % PHRASE_BARS, minlength=PHRASE_BARS)
    return int(max(np.flatnonzero(votes == votes.max()), key=change))


def drops(bar_t: np.ndarray, low: np.ndarray, loud: np.ndarray, bar_len: float) -> list:
    """Bars where the bass comes back hard after a stretch without it, and stays: the drops (bar numbers)."""
    if len(bar_t) < 9:
        return []
    lo = np.log10(low + 1e-9)
    top = np.percentile(loud, 90)
    found = []
    for i in range(4, len(bar_t) - 4):
        jump = lo[i:i + 4].mean() - lo[i - 4:i].mean()          # x10 per 1.0
        if jump >= 0.5 and loud[i:i + 4].mean() >= 0.6 * top:
            found.append((jump, i))
    keep: list = []
    for _jump, i in sorted(found, reverse=True):
        if all(abs(i - j) >= 16 for j in keep):
            keep.append(i)
    return sorted(keep)


# --- the grid ------------------------------------------------------------------------------------------------

def from_audio(pcm: np.ndarray, known: tuple[np.ndarray, np.ndarray, float] | None = None) -> SongGrid | None:
    """The grid from the samples (int16 or float, mono or stereo, 48 kHz). known: rekordbox's (beat times,
    places, bpm) to use instead of finding the beat; phrases and drops are still found from the sound."""
    spec = spectra(mono(pcm))
    env = onset_envelope(spec)
    if known is not None:
        t, place, bpm = known
        conf = 1.0
        source = "rekordbox"
    else:
        usual = float(np.log1p(100 * spec).sum(axis=1).mean()) if len(spec) else 0.0
        if usual <= 0 or np.percentile(env, 99) < MIN_HITS * usual:     # nothing hits: no beat to find
            return None
        bpm, conf = tempo(env)
        if conf < MIN_CONFIDENCE:
            return None
        t = beats(env, bpm)
        bpm = 60.0 / float(np.median(np.diff(t)))
        place = None
        source = "file"
    if len(t) < 9:
        return None
    feats = np.log10(np.stack([band(spec, 40, 150), band(spec, 150, 2000), band(spec, 2000, 16000)], axis=1) + 1e-6)
    pb = per_beat(feats, t)
    if place is None:                             # which beat is the 1: the one the bass leans on hardest
        down = downbeat(downbeat_weight(spec, t), novelty(pb, 4)[:len(t) - 1])
        place = ((np.arange(len(t)) - down) % 4) + 1
    bar_idx = np.flatnonzero(place == 1)
    bar_t = t[bar_idx]
    bar_len = 4 * 60.0 / bpm
    ends = np.append(bar_t[1:], bar_t[-1] + bar_len)
    per_bar = per_beat(np.stack([band(spec, 40, 150), spec.sum(axis=1)], axis=1), np.append(bar_t, ends[-1]))
    nov = novelty(np.log10(per_bar + 1e-6), 4)
    drop_bars = drops(bar_t, per_bar[:, 0], per_bar[:, 1], bar_len)
    phrase = phrase_offset(nov, drop_bars) if len(bar_t) >= 2 * PHRASE_BARS else 0
    return SongGrid(t=np.asarray(t, float), place=np.asarray(place, int), bpm=float(bpm), source=source,
                    phrase_offset=phrase, drops=[float(bar_t[i]) for i in drop_bars],
                    confidence=round(conf, 3))


def for_song(song: Path, pcm: np.ndarray) -> SongGrid | None:
    """rekordbox's grid when this computer has it, the file's own otherwise."""
    from tools.listening_check.hits import grid_of
    rb = grid_of(song)
    known = (rb.t, rb.place, rb.bpm) if rb is not None else None
    return from_audio(pcm, known)
