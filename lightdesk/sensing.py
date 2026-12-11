"""Extra musical sensing, in use on the line feed from the receiver.

  * Separator: splits each moment of sound into its hits (drums: short, spread across many frequencies)
    and its held notes (vocals, piano, pads: steady at a few frequencies). Median-filter
    harmonic/percussive separation (FitzGerald, DAFx 2010), in a causal form that only uses the present
    and the last 9 frames, so it adds no buffering. It does lag: a new held note counts as a hit until the
    median of those frames fills with it. Measured (tools/hpss_lag, through the real listener): the note is
    in the look ~27 ms after it starts and called held at ~90-110 ms, so 3-4 blocks (~65-85 ms) are the
    separator's own; the smoothed share (Features.perc_share) gets half way at ~350-370 ms.
  * KeyFinder: which key the music is in and whether it's major or minor, by comparing the notes heard
    over the last few seconds with the Krumhansl-Kessler key profiles.
  * lead_presence: how strongly a held melodic line (often a voice) sits in the voice range.
  * pan: where a part of the sound sits between the left and right speakers (needs stereo input).

Everything here is cheap enough to run on every 21 ms block, on the laptop or a Raspberry Pi 3.
"""
from collections import deque

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

NOTE_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
# Krumhansl-Kessler probe-tone profiles: how well each of the 12 notes fits a major or minor key on C.
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
_PROFILES = np.array([np.roll(MAJOR, k) for k in range(12)] + [np.roll(MINOR, k) for k in range(12)])
_PROFILES = (_PROFILES - _PROFILES.mean(axis=1, keepdims=True))
_PROFILES /= np.linalg.norm(_PROFILES, axis=1, keepdims=True)


def _comparators(n: int) -> list[tuple[int, int]]:
    """Batcher's odd-even merge sorting network for n values: pairs (a, b) to put in order, a before b."""
    size = 1
    while size < n:
        size *= 2
    out, p = [], 1
    while p < size:
        k = p
        while k >= 1:
            for j in range(k % p, size - k, 2 * k):
                for i in range(min(k, size - j - k)):
                    if (i + j) // (2 * p) == (i + j + k) // (2 * p) and i + j + k < n:
                        out.append((i + j, i + j + k))     # pairs past the end (filled with +inf) do nothing
            k //= 2
        p *= 2
    return out


def _needed(comparators, need: set) -> tuple[list[tuple[int, int, bool, bool]], set]:
    """Only the steps the wanted outputs depend on: (a, b, keep the smaller at a, keep the larger at b), and the
    inputs they read."""
    need, steps = set(need), []
    for a, b in reversed(comparators):
        lo, hi = a in need, b in need
        if lo or hi:
            steps.append((a, b, lo, hi))
            need |= {a, b}
    return steps[::-1], need


