"""Flash safety: the one flash limit. Every light's answer passes it, every tick, in every mode: the flash guard
applies it last (output_stage.FlashGuard, from boss.Boss.decide, on what each light shows after its own translator),
and the shows book their quick retriggers with it (FlashLimit.retrigger), so music, scenes and the test tools all
answer to the same count. There is one per desk.

WCAG 2.3.1 ("three flashes or below threshold"): nothing may flash more than 3 times in any one second.
  * A general flash is a rise and fall in brightness of 10% or more.
  * A red flash is a change into or out of saturated red (red is at least 80% of the colour), which is
    treated as more provocative than other colours, so it counts even when the brightness barely changes.
    The limit is handed the colour each light actually shows (output_stage.FlashGuard measures it after the light's
    own translation, through Driver.seen, as desk colour: colour.py XYZ), so red is judged per light on its own
    measured output, not on another light's numbers. Red's share is that light expressed as the sRGB primaries'
    light (colour.rgb_many, 0-255 at full): a fixed change of basis, the same numbers PR 2's cuts were set on.
    Into red at RED_IN, back out only below RED_OUT: a deep red-orange sits right on the 80% line, and the last bit
    of rounding flicking it across isn't a change anyone sees (it counted thousands of "flashes" a song on the bar).
    The band is sized to that jitter and no wider: one rounding step on red and on another channel moves red's
    share by at most 1/total, so 0.02 covers it for any colour brighter than a total of 50 (of 765). A real flash
    between red and a red-orange (say 0.96 and 0.75) still counts every time.
The limit judges what each light actually gives out: output_stage.FlashGuard calls it last, after trim, master,
hall dimmer, glides and the light's own colour translation (raw calibration holds included), with the level as the
share of that light's own full white (Driver.seen) and the colour it shows. It holds back a 4th flash within a
second: brightness is held just under a flash, and a red change keeps the previous colour until the window clears.

The whole room counts too (Phase 1): lights flashing together are one flash of the room. Flashes on different lights
within COINCIDE of each other are one moment; a moment on at least ROOM_SHARE of the room's lights (a light of many
LEDs counts when at least that share of its LEDs flash) is a whole-room flash. After 3 of those within a second, a
light whose flash would make a 4th is held, the same way as above. A chase (a few lights at a time) never makes one,
so it's never held for the room. Without this, half the room and then the other half could each keep to 3 a second
and the room still flash 6 times.

On top of that, flashing comes in bursts (Peter, 21 Nov): rapid flashing lasts at most about a bar, then rests for
at least about two bars. The shows plan their quick retriggers in bars (retrigger, below); the gate is the backstop
in seconds, per light and per LED, so it rarely has anything to hold:
  * A flash is quick when it comes within QUICK of the one tried before it. Steady beat pulses are slower than
    that (a quarter note is 0.4 s at 150 BPM), so they never count as flashing.
  * A run of quick flashes is a burst. It may last BURST_S from its first flash: a bar is 2.0 s at 120 BPM and
    1.875 s at 128, so a one-bar burst fits down to about 109 BPM. A quick flash past that is held.
  * After a flurry (a burst of 3 or more flashes; a pair is a double hit, not flashing) or a burst cut short, no
    quick flash shows until REST_S after the burst's last flash: two bars are 3.75 s at 128 BPM and at least 3.5 s
    up to about 137 BPM. Single flashes at the beat's pace still show while it rests.

A full on/off counts whatever the colour (Peter, 3 Dec: "Yes, catch them"). Level is a share of the light's own
white, and some colours never reach a step of it (saturated blue, or RGB white, on a Sun bulb: about 4%), so the
same rise is also measured in the light's own colour: as a share of the most the light shows of that colour (`lit`).
A rise counts as a full on/off when, in those terms, it starts dark (under DARK) and climbs STEP or more; it is then
judged, held (just under a step of that colour) and its fall measured on that scale. Anything else, fades between
colours included, stays on the share of white (WCAG). DARK is Claude's choice, not a standard: a light showing less
than one step of its own colour is not on in the sense the step rule counts, so switching on from there is switching
on; a fade from a lit colour (blue to magenta, at full) starts far above it and stays on the share of white.

A held flash that stays wanted (the light held just under its rise, or kept off red) is the same flash tried again,
not a new one, so it doesn't keep a burst going on its own.
"""
from __future__ import annotations

