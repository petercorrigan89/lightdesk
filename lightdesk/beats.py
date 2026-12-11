"""Predictive beat tracking: find the tempo, lock onto the beat, and say where the next beats will be.

Live audio can't see the future, but music is regular. Once the tempo and phase are locked, the
next beat can be predicted, so the lights can be triggered slightly early and land on the beat even
though the bulbs take about a tenth of a second to respond.

Method (standard real-time approach):
  1. Onset strength: how sharply the low/mid spectrum rises at each step (spectral flux).
  2. Tempo: autocorrelation of the last ~8 s of onset strength, scored for each beat length at 1, 2, 3 and 4 beats
     apart (a comb), with a gentle preference for the common 90-140 BPM range, and resistance to flipping between
     half and double tempo. (Reading the comb's harmonics within their own rounding, 27 Nov 2026: tempo right
     68% -> 91% of the time on 9 of Peter's tracks, 70% -> 86% on 34 others; mostly x1.5 errors gone.)
  3. Phase: a beat grid (anchor time + period). Each detected onset near a predicted beat nudges
     the grid (a phase-locked loop). Missed beats don't matter, because the grid keeps running.
  4. Confidence: how many recent predicted beats really had an onset. Low confidence (ambient
     music, speech) lets the light show lean on energy instead of beats.
  5. Downbeat (beat 1 of the bar): DownbeatFinder. Songs change on beat 1 (a new layer, a drop, the next phrase
     all come in there) and the kick tends to land hardest there. For each of the 4 places in the bar it keeps a
     running average of the kick and of the beat-to-beat jump in the sound; each is scaled 0-1 across the places,
     the two are added, and the top place is beat 1. (Measured 27 Nov 2026 on 13 of Peter's tracks against
     rekordbox's grids, on rekordbox's beats: right 82% of the time, against 58% for the earlier vote on big
     jumps with a light kick lean, and 23% for the bass alone. Live, on the tracker's own beats, it is right
     46% of the time on those 13, most misses being stretches where the tracker's tempo or phase is wrong;
     starting the evidence again on a tempo switch took 30 other tracks from 50% to 65%.)
"""
import math

import numpy as np

STEP = 1024 / 48000          # analysis step, seconds
HISTORY = int(8.0 / STEP)    # ~8 s of onset strength for tempo
DEFAULT_BEAT = 0.5           # seconds per beat before any steady beat has been heard (120 bpm): cues, engine, house
MIN_BPM, MAX_BPM = 70.0, 180.0
FOLD_LO, FOLD_HI = 80.0, 160.0   # tempos outside this are shown and used at half or double speed
BAR_MEMORY = 256             # beats the per-place averages remember (about 2 minutes at 125): 64 was worse, 512 alike
SWITCH_MARGIN = 0.25         # score (0-2) a new place needs over the current one before beat 1 moves (no flip-flopping)
HARMONICS = 4                # tempo evidence: the onsets' self-similarity 1, 2, 3 and 4 beats apart, weighted equally
PULSE_MIN = 0.02             # average of that evidence below this: no clear pulse (ambient, speech)
TEMPO_SWITCH = 0.04          # a beat-length change bigger than this is a tempo switch (drift moves it 1.5% at most, a
                             # switch at least 6%): beat 1's evidence starts again


