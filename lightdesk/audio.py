"""The music listener: turns live sound into musical features for the lights.

It produces two things:
  * MusicState: a simple, slow "intensity" plus beat accents, for the music readout on the phone.
  * Features: the richer picture the Show engine uses. That's the bass, mids and highs (each scaled to
    the current song's own range), energy at three timescales (moment, phrase, section), and a
    predictive beat grid (see beats.py).

Audio comes from, in order of preference: a line input (the USB adapter fed from the receiver's TAPE
OUT: the exact music, in stereo) or the laptop's own output when something plays on it. The Pi never
opens its own output: with no line input it feeds silence, named "no input". There is no
microphone: it would only hear the room. Only levels and frequency bands are measured; the sound itself is never stored, except the line input
while "record tonight" is switched on (lightdesk/recording.py: opt-in, until the morning, capped on disk).
It runs while the house is on or a show is running.
"""
import functools
import logging
import math
import multiprocessing
import os
import signal
import sys
import threading
import time
from collections import deque
import warnings
from dataclasses import dataclass

import numpy as np

from .beats import BeatTracker
from .recording import LineRecorder
from .sensing import KeyFinder, Separator, key_name, lead_presence, pan

log = logging.getLogger("lightdesk")

RATE = 48000
BLOCK = 1024                      # ~21 ms per analysis step
BLOCK_SECONDS = BLOCK / RATE
SPECTRUM_EDGES = np.geomspace(40, 12000, 13)   # 12 bands, evenly spaced on a log scale, like hearing
LONG = 4096                       # ~85 ms: a longer look for reading notes and splitting drums from held
                                  # notes (11.7 Hz detail; notes near middle C are only ~15 Hz apart)
BANDS = {"all": (20, 8000), "bass": (30, 150), "mids": (150, 2000), "highs": (2000, 8000)}
SONG_MEMORY = 240.0               # seconds: loud moments and the song's average are remembered this long
LINE_QUIET = 3e-4                 # line input below this (about -70 dBFS) counts as nothing playing
RESCAN_SECONDS = 10.0             # look for a newly plugged-in line input this often
SONG_GAP = 1.5                    # seconds of silence after a while of music = a new song
SILENCE_DB = -62.0                # below this for a while = music has stopped
MAX_ACCENTS_PER_SECOND = 3.0      # beat accents obey the same 3-per-second safety limit as flashes

# Smoothing for MusicState's intensity, per response setting.
RESPONSE = {
    "slow":   {"phrase": 2.5, "section": 8.0, "rise": 0.20, "fall": 0.12},
    "medium": {"phrase": 1.2, "section": 4.0, "rise": 0.40, "fall": 0.25},
    "quick":  {"phrase": 0.5, "section": 2.0, "rise": 0.80, "fall": 0.50},
}


# Where each kind of hit is heard (Hz): the kick's thump, a transient's width, a snare's noise and air, other mid accents.
HIT_BANDS = {"kick": (40, 150), "wide": (150, 6000), "snare": (1500, 6000), "hat": (6000, 16000), "stab": (400, 1500)}


@functools.lru_cache(maxsize=8)
def _kit(n: int) -> dict:
    """What every block of n samples needs that never changes: its window, its frequencies and which of them
    each band covers. Made once (each block used to make them again)."""
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    onset = (freqs >= 30) & (freqs < 4000)
    tone = (freqs >= 60) & (freqs <= 8000)
    kit = {"window": np.hanning(n), "freqs": freqs, "onset": onset, "onset_weights": np.where(freqs[onset] < 400, 1.0, 0.4),
           "tone": tone, "tone_freqs": freqs[tone], "air": (freqs >= 6000) & (freqs < 16000),
           "hits": {name: (freqs >= lo) & (freqs < hi) for name, (lo, hi) in HIT_BANDS.items()},
           "bands": {name: (freqs >= lo) & (freqs < hi) for name, (lo, hi) in BANDS.items()}}
    for a in (kit["window"], freqs, onset, kit["onset_weights"], tone, kit["tone_freqs"], kit["air"], *kit["bands"].values(),
              *kit["hits"].values()):
        a.flags.writeable = False           # shared by every block: read only
    return kit


def ema_alpha(seconds: float) -> float:
    """Smoothing factor for an exponential moving average with this time constant."""
    return 1 - math.exp(-BLOCK_SECONDS / max(seconds, BLOCK_SECONDS))