import math

import numpy as np

from .colour import as_three, rgb_many, rgb_one

WINDOW = 1.15        # seconds: a touch over the 1-second rule, to stay on the safe side
MAX_FLASHES = 3
STEP = 9.0           # points of brightness (0-100) that count as a flash; a little under 10 for rounding
DARK = STEP          # (Claude's) a light switching on starts from under this, in its own colour's terms; see below
QUICK = 0.4          # seconds: a flash this soon after the one tried before it is flashing (see above)
LIT_TOP = 100.0      # lit (the share of a light's own colour at full) is a percent, at most this (not a pick: the
                     # bound of the measure itself, FlashGuard._lit). See _most_scale.
BURST_S = 2.2        # seconds: the longest a burst of quick flashes may run (about one bar)
REST_S = 3.5         # seconds: the rest after a burst before quick flashes show again (about two bars)
FLURRY = 2           # quick flashes in a burst (after its first) that make it flashing, not a double hit
RED_IN = 0.8         # red's share of the colour that makes it saturated red (WCAG)
RED_OUT = 0.78       # ...and the share it must fall below to leave it again (sized to rounding; see above)
# Known dim gap: a red-orange with a total of 31 to 49 can still be jittered across 0.78 by rounding. Nobody sees
# that at such a low level; it only spends some of that light's flash budget, so the band stays sized to the bright case.
COINCIDE = 0.2       # seconds: flashes on different lights closer than this are one flash of the room (to a µs)
ROOM_SHARE = 0.5     # the share of the room's lights (or a light's LEDs) that makes a flash a whole-room one
MIN_GAP = 1 / 3.0    # the quickest any show feature retriggers: 3 times a second


def is_saturated_red(colour, was: bool = False) -> bool:
    """Is this desk colour (XYZ) saturated red, given whether the light was (into red at RED_IN, out below RED_OUT)?"""
    three = as_three(colour)
    rgb = rgb_one(*three) if three is not None else rgb_many(colour)[0]
    total = sum(rgb)
    return total > 30 and rgb[0] / total >= (RED_OUT if was else RED_IN)


def _new_bursts() -> dict:
    """A light's burst state: its last two tries, its last shown flash, the burst under way (its first flash and
    how many quick flashes since), the end of its rest, whether a held flash is still wanted, and this frame's
    decision (FlashLimit.decide: when it was made and tried, what was wanted and what may show)."""
    return {"last": -np.inf, "prev": -np.inf, "shown": -np.inf, "start": -np.inf, "n": 0, "rest": -np.inf,
            "pending": False, "decided": -np.inf, "asked": -np.inf, "want": False, "ok": False}


def _resized(g: dict, n: int, now: float) -> dict:
    """A light of many whose row count changed (the lamps' palette follows the colour dial): its flash history
    carries over, so turning a dial never wipes a count. Rows it still has keep their own state, row for row (the
    palette keeps its first colours); a new row takes the whole state of the old row that flashed most in its window
    (ties: the one that flashed last), so it is held as that row is and measured from what that row last showed:
    its first frame is a flash if it rises or turns red from there."""
    old = len(g["trough"])                          # (at least one: a light of no rows starts afresh)
    times = g["times"]
    count = (now - times < WINDOW).sum(axis=1)     # flashes still in the window (older ones are forgotten anyway)
    busiest = int(np.lexsort((g["shown"], count))[-1])
    pick = np.minimum(np.arange(n), old - 1)
    pick[old:] = busiest
    return {k: (v[pick].copy() if isinstance(v, np.ndarray) else v) for k, v in g.items()}


