# 0009: The house's desk keeps a flash log, on by default

**Status:** Accepted, 7 Dec 2026, as a temporary diagnostic: to be removed once the flashes are caught. Peter, through
the manager: "It doesn't need to be free, but the benefits need to outweigh the costs." It costs about 0.4-0.6 ms a
tick while on (Pi bench), so `logs/flash_log.off` switches it off live (no restart) when the cost matters more.

## Context
The Living bulbs flash a wrong colour now and then (Peter saw one at 17:36 on 6 Dec). Nothing recorded what the bulbs
were sent at that moment, so each flash had to be guessed at. The suspect, not proven, is the sunset hand-over from
the white LEDs to the colour LEDs below 3000 K. Recordings ("record tonight") only run when asked, and a flash comes
when nobody is recording.

## Decision
- `lightdesk/flashlog.py` writes `logs/flash_log.jsonl` on the Pi: one line for each sudden change a light is sent (an
  LED or the dimmer moving by 40 of 255 or more against its last lit frame, the white LEDs alone handing to the colour
  LEDs alone, or dark between lit frames: under 0.25 s, or up to 1.5 s when the desk asked light all through), with the light's last 2 s of frames, what the desk asked of it, which path sent it, and the desk's
  situation (mode, scene, look, palette, glide, fade, tests, sun hour, music). Changes of power, mode, scene, look,
  palette, tests and music are lines too. Sound is never recorded.
- All 11 lights go through the one detector (`FlashLog.sent`), each from its own driver's send and in its shape
  (dimmer, red, green, blue, warm, cool), with what that light type has: the 9 bulbs send a dimmer, colour and
  white LEDs (so they can swap); the bar sends RGB only, each channel its mean over the 108 LEDs, put on the
  bulbs' 0-255 scale by the bar's own brightest (its power cap); the lamps send the mean of their palette (a new
  palette is a frame, an unchanged resend a hold), and as they send only on a change, their dark gap is the resend
  time plus 0.5 s. Neither the bar nor the lamps has a dimmer or white LEDs, so they never swap.
- A change is **intended** when the desk asked it (a frame or colour-test step of the desk's, not a hold or a fresh
  stream; not dark when it asked light; not a white/colour swap when it asked the same kind both times) and something
  drives that light in jumps by design (`Desk.flash_driver`, from what the desk already knows: `boss.layer` and
  `hearing.is_music`, so no second judge of what's intended): the music on the run in a scene (Theatre or Music,
  never Living's day; a glide or fade into it carries music's own jumps), or the colour test. Intended jumps are
  only counted, one `intended` line a minute, and never use the caps. Every other change is **unexplained** and
  gets its line (with `asked`): Living's day, firelight and a light of his own move smoothly, so a jump in them is a
  finding whoever asked it. During music, a bulb dark under 0.25 s or a swap music didn't ask for still
  gets a line.
- A line's moment is taken on the send (the frames as they stand, the desk's side, the time) and its text made at most
  one a frame afterwards, in order: a line costs about 1.5 ms on the Pi 3B, and 11 lights flashing in one tick made a
  17-18 ms tick (the bench's 16.5 ms one).
- Only the house's desk arms it; tests and benches never write it. It's on by default; `logs/flash_log.off` turns it
  off, and off costs one check per send; switched off, it forgets what it held, so back on starts with a `started`
  line.
- It goes through the recordings' one writer thread, rolls at 1 MB keeping 3 old files (4 MB at most), and writes at
  most 100 lines a minute and 1000 in any hour (said once in the desk log, then counted), so at least the last hour
  survives a storm. After a failed write it tries again a minute later.
- Every number in it is Claude's pick, labelled with its basis in the code.

## Consequences
- A flash Peter sees can be looked up by time and matched to its cause.
- Music's own jumps can't flood the log or crowd out a real flash; a flash during music still shows when it is a dark
  blip or a swap music didn't ask for. A jump music asked of a bulb shows only in the count (a known gap: one the
  desk asked by mistake during music would hide there).
- The log watches the frames sent, not the light the bulb makes: a flash made inside the bulb (its firmware) shows as
  no line, which is itself a finding.
- The bar is watched by its mean: a whole-bar or part-bar jump is seen (30 LEDs going full is a step of 86), a
  single LED's twinkle isn't (about 1). The lamps are watched by the palette handed to their writer, not their own
  easing, and a newer palette can replace one before it goes out.
- On the Pi (6 Dec, 9 bulbs plus the bar and lamps through their drivers, log off and on alternating in one run)
  the log adds about 0.8-0.9 ms to a tick's mean and lifts its worst from about 6 ms to 8.5-10 ms; garbage
  collection is no more frequent or longer with it on (0-3 runs a mode, each under 1 ms).
- Then cut (6 Dec, profiled, same bench): each light's measure scales are worked out once (`flashlog.scales`), the
  bar's levels are summed in one numpy call, a light's last state is kept with it instead of looked up, and what the
  desk asked is only read when a light goes dark. On the laptop the log's cost fell 40-45% (firelight +133 to
  +80 us a tick, music +148 to +105 us), all 11 lights still watched. What's left is numpy's and Python's per-call
  cost (about 4 us a bulb, 20 us the bar, 14 us the lamps on the laptop). Getting near free would mean moving the
  work to another thread (racing the desk state it reads, and the tick waiting on the GIL) or sampling (losing
  coverage); neither was done.
- On the Pi 3B (6 Dec 23:50, lights off, desk idle, `nice -n 19`, old and new code run twice each in turn, 2700
  ticks a mode): firelight +715 to +427 us a tick (40% less), music +832 to +548 us (34% less); worst tick on
  8.4-9.7 ms firelight, 6.5-6.9 ms music (off 6.0-6.7 ms).
