"""Which palettes have really been on the lights, and for how long: the phone's "most used" (Peter, 9 Nov 2026: "for
palettes, rather than recents, I think I want favourites, or most used or something. The recents often doesn't even
have my recent palettes in it").

The phone's old recents only noted palettes picked on that phone, so a palette the house, a habit, waking up or the
web page put on never showed. This counts whatever is on the lights, whoever chose it, one list for every mode (the
desk keeps one palette for every mode).

Counting
  Time on the lights: a mode running with something lit. A stretch of one palette counts in full for its first
  half hour, then less and less (a quarter hour more for each doubling), so a palette left on all night while he
  sleeps counts about as much as two evenings of real use, not eight. A stretch ends when the palette changes or the
  room goes dark.
  Older use fades, by half every two weeks, so the list follows what he's using lately.
  Kept in state.json (so it survives restarts and goes into the nightly backup).
"""
from __future__ import annotations

import math

FULL_MINUTES = 30.0          # a stretch counts in full up to here ...
MORE_PER_DOUBLING = 15.0     # ... then this many minutes more for each doubling of the time past it
HALF_LIFE = 14 * 86400.0     # seconds: older use counts half after this long
REBASE = 30 * 86400.0        # (the stored numbers are kept against a time no further back than this)
SAVE_EVERY = 300.0           # seconds of counting between saves


def credit(seconds: float) -> float:
    """Minutes counted for a stretch this long."""
    m = max(0.0, seconds) / 60
    if m <= FULL_MINUTES:
        return m
    return FULL_MINUTES + MORE_PER_DOUBLING * math.log2(1 + (m - FULL_MINUTES) / FULL_MINUTES)


class PaletteUse:
    def __init__(self):
        self.base = 0.0              # wall-clock time the stored minutes are reckoned at
        self.minutes: dict[str, float] = {}
        self.stretch: str | None = None
        self.stretch_s = 0.0
        self.unsaved = 0.0

    def tick(self, pid: str | None, dt: float, now: float) -> bool:
        """pid has been on the lights for dt more seconds (None: nothing lit, or no palette showing). Returns True when
        it's time to save."""
        if not pid or dt <= 0:
            self.stretch, self.stretch_s = None, 0.0
            return False
        if pid != self.stretch:
            self.stretch, self.stretch_s = pid, 0.0
        gain = credit(self.stretch_s + dt) - credit(self.stretch_s)
        self.stretch_s += dt
        if not self.base or now - self.base > REBASE:
            self._rebase(now)
        self.minutes[pid] = self.minutes.get(pid, 0.0) + gain * 2 ** ((now - self.base) / HALF_LIFE)
        self.unsaved += dt
        if self.unsaved >= SAVE_EVERY:
            self.unsaved = 0.0
            return True
        return False

    def _rebase(self, now: float) -> None:
        k = 0.5 ** ((now - self.base) / HALF_LIFE) if self.base else 1.0
        self.minutes = {p: m * k for p, m in self.minutes.items() if m * k >= 0.01}
        self.base = now

    def now(self, now: float) -> dict[str, float]:
        """Each palette's minutes as they count now."""
        k = 0.5 ** ((now - self.base) / HALF_LIFE) if self.base else 1.0
        return {p: m * k for p, m in self.minutes.items()}

    def top(self, now: float, keep=lambda pid: True, n: int = 8) -> list[dict]:
        """The most used first: [{"id", "minutes"}], only palettes keep() still has."""
        ranked = sorted(((m, p) for p, m in self.now(now).items() if keep(p)), reverse=True)
        return [{"id": p, "minutes": round(m)} for m, p in ranked[:n] if m >= 0.5]

    def forget(self, pid: str) -> None:
        self.minutes.pop(pid, None)

    def to_dict(self) -> dict:
        return {"base": self.base, "minutes": {p: round(m, 2) for p, m in self.minutes.items()}}

    def load(self, d) -> None:
        if not isinstance(d, dict):
            return
        base = d.get("base")
        mins = d.get("minutes")
        if isinstance(base, (int, float)) and not isinstance(base, bool) and math.isfinite(base) and isinstance(mins, dict):
            self.base = float(base)
            self.minutes = {p: float(m) for p, m in mins.items() if isinstance(p, str)
                            and isinstance(m, (int, float)) and not isinstance(m, bool) and math.isfinite(m) and m > 0}