def _tried(g: dict, now: float, fresh: bool) -> None:
    """A flash tried now: its timing noted (a held flash tried again keeps the time it was first tried)."""
    if fresh:
        g["prev"], g["last"] = g["last"], now


def _may(g: dict, now: float) -> bool:
    """Whether a flash tried now on one light may show (its timing already noted by _tried). Nothing is booked:
    a flash counts once the light has shown it (_book)."""
    if g["shown"] == now:                          # a second change in the frame that showed: one flash, already
        return True                                # counted, so it shows with it (never half a change on the wire)
    quick = g["last"] - g["prev"] < QUICK        # (timed when first tried: held, it stays as quick as it was)
    if len(g["times"]) >= MAX_FLASHES:
        return False
    if quick and (now < g["rest"] or (g["n"] and now - g["start"] > BURST_S)):
        if now >= g["rest"]:                       # the burst ran past its limit: it rests from its last flash
            g["rest"], g["n"] = g["shown"] + REST_S, 0
        return False
    return True


def _book(g: dict, now: float) -> None:
    """A flash one light showed now: counted in its window and its burst (once a frame)."""
    if g["shown"] == now:
        return
    if g["last"] - g["prev"] >= QUICK:
        if g["n"] >= FLURRY:                       # a flurry just ended: it rests from its last flash
            g["rest"] = g["shown"] + REST_S
        g["n"] = 0
    else:
        if not g["n"]:
            g["start"] = g["prev"]
        g["n"] += 1
    g["shown"] = now
    g["times"].append(now)


def _asker(level, lit, many: bool):
    """lit (see FlashLimit.__call__) as a function, measured at most once, and only if asked."""
    asked = []
    def lit_now():
        if not asked:
            if lit is None:
                asked.append(level.copy() if many else level)
            else:
                value = lit() if callable(lit) else lit
                asked.append(np.asarray(value, dtype=float) if many else float(value))
        return asked[0]
    return lit_now


def _rise_one(g: dict, level: float, lit_now):
    """A brightness flash on one light at level: a rise of a step from its last low point, on its share of white,
    or for a full on/off on the share of its own colour (scale: its points per point of white). (trough, scale,
    up); nothing is kept."""
    if g["rising"]:
        return g["trough"], g["scale"], False
    trough, scale = min(g["trough"], level), 1.0
    if (level > trough and trough < DARK           # (in its own colour it's at least as much: past DARK, no on/off)
            and (level - trough) * _most_scale(level, trough) >= STEP):   # (else no lit could make it one)
        s = max(1.0, lit_now() / level)
        if trough * s < DARK and (level - trough) * s >= STEP:
            scale = s
    return trough, scale, (level - trough) * scale >= STEP


def _red_one(g: dict, colour, lit_now):
    """A red flash on one light: changing into or out of saturated red while visibly lit. (red, change)."""
    red = is_saturated_red(colour, g["red"])
    return red, red != g["red"] and lit_now() >= 5


def _rise_many(g: dict, level: np.ndarray, lit_now):
    """_rise_one for every LED at once."""
    n = len(level)
    low = ~g["rising"]
    trough = np.where(low, np.minimum(g["trough"], level), g["trough"])
    scale = np.ones(n)
    maybe = low & (level > trough) & (trough < DARK)
    maybe &= (level - trough) * _most_scale(np.where(maybe, level, 1.0), trough) >= STEP   # (as _rise_one)
    if maybe.any():
        s = np.maximum(1.0, lit_now() / np.where(level > 0, level, 1.0))
        onoff = maybe & (trough * s < DARK) & ((level - trough) * s >= STEP)
        scale[onoff] = s[onoff]
    return trough, scale, low & ((level - trough) * scale >= STEP)


