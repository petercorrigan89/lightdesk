"""The look: how the bar draws a phrase (music plan, step 1c step 3, "movement back").

Two families the director picks from on each phrase line:

  shapes   step 1's shapes, the base vocabulary: the snare slashes along the bar, the kick punches out from the middle
           or in from both ends, hats spark, stabs swell. Each look says whether the kick, hats and stabs take their
           travelling form (`travel`): the kick in from both ends, a hat spark that runs a few LEDs, a stab swell that
           slides across the bar.
  blocks   the bar cut into blocks (quarters, sixths or ninths) with one lit block, or a mirrored pair, stepping along
           it on the beat: a chase one way, a ping-pong back and forth, or a pair running out from the middle. The
           block always glides from one slot to the next (it never just switches on in place); the lead's hits flash
           it brighter. At most about one phrase in four (the director's weighting).

Each look also says which way the wobble's wave runs (`aim`: out, in, right or left; never the last look's) and how
many comets it makes (`count`), so phrase after phrase the movement changes direction and size.

Every look is tagged moving or in place (`moving`): the director never plays two in-place looks in a row.

The wobble has its own treatments: the carve (step 1's travelling wave), the stepper (three blocks stepping along at
the wobble's rate) and talk (the carve in one half, the stab's re-strikes swap the halves) may lead; pump (the carve inside
a meter from the middle) and squeeze (inside one width breathing with the swell) are the support layer only, never the
lead (`wobble_treatment`)."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

LAYOUTS = {"quarters": 4, "sixths": 6, "ninths": 9}
ORDERS = ("chase", "pingpong", "out")
STEP_RATE = {"beat": 1.0, "half": 2.0}       # slots a beat
LEAD_WOBBLES = ("carve", "stepper", "talk")
SUPPORT_WOBBLES = ("carve", "pump", "squeeze")
AIMS = ("out", "in", "right", "left")        # which way the wobble's wave runs: from the middle, to it, or along
COUNTS = (1, 2, 4)                           # how many comets the wave makes (fewer, wider; more, narrower)
MOVE_SHARE = {"beat": 0.6, "half": 1.0}     # a block glides over the first 60% of a beat's step, then holds (a
                                             # half-beat step glides all the way: never a jump of more than a few LEDs)


@dataclass(frozen=True)
class Look:
    family: str = "shapes"      # "shapes" or "blocks"
    travel: bool = False        # shapes: the kick, hats and stabs take their travelling form
    layout: str = "sixths"      # blocks: how the bar is cut
    order: str = "chase"        # blocks: chase, pingpong or out (a mirrored pair from the middle)
    way: int = 1                # blocks: which way the chase runs
    step: str = "beat"          # blocks: a slot a beat, or two
    wobble: str = "carve"       # how a wobble draws (see wobble_treatment)
    seed: int = 0
    picked: bool = False        # the director chose it (the default Look is step 1's shapes as they were)
    aim: str = "out"            # the wobble's wave: out from the middle, in to it, or along the bar right or left
    count: int = 2              # the wobble's wave: how many comets (2 is step 1's carve)

    def describe(self) -> str:
        if self.family == "blocks":
            return f"blocks: {self.layout}, {self.order} {'→' if self.way > 0 else '←'} a {self.step}, wobble {self.wobble}"
        return f"shapes{', travelling' if self.travel else ''}, wobble {self.wobble} {self.aim} x{self.count}"


def moving(look: Look, lead: str | None) -> bool:
    """Whether the look, with this lead, moves light along the bar (rather than lighting it in place)."""
    if look.family == "blocks" or lead in ("pad", "fill", "snare"):
        return True
    if lead == "wobble":
        return True                           # every treatment carries a travelling wave or a stepping block
    return look.travel                        # kick, hat, stab (or no lead): their travelling form or not


def wobble_treatment(look: Look | None, lead: str | None) -> str:
    """How the wobble draws now. Pump and squeeze are the support layer only: when the wobble leads they give way to
    the carve."""
    w = look.wobble if look is not None else "carve"
    if lead == "wobble" and w not in LEAD_WOBBLES:
        return "carve"
    return w


def ease(f: float, share: float = 0.6) -> float:
    """0 to 1 over the first `share` of a step, smooth at both ends, then held."""
    k = min(1.0, max(0.0, f / share))
    return k * k * (3 - 2 * k)


def slot(count: int, order: str, cursor: float, share: float = 0.6) -> tuple[float, int]:
    """(where the lit block is, in slots, possibly fractional; slots on its run) at a running cursor (slots stepped)."""
    i = math.floor(cursor)
    e = ease(cursor - i, share)
    if order == "out":
        m = max(1, count // 2)
        return (i % m) + e, m
    if order == "pingpong" and count > 1:
        period = 2 * (count - 1)
        p = i % period
        return (p + e if p < count - 1 else period - p - e), count
    return (i % count) + e, count


def block_mask(n: int, look: Look, beats: float) -> np.ndarray:
    """The lit block (or mirrored pair) `beats` beats into the look: soft-edged, a one-LED gap to the next slot,
    gliding between slots. A chase runs off one end and back on at the other."""
    count = LAYOUTS.get(look.layout, 6)
    pos, m = slot(count, look.order, beats * STEP_RATE.get(look.step, 1.0), MOVE_SHARE.get(look.step, 0.6))
    u = (np.arange(n) + 0.5) / n
    if look.order == "out":                   # a mirrored pair: x runs from the middle (0) to the ends (1)
        x, per = np.abs(u - 0.5) * 2, n / 2
    else:
        x, per = u, n
    if look.way < 0:
        x = 1 - x
    centre = (pos + 0.5) / m
    dist = np.abs((x - centre + 0.5) % 1.0 - 0.5) * per          # LEDs from the block's centre (wrapping)
    half = 0.5 * per / m - 1.0                                    # half a block, less a one-LED gap
    return np.clip(half - dist + 0.5, 0.0, 1.0)
