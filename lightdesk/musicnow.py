"""MusicNow: where the music is, read once a frame, for every part of the desk.

One record per frame, built after the song reader and the director have heard the frame:
  - the clock: the director's steady bar count, where the phrase is and how big it is, and how many phrase lines
    the section has crossed (director.PhraseCounter: the only place that counts phrases);
  - the hits: the listener's kicks, snares and hats (audio.py), each fading out over HIT_FALL.
The song's section, tension and drops stay on the song reader, and "is it music" on the one Hearing (house.py);
only what's read is copied here (this is built every frame on a Pi 3).

Colour, movement and the bar strip all read this, so they turn on the same line."""

from __future__ import annotations

from dataclasses import dataclass

from .director import PHRASE

HIT_FALL = 0.12             # seconds a hit takes to fade out (a push of light, not a flash)
HIT_STALE = 0.5            # a hit older than this when first seen is left (a stalled feed), not fired late


def _hit(now: float, t: float, strength: float) -> float:
    """A hit heard at t with this strength, as it stands now: full on the hit, gone HIT_FALL later."""
    age = now - t
    if t <= 0 or age < 0 or age >= HIT_FALL:
        return 0.0
    return strength * (1.0 - age / HIT_FALL)


@dataclass
class MusicNow:
    # the clock
    bar: int | None = None          # the director's bar count (steady through the reader's re-counts)
    new_bar: bool = False           # this frame started a bar
    phrase_pos: int | None = None   # bars into the phrase (0 = a phrase line), None until the count is set
    half_line: bool = True          # the bar is on a 4-bar line (a phrase line or its middle); True until counted
    phrase_size: int = 0            # 8, 16 or 32 on a phrase line, else 0
    phrase_index: int = 0           # phrases since the count's anchor
    phrase_len: int = PHRASE        # bars in a phrase
    section_bars: int = 0           # the director's bars since the section began (its first phrase: under phrase_len)
    section: str = ""               # the reader's section this frame (only to see it change)
    is_music: bool = False          # the one Hearing's "is it music" (the house's), read once a frame
    # the hits (0-1, fading out over HIT_FALL)
    kick: float = 0.0
    snare: float = 0.0
    hat: float = 0.0
    # a hit that landed since the last frame, at its full strength (the triggers: bursts, turns, accents). The faded
    # hits above can be past a trigger's line by the first frame that sees them (at 30 frames a second a hit is up
    # to a frame old, and the listener dates a hit back to its onset), so a trigger reads the hit itself, once:
    # new is any hit timed after the last one seen. The listener keeps one time per drum, so two kicks inside one
    # frame count as one (they'd be one push of light anyway).
    new_hit: float = 0.0
    new_hat: float = 0.0
    kick_t: float = 0.0             # the hits' times, so the next frame knows which are new
    snare_t: float = 0.0
    hat_t: float = 0.0

    @property
    def first_phrase(self) -> bool:
        """Still in the section's first phrase: its first phrase_len bars on the one clock, wherever the section
        started against the phrase lines (a section that starts mid-phrase still gets a whole first phrase)."""
        return self.section_bars < self.phrase_len

    @property
    def section_phrase(self) -> int:
        """Whole phrases into the section (0 = its first)."""
        return self.section_bars // self.phrase_len

    @classmethod
    def read(cls, now: float, director, song, f, last: MusicNow | None = None, hearing=None) -> MusicNow:
        bar = director.bar_no
        counter = director.counter
        new_bar = bar is not None and (last is None or bar != last.bar)
        pos = counter.pos(bar)
        # The director's bars since the section began: 0 through the section's first bar, phrase_len once a whole
        # phrase has gone by, however the section started. A section this record hasn't seen yet starts from the
        # reader's count less the bar it is on (the reader counts the bar a section starts on as 1 when a bar line
        # brings it, and 0 when a drop or a silence does, before that bar is counted; either way 0 here, and more only
        # when the desk joins a section already under way). From then on it counts the bars the director moves on (a
        # late frame can skip one), and none while the reader's count is still 0 (a drop's director bar can land a
        # frame after the drop).
        if last is None or song.section != last.section:
            bars = max(0, song.section_bars - 1)
        else:
            bars = last.section_bars
            if new_bar and song.section_bars > 0:
                bars += bar - last.bar if last.bar is not None and bar > last.bar else 1

        def fresh(t: float, strength: float, seen: float) -> float:
            return strength if t > seen and now - t < HIT_STALE else 0.0

        hat_new = fresh(f.hat_t, f.hat, last.hat_t if last else 0.0)
        new_hit = max(fresh(f.kick_t, f.kick, last.kick_t if last else 0.0),
                      fresh(f.snare_t, f.snare, last.snare_t if last else 0.0), hat_new)
        return cls(
            bar=bar, new_bar=new_bar, phrase_pos=pos,
            half_line=bar is None or counter.half_line(bar),
            phrase_size=counter.size(bar) if bar is not None else 0,
            phrase_index=counter.index(bar) if bar is not None else 0,
            section_bars=bars, section=song.section, is_music=bool(hearing is not None and hearing.is_music),
            kick=_hit(now, f.kick_t, f.kick), snare=_hit(now, f.snare_t, f.snare), hat=_hit(now, f.hat_t, f.hat),
            new_hit=new_hit, new_hat=hat_new, kick_t=f.kick_t, snare_t=f.snare_t, hat_t=f.hat_t,
        )