def _red_many(g: dict, colour: np.ndarray, lit_now):
    """_red_one for every LED at once."""
    red = saturated_red_many(colour, g["red"])
    change = red != g["red"]
    if change.any():
        change &= lit_now() >= 5
    return red, change


def _many_input(colour, level):
    return np.asarray(colour, dtype=float).reshape(-1, 3), np.array(level, dtype=float)



def _most_scale(level, trough):
    """The most a full on/off can scale a rise from trough to level, before measuring how lit the light is (works on
    numbers and on arrays). The scale is lit / level, and lit is at most LIT_TOP; and it counts only while the trough,
    scaled, stays under DARK, so it is under DARK / trough. A rise that falls short of STEP even at this scale is no
    on/off whatever the measure says, so the measure (a second pass through the light's translator) is skipped."""
    if not isinstance(level, np.ndarray) and not isinstance(trough, np.ndarray):   # one light: plain numbers
        return max(1.0, min(LIT_TOP / max(level, 1e-9), DARK / max(trough, 1e-9)))
    by_lit = LIT_TOP / np.maximum(level, 1e-9)
    by_dark = DARK / np.maximum(trough, 1e-9)
    return np.maximum(1.0, np.minimum(by_lit, by_dark))


class FlashLimit:
    """The one flash limit: per light, per LED and for the whole room. A light's level is a number (a bulb) or an array (a light made of many LEDs or colours:
    the bar's 108 LEDs, the lamps' palette), every LED then checked on its own, all in one go (numpy): the bar's
    LEDs one by one, 40 times a second, filled a Raspberry Pi 3's core. Each LED keeps exactly the state a single
    light keeps, and the same rules apply step for step. A change of length carries the history over (_resized).
    With hold=False it only measures (the scorecard): nothing is held back, and `flashed` marks what flashed on the
    last call (a bool for a single light, an array for many), and `wholes` the room's whole-room flashes.
    The room is every light seen within the last WINDOW."""

    def __init__(self, hold: bool = True):
        self.state: dict[str, dict] = {}
        self.hold = hold
        self.flashed: bool | np.ndarray = False
        # the room: when each light was last seen, the moment under way, and its whole-room flashes in the window
        self.seen: dict[str, float] = {}
        self.moment: tuple[float, set[str], bool] = (-math.inf, set(), False)   # (start, lights flashed, whole)
        self.wholes: list[float] = []
        self.whole_count = 0                       # every whole-room flash so far (measuring: the scorecard)
        # the shows' quick retriggers, planned in bars (retrigger)
        self.plan_start: float | None = None       # the open window's first flash (the retrigger before the quick one)
        self.plan_bar: int | None = None           # the bar it opened in
        self.plan_last = -math.inf                 # the last quick retrigger
        self.rest_bar: int | None = None           # the bar the last window opened in (it rests two bars past the next)

    def __call__(self, light_id: str, now: float, colour, level, lit=None):
        """A light's colour (as desk colour, XYZ: one, or n x 3 with level an array) and level (0-100, the share of
        its own full white) through the limit, for a caller that shows exactly what it is given: the (colour, level)
        it may show, the colour held back to its last, the level held under a flash, and that kept as shown.
        lit (0-100, like level): how lit that colour is, as a share of the most the light shows of that same colour,
        the red rule's "visibly lit" and the scale of a full on/off (a bulb's colour LEDs give a few percent of its white
        at most, so share of white would leave its reds and its blue on/offs never counted); None: level. Either the
        value or a function giving it, asked only when it can matter: a colour changing into or out of red, or a rise
        from under DARK (measuring it costs a second translation).
        A caller whose output can't show exactly that (output_stage.FlashGuard: a held colour on a bulb's colour
        LEDs, a power cap) uses decide, breaks and commit instead, and commits what its output really shows."""
        memo = []
        def once():                                # lit, measured at most once
            if not memo:
                memo.append(lit() if callable(lit) else lit)
            return memo[0]
        given = None if lit is None else once
        colour2, level2 = self.decide(light_id, now, colour, level, given)
        shown = given
        before, after = np.asarray(level, dtype=float), np.asarray(level2, dtype=float)
        if given is not None and not np.array_equal(before, after):
            def shown():                           # held lower: as lit, in the same proportion
                got = np.asarray(once(), dtype=float)
                out = np.where(before > 0, got * after / np.where(before > 0, before, 1.0), got)
                return out if out.ndim else float(out)
        self.commit(light_id, now, colour2, level2, shown)
        return colour2, level2

    def decide(self, light_id: str, now: float, colour, level, lit=None):
        """What this light (colour and level as __call__ has them) may show now: (colour, level), with a flash the
        limit holds back held, its colour at the last shown, its level under a step from its low point. Nothing is
        counted here: a flash counts once commit is told the light showed it. Each frame: decide, then commit."""
        self.seen[light_id] = now
        if isinstance(level, np.ndarray):
            return self._decide_many(light_id, now, *_many_input(colour, level), lit)
        return self._decide_one(light_id, now, colour, level, lit)

    def breaks(self, light_id: str, colour, level, lit=None):
        """Whether showing this (colour and level, as decide had them) now would be a flash decide didn't allow this
        frame (one light: a bool; many: an array, per LED). An output that can't show what decide gave it tries
        what it can show against this."""
        g = self.state.get(light_id)
        if g is None:                              # never decided: nothing held back
            return np.zeros(len(level), bool) if isinstance(level, np.ndarray) else False
        if isinstance(level, np.ndarray):
            colour, level = _many_input(colour, level)
            lit_now = _asker(level, lit, True)
            up = _rise_many(g, level, lit_now)[2]
            return (up | _red_many(g, colour, lit_now)[1]) & ~g["ok"]
        lit_now = _asker(level, lit, False)
        return (_rise_one(g, level, lit_now)[2] or _red_one(g, colour, lit_now)[1]) and not g["ok"]

    def commit(self, light_id: str, now: float, colour, level, lit=None):
        """What this light really showed now (after decide, measured on the output as it went out): kept as its
        state, its flashes counted. A held flash it didn't show is still wanted next frame. Returns (colour, level,
        flashed). (steady keeps the state as decide and commit would for a light holding still: a change to the state
        either keeps goes there too; tests.test_flash_steady compares the two.)"""
        if isinstance(level, np.ndarray):
            return self._commit_many(light_id, now, *_many_input(colour, level), lit)
        return self._commit_one(light_id, now, colour, level, lit)

    def steady(self, light_id: str, now: float, since: float) -> bool:
        """A light showing again exactly what it showed at `since`, its last frame (the same colour and level,
        measured the same way: the caller knows its input is unchanged), when that frame wanted nothing: decide and
        commit now would want nothing again and change nothing but the frame's time (its low point, its high and its
        red already took that level and colour, so measured from there it is no rise and no red change). Kept as
        decide and commit would keep it; True. Anything wanted or still held then, or decided by anyone since:
        False, nothing kept, and the caller decides and commits as ever (tests.test_flash_steady). The flash guard's
        saving on a light that holds still (output_stage.FlashGuard)."""
        g = self.state.get(light_id)
        if g is None:
            return False
        many = "many" in g
        if many:
            if not len(g["trough"]) or (g["decided"] != since).any() or g["want"].any() or g["pending"].any():
                return False
        elif g["decided"] != since or g["want"] or g["pending"]:
            return False
        self.seen[light_id] = now
        if many:
            n = len(g["trough"])
            times = g["times"]
            times[now - times >= WINDOW] = -np.inf     # (as decide forgets them)
            g["decided"], g["want"], g["ok"] = np.full(n, now), np.zeros(n, bool), np.zeros(n, bool)
            g["pending"], self.flashed = np.zeros(n, bool), np.zeros(n, bool)
        else:
            g["times"] = [t for t in g["times"] if now - t < WINDOW]
            g["decided"], g["want"], g["ok"], g["pending"] = now, False, False, False
            self.flashed = False
        return True

    def _state_one(self, light_id: str, colour, level: float) -> dict:
        g = self.state.get(light_id)
        if g is None or "many" in g:
            g = self.state[light_id] = {"trough": level, "crest": level, "rising": False, "scale": 1.0, "times": [],
                                        "red": is_saturated_red(colour), "colour": colour, **_new_bursts()}
        return g

    def _state_many(self, light_id: str, now: float, colour: np.ndarray, level: np.ndarray) -> dict:
        n = len(level)
        g = self.state.get(light_id)
        if g is None or "many" not in g or not len(g["trough"]):
            g = self.state[light_id] = {"many": True, "trough": level.copy(), "crest": level.copy(),
                                        "rising": np.zeros(n, bool), "scale": np.ones(n),
                                        "times": np.full((n, MAX_FLASHES), -np.inf),
                                        "red": saturated_red_many(colour), "colour": colour.copy(),
                                        **{k: np.full(n, v) for k, v in _new_bursts().items()}}
        elif len(g["trough"]) != n:
            g = self.state[light_id] = _resized(g, n, now)
        return g

    def _decide_one(self, light_id: str, now: float, colour, level: float, lit=None):
        g = self._state_one(light_id, colour, level)
        g["times"] = [t for t in g["times"] if now - t < WINDOW]
        lit_now = _asker(level, lit, False)
        trough, scale, up = _rise_one(g, level, lit_now)
        change = _red_one(g, colour, lit_now)[1]
        want = up or change
        ok = want
        if self.hold and want:
            _tried(g, now, fresh=not g["pending"])
            g["asked"] = now
            ok = not self._room_full(light_id, now) and _may(g, now)   # (the room's 4th whole-room flash: waits)
        g["decided"], g["want"], g["ok"] = now, want, ok
        if want and not ok:
            if up:
                level = trough + (STEP - 1) / scale
            if change:
                colour = g["colour"]                # hold the previous colour for now
        return colour, level

    def _commit_one(self, light_id: str, now: float, colour, level: float, lit=None):
        g = self._state_one(light_id, colour, level)
        lit_now = _asker(level, lit, False)
        flashed = False
        if g["rising"]:                            # a fall of a step from the high ends the rise
            g["crest"] = max(g["crest"], level)
            if (g["crest"] - level) * g["scale"] >= STEP:
                g["rising"], g["trough"] = False, level
        else:
            g["trough"], scale, up = _rise_one(g, level, lit_now)
            if up:
                g["rising"], g["crest"], g["scale"], flashed = True, level, scale, True
        g["red"], change = _red_one(g, colour, lit_now)
        g["colour"] = colour
        flashed = flashed or change
        if self.hold and flashed:
            if g["asked"] != now:                  # (shown without being tried: timed now)
                _tried(g, now, fresh=True)
            _book(g, now)
        g["pending"] = g["decided"] == now and g["want"] and not flashed   # (still wanted next frame: tried again)
        self.flashed = flashed
        if flashed:
            self._room_note(light_id, now)
        return colour, level, flashed

    def _decide_many(self, light_id: str, now: float, colour: np.ndarray, level: np.ndarray, lit=None):
        n = len(level)
        g = self._state_many(light_id, now, colour, level)
        times = g["times"]
        times[now - times >= WINDOW] = -np.inf       # forget flashes more than a window ago
        lit_now = _asker(level, lit, True)
        trough, scale, up = _rise_many(g, level, lit_now)
        change = _red_many(g, colour, lit_now)[1]
        want = up | change
        ok = want.copy()
        if self.hold and want.any():
            fresh = want & ~g["pending"]
            g["prev"] = np.where(fresh, g["last"], g["prev"])
            g["last"] = np.where(fresh, now, g["last"])
            g["asked"] = np.where(want, now, g["asked"])
            # A flash of most of the light is a flash of the whole light: with the room's 3 in the window, all of it
            # waits.
            if want.sum() >= ROOM_SHARE * n and self._room_full(light_id, now):
                ok[:] = False
            else:
                ok = want & self._may_many(g, now, want, (times > -np.inf).sum(axis=1))
        g["decided"], g["want"], g["ok"] = np.full(n, now), want, ok
        held = want & ~ok
        if held.any():
            rise = held & up
            level[rise] = trough[rise] + (STEP - 1) / scale[rise]
            colour = np.where((held & change)[:, None], g["colour"], colour)   # hold the previous colour for now
        return colour, level

    def _commit_many(self, light_id: str, now: float, colour: np.ndarray, level: np.ndarray, lit=None):
        n = len(level)
        g = self._state_many(light_id, now, colour, level)
        lit_now = _asker(level, lit, True)
        rising = g["rising"]
        trough, scale, up = _rise_many(g, level, lit_now)
        crest = np.where(rising, np.maximum(g["crest"], level), g["crest"])
        down = rising & ((crest - level) * g["scale"] >= STEP)   # a fall of a step from the high ends the rise
        crest[up] = level[up]
        trough[down] = level[down]
        g["scale"] = np.where(up, scale, g["scale"])
        g["rising"] = (rising & ~down) | up
        g["trough"], g["crest"] = trough, crest
        g["red"], change = _red_many(g, colour, lit_now)
        g["colour"] = colour.copy()
        flashed = up | change
        if self.hold and flashed.any():
            fresh = flashed & (g["asked"] != now)    # (shown without being tried: timed now)
            g["prev"] = np.where(fresh, g["last"], g["prev"])
            g["last"] = np.where(fresh, now, g["last"])
            self._book_many(g, now, flashed)
        g["pending"] = (g["decided"] == now) & g["want"] & ~flashed   # (still wanted next frame: tried again)
        self.flashed = flashed
        if n and flashed.sum() >= ROOM_SHARE * n:
            self._room_note(light_id, now)
        return colour, level, flashed

    def _need(self, now: float) -> int:
        """How many lights flashing together make a whole-room flash: half the lights seen in the last WINDOW."""
        self.seen = {k: t for k, t in self.seen.items() if now - t < WINDOW}
        return max(1, math.ceil(ROOM_SHARE * len(self.seen)))

    def _room_full(self, light_id: str, now: float) -> bool:
        """Whether a flash on this light now would make the room's 4th whole-room flash in the window. A flash
        joining a moment that is already whole, or one this light is already in, adds none; nor do fewer lights
        than half the room (a chase), so those always go to the per-light rules."""
        if not self.hold:
            return False
        self.wholes = [t for t in self.wholes if now - t < WINDOW]
        if len(self.wholes) < MAX_FLASHES:
            return False
        start, lights, whole = self.moment
        if now - start >= COINCIDE - 1e-6:                # this flash would start a new moment
            lights, whole = set(), False
        if whole or light_id in lights:
            return False
        return len(lights) + 1 >= self._need(now)

    def _room_note(self, light_id: str, now: float) -> None:
        """A flash shown on this light now: it joins the moment under way (or starts one), and the moment that
        reaches half the room is a whole-room flash."""
        start, lights, whole = self.moment
        if now - start >= COINCIDE - 1e-6:
            start, lights, whole = now, set(), False
        lights.add(light_id)
        if not whole and len(lights) >= self._need(now):
            whole = True
            self.wholes = [t for t in self.wholes if now - t < WINDOW] + [now]
            self.whole_count += 1
        self.moment = (start, lights, whole)

    def retrigger(self, now: float, last: float, bar: int | None, beat: float) -> bool:
        """Whether a show feature last retriggered at `last` may retrigger now (Peter, 21 Nov: flashing comes in
        bursts of at most a bar, then at least two bars' rest). The room's quick retriggers (the hit bursts and the
        pattern's steps on the hits) share one window: a quick one opens it, and it stays open to the next bar line,
        never longer than the whole beats that fit in BURST_S. Then it rests: no quick retrigger until the bar line
        at least two bars after the one that closed it, and at least REST_S after the last one. Retriggers at a
        beat's pace (QUICK apart or more) aren't flashing and always go. Planned in bars, the light-by-light limit
        above has next to nothing to hold; whatever it lets through still passes that limit at the output."""
        gap = now - last
        if gap >= QUICK:
            return True
        if gap < MIN_GAP:
            return False
        if self.plan_start is not None:
            limit = max(1, math.floor(BURST_S / beat)) * beat if beat > 0 else BURST_S
            if (bar is not None and bar != self.plan_bar) or now - self.plan_start >= limit:
                self.plan_start, self.rest_bar = None, self.plan_bar   # the bar line (or the limit) closed it
        if self.plan_start is None:
            if now - self.plan_last < REST_S:
                return False
            if bar is not None and self.rest_bar is not None and self.rest_bar <= bar < self.rest_bar + 3:
                return False                                            # two whole bars after the one that closed it
            self.plan_start, self.plan_bar = last, bar
        self.plan_last = now
        return True

    @staticmethod
    def _may_many(g: dict, now: float, want: np.ndarray, count: np.ndarray) -> np.ndarray:
        """_may for every LED at once: which of the flashes wanted now may show."""
        with np.errstate(invalid="ignore"):                    # (LEDs never tried: -inf less -inf, not wanted)
            quick = g["last"] - g["prev"] < QUICK
        same = want & (g["shown"] == now)          # a second change in the frame that showed: one flash, already
        want = want & ~same                        # counted, so it shows with it (never half a change on the wire)
        room = count < MAX_FLASHES
        resting = now < g["rest"]
        over = (g["n"] > 0) & (now - g["start"] > BURST_S)
        cut = want & room & quick & ~resting & over          # the burst ran past its limit: rests from its last flash
        g["rest"] = np.where(cut, g["shown"] + REST_S, g["rest"])
        g["n"] = np.where(cut, 0, g["n"])
        return (want & room & ~(quick & (resting | over))) | same

    @staticmethod
    def _book_many(g: dict, now: float, rows: np.ndarray) -> None:
        """_book for every LED at once: each flash shown now noted in a free slot of its window (or, past the
        limit, over its oldest: a flash shown is always counted)."""
        rows = rows & (g["shown"] != now)
        if not rows.any():
            return
        with np.errstate(invalid="ignore"):
            quick = g["last"] - g["prev"] < QUICK
        q, slow = rows & quick, rows & ~quick
        g["rest"] = np.where(slow & (g["n"] >= FLURRY), g["shown"] + REST_S, g["rest"])   # a flurry just ended
        g["start"] = np.where(q & (g["n"] == 0), g["prev"], g["start"])
        g["n"] = np.where(slow, 0, g["n"] + q)
        g["shown"] = np.where(rows, now, g["shown"])
        idx = np.flatnonzero(rows)
        g["times"][idx, np.argmin(g["times"][idx], axis=1)] = now


def saturated_red_many(colour: np.ndarray, was: np.ndarray | None = None) -> np.ndarray:
    """is_saturated_red for every LED's desk colour (n x 3, XYZ) at once, each by whether it was."""
    rgb = rgb_many(colour)
    total = rgb[:, 0] + rgb[:, 1] + rgb[:, 2]
    line = RED_IN if was is None else np.where(was, RED_OUT, RED_IN)
    with np.errstate(divide="ignore", invalid="ignore"):
        return (total > 30) & (rgb[:, 0] / np.where(total > 0, total, 1.0) >= line)
