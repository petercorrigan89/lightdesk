"""The flash log: one line for each sudden colour change a light is sent, with what led up to it, so a flash Peter
sees can be matched to its cause (logs/flash_log.jsonl).

Temporary diagnostic (Peter's OK, 6-7 Dec): it's here only to catch the flashes he sees, and is to be removed once
they're caught and fixed. It costs about 0.4-0.6 ms a tick while on (Pi bench), so it has an off switch below
(logs/flash_log.off, seen within a second, no restart): kept on while flashes are being hunted, off when the cost
matters more.

Every light goes through this one detector, from the one place its driver knows what went on the wire, in one
shape (a dimmer and five LEDs), as much as each kind has:
  - a bulb (WledE131SunBulb._stream): its dimmer and its five LEDs, as sent;
  - the bar (WledStrip._send): RGB LEDs only, no dimmer and no white, so it can't swap: each channel's mean across
    its LEDs (rounded up, so one lit LED keeps it lit), put on the bulbs' scale by the bar's brightest (its power
    cap holds one channel across the whole bar to a mean of about 134), so a jump of the whole bar or a stretch of
    it is seen (20 of its 108 LEDs going from dark to full red is a step of about 90), but one LED's twinkle isn't;
  - the lamps (WispDriver.send_palette): the palette of colours sent, measured the same way. The lamps ease between
    palettes themselves, so what they then show (their own easing, any flash of theirs) can't be seen from here.
For the bar and the lamps, whether the desk asked light comes from its frame (all black: dark asked, as music's
black beat), not the Output, which asks a whole frame rather than one colour.

A line is written when a light is sent a lit frame that, against its last lit frame (dark frames between are skipped:
on and off themselves are the power events' business), is
  - a jump: one of its five LEDs (red, green, blue, warm white, cool white) or its dimmer moving by JUMP or more,
  - a swap: its white LEDs alone handing over to its colour LEDs alone (or back) at once, or
  - a dark blip: dark frames between the two, less than BLIP apart (a flash of dark), or up to GAP apart when the
    desk asked light all through the dark. Longer dark isn't compared (GAP): a light held very dim for a while can
    round to dark while still asked light, and coming back from that is no flash. A hold of a dark frame (out None:
    the same frame again) says nothing about whether the desk asked it, so it counts as neither.
Such a change is intended when the desk asked it and something moves that light in jumps by design (Desk.flash_driver:
the music on the run, the colour test): those are only counted, one line a minute ("intended", by what drove them),
and never use the caps below, so music can't crowd out a real flash. Every other one is unexplained and gets a line:
  - the desk didn't ask it: a hold or a stream started afresh (the light's own path, not a new frame of the desk's),
    a light dark though the desk asked for light, or a swap between white and colour though the desk asked the same
    kind of light both times (the music asks colours; the LEDs swapping under it is the bulb's or translation's);
  - or nothing moves the light in jumps by design: Living's day, a glide, a fade and firelight all move smoothly, so a
    jump in them is a finding whoever asked it.
Each line carries the light's last RING_SECONDS of frames (so the run-up can be seen), what the desk asked of it (the Output), which path sent it, and the desk's
situation then (Desk.flash_context: mode, scene, look, palette, glide, fade, the tests, the sun's hour, the music).
The situation's own changes (power on and off, mode, scene, look, palette, the tests, music) are lines too
(Desk.house_frame), so the file reads as a story. Sound is never recorded.

Only the house's desk (the Pi's service, live.may_reach_house) arms it (__main__), so tests and benches write
nothing. On by default there: logs/flash_log.off turns it off (checked once a second; a time in it, as for the
recordings, turns it back on then). Off, a light's send does one check and nothing more.

The file goes through the recordings' one writer thread (recording.Capture), so a send never waits on the disk. It
rolls over at FILE_BYTES with KEEP old files (flash_log.jsonl.1 ... .3), so it never takes more than about 4 MB. At
most PER_MINUTE lines a minute and PER_HOUR an hour: past either, lines are dropped, the desk log says so once, and
when the minute is up one line says how many were dropped (a storm is itself a finding, and at least the last
hour's lines survive it).

A line's moment is taken on the send (the light's frames as they stand, the desk's side, the time: tens of
microseconds), and its text is made later, at most one a MAKE_EVERY (on a later send or house frame), in the order
taken. Making one is the costly part (about 1.5 ms on the Pi 3B), and lights that flash together (the sunset hand-over,
a storm) would otherwise all be made in one tick and push it past its budget.

The numbers here are Claude's picks (not Peter's), each with its basis beside it.
"""
from __future__ import annotations

