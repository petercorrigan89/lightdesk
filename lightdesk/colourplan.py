"""Colour follows energy: Music's choice, bar by bar, between evening the palette's colours out and using their contrast.

Peter, 10 Nov 2026: "make the robot controlling the lights make educated decisions based on what is best for what is
happening. If evening them out seems better in the moment, do it, if having contrast seems better do that." A palette's
colours give very different light at the same brightness (deep favez's and Lavender haze's about 3.5 times, Neon
night's 1.8), so left alone, which colour came up made the room brighter or dimmer by chance.

  - Even: each colour's level is raised or lowered so it gives the palette's average light; which colour comes up never
    makes the room brighter or darker. For calm, steady listening: the calm vibes, a steady groove, background
    listening, late at night when it's quiet.
  - Contrast: the colours' differences are kept and used. The order leans to the darker colours in quiet parts and
    breakdowns, climbs through a build and takes the brightest at a peak or a drop, so the brightest colour arrives
    with the lift on purpose. When the music moves, in a vibe with contrast.

The amount glides over a bar; the colours change only on bar lines (in a groove, on phrase lines). The vibe owns the
level range: evening out aims at the palette's harmonic mean, so the room's average brightness stays where it was
and nothing is lifted above the room's level. Blues and greens are never lifted when it's dim or late (in dim light
the eye favours them: Purkinje; Peter finds them too bright late at night). The time of night is read once, when the
show starts (no changes while the lights are on). cue() is the hook for what will know a song's builds and drops.

The engine (engine.py) owns the song, the colours and the lights; this keeps the plan and answers it.
"""
from __future__ import annotations

import math

from .palettes import late_night
from .perception import clamp01, lerp

GROOVE_DEADBAND = 0.35      # the groove's lean moves only when the music has moved this far from where it is


class ColourPlan:
    def __init__(self, hour_fn):
        self.hour_fn = hour_fn
        self.amount = 0.0           # 0 even .. 1 contrast, as it is now (glides over a bar)
        self.target = 0.0           # where it's going (set on the bar line, a new part of the song, a drop)
        self.lean = 0.0             # -1 the darker colours .. +1 the brighter ones (times the contrast; on bars)
        self.cue_held: dict | None = None   # a cue from what knows the song: {"from", "until"} bars, lean, contrast
        self.late: float | None = None      # how late at night it was when the show started (latched)
        self._at = (None, None, 0)  # the bar, section and drop count the plan was last made on
        self._lean_bar = -99        # the bar the lean last recoloured the room on
        self._groove = 0.0          # the groove's lean (moves on phrase lines, past a dead-band)

    # --- deciding -------------------------------------------------------------------------------------------

    def cue(self, bar: int | None, lean: float | None = None, contrast: float | None = None, bars: int = 4) -> None:
        """For what knows the song's structure ahead (known builds and drops): from the next bar line, for `bars` bars,
        hold the lean (-1 darker .. +1 brighter) and/or the contrast (0 even .. 1 contrast) instead of what the song
        reader alone would choose. A known build can ramp the lean bar by bar; a known drop can cue the brightest."""
        start = (bar if bar is not None else 0) + 1
        self.cue_held = {"from": start, "until": start + max(1, int(bars)),
                         "lean": None if lean is None else max(-1.0, min(1.0, float(lean))),
                         "contrast": None if contrast is None else clamp01(float(contrast))}

    def step(self, eng, now: float, dt: float, f, d: dict) -> None:
        """Once a frame (Music): on a new bar, part of the song or drop, decide; glide the amount."""
        song = eng.song
        mn = eng.music_now
        bar = mn.bar if mn.bar is not None else 0
        beat = song.beat_period()
        if self.late is None:
            self.late = late_night(self.hour_fn())            # (read once, as the lights come on)
        key = (bar, song.section, song.drops)
        if key != self._at:
            self._at = key
            target, lean = self._aim(song, f, d, now, eng.background, mn.phrase_pos == 0)
            cue = self.cue_held
            if cue is not None and bar >= cue["until"]:
                self.cue_held = cue = None
            if cue is not None and bar >= cue["from"]:
                target = target if cue["contrast"] is None else cue["contrast"]
                lean = lean if cue["lean"] is None else cue["lean"]
            self.target = target
            new_lean = round(target * lean, 2)
            # (the jobs by moment choose which colours are in play: the lean is kept for the debug view and the cue
            # from what knows the song; the chord lean in step 3 reads it)
            self.lean = new_lean
        self.amount += (1 - math.exp(-dt / max(1e-3, 4 * beat))) * (self.target - self.amount)

    def _aim(self, song, f, d: dict, now: float, background: float, phrase_line: bool) -> tuple[float, float]:
        """Where the plan wants to be: (contrast 0-1, lean -1..1) from the vibe, the song and the hour."""
        section = song.section
        since_drop = now - song.drop_time
        vibe = clamp01((d["contrast"] - 0.35) / 0.45)        # Ambient 0, Chill 0.2, Groove 0.7, Party and Hype 1
        if since_drop < 8.0 or section in ("build", "peak", "breakdown", "quiet"):
            moving = 1.0                                     # the song is moving: something to show
        elif section == "reset":
            moving = 0.6
        elif section == "silence":
            moving = 0.0
        else:                                                # a groove: as lively as its last 8 bars rose and fell
            recent = [b["energy"] for b in song.bars[-8:]]
            moving = clamp01((max(recent) - min(recent) - 0.05) / 0.15) if len(recent) >= 2 else 0.0
        hush = (self.late or 0.0) * clamp01((0.6 - f.phrase) / 0.3)          # late at night and quiet
        target = vibe * moving * (1 - background) * (1 - 0.8 * hush)
        if since_drop < 4.0 or section == "peak":
            lean = 1.0
        elif section == "build":
            lean = lerp(-0.6, 0.8, clamp01(song.build_bars / 8))
        elif section in ("quiet", "breakdown", "silence"):
            lean = -1.0
        elif section == "reset":
            lean = -0.4
        else:
            # a groove: up a little when the music is above its usual, down when under; on phrase lines only, and
            # only past a dead-band, in three steps (so the room's order doesn't flip every other bar)
            if phrase_line:                                  # (the director's phrase count, via MusicNow)
                mean = song.e_mean if song.e_mean is not None else f.phrase
                spread = max(0.06, math.sqrt(max(song.e_var, 0.0)))
                raw = 0.5 * max(-1.0, min(1.0, (f.phrase - mean) / spread))
                if abs(raw - self._groove) >= GROOVE_DEADBAND:
                    self._groove = 0.5 * round(raw / 0.5)
            lean = self._groove
        return target, lean

    def debug(self) -> dict:
        return {"contrast": round(self.amount, 2), "to": round(self.target, 2), "lean": self.lean,
                "cue": self.cue_held is not None, "late": None if self.late is None else round(self.late, 2)}
