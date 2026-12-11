"""The made-up music the desk's tools and tests play when they need a song with no recording: generated, so it is the
same on every computer and nobody's copyright. tools/pi_bench.py plays it at real time; the reference show
(tests/reference.py) plays it frame by frame through the real desk."""
import numpy as np

from lightdesk.audio import RATE

BPM = 124
BAR = 4 * 60 / BPM          # seconds a bar
CYCLE = 32 * BAR            # one round of the song: 16 bars of groove, 8 of breakdown, 8 back in (~62 s)


def make_music(seconds: float) -> np.ndarray:
    """124 bpm: 16 bars of groove, 8 bars of breakdown (no kick), 8 bars back in, round again. Stereo, float32.
    Fixed seed: the same samples every run."""
    rng = np.random.default_rng(3)
    t = np.arange(int(seconds * RATE)) / RATE
    p = 60 / BPM
    beat = (t % p) / p
    bar = (t // (4 * p)).astype(int) % 32
    kick = np.where((bar < 16) | (bar >= 24), 1.0, 0.0) * np.sin(2 * np.pi * 55 * t) * np.exp(-9 * beat) * 0.4
    hats = 0.05 * rng.standard_normal(len(t)) * np.exp(-30 * ((t % (p / 2)) / (p / 2)))
    root = np.where((bar // 4) % 2 == 0, 1.0, 2 ** (5 / 12))           # the chord moves every 4 bars
    chord = sum(0.04 * np.sin(2 * np.pi * f * root * t) for f in (261.6, 329.6, 392.0))
    return np.stack([kick + chord + 0.4 * hats, kick + chord + hats], axis=1).astype(np.float32)
