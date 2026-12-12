"""The output stage: what happens to a light's output between the layers' decision (boss.py) and its driver.
- Hall: the hallway's share of the room, before each light's translator (translate.py) turns desk colour into its
  own LEDs.
- FlashGuard: the flash limit (safety.FlashLimit) on what each light really shows, last, just before it's sent: each
  driver measures its own output (drivers.Driver.seen, by its translator), and the guard holds back whatever would
  be a flash there.
How the eye sees the colours is perception.py's.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from .colour import DeskColour, rgb_many
from .translate import desk_seen, wire_rows

TOLERANCE = 1e-3       # share of a light's white: a held-back light may show this much over its limit (rounding)
ROUNDS = 16            # passes at most to bring a light of many under its limit (the power cap moves as rows dim)
DIM_STEPS = 8          # halvings of a 0-100 level to a held one: 100/2**8 is under one wire step (8-bit, 100/255)


class Hall:
    """The hallway's share of the room, decided here and nowhere else. Two parts, each applied once:
    - follow(): a following room's light (Engine.echo, the hallway) at its share of the room's level, a path light
      late at night in Living (path_dim), never below FLOOR (someone may be walking through). The engine applies it
      to the show (share, its slow drift, then settle()); the desk works out where a light settles with the same
      call (Engine.followed, Desk._look_levels).
    - dim(): the hall dimmer, the hall bulbs a little below whatever the room shows them (Desk's hall_dimmer
      settings: `low` percent off at LOW_AT and below, `full` percent off at 100%, a straight line between, fading
      out near a bulb's minimum, where its steps are coarse)."""

    FLOOR = 12.0                       # the least a following room shows, in percent: enough to walk by
    LOW_AT = 20.0                      # percent: at and below this the dimmer's cut is the low-level one
    TAPER_FROM, TAPER_TO = 1.0, 6.0    # percent: the cut fades out between here and the bulb's minimum
    MAX_CUT = 50.0                     # the most either cut may be, in percent
    DEFAULTS = {"on": True, "full": 20.0, "low": 10.0}

    @staticmethod
    def path_dim(night: float) -> float:
        """Late at night in Living, a following room's path light dims to a glow (night: how late it is,
        fire.lateness: from just after dusk, 0.52, to the fire nearly down to embers, 0.92)."""
        return 1.0 + (0.3 - 1.0) * max(0.0, min(1.0, (night - 0.52) / 0.4))

    @classmethod
    def settle(cls, level: float, night: float | None = None) -> float:
        """A following light's level, its share already taken (and drifted): a path light's glow (night: how late
        it is, fire.lateness; None: not a path light now), never below the floor."""
        return max(level * (1.0 if night is None else cls.path_dim(night)), cls.FLOOR)

    @classmethod
    def follow(cls, light_id: str, level: float, echo: dict, night_path, night: float | None) -> float:
        """Where a light settles for a level of the room's, before the master: one in a following room (echo: light
        -> share) at its share, a path light (in night_path) at night (night: how late it is, fire.lateness; None when
        no path light is lit now), never below the floor; any other light, the level as it is."""
        if light_id not in echo:
            return level
        return cls.settle(level * echo[light_id], night if light_id in night_path else None)

    @classmethod
    def clean(cls, data: dict, base: dict | None = None) -> dict:
        """The dimmer's settings, sensible values only: on/off, and both cuts between 0 and MAX_CUT percent."""
        out = dict(base or cls.DEFAULTS)
        if not isinstance(data, dict):
            return out
        if "on" in data:
            out["on"] = bool(data["on"])
        for k in ("full", "low"):
            if k in data:
                try:
                    v = float(data[k])
                except (TypeError, ValueError):
                    continue
                if v == v:      # not NaN
                    out[k] = round(max(0.0, min(cls.MAX_CUT, v)), 1)
        return out

    @classmethod
    def cut(cls, level: float, full: float, low: float) -> float:
        """The hall's brightness (percent) for a room brightness (percent), through the dimmer."""
        if level <= 0:
            return level
        t = max(0.0, min(1.0, (level - cls.LOW_AT) / (100.0 - cls.LOW_AT)))
        c = low + (full - low) * t
        w = max(0.0, min(1.0, (level - cls.TAPER_FROM) / (cls.TAPER_TO - cls.TAPER_FROM)))
        c *= w * w * (3 - 2 * w)
        return level * (1 - c / 100.0)

    @classmethod
    def dimmed(cls, level: float, settings: dict) -> float:
        """A level through the dimmer, as its settings have it (as it is when the dimmer is off)."""
        return cls.cut(level, settings["full"], settings["low"]) if settings.get("on") else level

    @classmethod
    def dim(cls, out, settings: dict):
        """The output (drivers.Output) for a hall bulb, given what the room would show."""
        if not settings.get("on") or not out.on:
            return out
        level = out.exact if out.exact is not None else float(out.brightness)
        new = cls.cut(level, settings["full"], settings["low"])
        return replace(out, brightness=max(1, min(100, round(new))), exact=new)

    @classmethod
    def undim(cls, out, settings: dict):
        """The other way: the room's output a hall bulb showing out was given (what it was read showing at startup,
        in the room's terms, where the show's glide starts). Past what full brightness gives, full."""
        if not settings.get("on") or not out.on:
            return out
        level = out.exact if out.exact is not None else float(out.brightness)
        full, low = settings["full"], settings["low"]
        # cut() rises with the room's level up to its peak, then (with a cut that grows faster than the level, full
        # far above low) may fall a little: the read level is found on the rising part, at most the peak.
        lo, hi = 0.0, max((x / 10 for x in range(1001)), key=lambda x: cls.cut(x, full, low))
        if cls.cut(hi, full, low) > level:
            for _ in range(40):
                mid = (lo + hi) / 2
                if cls.cut(mid, full, low) < level:
                    lo = mid
                else:
                    hi = mid
        return replace(out, brightness=max(1, min(100, round(hi))), exact=hi)


def _once(fn):
    """fn, worked out at most once and only if asked: a guard measure the limit may want in decide and again in
    commit (one frame, one measure of what goes out)."""
    memo = []

    def once():
        if not memo:
            memo.append(fn())
        return memo[0]
    return once


def _close(a, b) -> bool:
    """np.allclose on two short colours, without numpy's cost on three numbers (same tolerances)."""
    return all(abs(x - y) <= 1e-8 + 1e-5 * abs(y) for x, y in zip(a, b))


class FlashGuard:
    """The flash limit on what each light really shows, the last thing before its driver (outputs.Outputs.send by
    Boss.decide): every light, every source, one measure. Each light's output is measured as its driver will show it
    (Driver.seen: its translator's LEDs, as light and colour after the profile, the white LEDs, the power cap), run
    through the limit (FlashLimit.decide), and held back where the limit says:
    - a held rise: the light (or LED) dimmed until it shows no more than the limit's level;
    - a held colour change: the colour it last showed, as near the limit's level as the light can show it;
    - a light of many: every row kept at or under what the limit let it show, so dimming some LEDs, which loosens
      the bar's power cap, can't brighten the others past it;
    - a raw output (a colour test's settled hold) held back in any way: sent as desk colour instead, so no
      calibration levels go out past the limit.
    Then the limit is told what the wire really shows (FlashLimit.commit), measured once on the output as it goes
    out, after every hold, dim and cap: what it counts and keeps is what the light showed, whatever it was asked.
    A light's level for the limit is its light as a percent of its own white at full; its colour, desk colour at its
    brightest channel 255, a dark row (or bulb) keeping its last lit colour, so coming back from black is a rise, not
    a change of colour too. Never depends on which light it is beyond its own driver and its own history."""

    def __init__(self, limit):
        self.limit = limit                  # safety.FlashLimit: the one limit (the engine's retriggers share it)
        self._shown: dict[str, tuple | np.ndarray] = {}   # per light: each row's last lit colour as shown (the limit's)
        self._desk: dict[str, np.ndarray] = {}    # per light of many: each row's last lit desk colour, top 255
        self._out: dict[str, object] = {}         # per light of one colour: the last lit output it let out
        self._last: dict[str, tuple] = {}         # per light: its last frame's time and input (_again)

    @staticmethod
    def _measure(light, out, frame, raw, capped: bool = True):
        driver = getattr(light, "driver", None)
        seen = getattr(driver, "seen", None)
        return seen(out, frame, raw, capped) if seen is not None else desk_seen(out, frame)

    def _lit(self, light, y, out, frame, raw) -> np.ndarray:
        """How lit each row's colour is (percent): its light against the most the light shows of that same colour
        (the output at full, each row's colour at its brightest), by the same measure, less any cap on the whole frame
        (the bar's power cap: it trims a frame, not a colour, as gives() has it; with it, a whole bar of white at 5%
        read as 9% of white's own). The red rule's "visibly lit", and the scale a full on/off is judged on
        (safety.DARK)."""
        full = replace(out, brightness=100, exact=100.0)
        if raw and out.raw is not None and frame is None:
            top = max(out.raw) if out.raw else 0
            full = replace(full, raw=tuple(c * 255.0 / top for c in out.raw) if top > 0 else out.raw)
        if frame is not None:
            top = (np.abs(frame).max(axis=1) if raw else rgb_many(frame).max(axis=1))[:, None]
            frame = np.where(top > 1e-9, frame * (255.0 / np.maximum(top, 1e-9)), 0.0)
        reach = np.asarray(self._measure(light, full, frame, raw, capped=False)[0], dtype=float)
        y = np.asarray(y, dtype=float)
        return np.where(reach > 1e-9, 100.0 * np.minimum(y / np.maximum(reach, 1e-9), 1.0), 0.0)

    def _colour(self, light_id: str, y, colour) -> np.ndarray:
        """The colour the limit judges: each row's own, or its last lit one where dark."""
        colour = np.array(colour, dtype=float).reshape(-1, 3)
        kept = self._shown.get(light_id)
        kept = None if kept is None else np.asarray(kept, dtype=float)
        dark = np.asarray(y) <= 0
        if kept is not None and len(kept) == len(colour):
            colour[dark] = kept[dark]
        return colour

    def apply(self, light, now: float, out, frame, raw: bool):
        """(out, frame, raw) as the layers decided it -> as the light may show it now. frame: None for a light of one
        colour, else rows of desk colour; raw: out.raw's LED levels go to the wire (translate.wire_rows)."""
        if frame is not None:
            frame = np.asarray(frame, dtype=float).reshape(-1, 3)
        if self._again(light, now, out, frame, raw):          # as it was, and let out as it was
            return out, frame, raw and (frame is not None or out.raw is not None)
        given = (out, raw, frame)
        if frame is None:
            out = self._one(light, now, out, raw)
            done = out, None, raw and out.raw is not None
        else:
            done = self._many(light, now, out, frame, raw)
        self._kept(light, now, *given)                      # only once decided and committed: a raise keeps nothing
        return done

    def _again(self, light, now: float, out, frame, raw: bool) -> bool:
        """Whether this light is sent again exactly what it was last frame, which the limit let out as it was
        (FlashLimit.steady: it wanted nothing held or shown), so the guard's answer and everything it kept are as
        they were: nothing measured, decided or committed (the measure, the most of a send's cost, is the same: the
        same input through the same translator, which is never changed in place, only made again). Its own state is
        as it was too: the colours a dark row keeps (_shown, _desk) are the ones last frame kept, and they took this
        input. The limit notes the frame's time (steady); anything else goes the whole way (apply), which keeps this
        frame's input once it has finished (_kept).
        The skip asks the limit's steady(), not decide() or commit(): a FlashLimit subclass that changes those must
        change steady to match (or return False from it), or a light holding still never reaches its own."""
        translator = getattr(getattr(light, "driver", None), "translator", None)
        last = self._last.pop(light.id, None)      # (gone until this frame finishes: a raise leaves nothing to reuse)
        if (last is not None and last[1] == out and last[2] == raw and last[3] is translator
                and (frame is None if last[4] is None else frame is not None and np.array_equal(frame, last[4]))
                and self.limit.steady(light.id, now, last[0])):
            self._last[light.id] = (now,) + last[1:]
            return True
        return False

    def _kept(self, light, now: float, out, raw: bool, frame) -> None:
        """This frame's input, kept for _again once the limit has decided and committed it."""
        translator = getattr(getattr(light, "driver", None), "translator", None)
        self._last[light.id] = (now, out, raw, translator, None if frame is None else frame.copy())

    def _judge_one(self, light_id: str, y, colour):
        """A light of one colour as the limit judges it: (level, colour), dark keeping its last lit colour (_colour)."""
        y0 = float(np.asarray(y, dtype=float).reshape(-1)[0])
        kept = self._shown.get(light_id)
        if y0 <= 0 and kept is not None and len(kept) == 1:
            return 100.0 * y0, tuple(float(c) for c in kept[0])
        return 100.0 * y0, tuple(float(c) for c in np.asarray(colour, dtype=float).reshape(-1)[:3])

    def _one(self, light, now: float, out, raw: bool):
        y, colour = self._measure(light, out, None, raw)
        level, colour = self._judge_one(light.id, y, colour)
        lit = _once(lambda: float(self._lit(light, y, out, None, raw)[0]))
        colour2, level2 = self.limit.decide(light.id, now, colour, level, lit)
        colour2 = tuple(float(c) for c in colour2)
        held_colour = not _close(colour2, colour)
        if level2 != level or held_colour:
            was_raw = raw and out.raw is not None
            raw_out = out
            out = replace(out, raw=None)            # (held back: no calibration levels go out past the limit)
            raw = False
            if was_raw and not held_colour:         # its rise held: the mix it shows, as desk colour (a raw
                out = self._as_desk_one(light, raw_out, colour)     # output's rgb is LED levels, white in raw)
            if held_colour:                       # its colour held: as it was sent (a white stays on its white LEDs,
                prev = getattr(light, "last_sent", None)   # a handover keeps its white share): what was last sent,
                if prev is None or not prev.on:             # or dark since, the last lit output the guard let out
                    prev = self._out.get(light.id)
                if prev is not None and prev.raw is None:   # (a raw output's rgb is LED levels, not desk colour)
                    out = replace(out, rgb=prev.rgb, kelvin=prev.kelvin, under=prev.under,
                                  fade_white=prev.fade_white, flame=prev.flame)
                else:                               # nothing lit let out yet, or raw: the colour the limit saw
                    out = replace(out, rgb=DeskColour(tuple(colour2)).to_rgb(), kelvin=None, under=None,
                                  fade_white=None, flame=0.0)   # (that colour alone: no white or firelight on it)
            out = self._fit(light, out, level2, brighten=held_colour or was_raw)
            y, colour = self._measure(light, out, None, False)
            level, colour = self._judge_one(light.id, y, colour)
            lit = _once(lambda: float(self._lit(light, y, out, None, raw)[0]))   # (held: what it shows now)
        # the limit told what the wire shows, measured once on the output as it goes out (let out as it was, the
        # measure decide asked for is reused)
        self.limit.commit(light.id, now, colour, level, lit)
        self._shown[light.id] = (colour,)
        return self._note(light, out, y)

    def _note(self, light, out, y):
        """out, kept as the light's last lit output where it shows light: the colour a later hold restores (as the
        light showed it, its white parts and all, never one the limit didn't let out)."""
        if out.on and float(np.asarray(y, dtype=float).reshape(-1)[0]) > 0:
            self._out[light.id] = out
        return out

    def _fit(self, light, out, level: float, brighten: bool):
        """A held light of one colour at the most it can show within the limit: no more than level (percent of its
        white, by its own measure) and nothing the limit holds back this frame. A held colour (brighten) is tried up
        to full brightness, so it shows the level the limit allows where the device can (a bulb's colour LEDs give
        a few percent of its white at most: at the brightness asked of its white, a held red was all but off)."""
        def fits(o):
            y, colour = self._measure(light, o, None, False)
            shown, colour = self._judge_one(light.id, y, colour)
            return shown <= level + 100 * TOLERANCE and not self.limit.breaks(
                light.id, colour, shown, lambda: float(self._lit(light, y, o, None, False)[0]))
        if not out.on:
            return out
        top = replace(out, brightness=100, exact=100.0) if brighten else out
        if fits(top):
            return top
        lo, hi = 0.0, top.exact if top.exact is not None else float(top.brightness)
        for _ in range(DIM_STEPS):              # (lands within one wire step below where it would show more)
            mid = (lo + hi) / 2
            if fits(replace(top, exact=mid)):
                lo = mid
            else:
                hi = mid
        if lo <= 0.0:                           # nothing fits: on but dark, level and exact both nought (as
            return replace(top, brightness=0, exact=0.0)    # drivers.WledE131SunBulb.reading gives a dark light)
        return replace(top, brightness=max(1, min(100, round(lo))), exact=lo)

    def _many(self, light, now: float, out, frame: np.ndarray, raw: bool):
        wire = wire_rows(light.profile, out, frame, raw) if raw else frame
        y, colour = self._measure(light, out, wire, raw)
        level = 100.0 * y
        colour = self._colour(light.id, y, colour)
        kept = self._desk.get(light.id)
        last = kept if kept is not None and len(kept) == len(frame) else _top_255(frame)
        lit = _once(lambda: self._lit(light, y, out, wire, raw))
        colour2, level2 = self.limit.decide(light.id, now, colour, level, lit)
        held_colour = ~np.isclose(np.asarray(colour2), colour).all(axis=1)
        work = frame
        if held_colour.any() or not np.array_equal(level2, level):
            if raw:                                 # held back: no calibration levels go out past the limit
                out, raw = replace(out, raw=None), False
                frame = self._as_desk(light, out, y, colour)    # (its rows are LED levels: as the colour they show)
                if kept is None or len(kept) != len(frame):
                    last = _top_255(frame)
            work = self._hold_many(light, out, frame, last, held_colour, np.asarray(level2) / 100.0)
            y, colour = self._measure(light, out, work, False)
            level = 100.0 * y
            colour = self._colour(light.id, y, colour)
            wire = work
            lit = _once(lambda: self._lit(light, y, out, wire, raw))   # (held: what it shows now)
        # the limit told what the wire shows, measured once on the output as it goes out (let out as it was, the
        # measure decide asked for is reused)
        self.limit.commit(light.id, now, colour, level, lit)
        self._shown[light.id] = colour
        self._desk[light.id] = np.where((y > 0)[:, None] & (rgb_many(work).max(axis=1) > 1e-9)[:, None],
                                        _top_255(work), last)
        return out, work, raw

    @staticmethod
    def _as_desk_one(light, out, colour):
        """A raw output of one colour (LED levels: a colour test) as desk colour showing the same: its driver's own
        (a bulb keeps its white LEDs' share, drivers.WledE131SunBulb.as_desk), or else the colour it was measured
        showing, that colour alone (a light whose raw is its red, green and blue). Its level is _fit's."""
        as_desk = getattr(getattr(light, "driver", None), "as_desk", None)
        if as_desk is not None:
            return as_desk(out)
        return replace(out, raw=None, rgb=DeskColour(tuple(colour)).to_rgb(), kelvin=None, under=None,
                       fade_white=None, flame=0.0)

    def _as_desk(self, light, out, y, colour) -> np.ndarray:
        """A raw output's rows (LED levels: a colour test's settled hold) as the desk colour they show: each row's
        measured colour, as bright as it showed (its light y), so a hold works on what the light really shows."""
        full = np.asarray(colour, dtype=float).reshape(-1, 3) * (np.asarray(y) > 0)[:, None]
        reach = np.asarray(self._measure(light, out, full, False, capped=False)[0], dtype=float)
        k = np.where(reach > 1e-9, np.minimum(np.asarray(y, dtype=float) / np.maximum(reach, 1e-9), 1.0), 0.0)
        return full * k[:, None]

    def _hold_many(self, light, out, frame, last, held_colour, target):
        """A light of many, held: each row with its colour held back at its last lit colour (dark if it has none),
        every row kept at or under what the limit let it show (dimming some LEDs loosens the bar's power cap, so
        others are measured again), and a row that would still show a flash the limit holds back goes dark."""
        top = rgb_many(frame).max(axis=1)
        restore = held_colour & (last.max(axis=1) > 0)
        work = frame.copy()
        work[restore] = last[restore] * (top[restore, None] / 255.0)   # its last colour, as bright on the bar
        work[held_colour & ~restore] = 0.0          # held, but never lit: no colour to go back to, so it goes dark
        under = work.copy()                         # each row's last level that showed at or under its target
        rising = np.zeros(len(work), dtype=bool)    # rows brightened last pass towards their target
        settled = np.zeros(len(work), dtype=bool)   # rows the wire can't bring nearer: its next step up is over
        rounds = 0
        while rounds < ROUNDS:
            y, colour = self._measure(light, out, work, False)
            over = y > target + TOLERANCE
            back = over & rising                    # brightened past it: the wire's whole steps jump over the
            if back.any():                          # target, so back to the step under it, as near as it gets
                work[back] = under[back]            # (not a round: it settles at least one row, and rising is
                settled |= back                     # cleared, so it can't come twice running)
                rising[:] = False
                continue
            rounds += 1
            under[~over] = work[~over]
            near = restore & (y > 0) & ~np.isclose(y, target, atol=TOLERANCE) & ~settled
            rising = near & (y < target)
            if not (over.any() or near.any()):
                bad = self._breaks_many(light, out, work, y, colour)
                if not bad.any():
                    return work
                work[bad] = 0.0                     # (a fall is never a flash)
                continue
            k = np.ones(len(work))
            fix = over | near
            k[fix] = target[fix] / np.where(y[fix] > 0, y[fix], 1.0)
            if over.any():                          # dimmed by what they show without the power cap: under the cap,
                free = self._measure(light, out, work, False, capped=False)[0]   # a dim only loosens it and
                k[over] = target[over] / np.maximum(np.maximum(free[over], y[over]), 1e-9)   # nothing shows any
                # less; and by the wire where it shows more (its whole steps round up), so each pass dims an over row
            room = 255.0 / np.maximum(rgb_many(work).max(axis=1), 1e-9)      # (no channel past full)
            work *= np.minimum(k, room)[:, None]
        while True:                                 # still over: dark, measured again each time (a dark row loosens
            y, colour = self._measure(light, out, work, False)   # the power cap for the rest); dark rows only
            bad = ((y > target + TOLERANCE) | self._breaks_many(light, out, work, y, colour)) & (y > 0)   # grow,
            if not bad.any():                       # so it ends within one pass a row
                return work
            work[bad] = 0.0

    def _breaks_many(self, light, out, work, y, colour) -> np.ndarray:
        """Which rows of work, shown, would be a flash the limit holds back this frame."""
        return self.limit.breaks(light.id, self._colour(light.id, y, colour), 100.0 * y,
                                 lambda: self._lit(light, y, out, work, False))


def _top_255(frame: np.ndarray) -> np.ndarray:
    """Each row's desk colour at its brightest channel 255 (dark rows 0)."""
    top = rgb_many(frame).max(axis=1)
    lit = top > 1e-9
    desk = np.zeros_like(frame)
    desk[lit] = frame[lit] * (255.0 / top[lit, None])
    return desk