import datetime
import json
import logging
import math
import time
from collections import deque

import numpy as np

from .recording import LOGS, Capture

log = logging.getLogger("lightdesk")

OFF_FLAG, OUT = LOGS / "flash_log.off", LOGS / "flash_log.jsonl"
# Claude's pick: 40 of 255 in one frame. Measured on the Pi's own capture of firelight (25 Nov, 9 bulbs, 20 s, 2134
# frame-to-frame steps): the LEDs' biggest step was 7 (99% at or under 3) and the dimmer's 14 (99% under 9), so 40 is
# far above the flicker; a step of 40 on a channel at full is about a sixth of its light, which can be seen.
JUMP = 40
RING_SECONDS = 2.0     # Claude's pick: long enough to show a glide or flicker leading in, short enough to keep lines small
GAP = 1.5              # Claude's pick: frames further apart than this aren't compared (a bulb streams at least every
#                        keep_alive, 1 s, so a longer gap is a pause: the log off, the bulb held), seconds. A light
#                        that sends only on a change sets its own (FLASH_GAP: the lamps', WispDriver)
PER_MINUTE = 100       # Claude's pick: far more than any real evening's flashes; a storm past it is a finding in itself
PER_HOUR = 1000        # Claude's pick: lines were 0.5-2.6 KB (PC and Pi benches, 6 Dec), so an hour at the cap is at
#                        most about 2.6 MB and the 4 MB kept holds at least the last hour, whatever storm came after
BLIP = 0.25            # Claude's pick: dark between lit frames for less than this (about 10 frames) is a line; nobody
#                        turns the lights off and on that fast, and the desk's fades go through dim frames, not dark ones
FILE_BYTES = 1024 ** 2  # Claude's pick: 1 MB a file, as the desk log (lightdesk.log) rolls
KEEP = 3                # Claude's pick: with the live file, 4 MB at most
MAKE_EVERY = 0.02       # Claude's pick: one line's text at most a frame (the desk's tick is 22-23 ms). Measured on the
#                        Pi 3B (6 Dec): a line with its 2 s of frames took about 1.5 ms to make, and 11 at once made a
#                        17-18 ms tick. One a frame keeps any tick to one line's cost and still makes 50 a second,
#                        far above PER_MINUTE, so a burst of 11 is all written within about a quarter of a second


def _kind(leds: tuple) -> str | None:
    """'white' for the white LEDs alone, 'colour' for the colour LEDs alone, else None (both, or nothing lit)."""
    r, g, b, warm, cool = leds
    colour, white = r or g or b, warm or cool
    if white and not colour:
        return "white"
    if colour and not white:
        return "colour"
    return None


_PLACE = {"red": 0, "green": 1, "blue": 2, "warm": 3, "white": 3, "cool": 4}   # a channel's place in the five


def scales(channels, full=None) -> tuple:
    """A light of many LEDs or colours, for many(): each channel's (place in the five, factor to the bulbs' scale).
    full: each channel's mean at the light's brightest, when that's under 255 (the bar's power cap), so its mean is
    put on the bulbs' scale (its brightest is 255, as a bulb's is) and JUMP means the same share of its light. Worked
    out once a light (and again when its full changes), not each frame."""
    return tuple((_PLACE[c], 1.0 if full is None else 255 / max(full[i], 1)) for i, c in enumerate(channels))


