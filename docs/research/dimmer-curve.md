# The dimmer curve (9 Nov 2026)

> The curve itself (`lightdesk/dimmer.py`) is still in force. The Govee and WiZ columns and paragraphs below are a record:
> those bulbs were replaced by WLED bulbs in November 2026, which dim smoothly to black.

Peter: "Brightness seems funny on the lights. Lowest 10% seems to do more than the first 90%. Difference between 100
and 50 doesn't seem like much, but from 10 to 2 is huge." Until now every fader was light itself (50 = half the
light), and the eye sees light roughly as its cube root: half the light looks about three quarters as bright, and
the last tenth of the light holds about a third of what the eye can tell apart.

## What the trade uses

- **Square law** (theatre dimmers, ETC's "square" and "incandescent" curves, grandMA's square curve, most LED
  fixtures' "dimmer curve" menu next to linear and S-curve): output = fader². 50 gives 25% of the light.
- **CIE L\*** (the colour-science measure of lightness, what "looks half as bright" means): output = ((L\*+16)/116)³.
  50 gives 18% of the light. From fader 20 up it sits within a few points of the square law.
- Both send fader 1 to about 0.01-0.1% of the light. No light here can show that in white (Govee whites step in whole
  percent, WiZ whites stop at 10%), so the bottom tenth of the fader would do nothing.

## What the desk does (lightdesk/dimmer.py)

CIE L\*, anchored so fader 1 is 1% of the light (the dimmest whole step, and the old fader's bottom) and spread
evenly in lightness from there to 100. Fader 50 is 22% of the light and looks half as bright as 100; every step looks
the same size (tests/test_dimmer_curve.py).

Only the faders use it: the master and the room's brightness bar, each light's bar, Follows the sun's day / evening /
night, Theatre's bias / casual / bright, the room map's levels, and the house's sentences ("about 74%"). The phone,
the web page and the widget's desk all get them from the desk the same way. Inside, every level is light as before,
so no look, driver, low end or gamma changes, and everything saved (state.json's master, his brightness habits) gives
the same light as before, at a new number. Habits now count as "the same choice" within 10 steps of the fader, not 10%
of the light.

## Fader against what each light is sent

Through the real drivers (Govee whites step in whole percent; Govee colours hold the bulb at 20% and dim by the colour
below it; WiZ holds at 10% and, under it, makes whites from its colour LEDs (2700 K shown); the bar per LED; the lamps before their own gamma, floor 44):

| Fader | Light % | Light % before | Govee white | Govee colour (amber) | WiZ white | WiZ colour (amber) | Bar (white, per LED) | Lamps (sent, before their gamma) |
|---|---|---|---|---|---|---|---|---|
| 1 | 1.0 | 1 | 1% | 20% x 13/255 | 10% x 26/255 (colour LEDs, 2700 K) | 10% x 26/255 | 3/255 | 44/255 |
| 2 | 1.1 | 2 | 1% | 20% x 14/255 | 10% x 28/255 (colour LEDs, 2700 K) | 10% x 28/255 | 3/255 | 45/255 |
| 3 | 1.2 | 3 | 1% | 20% x 16/255 | 10% x 32/255 (colour LEDs, 2700 K) | 10% x 32/255 | 3/255 | 47/255 |
| 5 | 1.5 | 5 | 2% | 20% x 19/255 | 10% x 38/255 (colour LEDs, 2700 K) | 10% x 38/255 | 5/255 | 51/255 |
| 10 | 2.4 | 10 | 2% | 20% x 30/255 | 10% x 60/255 (colour LEDs, 2700 K) | 10% x 60/255 | 5/255 | 60/255 |
| 15 | 3.5 | 15 | 3% | 20% x 44/255 | 10% x 89/255 (colour LEDs, 2700 K) | 10% x 89/255 | 8/255 | 70/255 |
| 20 | 4.9 | 20 | 5% | 20% x 63/255 | 10% x 125/255 (colour LEDs, 2700 K) | 10% x 125/255 | 13/255 | 80/255 |
| 30 | 8.8 | 30 | 9% | 20% x 113/255 | 10% x 225/255 (colour LEDs, 2700 K) | 10% x 225/255 | 23/255 | 100/255 |
| 40 | 14.4 | 40 | 14% | 20% x 184/255 | 14% | 14% x 255/255 | 36/255 | 121/255 |
| 50 | 22.0 | 50 | 22% | 22% x 255/255 | 22% | 22% x 255/255 | 56/255 | 142/255 |
| 60 | 31.9 | 60 | 32% | 32% x 255/255 | 32% | 32% x 255/255 | 82/255 | 164/255 |
| 70 | 44.3 | 70 | 44% | 44% x 255/255 | 44% | 44% x 255/255 | 112/255 | 186/255 |
| 80 | 59.6 | 80 | 60% | 60% x 255/255 | 60% | 60% x 255/255 | 153/255 | 209/255 |
| 90 | 78.1 | 90 | 78% | 78% x 255/255 | 78% | 78% x 255/255 | 199/255 | 232/255 |
| 100 | 100.0 | 100 | 100% | 100% x 255/255 | 100% | 100% x 255/255 | 255/255 | 255/255 |

The kitchen island (WiZ) can't dim its white LEDs below 10%, so in a white look fader 1 to 38 sat at that floor.
Since 9 Nov, below 10% it makes the same white from its colour LEDs (the white's colour, held at 10% dimming, the
values carrying the rest) and keeps dimming with the other lights; at 10% and above the white LEDs take over again at
the same tint and level. If the colour LEDs' white turns out dimmer than the white LEDs' at the same setting (a step
at fader 38), a "colour_white_gain" evened it out (how many times dimmer). Since 27 Nov the WLED bulbs work out
the same match exactly from their colour profile's measured LEDs (ColourProfile.warm_on_colour_leds: the warm
LEDs' light and colour on the colour LEDs); the lights.json key is dropped.

The Govee bulbs' whites had the same problem one step lower: the brightness setting's dimmest step is 1%, so in a show
that dims a white look below 1% (quiet parts, fades into a blackout) they sat at 1% while the bar kept going. Since
10 Nov, below 1% they make the white from their colour LEDs too (brightness held at 1%, the colour values carrying the
rest, in 255 steps), and the white LEDs take over again at 1%. (A
plain look's fade to off still stops at 1% and switches off from there: fades between looks are whole-percent.)
