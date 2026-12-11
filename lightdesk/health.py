"""Light health: which lights keep dropping off the network, or have gone, so nobody has to find it by eye.

On 16 Nov 2026 the Govee bulbs dropped off the Wi-Fi about 25 times an hour (a flaky Deco node) and nothing told
Peter: the desk only wrote "isn't answering" to its log. Peter: "why is that not a problem that is being automatically
found and fixed?" This watches every light's answering / not answering, flags the ones in trouble on the phone, and
emails him: one email when a problem starts and one when it clears.

What it watches
  The desk already knows when a light stops answering and when it's back (driver.online, set by the desk's own
  health check and the drivers). This counts those changes: no extra network traffic, and no clock of its own (the
  desk's health check, which runs every 15 s to 2 min, calls tick()).

Flags
  missing  not answering for 10 minutes (MISSING_AFTER): long enough that it isn't a blip, a reboot or a bulb
           being found at a new address (a search runs every 15 s while one is missing).
  flaky    dropped off 4 or more times in the last hour (FLAKY_DROPS). A wall switch flicked off and on, or a power
           cut, is one drop; a bulb that's fine drops none or one in an hour. On 16 Nov the bad ones dropped 15-22
           times an hour, so 4 catches that in its first quarter hour or so with room to spare. It stays flagged
           until the last hour holds at most one drop (FLAKY_CLEARS_AT), so a light hovering round 4 doesn't flip
           back and forth.

Emails (send is the desk's; see scripts/pi/pi-alert.sh)
  A change waits 5 minutes (HOLD) before it's emailed, so lights going one after another make one email, and a light
  that comes back and goes again inside that time doesn't send two. Each email tells what changed since the last one
  (and what's still wrong). At most DAILY_CAP a day (the desk's own day); the last one says so. A send that fails is
  tried again RETRY later, doubling each time up to RETRY_MAX. What the last email said, the hour's drops and when
  each missing light went are kept in health.json, so a restart neither sends an email again nor clears a flag.

Daily summary
  At the first check of each day the desk log gets one line: each light's drops the day before.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

MISSING_AFTER = 600.0      # seconds not answering before a light counts as missing
FLAKY_DROPS = 4            # drops in the last hour that make a light flaky ...
FLAKY_CLEARS_AT = 1        # ... and it stays flaky until the last hour holds at most this many
WINDOW = 3600.0            # the "last hour"
KEEP = 26 * 3600.0         # drops kept this long (for yesterday's summary line)
HOLD = 300.0               # seconds a change waits before it's emailed
RETRY = 600.0              # seconds before a failed email is tried again, doubling each time it fails again ...
RETRY_MAX = 7200.0         # ... up to this (a broken setup doesn't try every 10 minutes forever)
DAILY_CAP = 6              # emails a day at most
SAVE_EVERY = 60.0          # seconds between saves while only the drop counts change
NETWORK_SHARE = 0.75       # this share of the lights missing at once: likely the network, not the bulbs

OK, FLAKY, MISSING = "ok", "flaky", "missing"


def _when(t: float, now: float) -> str:
    """'14:10' today, else '16 Nov 14:10'."""
    d = datetime.fromtimestamp(t)
    if d.date() == datetime.fromtimestamp(now).date():
        return d.strftime("%H:%M")
    return f"{d.day} {d.strftime('%b %H:%M')}"


def _times(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


@dataclass
class _Light:
    name: str
    online: bool = True
    down_since: float | None = None    # when it stopped answering (None: answering)
    last_seen: float | None = None     # when it was last known to be answering
    drops: list[float] = field(default_factory=list)
    flaky: bool = False
    changed_at: float | None = None    # since when its state has differed from what the last email said
    shown: str = "ok"                  # its state as the phone last had it


class Health:
    def __init__(self, saved: dict | None = None):
        self.lights: dict[str, _Light] = {}
        self.started = False
        self.reported: dict[str, str] = {}     # what the last email said of each light (ok when not listed)
        self.sent_day = ""
        self.sent_count = 0
        self.summary_day = ""
        self.retry_at = 0.0
        self.failures = 0                      # failed sends in a row
        self.sending = False
        self.dirty = False
        self._saved_at = 0.0
        self._saved = saved if isinstance(saved, dict) else {}

    # --- what the desk tells it ----------------------------------------------------------------

    def begin(self, lights: dict[str, tuple[str, bool]], now: float) -> None:
        """The desk is up: each light's name and whether it's answering. Changes before this (the desk finding its
        lights at startup) aren't drops."""
        s = self._saved
        drops = s.get("drops") if isinstance(s.get("drops"), dict) else {}
        reported = s.get("reported") if isinstance(s.get("reported"), dict) else {}
        down = s.get("down") if isinstance(s.get("down"), dict) else {}
        seen = s.get("seen") if isinstance(s.get("seen"), dict) else {}

        def when(d, i):
            t = d.get(i)
            return float(t) if isinstance(t, (int, float)) and 0 < t <= now else None

        for i, (name, online) in lights.items():
            kept = [float(t) for t in drops.get(i, []) if isinstance(t, (int, float)) and now - KEEP < t <= now]
            l = _Light(name=name, online=online, drops=kept)
            if online:
                l.last_seen = now
            else:
                # Still not answering after a restart: its outage goes on from when it began, so a light that was
                # missing stays missing (no false "fine again" email, the phone keeps its marker).
                l.down_since = when(down, i) or now
                if reported.get(i) == MISSING:     # (it was already missing: at least MISSING_AFTER ago)
                    l.down_since = min(l.down_since, now - MISSING_AFTER)
                l.last_seen = when(seen, i)
            l.flaky = self._drops_in_hour(l, now) >= FLAKY_DROPS
            self.lights[i] = l
        self.reported = {i: v for i, v in reported.items() if i in self.lights and v in (FLAKY, MISSING)}
        self.sent_day = str(s.get("sent_day", ""))
        self.sent_count = int(s.get("sent_count", 0)) if isinstance(s.get("sent_count"), int) else 0
        self.summary_day = str(s.get("summary_day", "")) or self._day(now)
        self.started = True
        self._saved = {}

    def went(self, light_id: str, online: bool, now: float) -> None:
        """A light stopped answering (online False) or is answering again."""
        l = self.lights.get(light_id)
        if not self.started or l is None or l.online == online:
            return
        l.online = online
        if online:
            l.down_since, l.last_seen = None, now
        else:
            l.down_since = now
            l.last_seen = now                  # (answering until the desk found it gone)
            l.drops.append(now)
        self.dirty = True

    # --- what it works out -----------------------------------------------------------------------

    @staticmethod
    def _drops_in_hour(l: _Light, now: float) -> int:
        return sum(1 for t in l.drops if now - WINDOW < t <= now)

    def drops_last_hour(self, light_id: str, now: float) -> int:
        l = self.lights.get(light_id)
        return self._drops_in_hour(l, now) if l else 0

    def state(self, light_id: str, now: float) -> str:
        l = self.lights.get(light_id)
        if l is None:
            return OK
        if not l.online and l.down_since is not None and now - l.down_since >= MISSING_AFTER:
            return MISSING
        return FLAKY if l.flaky else OK

    def _settled(self, light_id: str, now: float) -> str:
        """Its state for the phone and the emails: a light the last email called missing stays missing until it really
        answers (not merely because a blink back or a restart started its outage clock again)."""
        st = self.state(light_id, now)
        if st == OK and self.reported.get(light_id) == MISSING and not self.lights[light_id].online:
            return MISSING
        return st

    def why(self, light_id: str, now: float) -> str:
        """One plain line on why it's flagged ('' when it isn't)."""
        l, st = self.lights.get(light_id), self._settled(light_id, now)
        if st == MISSING:                      # (a fixed time: the line stays true on a phone that isn't updated)
            return f"Not answering since {_when(l.down_since, now)}"
        if st == FLAKY:
            n = self._drops_in_hour(l, now)
            return f"Dropped off the network {_times(n)} in the last hour" if n else "Dropping off the network"
        return ""

    def describe(self, light_id: str, now: float) -> dict | None:
        """For the phone: None when the light's fine, else its flag, the line why, and its drops in the hour."""
        if light_id not in self.lights:
            return None
        st = self._settled(light_id, now)
        if st == OK:
            return None
        l = self.lights[light_id]
        return {"state": st, "why": self.why(light_id, now), "dropsLastHour": self._drops_in_hour(l, now),
                "lastSeen": round(l.last_seen) if l.last_seen else None}

    @staticmethod
    def _day(now: float) -> str:
        return datetime.fromtimestamp(now).strftime("%Y-%m-%d")

    # --- the regular check -------------------------------------------------------------------------

    def tick(self, now: float) -> tuple[bool, dict | None, str | None]:
        """Called from the desk's health check. Returns (whether any light's flag changed, an email to send or None,
        a daily summary line for the log or None)."""
        changed = False
        for i, l in self.lights.items():
            l.drops = [t for t in l.drops if now - KEEP < t <= now]
            n = self._drops_in_hour(l, now)
            if not l.flaky and n >= FLAKY_DROPS:
                l.flaky = True
            elif l.flaky and n <= FLAKY_CLEARS_AT and l.online:
                l.flaky = False
            st = self._settled(i, now)
            changed |= st != l.shown
            l.shown = st
            if self._settled(i, now) != self.reported.get(i, OK):
                if l.changed_at is None:
                    l.changed_at = now
            else:
                l.changed_at = None
        summary = self._summary(now)
        return changed, self._email(now), summary

    def _summary(self, now: float) -> str | None:
        today = self._day(now)
        if not self.started or today == self.summary_day:
            return None
        yesterday = self.summary_day
        self.summary_day = today
        self.dirty = True
        counts = []
        for l in self.lights.values():
            n = sum(1 for t in l.drops if self._day(t) == yesterday)
            if n:
                counts.append((n, l.name))
        if not counts:
            return f"Light health {yesterday}: every light steady, no drops"
        counts.sort(key=lambda c: (-c[0], c[1]))
        listed = ", ".join(f"{name} {n}" for n, name in counts)
        return f"Light health {yesterday}: drops off the network: {listed}; the rest steady"

    def _email(self, now: float) -> dict | None:
        if self.sending or now < self.retry_at:
            return None
        states = {i: self._settled(i, now) for i in self.lights}
        # Gone, but not for long enough to count as missing: never called fine (it isn't answering), and its change
        # waits until it answers again or turns missing. (17:26 on 23 Nov: Island 2 stopped answering, the desk looked
        # for it at once, and that check emailed "all answering again" with it gone.)
        down = [i for i, l in self.lights.items() if not l.online and states[i] == OK]
        changes = [i for i, l in self.lights.items() if l.changed_at is not None and i not in down]
        due = [i for i in changes if now - self.lights[i].changed_at >= HOLD]
        if not due:
            return None
        today = self._day(now)
        if self.sent_day != today:
            self.sent_day, self.sent_count = today, 0
        if self.sent_count >= DAILY_CAP:
            return None
        new = [i for i in changes if states[i] != OK]
        cleared = [i for i in changes if states[i] == OK]
        still = [i for i in self.lights if states[i] != OK and i not in changes]
        name = lambda i: self.lights[i].name                                    # noqa: E731

        lines = [f"{name(i)}: {self.why(i, now).lower()}." for i in new]
        for i in cleared:
            if self.reported.get(i) == MISSING:
                lines.append(f"{name(i)} is answering again.")
            else:
                n = self._drops_in_hour(self.lights[i], now)
                lines.append(f"{name(i)} is steady again ({_times(n) if n else 'no drops'} in the last hour).")
        if down:
            lines.append("")
            lines.append("Not answering right now: " + ", ".join(name(i) for i in down) + ".")
        if still:
            lines.append("")
            lines.append("Still not right: " + "; ".join(f"{name(i)} ({self.why(i, now).lower()})" for i in still) + ".")
        missing = [i for i in self.lights if states[i] == MISSING]
        if len(self.lights) >= 3 and len(missing) >= math.ceil(NETWORK_SHARE * len(self.lights)):
            lines += ["", "Most of the lights went at once, so it's most likely the network (a Deco node, or the Pi's "
                          "own connection), not the lights."]
        elif any(states[i] != OK for i in self.lights):
            lines += ["", "The usual cause is the Wi-Fi where those lights are: check the Deco app for the node "
                          "they're on. The phone app marks them too."]
        if self.sent_count + 1 >= DAILY_CAP:
            lines += ["", f"That's {DAILY_CAP} emails today, the most it sends in a day. The phone app keeps showing "
                          "what's wrong; tomorrow's first email will catch up."]

        problems = [i for i in self.lights if states[i] != OK]
        if not problems and not down:
            subject = "Lights: all answering again" if len(cleared) != 1 else f"Lights: {name(cleared[0])} is fine again"
        else:
            parts = [f"{name(i)} {'missing' if states[i] == MISSING else 'dropping off'}" for i in new] or [
                f"{name(i)} {'fine again' if i in cleared else ''}".strip() for i in cleared]
            subject = "Lights: " + ", ".join(parts[:3]) + (f" and {len(parts) - 3} more" if len(parts) > 3 else "")
        self.sending = True
        return {"subject": subject, "body": "\n".join(lines) + "\n", "all_clear": not problems and not down,
                "states": {i: states[i] for i in changes}}

    def sent(self, email: dict, ok: bool, now: float) -> None:
        """The desk's answer for an email from tick(): sent, or not (then it's tried again later)."""
        self.sending = False
        if not ok:
            self.retry_at = now + min(RETRY_MAX, RETRY * 2 ** min(self.failures, 10))
            self.failures += 1
            return
        self.failures = 0
        self.sent_count += 1
        for i, st in email.get("states", {}).items():
            if st == OK:
                self.reported.pop(i, None)
            else:
                self.reported[i] = st
            if i in self.lights:            # (changed again while it went: that waits its own HOLD)
                self.lights[i].changed_at = None if self._settled(i, now) == st else now
        self.dirty = True
        self._saved_at = 0.0                   # save it now

    # --- keeping it ---------------------------------------------------------------------------------

    def to_save(self, now: float, force: bool = False) -> dict | None:
        """What to write to health.json, when it's due (None: nothing to save yet)."""
        if not self.started or not self.dirty or (now - self._saved_at < SAVE_EVERY and not force):
            return None
        self.dirty = False
        self._saved_at = now
        return {"drops": {i: [round(t, 1) for t in l.drops] for i, l in self.lights.items() if l.drops},
                "reported": dict(self.reported), "sent_day": self.sent_day, "sent_count": self.sent_count,
                "summary_day": self.summary_day,
                "down": {i: round(l.down_since, 1) for i, l in self.lights.items() if l.down_since is not None},
                "seen": {i: round(l.last_seen, 1) for i, l in self.lights.items() if l.last_seen is not None}}