def many(levels, scales) -> tuple[int, tuple]:
    """A light of many LEDs or colours (the bar's frame, the lamps' palette: rows of 8-bit levels, one a channel) in
    the log's one shape: (dimmer, (r, g, b, warm, cool)). scales: its channels' (scales() above). Each channel is its
    mean across the rows, on the bulbs' scale, rounded up (one lit LED keeps the light lit); one it hasn't is 0. It
    has no dimmer of its own: 255 lit, 0 dark. Called on the frame tick for every frame the bar and lamps send, so
    it's kept lean: one numpy sum for the bar's LEDs (a product with ones, numpy's quickest), plain Python for a
    short palette."""
    if isinstance(levels, np.ndarray):
        a = levels.reshape(-1, len(scales))
        rows = len(a)
        if rows:
            ones = _ONES.get(rows)
            if ones is None:
                ones = _ONES[rows] = np.ones(rows)
            sums = (ones @ a).tolist()
    else:
        rows = len(levels)
        sums = [sum(c) for c in zip(*levels)]
    if not rows:
        return 0, (0, 0, 0, 0, 0)
    per = 1 / rows
    leds = [0, 0, 0, 0, 0]
    for (place, k), s in zip(scales, sums):
        m = s * k * per
        m = 255 if m >= 255 else math.ceil(m - 1e-9)
        if m > leds[place]:
            leds[place] = m
    return (255 if any(leds) else 0), tuple(leds)


_ONES: dict[int, np.ndarray] = {}            # rows: ones to sum them by, for many() (one a length the bar has had)


def _key(driver) -> str:
    """Which light a driver is: its id in lights.json, else its address."""
    cfg = getattr(driver, "cfg", None)
    cfg = cfg if isinstance(cfg, dict) else {}
    # (the lamps' wisp has no address: its port, else its kind, as there's only one)
    return cfg.get("id") or getattr(driver, "ip", None) or cfg.get("port") or type(driver).__name__


ASKED = ("frame", "colour test")     # the paths that send a new frame the desk asked (not a hold, not a fresh stream)


def _asks_light(out) -> bool:
    """Whether the desk asked this light for any light (a dark frame it asked is no blip: music's black beat)."""
    if out is None or not out.on or out.brightness <= 0:
        return False
    if out.raw is not None:
        return any(out.raw)
    return (out.rgb is None or any(out.rgb)
            or any(w is not None and w[1] > 0 for w in (out.under, out.fade_white)))


def _asks(out) -> str | None:
    """The kind of light the desk asked: 'white', 'colour', or None (a blend of both, a hold, or a colour test's
    LEDs lighting both or neither)."""
    if out is None:
        return None
    if out.raw is not None:                     # (a bulb's five LEDs; a strip's raw levels can't say, so None)
        return _kind(tuple(out.raw)) if len(out.raw) == 5 else None
    if out.rgb is None:
        return "white"
    return "colour" if out.under is None and out.fade_white is None else None


def _swap_asked(was, out) -> bool:
    """Whether the desk asked a swap between white and colour: a different kind of light asked each time."""
    a, b = _asks(was), _asks(out)
    return a is not None and b is not None and a != b


def _wall(t: float | None = None) -> str:
    """The wall time, as lines give it (t: a time.time() taken earlier; default now)."""
    return (datetime.datetime.now() if t is None else datetime.datetime.fromtimestamp(t)).isoformat(
        timespec="milliseconds")


def _output(out) -> dict | None:
    """What the desk asked of the light, as a line shows it (None on the hold path, which resends the last frame)."""
    if out is None:
        return None
    o = {"on": out.on, "brightness": out.brightness,
         "rgb": None if out.rgb is None else [round(c, 1) for c in out.rgb], "kelvin": out.kelvin}
    if out.flame:
        o["flame"] = round(out.flame, 3)
    if out.under is not None:
        o["under"] = [round(out.under[0]), round(out.under[1], 3)]
    if out.fade_white is not None:
        o["fade_white"] = [round(out.fade_white[0]), round(out.fade_white[1], 3)]
    if out.raw is not None:
        o["raw"] = list(out.raw)
    return o


