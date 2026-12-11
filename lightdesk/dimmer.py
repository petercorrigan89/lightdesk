"""The dimmer curve: where a fader sits against how much light the lights give.

Peter, 9 Nov 2026: "Lowest 10% seems to do more than the first 90%. Difference between 100 and 50 doesn't seem like
much, but from 10 to 2 is huge." The faders used to be light itself, and the eye doesn't see light in straight
proportion: half the light looks about three quarters as bright. Stage consoles fix this with a dimmer curve between
the fader and the output (the square law of theatre dimmers, the "incandescent" or square curves of ETC, grandMA and
LED fixtures). This one is CIE L*, the standard measure of how bright a light looks (lightness): a fader at 50 looks
half as bright as at 100, and every step along it looks about the same size. Between 20 and 100 it sits within a few
points of the square law; at the bottom the square law sends fader 1 to 0.01% of the light, which no bulb here can
show (the lights' bottom steps are whole percent), so it would leave the bottom tenth of the fader doing nothing. L* is
anchored instead so fader 1 is 1% of the light, the dimmest whole step every light can make (the old faders' bottom),
and the curve spreads perceptually even from there to 100.

Only the faders use it (the phone, the web page and the house's sentences all go through here): inside the desk
every level stays light, as before, so each look, the fire, the music, the hall dimmer, the drivers' own low ends
and gammas, and every saved level (the master in state.json, his brightness habits) give exactly the light they did.
"""
from __future__ import annotations

FLOOR = 1.0                                   # percent of light at fader 1
_L_FLOOR = 116 * (FLOOR / 100) ** (1 / 3) - 16  # its lightness (L*): about 9


def light(position: float) -> float:
    """Percent of light (0-100) for a fader position (0-100). Below 1 (between off and the first step, which only
    readings land on) it runs straight to 0."""
    p = max(0.0, min(100.0, float(position)))
    if p <= 1:
        return p * FLOOR
    lightness = _L_FLOOR + (p - 1) * (100 - _L_FLOOR) / 99
    return 100 * ((lightness + 16) / 116) ** 3


def position(level: float) -> float:
    """The fader position (0-100) for a percent of light: light's inverse."""
    y = max(0.0, min(100.0, float(level)))
    if y <= FLOOR:
        return y / FLOOR
    lightness = 116 * (y / 100) ** (1 / 3) - 16
    return 1 + (lightness - _L_FLOOR) * 99 / (100 - _L_FLOOR)


def shown(level: float) -> int:
    """A level of light as the phone shows it: the fader position, whole, and at least 1 while anything is lit."""
    return 0 if level <= 0 else max(1, round(position(level)))


def share_light(fraction: float) -> float:
    """A 0-1 setting from the phone's fader (Follows the sun's day, evening and night, Theatre's levels) as light, 0-1."""
    return light(float(fraction) * 100) / 100


def share_shown(fraction: float) -> float:
    """A 0-1 light setting as the phone's fader shows it, 0-1 (to the thousandth, as the phone sends them)."""
    return round(position(float(fraction) * 100) / 100, 3)