class WobbleSense:
    """A sub-bass wobble: the low end swelling and dipping, read fresh every block, in two bands (30-80 Hz for
    a deep sub, 80-200 Hz for a growl); whichever swings more is the wobble. `level` (0-1) is where the swell
    is now, against the last ~2 bars' lowest and highest; `on` (0-1) is how much of a wobble there is: a deep
    swing of a held bass while the bass is really there (a quiet band's noise swings too, so the bass's
    share gates it; the kick swings the low end as well, but its power is percussive, so the held share
    gates it too)."""

    WINDOW = 3.4                      # seconds kept (~2 bars at 140 bpm)

    def __init__(self):
        n = int(self.WINDOW / BLOCK_SECONDS)
        self.hist = (deque(maxlen=n), deque(maxlen=n))
        self.level = 0.0
        self.on = 0.0
        self.held = 0.0
        self.rate = 0.0               # swings a beat of the chosen band (a wobble swings 2-4 times a beat)
        self.rate_peak = 0.0          # the same, rising at once and easing back over about a second

    @staticmethod
    def _swings(recent: list) -> int:
        """Crossings of the middle (with 1 dB of hysteresis, so noise doesn't count)."""
        mid = float(np.mean(recent))
        side, n = 0, 0
        for v in recent:
            s = 1 if v > mid + 1.0 else (-1 if v < mid - 1.0 else 0)
            if s and s != side:
                n += side != 0
                side = s
        return n

    def update(self, dbs: tuple, held_share: float, bass: float, period: float = 0.5) -> None:
        self.held += ema_alpha(0.4) * (held_share - self.held)
        best, x, rate = 0.0, 0.0, 0.0
        for h, db in zip(self.hist, dbs):
            h.append(db)
            if len(h) < 20:
                continue
            lo, hi = min(h), max(h)
            recent = list(h)[-len(h) // 2:]
            depth = min(1.0, max(0.0, (float(np.std(recent)) - 2.0) / 3.0))
            if depth >= best and hi - lo >= 3.0:
                best, x = depth, (db - lo) / (hi - lo)
                rate = self._swings(recent) / 2 / (len(recent) * BLOCK_SECONDS) * period
        self.level += (ema_alpha(0.02) if x > self.level else ema_alpha(0.05)) * (x - self.level)
        hold = min(1.0, max(0.0, (self.held - 0.35) / 0.3))
        there = min(1.0, max(0.0, (bass - 0.3) / 0.3))
        # A wobble that jumps from quarters to eighths is quick at once (the smoothed rate takes ~0.6 s to see it);
        # it eases back slowly, so a moment's noisy read can't flick the room's dip deep and shallow.
        self.rate_peak = rate if rate > self.rate_peak else self.rate_peak + ema_alpha(1.0) * (rate - self.rate_peak)
        self.rate += ema_alpha(0.6) * (rate - self.rate)
        # A wobble swings quicker than the beat; a bass pumping (or on the offbeat) swings about once a beat.
        quick = min(1.0, max(0.0, (self.rate - 1.15) / 0.35))
        self.on += ema_alpha(0.6) * (best * hold * there * quick - self.on)


class HitSense:
    """One kind of hit, heard as it happens: onsets in one frequency band, from the short block's spectrum
    (~21 ms). Log-compressed spectral flux against the last second's median, picked at its rise, with a
    refractory gap so one hit fires once. `t` is when the last one was heard, `strength` (0-1) how clear it
    was against the last second's flux, `rate` hits a second over ~2 s, `count` every hit so far."""

    def __init__(self, gap: float = 0.07, k: float = 1.8, floor: float = 0.01, min_strength: float = 0.15):
        self.gap, self.k, self.floor, self.min_strength = gap, k, floor, min_strength
        self.prev: np.ndarray | None = None
        self.flux: deque = deque(maxlen=int(1.0 / BLOCK_SECONDS))
        self.last = 0.0
        self.t = 0.0
        self.strength = 0.0
        self.rate = 0.0
        self.count = 0
        self.now = 0.0                # this block's flux against its threshold (0 when under), for others to read

    def flux_of(self, mag: np.ndarray) -> float:
        ls = np.log1p(100.0 * mag)
        flux = 0.0 if self.prev is None or len(self.prev) != len(ls) else float(np.clip(ls - self.prev, 0, None).mean())
        self.prev = ls
        return flux

    def update(self, mag: np.ndarray, t: float, veto: bool = False) -> bool:
        """Read one block's band; True when a hit fires on it. `veto` holds a hit back (it belongs to another
        kind) but still learns the flux."""
        flux = self.flux_of(mag)
        hist = self.flux
        hit = 0.0
        self.now = 0.0
        if len(hist) >= 10:
            med = float(np.median(hist))
            top = max(float(max(hist)), 1e-6)
            if flux > med * self.k + self.floor and flux >= self.last:
                self.now = min(1.0, (flux - med) / max(top - med, 1e-6))
                if t - self.t > self.gap and not veto:
                    hit = self.now
        hist.append(flux)
        self.last = flux
        fired = hit > self.min_strength
        if fired:
            self.t, self.strength = t, hit
            self.count += 1
        self.rate += ema_alpha(2.0) * ((1.0 / BLOCK_SECONDS if fired else 0.0) - self.rate)
        return fired


class HatSense(HitSense):
    """Hi-hats and other bright ticks: onsets in the air band (6-16 kHz)."""


class DrumSense:
    """The separate hits of a kit, heard live each ~21 ms block. A drum hit is a transient: most of the spectrum
    jumps at once (a growling bass or a chord moving shifts only some of it), so hits are found by how widely
    the spectrum rises (the share of 150 Hz-6 kHz bins that jumped), against the last second, picked at the
    rise. Each transient is then named:
      kick   the low end (40-150 Hz) swells by 2.5 dB or more in the next block (a kick's thump builds a block
             after its click, and a sidechained mix ducks just before it), so a kick is named ~21 ms late
             and dated back to its click
      snare  a snare or clap: among the loudest noise (1.5-6 kHz) cracks of the last two bars, and the air
             (6-16 kHz) jumps with it (a snare can land with a kick)
      stab   any other transient: a chop, a pluck, the wobble re-striking
    `any_t` is every transient as it is heard (no wait), so a light can start on the click and be told what
    it was a frame later. Hats and shakers are air-band ticks with no transient below (HatSense)."""

    RISE = 0.3                    # a bin "jumped" when its log magnitude rose this much in one block

    def __init__(self):
        self.kick, self.snare, self.stab = HitSense(gap=0.11), HitSense(gap=0.09), HitSense(gap=0.09)
        self.hat = HatSense()
        self.prev: np.ndarray | None = None
        self.prev_low = -120.0
        self.wide: deque = deque(maxlen=int(1.0 / BLOCK_SECONDS))
        self.cracks: deque = deque(maxlen=int(3.0 / BLOCK_SECONDS))   # (time, noise flux) of recent transients
        self.last = 0.0
        self.any_t, self.any_strength = 0.0, 0.0
        self.pending: tuple | None = None   # a transient waiting one block to hear whether the low end swells

    def _fire(self, s: HitSense, t: float, strength: float) -> bool:
        if t - s.t <= s.gap:
            return False
        s.t, s.strength, s.now = t, max(0.2, strength), strength
        s.count += 1
        return True

    def update(self, spec: np.ndarray, kit: dict, t: float) -> None:
        h = kit["hits"]
        ls = np.log1p(100.0 * spec)
        low_db = 10 * math.log10(float(np.sum(spec[h["kick"]] ** 2)) + 1e-12)
        jump, self.prev_low = low_db - self.prev_low, low_db
        fired = set()
        if self.prev is None or len(self.prev) != len(ls):
            self.prev = ls
            return
        d = ls - self.prev
        self.prev = ls
        if self.pending is not None:      # last block's transient: did the low end swell?
            pt, strength, crack = self.pending
            self.pending = None
            if jump >= 2.5 and float(np.clip(d[h["kick"]], 0, None).mean()) > 0.25 and self._fire(self.kick, pt, strength):
                fired.add("kick")
            elif not crack and self._fire(self.stab, pt, strength):
                fired.add("stab")
        up = d > self.RISE
        wide = float(up[h["wide"]].mean())
        hist = self.wide
        if len(hist) >= 10:
            med = float(np.median(hist))
            top = max(float(max(hist)), 1e-6)
            if wide > max(med * 1.6, med + 0.12, 0.3) and wide >= self.last and t - self.any_t > 0.07:
                strength = min(1.0, (wide - med) / max(top - med, 1e-6))
                self.any_t, self.any_strength = t, strength
                noise = float(np.clip(d[h["snare"]], 0, None).mean())
                loud = max((n for ct, n in self.cracks if t - ct < 3.0), default=0.0)
                self.cracks.append((t, noise))
                crack = noise >= 0.7 * loud and float(up[h["hat"]].mean()) > 0.35 and noise > 0.5
                if crack and self._fire(self.snare, t, strength):
                    fired.add("snare")
                self.pending = (t, strength, crack)
        hist.append(wide)
        self.last = wide
        for s, k in ((self.kick, "kick"), (self.snare, "snare"), (self.stab, "stab")):
            s.rate += ema_alpha(2.0) * ((1.0 / BLOCK_SECONDS if k in fired else 0.0) - s.rate)
        self.hat.update(spec[kit["air"]], t, veto=bool(fired) or self.pending is not None)


class RangeTracker:
    """Learns a signal's typical quiet and loud levels (in dB). Loud moments are remembered for `memory`
    seconds (about a song's length by default), so a long quiet passage doesn't become the new normal.
    Until it has heard anything, it assumes the music may get `headroom` dB louder than what it hears first."""

    def __init__(self, floor=-55.0, ceil=-25.0, min_range=12.0, memory=240.0, headroom=None):
        self.floor, self.ceil, self.min_range = floor, ceil, min_range
        self.memory, self.headroom = memory, headroom
        self.seeded = headroom is None

    def update(self, db: float) -> None:
        if not self.seeded:
            self.seeded = True
            self.ceil, self.floor = db + self.headroom, db - self.min_range
        up, down = ema_alpha(1.5), ema_alpha(self.memory)
        self.ceil += (up if db > self.ceil else down) * (db - self.ceil)
        self.floor += (up if db < self.floor else ema_alpha(self.memory / 2)) * (db - self.floor)
        if self.ceil - self.floor < self.min_range:
            self.floor = self.ceil - self.min_range

    def norm(self, db: float) -> float:
        return min(1.0, max(0.0, (db - self.floor) / (self.ceil - self.floor)))


@dataclass
class MusicState:
    active: bool = False
    source: str = ""              # "line in" | "laptop audio" | "no input" (the Pi, line unplugged) | ""
    level_db: float = -120.0
    intensity: float = 0.0        # 0-1, the slow musical energy
    beat: float = 0.0             # 0-1 accent envelope, decays after each beat
    bpm: float = 0.0
    silent: bool = True


@dataclass
class Features:
    active: bool = False
    t: float = 0.0                # when this was measured (time.monotonic clock)
    source: str = ""
    silent: bool = True
    bass: float = 0.0             # 0-1, each band scaled to this song's range, lightly smoothed
    mids: float = 0.0
    highs: float = 0.0
    energy: float = 0.0           # 0-1 overall, ~0.3 s
    phrase: float = 0.0           # ~3 s
    section: float = 0.0          # ~12 s
    bpm: float = 0.0
    beat_period: float = 0.5
    beat_anchor: float | None = None
    beat_confidence: float = 0.0
    downbeat_slot: int = 0
    chroma: tuple = (0.0,) * 12   # how strongly each of the 12 notes (C, C#, D ... B) is sounding, ~1.5 s
    change: float = 0.0           # 0-1: how much the harmony has just changed (chord/key movement)
    tone: float = 0.5             # 0-1: dark/bassy (0) to bright/airy (1), scaled to this song
    drive: float = 0.0            # 0-1: how much of the sound is kick and bass
    low_now: float = 0.0          # 0-1: drive's measure, fast (~0.12 s): the kick and bass right now
    air_db: float = -40.0         # dB: the air band's (6-16 kHz) share of the whole, ~0.4 s (risers, noise sweeps)
    loud_db: float = -60.0        # dB: overall loudness, not scaled to the song, ~0.3 s
    # Sensing that needs the clean line feed:
    perc: float = 0.0             # 0-1: drums and hits, scaled to the last few minutes
    harm: float = 0.0             # 0-1: held notes (vocals, keys, pads), scaled the same way
    perc_share: float = 0.0       # 0-1: hits' share of the sound right now
    lead: float = 0.0             # 0-1: a clear held line in the voice range (often a singer)
    key: str = ""                 # e.g. "A minor"
    mood: float = 0.0             # -1 minor .. +1 major, smoothed
    key_confidence: float = 0.0
    pan_bass: float = 0.0         # -1 left .. +1 right (0 when the input is mono)
    pan_mids: float = 0.0
    pan_highs: float = 0.0
    input_peak: float = -120.0    # dBFS: how close the input comes to distorting (0 = the limit)
    clipping: bool = False        # the input hit the limit in the last few seconds
    song: int = 0                 # goes up by one at each new song (after a silent gap)
    spectrum: tuple = (0.0,) * 12 # 0-1 per band, low to high (40 Hz-12 kHz), each scaled to the last few minutes
    wobble: float = 0.0           # 0-1: where a sub-bass wobble's swell is now (against the last ~2 bars)
    wobble_on: float = 0.0        # 0-1: how much of a wobble there is (a deep swing of a held bass)
    wobble_rate: float = 0.0      # the wobble's swings a beat (2 = twice a beat), smoothed over ~0.6 s
    wobble_rate_peak: float = 0.0  # ... rising at once, easing back over ~1 s (a wobble that jumps quicker shows here first)
    hat_t: float = 0.0            # when the last hi-hat (or other bright tick) was heard (monotonic clock)
    hat: float = 0.0              # 0-1: how clear that tick was
    hat_rate: float = 0.0         # ticks per second, over ~2 s (more drums coming in reads as more)
    kick_t: float = 0.0           # when the last kick (40-150 Hz thump) was heard
    kick: float = 0.0             # 0-1: how clear it was
    kick_rate: float = 0.0        # kicks per second, over ~2 s
    snare_t: float = 0.0          # when the last snare or clap was heard
    snare: float = 0.0
    snare_rate: float = 0.0
    stab_t: float = 0.0           # when the last other mid accent (chord stab, chop, pluck) was heard
    stab: float = 0.0


class Listener:
    def __init__(self):
        self.state = MusicState()
        self.features = Features()
        self.band = "all"
        self.response = "slow"
        self.sensitivity = 0.5
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.on_update = None             # called with (features, state) after every block (ListenerProcess)
        self._reset()

    def _reset(self) -> None:
        self.ranges = {name: RangeTracker(memory=SONG_MEMORY, headroom=6.0) for name in BANDS}
        # Drive: how much of the sound is kick and bass (the low end's share of the whole, so the volume
        # doesn't matter). Vocals and piano score low however loud they are; a drop scores high.
        self.drive = 0.0
        self.low_now, self.air_db, self.loud_db = 0.0, -40.0, -60.0
        self.wob, self.drums = WobbleSense(), DrumSense()
        self.hats = self.drums.hat
        self.phrase = self.section = 0.0
        self.intensity = 0.0
        self.prev_spec = None
        self.beat_env = self.beat_peak = 0.0
        self.last_accent = 0.0
        self.quiet_for = 0.0
        self.noise_floor = SILENCE_DB             # the input's own noise, learned (WLED calls this squelch)
        self.recent = {}                          # last three readings per band, for the spike limiter
        self.last_source = ""
        self.tracker = BeatTracker()
        self.smooth = {"bass": 0.0, "mids": 0.0, "highs": 0.0, "energy": 0.0, "phrase": 0.0, "section": 0.0}
        self.blocks = 0
        self.clock_anchor = None
        self.chroma = np.zeros(12)
        self.chroma_slow = np.zeros(12)
        self.change = 0.0
        self.tone_range = RangeTracker(floor=6.0, ceil=8.0, min_range=0.6)   # log2 of centroid (Hz)
        self.tone = 0.5
        self.separator = Separator()
        self.long_buf = np.zeros(LONG, dtype=np.float32)
        self.long_window = np.hanning(LONG)
        self.long_freqs = np.fft.rfftfreq(LONG, 1 / RATE)
        note_band = (self.long_freqs >= 80) & (self.long_freqs <= 2000)
        self.long_pc = (note_band, np.round(69 + 12 * np.log2(self.long_freqs[note_band] / 440.0)).astype(int) % 12)
        self.keys = KeyFinder()
        self.split_ranges = {k: RangeTracker(memory=SONG_MEMORY, headroom=6.0) for k in ("perc", "harm")}
        self.split = {"perc": 0.0, "harm": 0.0, "share": 0.0, "lead": 0.0}
        self.mood = 0.0
        self.pans = {"bass": 0.0, "mids": 0.0, "highs": 0.0}
        self.peak_db = -120.0
        self.clip_until = 0.0
        self.music_for = 0.0
        self.song = 0
        self.spec_ranges = [RangeTracker(memory=SONG_MEMORY, headroom=6.0) for _ in range(12)]
        self.spec = np.zeros(12)
        lf = np.fft.rfftfreq(LONG, 1 / RATE)
        self.spec_bins = [(lf >= lo) & (lf < hi) for lo, hi in zip(SPECTRUM_EDGES[:-1], SPECTRUM_EDGES[1:])]
        self.long_low = (lf >= 30) & (lf < 150)
        self.db_body = ((lf >= 150) & (lf < 500)) | ((lf >= 1500) & (lf < 6000))
        self.db_bins = self.long_low | ((lf >= 6000) & (lf < 16000))     # the downbeat's flux: the kick and the air
        self.db_low = self.long_low[self.db_bins]
        self.db_prev = None
        self.long_all = (lf >= 20) & (lf < 8000)
        self.long_air = (lf >= 6000) & (lf < 16000)
        self.wob_bins = ((lf >= 30) & (lf < 200), (lf >= 30) & (lf < 80), (lf >= 80) & (lf < 200))
        self.long_wide = (lf >= 20) & (lf < 16000)

    # --- control ---------------------------------------------------------------------------------

    def configure(self, band: str, response: str, sensitivity: float) -> None:
        with self._lock:
            self.band = band if band in BANDS else "all"
            self.response = response if response in RESPONSE else "slow"
            self.sensitivity = max(0.0, min(1.0, float(sensitivity)))

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            if not self._stop.is_set():
                return                      # already listening
            self._thread.join(timeout=2.0)  # it was just told to stop; let it finish first
            if self._thread.is_alive():
                # Still busy (opening a device can take a while): let it carry on listening rather than start a
                # second listener beside it, which would share and scramble its measurements.
                self._stop.clear()
                return
        self._stop.clear()
        self._reset()
        self._thread = threading.Thread(target=self._run, name="music-listener", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.state = MusicState()
        self.features = Features()

    # --- capture -----------------------------------------------------------------------------------

    def _run(self) -> None:
        import soundcard as sc
        if hasattr(sc, "SoundcardRuntimeWarning"):      # Windows only: "data discontinuity" chatter
            warnings.filterwarnings("ignore", category=sc.SoundcardRuntimeWarning)
        log.info("Music listener started")
        from contextlib import ExitStack
        failures = 0
        while not self._stop.is_set():
            try:
                # Windows sometimes drops this thread's connection to its audio system (error 0x800401F0,
                # "not initialised"), and every retry fails the same way until it's made again. Making it
                # again is harmless when it's already there.
                if failures and sys.platform == "win32":
                    import ctypes
                    ctypes.windll.ole32.CoInitializeEx(None, 0)
                line_dev = find_line_input(sc)
                if line_dev is not None:
                    log.info("Listening to the line input: %s", line_dev.name)
                with ExitStack() as stack:
                    line_rec = stack.enter_context(line_dev.recorder(samplerate=RATE, channels=2, blocksize=BLOCK)) \
                        if line_dev is not None else None
                    # The laptop's own output is an extra, and only off the Pi: the Pi plays nothing, so its own
                    # output would only ever be silence. The line input must work without it.
                    loop_rec = None if ON_A_PI else _optional_recorder(
                        stack, lambda: sc.get_microphone(sc.default_speaker().name, include_loopback=True),
                        line_rec is not None)
                    next_scan = time.monotonic() + RESCAN_SECONDS
                    if failures:
                        log.info("Music listener working again after %d tries", failures)
                    failures = 0
                    tape = LineRecorder()
                    due = time.monotonic()                     # (pacing for the no-input silence below)
                    while not self._stop.is_set():
                        line = line_rec.record(numframes=BLOCK) if line_rec is not None else None
                        if line is not None:
                            tape.write(time.monotonic(), line)
                        loop = loop_rec.record(numframes=BLOCK)[:, 0] if loop_rec is not None else None
                        if line is not None and np.sqrt(np.mean(line ** 2)) > LINE_QUIET:
                            stereo = line if line.ndim == 2 and line.shape[1] >= 2 else None
                            self._analyse(line.mean(axis=1) if line.ndim == 2 else line, "line in", stereo)
                        elif loop is not None and np.sqrt(np.mean(loop ** 2)) > 1e-4:
                            self._analyse(loop, "laptop audio")       # something playing on the laptop
                        elif line is not None:
                            # The line input is plugged in but quiet: that's silence.
                            stereo = line if line.ndim == 2 and line.shape[1] >= 2 else None
                            self._analyse(line.mean(axis=1) if line.ndim == 2 else line, "line in", stereo)
                        elif loop is not None:
                            self._analyse(loop, "laptop audio")   # quiet
                        else:
                            # The Pi with its line input unplugged: silence, at the music's pace, until it's back.
                            # (Paced to a fixed deadline, so the block clock in _audio_time keeps real time.)
                            self._analyse(np.zeros(BLOCK, dtype=np.float32), "no input")
                            due = max(due + BLOCK_SECONDS, time.monotonic() - 1.0)
                            self._stop.wait(max(0.0, due - time.monotonic()))
                        if time.monotonic() > next_scan:
                            next_scan = time.monotonic() + RESCAN_SECONDS
                            found = find_line_input(sc)
                            if (found is None) != (line_dev is None):
                                break                                   # plugged in or out: reopen
            except Exception as e:  # noqa: BLE001 — devices come and go; keep listening
                failures += 1
                if failures == 1 or failures % 30 == 0:   # say so once, then now and then, not every 2 s
                    log.warning("Music listener problem (%s); retrying (%d tries)", e, failures)
                self._stop.wait(2.0)
        log.info("Music listener stopped")

    def _audio_time(self) -> float:
        """A steady timestamp for this block. Audio arrives in bursts, so wall-clock arrival time jitters."""
        now = time.monotonic()
        self.blocks += 1
        ideal = now - self.blocks * BLOCK_SECONDS
        if self.clock_anchor is None:
            self.clock_anchor = ideal
        else:
            self.clock_anchor += 0.02 * (ideal - self.clock_anchor)
        return self.clock_anchor + self.blocks * BLOCK_SECONDS

    # --- analysis ----------------------------------------------------------------------------------

    def _analyse(self, x: np.ndarray, source: str, stereo: np.ndarray | None = None) -> None:
        with self._lock:
            band, resp, sens = self.band, RESPONSE[self.response], self.sensitivity
        t = self._audio_time()
        kit = _kit(len(x))
        spec = np.abs(np.fft.rfft(x * kit["window"]))
        dbs = {}
        for name in BANDS:
            sel = kit["bands"][name]
            dbs[name] = 10 * math.log10(float(np.mean(spec[sel] ** 2)) + 1e-12) - 20

        # Noise floor: the quietest the input has been lately, creeping up slowly (0.05 dB a second) so it
        # follows the input's own hum and hiss as it changes. Sound within 6 dB of it is that noise, not music.
        self.noise_floor = min(dbs["all"], self.noise_floor + 0.05 * BLOCK_SECONDS)
        if source != self.last_source:                  # a different input has its own noise: relearn it
            self.last_source, self.noise_floor = source, SILENCE_DB
        silent_now = dbs["all"] < max(SILENCE_DB, self.noise_floor + 6.0)
        self.quiet_for = self.quiet_for + BLOCK_SECONDS if silent_now else 0.0
        silent = self.quiet_for > 3.0
        if not silent:
            for name in BANDS:
                self.ranges[name].update(dbs[name])
        norms = {name: (0.0 if silent else self.ranges[name].norm(dbs[name])) for name in BANDS}
        # Spike limiter: the middle of the last three readings, so a single 20 ms click is ignored while drum
        # hits, which last longer, still come through (21 ms later). Made for the old microphone; the line feed
        # has no clicks, but dropping it makes every hit 21 ms sooner, so it stays until that's been seen.
        for name in norms:
            r = (self.recent.get(name, []) + [norms[name]])[-3:]
            self.recent[name] = r
            norms[name] = sorted(r)[len(r) // 2]

        # --- Show features: bands and energy at three timescales -----------------------------
        s = self.smooth
        for name in ("bass", "mids", "highs"):
            s[name] += ema_alpha(0.06) * (norms[name] - s[name])
        s["energy"] += ema_alpha(0.3) * (norms["all"] - s["energy"])

        # Onset strength from the bass and low mids (kick, snare body), for beats.
        # Log-compressed spectral flux (robust to loudness): bass/low-mids for kicks, plus a little of the
        # upper mids for snares and claps.
        logspec = np.log1p(100.0 * spec[kit["onset"]])
        weights = kit["onset_weights"]
        flux = 0.0 if self.prev_spec is None else float(np.sum(weights * np.clip(logspec - self.prev_spec, 0, None)))
        self.prev_spec = logspec
        self.long_buf = np.concatenate([self.long_buf[len(x):], x.astype(np.float32)])[-LONG:]
        long_spec = np.abs(np.fft.rfft(self.long_buf * self.long_window))
        onset = False if silent else self.tracker.update(t, flux, norms["bass"], self._downbeat_bands(long_spec))
        if not silent:
            # The low end's share of the whole, from the long window so low chord notes (above 150 Hz)
            # aren't mistaken for bass. dB; about -25 with no kick or bass, near 0 in a drop.
            lp = long_spec ** 2
            low_share = 10 * math.log10((float(lp[self.long_low].sum()) + 1e-12)
                                        / (float(lp[self.long_all].sum()) + 1e-12))
            low = min(1.0, max(0.0, (low_share + 22.0) / 18.0))
            self.drive += ema_alpha(3.0) * (low - self.drive)
            # Fast, unscaled readings for hearing builds and drops: the kick and bass right now (a drop
            # slams it back), the air band's share (risers and noise sweeps climb in a build), loudness.
            self.low_now += ema_alpha(0.12) * (low - self.low_now)
            air_share = 10 * math.log10((float(lp[self.long_air].sum()) + 1e-12)
                                        / (float(lp[self.long_wide].sum()) + 1e-12))
            self.air_db += ema_alpha(0.4) * (air_share - self.air_db)
            self.loud_db += ema_alpha(0.3) * (dbs["all"] - self.loud_db)
            self.drums.update(spec, kit, t)
        # Song energy for the show: loudness (against the song's memory) and drive together.
        energy_now = 0.0 if silent else 0.55 * norms["all"] + 0.45 * self.drive ** 1.5
        s["phrase"] += ema_alpha(3.0) * (energy_now - s["phrase"])
        s["section"] += ema_alpha(12.0) * (energy_now - s["section"])

        # Harmony: fold the spectrum (80 Hz-2 kHz) onto the 12 musical notes. Smoothed over ~1.5 s so
        # it follows chords and key, not individual drum hits.
        note_band, pcs = self.long_pc
        energy = long_spec[note_band] ** 2
        frame = np.bincount(pcs, weights=energy, minlength=12)
        if frame.sum() > 0 and not silent:
            frame = frame / frame.sum()
            self.chroma += ema_alpha(1.5) * (frame - self.chroma)
            self.chroma_slow += ema_alpha(6.0) * (frame - self.chroma_slow)
            # Harmonic change: the current harmony versus the last few seconds (cosine distance).
            a, b = self.chroma, self.chroma_slow
            denom = float(np.linalg.norm(a) * np.linalg.norm(b)) or 1.0
            self.change += ema_alpha(0.5) * ((1 - float(a @ b) / denom) * 8.0 - self.change)
        # Tone: spectral centroid, on a log scale, scaled to this song.
        mag = spec[kit["tone"]]
        if mag.sum() > 0 and not silent:
            cf = kit["tone_freqs"]
            centroid = math.log2(float((cf * mag).sum() / mag.sum()))
            self.tone_range.update(centroid)
            self.tone += ema_alpha(0.8) * (self.tone_range.norm(centroid) - self.tone)
        self._sense(x, long_spec, self.long_freqs, silent, stereo, t)
        tr, sp = self.tracker, self.split
        key, major, _, key_conf = self.keys(self.chroma_slow)
        self.features = Features(
            active=True, t=t, source=source, silent=silent, bass=s["bass"], mids=s["mids"], highs=s["highs"],
            energy=s["energy"], phrase=s["phrase"], section=s["section"], bpm=tr.bpm, beat_period=tr.period,
            beat_anchor=tr.anchor, beat_confidence=tr.confidence, downbeat_slot=tr.downbeat_slot,
            chroma=tuple(float(x) for x in self.chroma), change=min(1.0, self.change), tone=self.tone,
            drive=self.drive, low_now=self.low_now, air_db=self.air_db, loud_db=self.loud_db, perc=sp["perc"], harm=sp["harm"], perc_share=sp["share"], lead=sp["lead"],
            key=key_name(key, major) if key_conf > 0.3 else "", mood=self.mood, key_confidence=key_conf,
            pan_bass=self.pans["bass"], pan_mids=self.pans["mids"], pan_highs=self.pans["highs"],
            input_peak=self.peak_db, clipping=t < self.clip_until, song=self.song,
            spectrum=tuple(float(v) for v in self.spec), wobble=self.wob.level, wobble_on=self.wob.on, wobble_rate=self.wob.rate,
            wobble_rate_peak=self.wob.rate_peak,
            hat_t=self.hats.t, hat=self.hats.strength, hat_rate=self.hats.rate,
            kick_t=self.drums.kick.t, kick=self.drums.kick.strength, kick_rate=self.drums.kick.rate,
            snare_t=self.drums.snare.t, snare=self.drums.snare.strength, snare_rate=self.drums.snare.rate,
            stab_t=self.drums.stab.t, stab=self.drums.stab.strength)

        # --- MusicState: one smoothed intensity plus accents -----------------
        norm = norms[band] ** (1.6 - 1.2 * sens)
        self.phrase += ema_alpha(resp["phrase"]) * (norm - self.phrase)
        self.section += ema_alpha(resp["section"]) * (norm - self.section)
        target = 0.5 if silent else 0.55 * self.section + 0.45 * self.phrase
        diff = target - self.intensity
        if abs(diff) > 0.02:
            step = (resp["rise"] if diff > 0 else resp["fall"]) * BLOCK_SECONDS
            self.intensity += max(-step, min(step, diff))
        if onset and t - self.last_accent >= 1 / MAX_ACCENTS_PER_SECOND:
            self.last_accent = t
            self.beat_peak = 1.0
        self.beat_peak *= math.exp(-BLOCK_SECONDS / 0.22)
        self.beat_env += ema_alpha(0.05) * (self.beat_peak - self.beat_env)
        self.state = MusicState(True, source, dbs["all"], self.intensity, self.beat_env, tr.bpm, silent)
        if self.on_update is not None:
            self.on_update(self.features, self.state)


    def _downbeat_bands(self, long_spec: np.ndarray) -> np.ndarray:
        """What the downbeat finder (beats.DownbeatFinder) hears each step, from the long window: the kick's flux (the
        rise in the bass bins), the energy of the bass, of the snare and body (150-500 Hz and 1.5-6 kHz) and of the
        notes (80 Hz-2 kHz), and the air's flux (6-16 kHz: cymbals and crashes)."""
        sel = self.db_bins
        logs = np.log1p(100.0 * long_spec[sel])
        rise = np.zeros_like(logs) if self.db_prev is None else np.clip(logs - self.db_prev, 0, None)
        self.db_prev = logs
        p = long_spec ** 2
        return np.array([float(rise[self.db_low].sum()), float(p[self.long_low].sum()), float(p[self.db_body].sum()),
                         float(p[self.long_pc[0]].sum()), float(rise[~self.db_low].sum())])

    def _sense(self, x: np.ndarray, spec: np.ndarray, freqs: np.ndarray, silent: bool,
               stereo: np.ndarray | None, t: float) -> None:
        """The newer sensing: drums versus held notes, the lead line, mood, left/right, level, songs."""
        # Input level: how close the signal comes to distorting.
        peak = float(np.max(np.abs(x))) if len(x) else 0.0
        peak_db = 20 * math.log10(peak + 1e-12)
        self.peak_db = peak_db if peak_db > self.peak_db else self.peak_db + ema_alpha(3.0) * (peak_db - self.peak_db)
        if peak > 0.98:
            self.clip_until = t + 3.0
        # Songs: a silent gap after a while of music starts a new one.
        if silent or self.quiet_for > SONG_GAP:
            if self.music_for > 20.0 and self.quiet_for > SONG_GAP:
                self.song += 1
                self.music_for = 0.0
                self.tracker.downbeat.new_song()          # a new song's beat 1 is found afresh
        else:
            self.music_for += BLOCK_SECONDS
        if silent:
            return
        # The 12-band spectrum: quick to rise, a quarter of a second to fall back.
        power = spec ** 2
        for k, sel in enumerate(self.spec_bins):
            db = 10 * math.log10(float(power[sel].mean()) + 1e-12) if sel.any() else -120.0
            self.spec_ranges[k].update(db)
            x = self.spec_ranges[k].norm(db)
            self.spec[k] += (ema_alpha(0.03) if x > self.spec[k] else ema_alpha(0.25)) * (x - self.spec[k])
        # Drums versus held notes.
        perc_p, harm_p = self.separator(spec)
        sp = self.split
        for name, pw in (("perc", perc_p), ("harm", harm_p)):
            db = 10 * math.log10(float(pw.sum()) + 1e-12)
            self.split_ranges[name].update(db)
            sp[name] += ema_alpha(0.08) * (self.split_ranges[name].norm(db) - sp[name])
        total = float(perc_p.sum() + harm_p.sum())
        sp["share"] += ema_alpha(0.3) * ((float(perc_p.sum()) / total if total > 0 else 0.0) - sp["share"])
        sp["lead"] += ema_alpha(0.5) * (lead_presence(harm_p, freqs) - sp["lead"])
        # The wobble: the low end's swing, gated by how much of it is held bass (not the kick's thump).
        lo, sub, growl = self.wob_bins
        low_p, low_h = float(perc_p[lo].sum()), float(harm_p[lo].sum())
        self.wob.update((10 * math.log10(float(power[sub].sum()) + 1e-12), 10 * math.log10(float(power[growl].sum()) + 1e-12)),
                        low_h / (low_p + low_h) if low_p + low_h > 0 else 0.0, self.low_now, self.tracker.period)
        # Mood from the key, slowly (major lighter, minor deeper).
        _, _, mood, conf = self.keys(self.chroma_slow)
        self.mood += ema_alpha(4.0) * (mood * min(1.0, conf / 0.5) - self.mood)
        # Left and right, per band, when the input is stereo.
        if stereo is not None:
            kit = _kit(stereo.shape[0])
            ls = np.abs(np.fft.rfft(stereo[:, 0] * kit["window"])) ** 2
            rs = np.abs(np.fft.rfft(stereo[:, 1] * kit["window"])) ** 2
            for name in ("bass", "mids", "highs"):
                sel = kit["bands"][name]
                self.pans[name] += ema_alpha(0.25) * (pan(float(ls[sel].sum()), float(rs[sel].sum())) - self.pans[name])


def _on_a_pi() -> bool:
    """Whether this is the Raspberry Pi (its board says so in the device tree)."""
    try:
        with open("/proc/device-tree/model", "rb") as f:
            return b"Raspberry Pi" in f.read()
    except OSError:
        return False


ON_A_PI = _on_a_pi()


def _optional_recorder(stack, device, may_fail: bool):
    """A recorder for device() (a function giving the device), opened in the stack. If may_fail, a device that
    isn't there or won't open gives None instead of an error."""
    try:
        return stack.enter_context(device().recorder(samplerate=RATE, channels=1, blocksize=BLOCK))
    except Exception as e:  # noqa: BLE001 — soundcard raises many kinds; any means "not available"
        if not may_fail:
            raise
        log.debug("Optional sound input not available (%s)", e)
        return None


def find_line_input(sc):
    """The USB line input (the Behringer UCA202/UCA222 shows up as "USB Audio CODEC" on Windows, and as
    "USB Audio CODEC Analog Stereo" or "PCM2902 Audio Codec Analog Stereo" on Linux), if plugged in.
    The device name can be pinned with the LIGHTDESK_LINE_INPUT environment variable."""
    import os
    wanted = os.environ.get("LIGHTDESK_LINE_INPUT", "").lower()
    for m in sc.all_microphones(include_loopback=False):
        name = " ".join(m.name.lower().split())          # Windows writes "USB AUDIO  CODEC" with two spaces
        if (wanted and wanted in name) or (not wanted and ("audio codec" in name or name.startswith("line"))):
            return m
    return None


# --- The listener in its own process ------------------------------------------------------------------
# Python runs one thread at a time, so a listener thread and the desk shared one core: on a Raspberry Pi 3 that
# core was full, the listener fell up to half a second behind and the light bar dropped frames. In its own
# process it has a core to itself. It hands each block's readings to the desk straight away, over a pipe (well
# under a millisecond). It lets go of the sound card and ends by itself the moment the desk goes, however the
# desk ends (closed, crashed or killed): it is always waiting on the desk's end of a pipe, and a pipe whose other
# end has gone reads as finished.

class ListenerProcess:
    """The same controls and readings as Listener (start, stop, configure, features, state), with the listening
    done in a child process. The child is started the first time the desk listens and kept until the desk
    closes; between start and stop it holds the sound card, otherwise it lets it go."""
    RESTART_SECONDS = 2.0

    def __init__(self, capture=None):
        self.state = MusicState()
        self.features = Features()
        self.capture = capture          # for tests and the bench: run in the child in place of the sound card
        self.delays: list[float] = []   # seconds from the child sending a block's readings to the desk having them
        self._settings = ("all", "slow", 0.5)
        self._lock = threading.Lock()
        self._proc = None
        self._cmd = None
        self._session = 0               # readings from before the latest start or stop are dropped
        self._want = False
        self._closed = False
        self._failures = 0              # child processes in a row that ended within a minute of starting
        self._started = 0.0

    def configure(self, band: str, response: str, sensitivity: float) -> None:
        with self._lock:
            self._settings = (band if band in BANDS else "all", response if response in RESPONSE else "slow",
                              max(0.0, min(1.0, float(sensitivity))))
            self._tell("configure", *self._settings)

    def start(self) -> None:
        with self._lock:
            if self._want or self._closed:
                return                      # already listening
            self._want = True
            self._session += 1
            self._ensure()
            self._tell("start", self._session)

    def stop(self) -> None:
        with self._lock:
            self._want = False
            self._session += 1
            self._tell("stop")
            self.state = MusicState()
            self.features = Features()

    def close(self) -> None:
        """End the child (when the desk stops). It ends by itself as well if the desk goes without saying so."""
        with self._lock:
            self._closed, self._want = True, False
            proc = self._proc
            self._tell("close")
        if proc is not None:
            proc.join(timeout=3.0)
            if proc.is_alive():
                proc.kill()              # (it ignores a polite stop: see _child_main)
        with self._lock:
            self._closed = False         # listening again later starts a new one
            self.state, self.features = MusicState(), Features()

    @property
    def pid(self) -> int | None:
        proc = self._proc
        return proc.pid if proc is not None else None

    def _ensure(self) -> None:
        if self._proc is not None and self._proc.is_alive():
            return
        ctx = multiprocessing.get_context("spawn")     # a fresh Python, the same on Windows and Linux
        cmd_child, cmd = ctx.Pipe(duplex=False)
        upd, upd_child = ctx.Pipe(duplex=False)
        proc = ctx.Process(target=_child_main, args=(cmd_child, upd_child, self.capture, self._settings),
                           name="music-listener", daemon=True)
        proc.start()
        self._started = time.monotonic()
        cmd_child.close()            # only the child holds its ends, so either side going reads as the end
        upd_child.close()
        self._proc, self._cmd = proc, cmd
        threading.Thread(target=self._read, args=(proc, upd), name="music-listener-reader", daemon=True).start()

    def _tell(self, *msg) -> None:
        if self._cmd is not None:
            try:
                self._cmd.send(msg)
            except (OSError, ValueError):
                pass                 # the child has gone; the reader starts a new one

    def _read(self, proc, conn) -> None:
        delays = self.delays
        while True:
            try:
                msg = conn.recv()
            except (EOFError, OSError):
                break
            if msg[0] == "f":
                _, session, sent, features, state = msg
                with self._lock:             # (a stop in between mustn't be undone by a reading from before it)
                    if not (session == self._session and self._want):
                        continue
                    self.features, self.state = features, state
                delays.append(time.monotonic() - sent)
                if len(delays) > 2000:
                    del delays[:1000]
            elif msg[0] == "log":
                log.log(msg[1], "%s", msg[2])
        conn.close()
        with self._lock:
            if self._proc is not proc:
                return
            self._proc = self._cmd = None
            again = self._want and not self._closed
            self.state, self.features = MusicState(), Features()
        if again:
            # A crash in the sound system mustn't leave the room deaf: start another. One that keeps failing
            # straight away is tried less and less often (up to once a minute), and said once in a while.
            proc.join(timeout=1.0)
            self._failures = self._failures + 1 if time.monotonic() - self._started < 60 else 1
            if self._failures == 1 or self._failures % 10 == 0:
                log.warning("Music listener ended unexpectedly (exit %s); starting it again (%d tries)",
                            proc.exitcode, self._failures)
            time.sleep(min(60.0, self.RESTART_SECONDS * 2 ** (self._failures - 1)))
            with self._lock:
                if self._want and not self._closed and self._proc is None:
                    self._session += 1
                    self._ensure()
                    self._tell("start", self._session)


def _child_main(cmd, upd, capture, settings) -> None:
    """The listener process: listens while told to, sends each block's readings back, and ends with the desk."""
    send_lock = threading.Lock()

    def send(msg) -> None:
        with send_lock:
            try:
                upd.send(msg)
            except (OSError, EOFError, ValueError):
                os._exit(0)              # the desk has gone

    class Forward(logging.Handler):
        def emit(self, record):
            send(("log", record.levelno, record.getMessage()))

    # The desk ends this process (closing, or its end of the pipe going), never a signal. On the Pi, systemd stops
    # the desk by signalling every process of the service at once, and Ctrl+C reaches both in a console: a listener
    # that died first looked like a crash, so the desk started another one while it was shutting down.
    ignore_stop_signals()
    root = logging.getLogger()
    root.handlers[:] = [Forward()]
    root.setLevel(logging.INFO)
    try:
        lst = Listener()
        lst.configure(*settings)
        if capture is not None:
            lst._run = lambda: capture(lst)
        session = [0]
        lst.on_update = lambda f, s: send(("f", session[0], time.monotonic(), f, s))
        while True:
            try:
                what, *args = cmd.recv()
            except (EOFError, OSError):
                break                    # the desk has gone (closed, crashed or killed)
            if what == "start":
                session[0] = args[0]
                lst.start()
            elif what == "stop":
                lst.stop()
            elif what == "configure":
                lst.configure(*args)
            elif what == "close":
                break
        lst.stop()
    except Exception as e:  # noqa: BLE001 — tell the desk why, then end; it starts a new one
        log.exception("Music listener process failed (%s)", e)
    os._exit(0)                          # at once: the capture thread may be waiting on the sound card


def ignore_stop_signals() -> None:
    for name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, signal.SIG_IGN)
            except (OSError, ValueError):
                pass


# The desk's listener. LIGHTDESK_LISTENER=thread keeps it in the desk's own process (as it was before 18 Oct 2026).
listener = Listener() if os.environ.get("LIGHTDESK_LISTENER") == "thread" else ListenerProcess()
