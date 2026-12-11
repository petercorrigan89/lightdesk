"""Club moves on the bar (step 1c, brought into the director in step 3 chunk C): the big moments a lighting op fires
by hand, chosen from the music. The director owns this (director.club): it decides here, the bars only draw what
frame() hands them (pixels.Kit).

  hit      the whole bar full white for a frame or two, then gone in about 150 ms: the drop's beat one
  blinder  the whole bar white, held a beat, then a slow fade over a beat and a half: the biggest drop only
  strobe   whole-bar flashes on the eighths for a bar or two, after a drop or on a peak's phrase line
  ramp     the last bars of a build: whole-bar pulses on the quarters, then eighths, then sixteenths, stopping dead
           at the producer's gap (the breath)
  chase    one bright block racing along the bar, there and back, in eighths or sixteenths
  sparkle  white sparks of three LEDs at spots picked here (no spot twice in half a second)

How likely each one is: the part of the song (peak and the drop 1, groove 0.4, builds ramp only, breakdowns and quiet
none), the vibe (from its pulse: Chill 0.05, Groove 0.5, Hype 1), the time of night (after 1am white hits and
blinders at 0.4 and the strobes deep red or purple; early evening 0.8), how recently it played (blinder at most once
in about 3 minutes, strobe once in about 2 phrases, each with some jitter), which drop it is (the first gets the lot,
the second something else: a chase in place of the blinder), the build's length, the song's white budget, and how
dark the bar was just before (a hit out of the dark scores higher).

Every flash is booked in the room's one flash limit (cues.flash, safety.FlashLimit): a flash it won't take is drawn as
sparks instead, never as a flash. Seeded per track (never wall-clock time or unseeded random) and the room's hour comes
from the engine's hour_fn, so a reel renders the same every time.
"""
from __future__ import annotations

import math
import random

WHITE_BUDGET = 6.0          # seconds of whole-bar white per track (a hit costs 0.25, a blinder 2, a strobe flash 0.06)
COST = {"hit": 0.25, "blinder": 2.0, "flash": 0.06}
BLINDER_EVERY = 180.0       # seconds, jittered
STROBE_EVERY = 16           # bars (two phrases), jittered
SPOT_GAP = 0.5              # seconds before a spark may land on the same spot again
SPOT_NEAR = 0.03            # of the bar: sparks closer than this count as the same spot
BEATS_BACK = 0.5            # beats: the count going back further than this is a new count (a new song, the grid's
                            # phase found again) or a seek; the tracker's phase lock nudges it back 0.024 at most, and
                            # a new tempo keeps it where it is (BeatTracker._set_period)
# Late-night strobes: a deep red and a deep purple (the desk's Purple, hue 285) at the same drive.
DEEP = ((230, 0, 20), (172, 0, 230))
SECTION = {"peak": 1.0, "groove": 0.4}


def clamp01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def vibe_weight(pulse: float) -> float:
    """The vibe's weight from its pulse dial: Ambient 0, Chill 0.05, Groove 0.5, Party 0.75, Hype 1 (and anything
    between for a vibe of his own)."""
    pts = ((0.05, 0.0), (0.30, 0.05), (0.60, 0.5), (0.80, 0.75), (0.95, 1.0))
    if pulse <= pts[0][0]:
        return 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if pulse <= x1:
            return y0 + (y1 - y0) * (pulse - x0) / (x1 - x0)
    return 1.0


def night(hour: float) -> tuple[float, float, bool]:
    """(all effects, white hits and blinders, deep strobes) for the hour: late (1am to 6am) whites at 0.4 and the
    strobes deep; early evening (5pm to 9pm) everything at 0.8."""
    h = hour % 24
    if 1.0 <= h < 6.0:
        return 1.0, 0.4, True
    if 17.0 <= h < 21.0:
        return 0.8, 1.0, False
    return 1.0, 1.0, False


