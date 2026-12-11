"""How often the desk's own flash guards (lightdesk.safety) held something back during a render.

Nothing here decides what a flash is: the guards' own __call__ is wrapped, and a "hit" is any call whose output
differs from what it was handed (a brightness held under a flash, or a colour kept back). Used by the render child
(tools/reel_render.py) when its job asks for count_guards.
"""
from __future__ import annotations

import numpy as np


class GuardCount:
    def __init__(self, stamp):
        self.stamp = stamp                  # where the song is, in seconds
        self.calls = 0
        self.held: list[tuple[float, str]] = []

    def note(self, light_id: str, before, after) -> None:
        self.calls += 1
        (rgb0, lv0), (rgb1, lv1) = before, after
        if not (np.array_equal(np.asarray(rgb0, float), np.asarray(rgb1, float))
                and np.array_equal(np.asarray(lv0, float), np.asarray(lv1, float))):
            self.held.append((round(float(self.stamp()), 3), light_id))

    def summary(self) -> dict:
        return {"k": "guard", "calls": self.calls, "held": self.held}


def count_guards(stamp) -> GuardCount:
    """Wrap the flash limit (for this process only: the render child) and return the running count. The desk being
    rendered can be an older one (run --src git:REF), so it wraps whichever the desk has: FlashLimit, or before
    Phase 1's one room-wide limit, FlashGate (the same call)."""
    from lightdesk import safety
    count = GuardCount(stamp)
    for cls in [c for c in (getattr(safety, n, None) for n in ("FlashLimit", "FlashGate")) if c is not None]:
        real = cls.__call__

        def wrapped(self, light_id, now, rgb, level, _real=real):
            before = (np.array(rgb, dtype=float, copy=True), np.array(level, dtype=float, copy=True))
            out = _real(self, light_id, now, rgb, level)
            count.note(light_id, before, out)
            return out
        cls.__call__ = wrapped
    return count