# The tempo comb's fixed parts (BeatTracker._update_tempo), worked out once: the lags (in steps) a beat can be, the
# gentle pull towards 120 BPM for each, and where each harmonic of each lag is read.
_LAGS = np.arange(int(np.floor(60 / MAX_BPM / STEP)), int(np.ceil(60 / MIN_BPM / STEP)) + 1)
_PRIOR = np.exp(-0.5 * np.log2(60 / (_LAGS * STEP) / 120.0) ** 2)
_COMB_SPOTS = [[m * _LAGS + d for d in range(-(m // 2), m // 2 + 1)] for m in range(1, HARMONICS + 1)]
# The farthest spot read (4 beats of the slowest tempo) sits inside the shortest history a tempo check runs on.
assert max(int(spots[-1][-1]) for spots in _COMB_SPOTS) < HISTORY // 2

class DownbeatFinder:
    """Which beat of the bar is beat 1. Fed every analysis step; counts the beats as they pass on the tracker's grid
    (its own count, so a re-found phase doesn't scramble the places), and once a beat is over, measures two things
    about it: its kick (the sharpest low rise near its start) and its jump (how much louder its bass, body, notes and
    air are than in either of the two beats before it). Each goes into a running average for that beat's place in
    the bar. Each average is scaled 0-1 across the four places (so neither measure's units decide), the two are
    added, and the top place is beat 1. It moves only when another place leads by SWITCH_MARGIN. When the tracker
    switches to another tempo, the averages start again: they were counted on a grid that no longer matches the bar
    (a wrong tempo puts 4 counts on 6 real beats, so where its count said beat 1 was says nothing after it)."""

    def __init__(self):
        self.new_song()

    def new_song(self) -> None:
        self.count = 0                 # beats counted
        self.last_beat = None          # time of the last counted beat
        self.acc = np.zeros(4)         # this beat's energies so far (bass, body, notes) and the air's flux
        self.n = 0
        self.recent: list[tuple[float, float]] = []      # (time, kick flux) over the last beat and a half
        self.hist: list[np.ndarray] = []
        self.sums = np.zeros((2, 4))   # running (fading) sums of kick and jump, per place in the bar
        self.weight = np.zeros(4)      # ... and how many beats each place's sums hold
        self.place = 0                 # which count (count % 4) is beat 1
        self.grid_period = None        # the tracker's beat length the averages were counted on

    def update(self, t: float, period: float, anchor: float, bands) -> None:
        if self.grid_period is not None and abs(period / self.grid_period - 1) > TEMPO_SWITCH:
            self.sums[:] = 0           # a new tempo: the places' evidence belongs to the old grid
            self.weight[:] = 0
        self.grid_period = period
        low_flux = float(bands[0])
        self.recent.append((t, low_flux))
        while self.recent and t - self.recent[0][0] > 1.5 * period:     # (back to the start of the beat just over)
            self.recent.pop(0)
        k = math.floor((t - anchor) / period)
        beat = anchor + k * period
        if self.last_beat is None:
            self.last_beat = beat
        elif beat - self.last_beat > 0.5 * period:
            self._close(period)
            self.count += max(1, round((beat - self.last_beat) / period))
            self.last_beat = beat
        self.acc += bands[1:]
        self.n += 1

    def _close(self, period: float) -> None:
        """The beat that started at last_beat is over: score it."""
        if self.n == 0:
            return
        v = np.log(self.acc / self.n + 1e-9)
        kick = max((x for tt, x in self.recent if abs(tt - self.last_beat) < 0.12 * period), default=0.0)
        self.acc, self.n = np.zeros(4), 0
        self.hist = (self.hist + [v])[-3:]
        if len(self.hist) < 3:
            return
        jump = float(np.clip(v - np.maximum(self.hist[0], self.hist[1]), 0, None).sum())
        fade = 1 - 1 / BAR_MEMORY
        self.sums *= fade
        self.weight *= fade
        slot = self.count % 4                  # (the beat just over: counted on as the next one starts)
        self.sums[0, slot] += kick
        self.sums[1, slot] += jump
        self.weight[slot] += 1
        if self.weight.min() == 0:
            return
        mean = self.sums / self.weight
        span = mean.max(axis=1, keepdims=True) - mean.min(axis=1, keepdims=True)
        score = ((mean - mean.min(axis=1, keepdims=True)) / np.where(span > 0, span, 1)).sum(axis=0)
        best = int(np.argmax(score))
        if best != self.place and score[best] > score[self.place] + SWITCH_MARGIN:
            self.place = best

    def slot(self, t: float, period: float, anchor: float) -> int:
        """Beat 1's place on the tracker's own grid (the k of beat k = anchor + k * period, mod 4)."""
        if self.last_beat is None:
            return 0
        k_last = round((self.last_beat - anchor) / period)
        return (self.place - self.count + k_last) % 4


class BeatTracker:
    def __init__(self):
        self.onsets: list[float] = []
        self.hits: list[bool] = []         # whether each step in onsets was a clear onset (to re-score a moved grid)
        self.period = 0.5          # seconds per beat (120 BPM until it knows better)
        self.anchor = None         # where beat 0 of the grid's count sits (beat k is at anchor + k * period)
        self.locked = False
        self.moved_at = -math.inf  # when the phase search last moved the grid
        self.candidate = None      # tempo candidate waiting to be confirmed
        self.candidate_hits = 0
        self.last_tempo_check = -1e9
        self.flux_mean = 0.0
        self.flux_var = 0.0
        self.matches: list[int] = []       # 1/0 for recent predicted beats: was there an onset?
        self.last_scored_beat = None
        self.onset_near_beat = False
        self.downbeat = DownbeatFinder()
        self.downbeat_slot = 0

    @property
    def bpm(self) -> float:
        return 60.0 / self.period if self.locked else 0.0

    @property
    def confidence(self) -> float:
        if not self.locked or not self.matches:
            return 0.0
        return sum(self.matches[-16:]) / len(self.matches[-16:])

    def beat_index(self, t: float) -> float:
        """Beats since the anchor, as a continuous number (whole numbers fall on beats)."""
        if self.anchor is None:
            return t / self.period
        return (t - self.anchor) / self.period

    def update(self, t: float, flux: float, bass: float, bands=None) -> bool:
        """Feed one analysis step. Returns True if this step had a clear onset. bands: for the downbeat (the kick's
        flux, then the bass, body and notes energies and the air's flux; DownbeatFinder)."""
        # Adaptive onset threshold (mean + 1.5 standard deviations over ~1 s)
        a = 1 - math.exp(-STEP / 1.0)
        self.flux_mean += a * (flux - self.flux_mean)
        self.flux_var += a * ((flux - self.flux_mean) ** 2 - self.flux_var)
        strength = max(0.0, flux - self.flux_mean)
        onset = flux > self.flux_mean + 1.5 * math.sqrt(max(self.flux_var, 1e-12)) and flux > 0
        self.onsets = (self.onsets + [strength])[-HISTORY:]
        self.hits = (self.hits + [onset])[-HISTORY:]

        if t - self.last_tempo_check >= 1.0 and len(self.onsets) >= HISTORY // 2:
            self.last_tempo_check = t
            self._update_tempo(t)
            # Search for the beat's place only once the grid has had 8 beats to prove itself and failed;
            # searching every second kept moving the grid on real (syncopated) music.
            if (self.locked and len(self.matches) >= 8 and t - self.moved_at >= 8 * self.period
                    and self.confidence < 0.5):
                self._find_phase(t)

        if self.anchor is None:
            if onset:
                self.anchor = t
            return onset
        if bands is not None:
            self.downbeat.update(t, self.period, self.anchor, bands)
            self.downbeat_slot = self.downbeat.slot(t, self.period, self.anchor)

        # Phase-locked loop: pull the grid towards onsets that land near a predicted beat.
        k = self.beat_index(t)
        nearest = round(k)
        error_beats = k - nearest
        if onset and abs(error_beats) < 0.2:
            self.anchor += 0.12 * error_beats * self.period
            self.onset_near_beat = True
        # Score each predicted beat once it has passed: did an onset land near it?
        if self.last_scored_beat is None:
            self.last_scored_beat = nearest
        if k - self.last_scored_beat > 1.25:
            self.last_scored_beat += 1
            self.matches = (self.matches + [1 if self.onset_near_beat else 0])[-32:]
            self.onset_near_beat = False
        return onset

    def _find_phase(self, t: float) -> None:
        """Phase search: fold the last ~8 s of onset strength onto one beat at the current tempo and put the
        grid where the hits actually cluster. The loop above only corrects small errors, so without this a
        grid that starts out of step never catches up (a wrong first onset, or a tempo found late)."""
        env = np.asarray(self.onsets)
        if env.size < 8 or not np.any(env):
            return
        times = t - (env.size - 1 - np.arange(env.size)) * STEP
        bins = 32
        phase = np.mod(times / self.period, 1.0)
        hist = np.bincount((phase * bins).astype(int) % bins, weights=env, minlength=bins)
        hist = hist + 0.5 * (np.roll(hist, 1) + np.roll(hist, -1))   # a little smoothing, round the circle
        best = int(np.argmax(hist))
        if hist[best] < 1.5 * np.mean(hist):
            return                                                    # no clear place in the beat
        offset = (best + 0.5) / bins * self.period
        if self.anchor is None:
            self.anchor = math.floor(t / self.period) * self.period + offset
        else:
            # Move the grid by the part of a beat it was out, keeping the count: beat k stays beat k (to the nearest
            # beat), so beat 1's place and a drop's beat number still mean the same beats afterwards.
            shift = ((offset - self.anchor) / self.period + 0.5) % 1.0 - 0.5
            if abs(shift) < 0.08:
                return                                                # already in step
            self.anchor += shift * self.period
        self.moved_at = t      # (its 8 beats to prove itself count from here: the re-score fills the score at once)
        self._rescore(t)

    def _rescore(self, t: float) -> None:
        """After the grid moves (a new phase or a new tempo), score it against the onsets of the last ~8 s straight
        away, as if it had been running all along. Clearing the score instead sent confidence to 0 until 8 new beats
        had passed, and everything reading the beat dropped back to its 120 BPM guess meanwhile: a confirmed tempo
        change showed as a few seconds of half-time."""
        if self.anchor is None or not self.hits:
            self.matches, self.last_scored_beat = [], None
            return
        n = len(self.hits)
        on = [(n - 1 - i) for i in range(n) if self.hits[i]]           # onsets, as steps before now
        on_k = [self.beat_index(t - d * STEP) for d in on]              # ... and where they sit on the grid
        k = self.beat_index(t)
        last = math.floor(k - 0.25)                                     # the newest beat the step loop has passed
        first = math.ceil(self.beat_index(t - (n - 1) * STEP) + 0.2)    # the oldest the history covers in full
        self.matches = [1 if any(abs(x - b) < 0.2 for x in on_k) else 0 for b in range(first, last + 1)][-32:]
        self.last_scored_beat = last
        self.onset_near_beat = any(abs(x - (last + 1)) < 0.2 for x in on_k)

    def _set_period(self, t: float, new: float) -> None:
        """A new tempo, with the count kept where it is: the last beat (k) keeps its time and its number, and only the
        beats after it take the new spacing. Re-spacing the grid from an anchor minutes back would move the count by
        a whole beat or more (and beat 1 with it)."""
        if self.anchor is not None:
            k = math.floor((t - self.anchor) / self.period)
            self.anchor += k * (self.period - new)
        self.period = new

    def _update_tempo(self, t: float) -> None:
        env = np.array(self.onsets) - np.mean(self.onsets)
        if not np.any(env):
            return
        ac = np.correlate(env, env, mode="full")[len(env) - 1:]
        if ac[0] <= 0:
            return
        ac = ac / ac[0]
        # Score each beat length by the self-similarity one, two, three and four of it apart, equally weighted (a
        # comb: Davies & Plumbley). A lag is a whole number of steps but the beat rarely is, so the m-th
        # harmonic of lag L is read as the best value within m/2 steps of m*L, the span L's own +-half a step
        # covers there. Read at exactly m*L it fell off the narrow peaks: at 150 BPM (18.75 steps) the
        # 4-beat peak was missed, so a dotted rhythm's 1.5 beats (28.1 steps, which lines up) won and the
        # tracker sat at 100 BPM. Weighting 2 and 4 beats less and skipping 3 favoured the same mistake.
        comb = np.zeros(len(_LAGS))
        for spots in _COMB_SPOTS:
            near = ac[spots[0]]
            for j in spots[1:]:
                near = np.maximum(near, ac[j])
            comb += near
        scores = np.zeros(_LAGS[-1] + 1)
        scores[_LAGS[0]:] = comb / HARMONICS * _PRIOR
        best_lag = int(np.argmax(scores))
        if scores[best_lag] < PULSE_MIN:
            return                                   # no clear pulse (ambient, speech)
        # Parabolic interpolation between neighbouring lags for a finer tempo estimate.
        if _LAGS[0] < best_lag < _LAGS[-1]:
            a, b, c = scores[best_lag - 1], scores[best_lag], scores[best_lag + 1]
            denom = a - 2 * b + c
            shift = 0.5 * (a - c) / denom if denom else 0.0
        else:
            shift = 0.0
        new_period = (best_lag + max(-0.5, min(0.5, shift))) * STEP
        while 60 / new_period > FOLD_HI:
            new_period *= 2
        while 60 / new_period < FOLD_LO:
            new_period /= 2
        if self.locked:
            # Resist half/double-tempo flips: compare with the current tempo at those multiples.
            for m in (0.5, 2.0):
                cand = new_period * m
                if FOLD_LO <= 60 / cand <= FOLD_HI and abs(cand - self.period) < abs(new_period - self.period):
                    new_period = cand
            if abs(new_period - self.period) / self.period < 0.06:
                self._set_period(t, self.period + 0.25 * (new_period - self.period))   # small drift: follow smoothly
                self.candidate, self.candidate_hits = None, 0
                return
        # A real tempo change must be seen 3 times in a row before the grid switches.
        if self.candidate and abs(new_period - self.candidate) / self.candidate < 0.06:
            self.candidate_hits += 1
        else:
            self.candidate, self.candidate_hits = new_period, 1
        if self.candidate_hits >= (1 if not self.locked else 3):
            self._set_period(t, self.candidate)
            self.locked = True
            self._rescore(t)
            self.candidate, self.candidate_hits = None, 0