class FlashLog:
    """The one flash log (FLASH). Every light's send calls sent(); the desk calls situation() and gives context."""

    def __init__(self, capture: Capture | None = None):
        self.capture = capture if capture is not None else Capture(OFF_FLAG, OUT, binary=False, limit=FILE_BYTES,
                                                                   off=True, keep=KEEP)
        self.armed = False
        self.desk = None           # the house's Desk: flash_context (a line's desk side), flash_driver (intended?)
        self.rings: dict[str, deque] = {}     # light (_key): its recent frames (time, dimmer, leds)
        self.lit: dict[str, tuple] = {}        # light (_key): its last lit frame (time, dimmer, leds, out, _kind)
        self._lights: dict[int, list] = {}     # id(driver): [driver, its _key, its FLASH_GAP, its ring, its last frame
        #                                        lit (None before any)]: one look a frame finds all of it
        self.dark_unasked: set[str] = set()    # lights sent dark since their last lit frame though the desk asked light
        self.dark_asked: set[str] = set()      # lights sent dark since their last lit frame that the desk asked dark
        self._intended: dict[str, int] = {}    # this minute's intended jumps, by what drove them
        self._pending: deque = deque()         # lines to write, in order: a jump's moment (its text not made yet) or
        #                                        a ready line (the desk's situation, the minute's counts)
        self._made_at = float("-inf")          # when the last jump line's text was made
        self._situation = None
        self._minute = float("-inf")
        self._count = 0
        self._dropped = 0
        self._hour_lines: deque = deque()     # when each line of the last hour (any 60 minutes, not the clock's) was taken
        self._dropped_hour = False             # this minute's drops were (some of them) the hour's cap
        self._warned = False
        self._desk_failed = False
        self._failed = False

    def arm(self) -> None:
        """The house's desk: log from now on (unless the off flag says otherwise)."""
        self.armed = True

    def write_waiting(self) -> None:
        """Make and write every line waiting now, whatever the pace (stopping; tests)."""
        while self._pending:
            self._made_at = float("-inf")
            self._make_one(0.0)

    @property
    def on(self) -> bool:
        """Whether to look at sends now: armed, and not switched off (the writer's last look at the flag)."""
        return self.armed and self.capture.on

    def sent(self, driver, dim: int, leds: tuple, out, path: str, now: float | None = None,
             asks=None) -> None:
        """A light's frame went on the wire (only while on). path: which way it went ('frame', 'colour test', 'hold';
        ', stream started afresh' for the first frame of a new stream). asks: whether the desk asked it light, for a
        light whose Output can't say (the bar, the lamps: their frame), as a callable, asked only when the light went
        dark (the frame tick's work kept to what's needed); None reads it from out. Notes it, and writes
        a line if it jumped, swapped or blinked dark. Never raises: the light is sent whatever happens here."""
        try:
            now = time.monotonic() if now is None else now
            self._sent(driver, dim, leds, out, path, now, asks)
            if self._pending:
                self._make_one(now)
        except Exception:  # noqa: BLE001 — the log must never stop a send
            if not self._failed:
                self._failed = True
                log.exception("Flash log: couldn't note a send (the light was sent all the same)")

    def sent_levels(self, driver, levels, scales, out, path: str, asks=None) -> None:
        """As sent, for a light that sends many pixels or colours (the bar, the lamps): levels are what went on the
        wire, measured here by many() with the light's scales (or a callable giving them, worked out here), inside
        the same never-raise guard."""
        try:
            dim, leds = many(levels, scales() if callable(scales) else scales)
        except Exception:  # noqa: BLE001 — the log must never stop a send
            if not self._failed:
                self._failed = True
                log.exception("Flash log: couldn't note a send (the light was sent all the same)")
            return
        self.sent(driver, dim, leds, out, path, asks=asks)

    def _sent(self, driver, dim: int, leds: tuple, out, path: str, now: float, asks=None) -> None:
        # (on the frame tick for every light's every frame: kept lean, the line's work done only for a jump)
        known = self._lights.get(id(driver))
        if known is None or known[0] is not driver:
            if len(self._lights) > 64:            # (drivers made afresh many times: a reload, tests; 64 is far past
                #                                    the house's 11 lights, so it never clears in a steady evening)
                self._lights.clear()
            ip = _key(driver)
            ring = self.rings.get(ip)
            if ring is None:
                ring = self.rings[ip] = deque(maxlen=200)    # 2 s at the bulbs' fastest (about 45 a second), and spare
            known = self._lights[id(driver)] = [driver, ip, getattr(driver, "FLASH_GAP", GAP), ring,
                                                bool(ring[-1][1] and any(ring[-1][2])) if ring else None]
        _, ip, gap, ring, lit_before = known
        dark_before = lit_before is False
        ring.append((now, dim, leds))
        if not (dim and any(leds)):
            known[4] = False
            if out is not None or asks is not None:     # (a hold, out None, can't say: neither)
                asked = _asks_light(out) if asks is None else asks() if callable(asks) else asks
                (self.dark_unasked if asked else self.dark_asked).add(ip)
            return
        known[4] = True
        before = self.lit.get(ip)
        kind = _kind(leds)
        self.lit[ip] = (now, dim, leds, out, kind)
        if dark_before:
            dark_unasked, dark_asked = ip in self.dark_unasked, ip in self.dark_asked
            self.dark_unasked.discard(ip)
            self.dark_asked.discard(ip)
        else:
            dark_unasked = dark_asked = False    # (a lit frame after a lit one: not in either set)
        if before is None or now - before[0] > gap:
            return
        blip = dark_before and (now - before[0] < BLIP or (dark_unasked and not dark_asked))
        r, g, b, warm, cool = leds
        r0, g0, b0, warm0, cool0 = before[2]
        step = max(r - r0, r0 - r, g - g0, g0 - g, b - b0, b0 - b, warm - warm0, warm0 - warm, cool - cool0, cool0 - cool)
        dim_step = dim - before[1] if dim >= before[1] else before[1] - dim
        was = before[4]
        swap = was is not None and kind is not None and was != kind
        if step < JUMP and dim_step < JUMP and not swap and not blip:
            return
        asked = path in ASKED and not (blip and dark_unasked) and not (swap and not _swap_asked(before[3], out))
        if asked and (by := self._driver(driver, now)) is not None:
            self._intended[by] = self._intended.get(by, 0) + 1     # intended: counted, never a line of its own
            return
        if not self._take(now):          # past the cap: dropped before any of the line is made
            return
        why = []
        if blip:
            why.append(f"dark {round((now - before[0]) * 1000)} ms")
        if swap:
            why.append(f"swap {was} to {kind}")
        if step >= JUMP:
            why.append(f"leds {step}")
        if dim_step >= JUMP:
            why.append(f"dimmer {dim_step}")
        desk = None
        if self.desk is not None:
            try:
                desk = self.desk.flash_context(driver, now)
            except Exception:  # noqa: BLE001 — the log must never stop a send
                self.desk_trouble()
        # its moment, taken now (the frames copied as they stand); its text is made in _make_one
        self._pending.append((time.time(), now, driver, ", ".join(why), asked, path, dim, leds, out, tuple(ring), desk))

    def _make_one(self, now: float) -> None:
        """Write what's waiting, in order: ready lines straight away, and at most one jump line's text a MAKE_EVERY."""
        pending = self._pending
        while pending:
            if isinstance(pending[0], dict):
                self._write(pending.popleft())
                continue
            if now - self._made_at < MAKE_EVERY:
                return
            self._made_at = now
            wall, at, driver, why, asked, path, dim, leds, out, ring, desk = pending.popleft()
            line = {"t": _wall(wall), "light": _key(driver)}
            if getattr(driver, "ip", None):
                line["ip"] = driver.ip            # (a bulb's or the bar's address; the lamps have none)
            line |= {"why": why, "asked": asked, "path": path,
                    "dim": dim, "leds": list(leds), "out": _output(out),
                    # the run-up: [ms before this frame, dimmer, r, g, b, warm, cool], oldest first
                    "ring": [[round((at - t) * 1000), d, *l] for t, d, l in ring if at - t <= RING_SECONDS]}
            if desk is not None:
                line["desk"] = desk
            self._write(line)

    def _driver(self, driver, now: float) -> str | None:
        """What moves this light in jumps by design now (Desk.flash_driver), or None: no desk, or its
        trouble (then the jump gets its line)."""
        if self.desk is None:
            return None
        try:
            return self.desk.flash_driver(driver, now)
        except Exception:  # noqa: BLE001 — the log must never stop a send
            self.desk_trouble()
            return None

    def desk_trouble(self) -> None:
        """The desk couldn't say its side (Desk.house_frame's situation, or a line's): said in the desk log once a
        minute at most (_roll), so a fault that keeps coming shows, without a traceback every frame."""
        if not self._desk_failed:
            self._desk_failed = True
            log.exception("Flash log: couldn't read the desk's situation (lines go on without it)")

    def situation(self, state: dict, now: float | None = None) -> None:
        """The desk's situation (Desk.house_frame, while on): a line when any of it changed since the last look.
        These are never dropped (they come at the speed of hands, and explain the lines around them). Also closes the
        minute, so its counts (lines dropped, intended jumps) are written when it's up, not at the next line."""
        now = time.monotonic() if now is None else now
        self._roll(now)
        if state != self._situation:
            first = self._situation is None
            self._situation = state
            self._pending.append({"t": _wall(), "event": "started" if first else "situation", **state})
        if self._pending:
            self._make_one(now)             # (so lines waiting are written even when no light is being sent)

    def forget(self) -> None:
        """Switched off (Desk.house_frame, while not on): nothing waiting or remembered is kept for later, so coming
        back on starts afresh, with a 'started' line (what waited couldn't be written while off anyway)."""
        if self._situation is not None or self._pending or self.lit:
            self._pending.clear()
            self._situation = None
            self._intended = {}
            self.rings.clear()
            self._lights.clear()                # (they hold the rings)
            self.lit.clear()
            self.dark_unasked.clear()
            self.dark_asked.clear()

    def _hour_full(self, now: float) -> bool:
        hour = self._hour_lines
        while hour and now - hour[0] >= 3600:
            hour.popleft()
        return len(hour) >= PER_HOUR

    def _roll(self, now: float) -> None:
        """A new minute once one has passed (after a storm: one line, and the desk log, say how many were dropped;
        one line counts the minute's intended jumps)."""
        if now - self._minute >= 60:
            if self._dropped:
                log.info("Flash log: %d lines dropped in that minute (past %d a minute or %d an hour)", self._dropped,
                         PER_MINUTE, PER_HOUR)
                self._pending.append({"t": _wall(), "event": "dropped", "lines": self._dropped,
                                      "limit": "an hour" if self._dropped_hour else "a minute"})
            if self._intended:
                self._pending.append({"t": _wall(), "event": "intended", "jumps": self._intended})
                self._intended = {}
            self._minute, self._count, self._dropped, self._dropped_hour = now, 0, 0, False
            self._failed = self._desk_failed = False   # (trouble said again next minute if it's still there)
            if not self._hour_full(now):
                self._warned = False

    def _take(self, now: float) -> bool:
        """Room for one more light line under the caps (counted if so); past them it's dropped, said once."""
        self._roll(now)
        hour_full = self._hour_full(now)
        if self._count >= PER_MINUTE or hour_full:
            if not self._warned:
                self._warned = True
                log.warning("Flash log: more than %d lines this minute or %d this hour, dropping the rest",
                            PER_MINUTE, PER_HOUR)
            self._dropped += 1
            self._dropped_hour |= hour_full
            return False
        self._count += 1
        self._hour_lines.append(now)
        return True

    def _write(self, line: dict) -> None:
        self.capture.write(json.dumps(line, separators=(",", ":"), default=str) + "\n")   # (an odd value: as text)


FLASH = FlashLog()
