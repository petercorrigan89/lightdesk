"""The frame clock: one steady beat that times the whole desk. Every frame, in this order:

1. the moment, the hour and the music are read once (Frame), and every part of this frame uses that one reading;
2. the running shows' world model moves on to that moment (Engine.update), once;
3. every HOUSE_EVERY-th frame, the house looks at what's on and decides (Desk.house_frame);
4. every light whose slot falls in this frame is drawn, limited and sent (Outputs.tick).

The frame rate is the fastest light's rate (profiles: a strip's lights.json fps, 40 a second by default); a slower
light (the wisp lamps at 2 a second) is sent on the frames where its own slots fall, so a rate that doesn't divide
the frame rate still comes out exact over time. Frames sit on fixed boundaries from the clock's start: a frame that
runs long doesn't make the next ones bunch up to catch up (a burst looks worse than a dropped frame), the clock skips
to the next boundary and counts what it skipped (TickStats: "skipped").

Owned by Outputs (outputs.py), so the frames, the watchdog's beat and the tick stats stay in one place. Nothing else
in the desk keeps its own time for what the lights show.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

EARLY = 0.0005           # a boundary this close is taken now (a sleep can wake a hair early)
HOUSE_SECONDS = 0.1      # how often the house looks at what's on (it acts only when that changes): every 4th frame at 40
EXACT = 1e-9          # (slot sums are worked out in floats: this keeps an exact one from landing a hair short)


@dataclass(frozen=True)
class Frame:
    """One frame's reading of the world, made once at its start: the moment (the desk's monotonic clock), the hour
    the lights follow (clock.hour: a sun test run's when one is going) and what the listener hears (audio.Features)."""
    now: float
    hour: float
    features: object


class FrameClock:
    """Frame boundaries and each light's slots. advance(now) says which frame now is in (None while it's still in
    the last one); due(light, rate) whether that light is sent in it."""

    def __init__(self):
        self.rate = 0.0
        self.start: float | None = None
        self.n = -1                          # the frame last run (counted from start)
        self._slot: dict[str, tuple[int, int]] = {}   # each light's (first frame, slot last taken)
        self._house = -1                     # the house's turn last taken

    def advance(self, now: float, rate: float) -> tuple[int, float] | None:
        """Move to the frame now is in, at rate frames a second: (frames skipped since the last one, how late this
        one starts in seconds) or None if now is still inside the frame last run. A changed rate (a strip's fps
        changed, the first light found) starts the boundaries again from now."""
        if rate != self.rate or self.start is None:
            self.rate, self.start, self.n, self._house = rate, now, -1, -1
            self._slot.clear()
        n = math.floor((now - self.start + EARLY) * self.rate)
        if n <= self.n:
            return None
        skipped, self.n = n - self.n - 1, n
        return skipped, max(0.0, now - self.at(n))

    def at(self, n: int) -> float:
        """When frame n begins."""
        return self.start + n / self.rate

    def next_at(self, now: float) -> float:
        """When the next frame after now begins (now + a frame before the clock has started)."""
        if self.start is None:
            return now + 1 / self.rate if self.rate else now
        return self.at(max(self.n, math.floor((now - self.start + EARLY) * self.rate)) + 1)

    def due(self, light_id: str, rate: float) -> bool:
        """Whether this light's next slot (rate a second, counted from the frame it was first seen in) has come by
        this frame. A light new to the clock is due at once; slots a slow frame passed by are not made up."""
        first, last = self._slot.get(light_id, (self.n, -1))
        slot = math.floor((self.n - first) * rate / self.rate + EXACT)
        if slot <= last:
            return False
        self._slot[light_id] = (first, slot)
        return True

    def house_due(self) -> bool:
        """Whether this frame is the house's turn (every HOUSE_SECONDS: every 4th frame at 40 a second)."""
        turn = math.floor(self.n / max(1, round(self.rate * HOUSE_SECONDS)))
        if turn <= self._house:
            return False
        self._house = turn
        return True