def median_network(n: int) -> list[tuple[int, int, bool, bool]]:
    """The steps of the sorting network that the middle value depends on, for an odd n. Run on whole arrays at
    once (see median_of), it gives exactly np.median."""
    return _needed(_comparators(n), {n // 2})[0]


def _merge(lo: int, n: int, r: int = 1):
    """Batcher's odd-even merge: puts n wires from lo in order when their two halves already are."""
    m = r * 2
    if m < n:
        yield from _merge(lo, n, m)
        yield from _merge(lo + r, n, m)
        for i in range(lo + r, lo + n - r, m):
            yield i, i + r
    else:
        yield lo, lo + r


def _run(wires: list, steps) -> list:
    for a, b, lo, hi in steps:
        x, y = wires[a], wires[b]
        if lo:
            wires[a] = np.minimum(x, y)
        if hi:
            wires[b] = np.maximum(x, y)
    return wires


class SlidingMedian:
    """The median of every window of k neighbours along an array (k = 2^p + 1: 3, 5, 9, 17, 33...). Neighbouring
    windows share all but one value, so the windows' sorted blocks are shared too: pairs sorted once for the
    whole array, merged into sorted 4s, 8s, 16s (only the ranks the median needs), then the last value placed.
    About 50 whole-array steps for k = 17 instead of 124 for each window on its own, and still only comparisons
    (minimum and maximum): exactly np.median's result."""

    def __init__(self, k: int):
        self.k = k
        block = k - 1
        assert block >= 2 and block & (block - 1) == 0, "k must be a power of two plus one"
        sizes, s = [], 1
        while s < block:
            sizes.append(s)
            s *= 2
        # Work backwards from the two ranks the median needs, so each merge only does what's used.
        need = {block // 2 - 1, block // 2}
        self.levels = []
        for s in reversed(sizes):
            steps, inputs = _needed(list(_merge(0, 2 * s)), need)
            self.levels.append((s, steps, sorted(inputs)))
            need = {w for w in inputs if w < s} | {w - s for w in inputs if w >= s}
        self.levels.reverse()

    def __call__(self, padded: np.ndarray, n: int) -> np.ndarray:
        """padded: the array with k // 2 extra values at each end; n: how many windows (the array's length)."""
        blocks = [padded]                                  # blocks of size s starting at every place
        for s, steps, inputs in self.levels:
            size = len(blocks[0])
            wires = [None] * (2 * s)
            for w in inputs:                               # block at i (wires 0..s-1) and the one at i + s
                wires[w] = blocks[w][: size - s] if w < s else blocks[w - s][s:]
            blocks = _run(wires, steps)
        block = self.k - 1
        lower, upper = blocks[block // 2 - 1][:n], blocks[block // 2][:n]
        return np.maximum(lower, np.minimum(padded[block:block + n], upper))


def median_of(values: list, steps) -> np.ndarray:
    """The middle of an odd number of equal-length arrays, element by element: only comparisons (minimum and
    maximum), so the result is one of the values themselves, exactly what np.median picks. About three times
    quicker than np.median here, which sorts each column separately."""
    return _run(list(values), steps)[len(values) // 2]


class Separator:
    """Harmonic/percussive split of a magnitude spectrum, one frame at a time."""

    def __init__(self, time_frames: int = 9, freq_bins: int = 17):
        self.history: deque = deque(maxlen=time_frames)
        self.k = freq_bins
        self.time_steps = median_network(time_frames) if time_frames % 2 else None
        self.freq_median = SlidingMedian(freq_bins) if freq_bins > 2 and (freq_bins - 1) & (freq_bins - 2) == 0 else None

    def __call__(self, spec: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Returns (percussive power, harmonic power) per frequency bin."""
        self.history.append(spec)
        if len(self.history) == self.history.maxlen and self.time_steps is not None:
            harmonic = median_of(self.history, self.time_steps)            # steady over time
        else:
            harmonic = np.median(np.asarray(self.history), axis=0)        # the first few frames (an even count)
        half = self.k // 2
        padded = np.pad(spec, half, mode="edge")
        if self.freq_median is not None:
            percussive = self.freq_median(padded, len(spec))               # spread across frequency
        else:
            percussive = np.median(sliding_window_view(padded, self.k), axis=1)
        p2, h2 = percussive ** 2, harmonic ** 2
        mask = p2 / (p2 + h2 + 1e-12)                                     # soft mask, 0 = held note, 1 = hit
        power = spec ** 2
        return power * mask, power * (1.0 - mask)


class KeyFinder:
    """Key and major/minor from a slow chroma (the 12 notes' share of the sound over a few seconds)."""

    def __call__(self, chroma: np.ndarray) -> tuple[int, bool, float, float]:
        """Returns (key 0-11 from C, major?, mood -1 minor .. +1 major, confidence 0-1)."""
        c = np.asarray(chroma, dtype=float)
        if c.sum() <= 0:
            return 0, True, 0.0, 0.0
        c = c - c.mean()
        n = np.linalg.norm(c)
        if n == 0:
            return 0, True, 0.0, 0.0
        r = _PROFILES @ (c / n)                    # correlation with all 24 keys
        best = int(np.argmax(r))
        best_major, best_minor = float(r[:12].max()), float(r[12:].max())
        mood = max(-1.0, min(1.0, (best_major - best_minor) * 4.0))
        return best % 12, best < 12, mood, max(0.0, float(r[best]))


def lead_presence(harm_power: np.ndarray, freqs: np.ndarray) -> float:
    """0-1: how much of the held (harmonic) sound sits in the voice range (about 250 Hz to 3.5 kHz) as a
    clear, peaky line rather than a flat bed. Voices and lead instruments score high; pads and bass low."""
    total = float(harm_power.sum())
    if total <= 0:
        return 0.0
    band = (freqs >= 250) & (freqs <= 3500)
    part = harm_power[band]
    share = float(part.sum()) / total
    if part.size == 0 or part.mean() <= 0:
        return 0.0
    peaky = float(np.sqrt(part.max() / (part.mean() + 1e-12)))         # a clear line has strong peaks
    return max(0.0, min(1.0, share * min(1.0, peaky / 6.0)))


def pan(left_power: float, right_power: float) -> float:
    """-1 (all left) .. 0 (centre) .. +1 (all right)."""
    total = left_power + right_power
    return 0.0 if total <= 1e-12 else (right_power - left_power) / total


def key_name(key: int, major: bool) -> str:
    return f"{NOTE_NAMES[key % 12]} {'major' if major else 'minor'}"