class Club:
    """The director's club moves. update() once a frame decides; frame() hands the bars what to draw."""

    def __init__(self):
        self.song_no: object = -1
        self.songs = 0                      # songs heard so far: seeds each song's own dice (song ids can be any object)
        self.reset(None)

    def reset(self, song_no) -> None:
        self.song_no = song_no
        self.songs += 1
        self.rng = random.Random((self.songs * 7919 + 202) & 0xFFFFFFFF)
        self.fx: list[dict] = []
        self.drop_t = -math.inf                   # when the club last fired a drop (its own, not the director's)
        self.bar_no: int | None = None
        self.white = WHITE_BUDGET
        self.drops = 0
        self.last: dict[str, float] = {}         # when each kind last started
        self.last_strobe_bar: int | None = None
        self.strobe_gap = STROBE_EVERY
        self.blinder_gap = BLINDER_EVERY
        self.drop_kit: str | None = None          # what the last drop got past the hit (blinder, chase, strobe, sparkle)
        self.dark = 0.0                           # how dark the bar has been just now (0-1)
        self.dark_t: float | None = None
        self.build_long = 0                       # the bars of the build just now
        self.build_best = 0                       # the longest build before this one
        self.ramp: dict | None = None
        self.ramp_plan: int | None = None
        self.flash_t = -math.inf                  # the last whole-bar flash the budget took
        self.sparks: list[tuple[float, float, float]] = []   # (start, place 0-1 along the bar, strength)
        self.spark_frame = False

    # -- deciding --
    def update(self, now: float, dr, song, pulse: float, hour: float, breath: float) -> None:
        """Once a frame (dr: the director, whose beat, bar, drop commit and armed downbeat these follow)."""
        if song.song_no != self.song_no:
            self.reset(song.song_no)
        beat = max(0.2, dr.beat)
        bar = 4 * beat
        bpm = 60.0 / beat
        vibe = vibe_weight(pulse)
        all_, whites, deep = night(hour)
        sec = song.section
        self.fx = [e for e in self.fx if now - e["t"] < e["len"]]
        if sec == "build":
            self.build_long = max(self.build_long, int(getattr(song, "build_bars", 0)))
        # The build ramp: the last bars of a build, on the beat grid, stopping dead at the producer's gap.
        self._ramp(now, dr, song, vibe * all_, bpm, beat, breath)
        # The drop: committed on beat one by the director. Only a live one (its first beats, the director says), once,
        # and seen even when the club sits it out, so it never fires later, late and off the downbeat.
        if self._new_drop(now, dr):
            if vibe > 0:
                self._drop(now, dr, beat, bar, vibe * all_, whites, deep)
            self.build_long = 0                       # its build spent, played or sat out
        if vibe <= 0:
            return
        # Phrase lines in a peak (or a groove, less): a strobe burst, a chase or sparkles.
        if dr.bar_no is not None and dr.bar_no != self.bar_no:
            self.bar_no = dr.bar_no
            pos = dr.counter.pos(dr.bar_no)          # the director's phrase count (None until it has one)
            w = SECTION.get(sec, 0.0) * vibe * all_
            if pos == 0 and w > 0 and not self.busy() and dr.lift(dr.bar_no) <= 0:
                self._phrase(now, dr, beat, bar, bpm, w, deep)

    def sit_out(self, now: float, dr, song) -> None:
        """A frame the club doesn't play (not Music, or over a white look): a drop now passes it by, seen, so the
        club never fires it late when it plays again, and the build before it is spent with it."""
        if song.song_no != self.song_no:
            self.reset(song.song_no)
        if self._new_drop(now, dr):
            self.build_long = 0

    def _new_drop(self, now: float, dr) -> bool:
        """True once for each live drop the director committed (in its first beats), the frame it's first seen."""
        since = dr.drop_since(now)
        if since is None or self.drop_t >= now - since:
            return False
        self.drop_t = now
        return True

    def busy(self) -> bool:
        return any(e["kind"] in ("blinder", "strobe", "chase", "ramp") for e in self.fx)

    def book(self, now: float, dr) -> bool:
        """One whole-bar flash, booked in the room's one flash limit (FlashLimit.retrigger)."""
        ok = dr.cues.flash.retrigger(now, self.flash_t, dr.bar_no, dr.beat)
        if ok:
            self.flash_t = now
        return ok

    def _start(self, kind: str, now: float, length: float, **kw) -> dict:
        e = {"kind": kind, "t": now, "len": length, **kw}
        self.fx.append(e)
        self.last[kind] = now
        return e

    def _drop(self, now: float, dr, beat: float, bar: float, w: float, whites: float, deep: bool) -> None:
        """A drop the director committed to, on its beat one. The first gets the full kit (a white hit, a blinder if
        it's earned, else a strobe burst); each later one gets something different from the one before (the second a
        chase where the first had the blinder). A long build, white left in the song's budget and a dark bar just
        before all make the big ones likelier."""
        self.drops += 1
        rng = self.rng
        build = clamp01(self.build_long / 16)
        budget = clamp01(self.white / WHITE_BUDGET)
        dark = 1.0 + 0.5 * self.dark                     # a hit out of the dark scores higher
        hit = False
        if (rng.random() < min(1.0, 1.2 * w * whites * (0.6 + 0.4 * budget) * dark)
                and self.white >= COST["hit"] and self.book(now, dr)):
            self._start("hit", now, 0.6)
            self.white -= COST["hit"]
            hit = True
        elif w > 0.3:
            self._start("sparkle", now, 2 * beat, rate=1.0)    # the hit the budget (or the dice) held back: sparks
        since_b = now - self.last.get("blinder", -1e9)
        can_blind = since_b >= self.blinder_gap and self.white >= COST["blinder"]
        kit = None
        if self.drops == 1:
            if can_blind and rng.random() < w * whites * budget * (0.5 + 0.5 * build) * dark:
                kit = "blinder"
            elif rng.random() < w:
                kit = "strobe"
        else:
            # The biggest drop only gets a blinder: a later one only when its build outdid every one before.
            bigger = self.build_long >= 8 and self.build_long > self.build_best
            if (bigger and self.drop_kit != "blinder" and can_blind
                    and rng.random() < w * whites * budget * 0.5 * dark):
                kit = "blinder"
            elif rng.random() < w:
                kit = rng.choice([k for k in ("chase", "strobe", "sparkle") if k != self.drop_kit])
            if kit is not None and kit == self.drop_kit:
                kit = "chase" if kit != "chase" else "sparkle"
        self.build_best = max(self.build_best, self.build_long)
        if kit == "blinder":
            if hit or self.book(now, dr):                # one flash with the hit it rides on
                self._start("blinder", now, 2.5 * beat + 0.15, hold=beat, fade=1.5 * beat)
                self.white -= COST["blinder"]
                self.blinder_gap = BLINDER_EVERY * rng.uniform(0.85, 1.15)
            else:
                kit = "chase"
        if kit == "strobe" and not self._strobe_ok(dr.bar_no):
            kit = "chase" if self.drop_kit != "chase" else "sparkle"
        if kit == "strobe":
            self._strobe(now + 4 * beat, bar, deep)      # after the drop's first bar
        elif kit == "chase":
            self._start("chase", now + beat, 2 * bar, step=beat / 4, sweep=beat * 2)
        elif kit == "sparkle":
            self._start("sparkle", now, 2 * bar, rate=1.0)
        self.drop_kit = kit

    def _strobe_ok(self, bar_no) -> bool:
        return (self.last_strobe_bar is None or bar_no is None
                or bar_no - self.last_strobe_bar >= self.strobe_gap)

    def _strobe(self, start: float, bar: float, deep: bool) -> None:
        n = self.rng.choice((1, 2))
        tint = DEEP[self.rng.randrange(2)] if deep else None
        self._start("strobe", start, n * bar, step=0.5, tint=tint, ok={})          # on the eighths (in beats)
        self.last_strobe_bar = (self.bar_no or 0) + 1
        self.strobe_gap = STROBE_EVERY + self.rng.choice((-2, 0, 0, 2, 4))

    def _phrase(self, now: float, dr, beat: float, bar: float, bpm: float, w: float, deep: bool) -> None:
        rng = self.rng
        slow = bpm < 100
        r = rng.random()
        if r < 0.35 * w * (0.3 if slow else 1.0) and self._strobe_ok(dr.bar_no) and self.white >= 0.5:
            self._strobe(now, bar, deep)
        elif r < 0.6 * w:
            step = beat / (2 if slow or rng.random() < 0.5 else 4)
            self._start("chase", now, rng.choice((1, 2)) * bar, step=step, sweep=step * 8)
        elif r < 0.85 * w:
            self._start("sparkle", now, rng.choice((2, 4)) * bar, rate=0.5 if slow else 1.0)

    def _ramp(self, now: float, dr, song, w: float, bpm: float, beat: float, breath: float) -> None:
        """The last 4 to 8 bars of a build (decided once a build): pulses on the quarters, eighths, then sixteenths
        (quarters only above 150 bpm; eighths at most below 100), while the director has a drop armed, and off the
        moment the producer's gap comes (the breath) or the build ends."""
        if song.section != "build":
            self.ramp_plan = None
        building = song.section == "build" and dr.armed is not None and breath <= 0.02
        if not building:
            if self.ramp is not None:                     # stops dead
                self.fx = [e for e in self.fx if e is not self.ramp]
                self.ramp = None
            return
        # Bars left in the build after this one, by the build's own count (cues.build_pace, the one estimate of how
        # long a build runs). Not the armed downbeat: once a build runs past its line that rolls to the next bar line.
        left = dr.cues.build_end - song.build_bars
        end = dr.bar_t + (left + 1) * 4 * beat           # the downbeat the build is due to drop on
        if self.ramp is not None:
            if left < self.ramp["plan"]:                  # it follows the build's count to its end
                self.ramp["end"] = end
                self.ramp["len"] = max(self.ramp["len"], end - self.ramp["t"] + beat)
                return
            self.fx = [e for e in self.fx if e is not self.ramp]   # the build ran long: its count starts again
            self.ramp, self.ramp_plan = None, None
        if self.ramp_plan is None:
            ok = w > 0 and self.rng.random() < min(1.0, 1.5 * w)
            self.ramp_plan = self.rng.choice((4, 6, 8)) if ok else 0
        if self.ramp_plan and 0 <= left < self.ramp_plan:
            top = 1 if bpm > 150 else 2 if bpm < 100 else 4   # pulses a beat at the end
            self.ramp = self._start("ramp", now, end - now + beat, end=end, top=top, ok={}, plan=self.ramp_plan)
            self.ramp_plan = -1                           # once a build (until it runs long)

    # -- what the bars draw --
    def frame(self, now: float, beats: float, beat: float, dr) -> tuple[list[dict], list[tuple[float, float, float]]]:
        """The moves playing now, each with what it needs to draw this frame (beats: the song's beat count, so strobe
        and ramp pulses land on its grid; beat: seconds a beat), and the sparks showing (start, place, strength).
        Each pulse is booked once, for the room, not per bar: one the budget refuses is drawn as sparks instead."""
        out = []
        spark_rate = 0.0
        for e in self.fx:
            since = now - e["t"]
            if since < 0:
                continue
            d = {"kind": e["kind"], "since": since, "len": e["len"]}
            if e["kind"] in ("strobe", "ramp"):
                step = e["step"] if e["kind"] == "strobe" else self._ramp_step(e, now)    # in beats
                k = math.floor(beats / step + 1e-6)
                at = k * step                            # the pulse's start, in beats: one pulse whatever the step
                ok = e["ok"]                             # (a ramp's step can flicker at its thresholds, frame to frame)
                if beats < e.get("beats", beats) - BEATS_BACK:   # a new count or a seek, not a nudge: start over
                    ok.clear()
                e["beats"] = beats
                if at not in ok:
                    ok[at] = self.book(now, dr)
                    if ok[at] and e["kind"] == "strobe":
                        self.white -= COST["flash"]
                    if len(ok) > 64:
                        for old in sorted(ok)[:-8]:
                            if old != at:
                                del ok[old]
                power = self._ramp_power(e, now) if e["kind"] == "ramp" else 1.0
                fade_out = clamp01((e["len"] - since) / 0.15) if e["kind"] == "strobe" else 1.0
                d.update(pulse=max(0.0, beats / step - k) * step * beat, on=ok[at], tint=e.get("tint"),
                         power=power * fade_out)
                if not ok[at]:                            # the budget said no: sparks instead
                    spark_rate = max(spark_rate, 1.5 * power * fade_out)
            elif e["kind"] == "blinder":
                d.update(hold=e["hold"], fade=e["fade"])
            elif e["kind"] == "chase":
                d.update(step=e["step"], sweep=e["sweep"])
            elif e["kind"] == "sparkle":
                env = clamp01(since / 0.1) * clamp01((e["len"] - since) / 0.3)
                spark_rate = max(spark_rate, e["rate"] * env)
            out.append(d)
        self._spark(now, spark_rate)
        return out, self.sparks

    def _spark(self, now: float, rate: float) -> None:
        """New sparks, on every other frame only and at most two at a time (so the room never sees them as one big
        flash), each at a spot that hasn't sparked in half a second."""
        self.sparks = [s for s in self.sparks if 0 <= now - s[0] < 0.4]
        self.spark_frame = not self.spark_frame
        if rate <= 0 or not self.spark_frame:
            return
        rng = self.rng
        want = min(2, sum(1 for _ in range(4) if rng.random() < 0.15 * rate))   # about 0.6 x rate a frame pair
        for _ in range(want):
            at = rng.random()
            if any(abs(at - p) < SPOT_NEAR and now - t < SPOT_GAP for t, p, _ in self.sparks):
                continue
            self.sparks.append((now, at, 0.7 + 0.3 * rng.random()))

    @staticmethod
    def _ramp_step(e: dict, now: float) -> float:
        span = max(1e-3, e["end"] - e["t"])
        p = clamp01((now - e["t"]) / span)
        sub = 1 if p < 0.5 else 2 if p < 0.8 else 4
        return 1.0 / min(sub, e["top"])

    @staticmethod
    def _ramp_power(e: dict, now: float) -> float:
        span = max(1e-3, e["end"] - e["t"])
        return 0.45 + 0.45 * clamp01((now - e["t"]) / span)

    def feed_dark(self, now: float, lit_mean: float) -> None:
        """How dark the bar is, smoothed over about half a second (a hit out of the dark scores higher)."""
        dt = min(0.1, now - self.dark_t) if self.dark_t is not None else 0.0
        self.dark_t = now
        self.dark += (clamp01(1 - 2.5 * lit_mean) - self.dark) * min(1.0, dt / 0.5)
