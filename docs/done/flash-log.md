# Definition of done

---

**Work:** The flash log &nbsp; **Branch:** `flash-log` &nbsp; **Builder:** flash-log session &nbsp; **Date:** 6 Dec 2026

## 1. The goal, in Peter's terms

Catch the random colour flashes on the Living bulbs with enough around them to name the cause (he saw one at 17:36 on
6 Dec; the suspect, not proven, is the sunset white-to-firelight hand-over). Live only if it costs the Pi effectively
nothing.

## 2. What he'll notice

Nothing on the lights. On the Pi, `logs/flash_log.jsonl` fills with a line per sudden change a light is sent (all 11: bulbs, bar and lamps), and a line
per change of power, mode, look, palette, test or music ([operations.md](../operations.md#the-flash-log)).
**Must not change:** what any light is sent, and when; the desk's timing; recordings; nothing is heard or saved.

## 3. Tests that prove it

- [x] `tests/test_flashlog.py`: a jump of 40 is a line and 39 isn't, on an LED or the dimmer; a white/colour swap is a
      line, across dark frames too; a blink of dark is a line; a crossfade, slow off and on, frames 1.5 s apart, and another bulb's frames are not; firelight twice as rough as
      the Pi's own capture writes nothing; the line's 2 s run-up and Output; the desk's trouble never stops a line; the log's own trouble never stops a send.
- [x] The bar and the lamps through their own drivers: the mean in the log's shape, rounded up, the bar's put on the
      bulbs' scale; a whole-bar jump is a line with light and ip, a part-bar stretch is seen and a twinkle isn't; a
      black beat asked isn't a blink; the lamps' new palette is a frame, a resend a hold, all black dark asked.
- [x] The cap: 100 lines a minute and 1000 an hour, said once, then a dropped-count line; situation lines never dropped.
- [x] Intended or unexplained: music's asked jumps (swaps included) and the colour test's steps are only counted, once
      a minute, and never use the caps; once music stops they're lines again; a hold, a fresh stream, a swap or a dark
      blip the desk didn't ask for, and the desk's trouble, are lines even during music.
- [x] Paced: 11 bulbs flashing in one tick are all logged, in order, each with its own moment, one made a frame; the
      house frame writes what waits when no bulb is sent.
- [x] The bulb's sends: each path named (frame, colour test, hold, stream started afresh); a frame that didn't go isn't
      shown; off, nothing is looked at.
- [x] The file: on with no flag, off with it, back on at a time (said rightly); rolls at the limit keeping 3; a failed write or roll tries again a minute later; the real one is 1 MB x 4.
- [x] Nothing in the tests arms it; only the house's desk (`__main__`).
- [x] The desk's side: situation and context fields; a power change is a line from the house frame.
- [x] A compressed noon-to-midnight Follows the sun (sunset hand-over included) through the real drivers: no line.
- [x] Tests are muted, open no windows and never touch real lights.
- [x] Quiet full suite passes; ruff passes.

## 4. Structure check

- [x] No second system: it writes through the recordings' one writer thread (`recording.Capture`, which gained roll-over
      and an on-by-default flag), and the power rule moved from the server to `Desk.power_on`, used by both.
- [x] It only watches: the single-writer list didn't grow; the output stage only hands each driver the Output it
      already had (for the log), and what each light is sent is unchanged.

## 5. Review

- [x] Code review at high, findings fixed.
- [x] Rules check against the north star and the ADRs.

## 6. Demo

- [x] The Pi's cost (Pi 3B, 6 Dec 20:11, `nice -n 19` from a scratch folder, desk running and idle; the log's CPU time
      a tick of 22.5 ms, 11 bulbs; mean / p99 / max): off 0.02 / 0.04 / 0.84 ms; firelight 0.17 / 0.24 / 0.6 ms;
      music jumping every frame 0.24 / 0.32 / 0.65 ms, no lines; an unexplained storm 0.31 / 1.9 / 3.1 ms. Ticks
      above that (up to 4-5 ms, and one of 19 ms with the log off) were Python's garbage collection, which runs
      whatever the log does. The earlier 16.5 ms tick was 11 lines made in one tick at a minute's start (17-18 ms,
      measured, no gc); paced, the worst is 3.1 ms.
- [x] All 11 lights, log off and on alternating in blocks of 100 ticks in one run (Pi 3B, 6 Dec 21:20, `nice -n 19`,
      desk idle; wall per tick of the 9 bulbs' log calls plus the bar's and lamps' real drivers, 2700 ticks a mode;
      mean / p99 / max, ticks over 6 ms, gc runs): firelight off 3.19 / 4.74 / 6.25 ms, 1, 0 runs; on 3.97 / 5.36 /
      8.51 ms, 15, 2 runs (max 0.96 ms). Music off 3.11 / 4.27 / 5.97 ms, 0, 0 runs; on 3.99 / 5.69 / 9.72 ms, 20,
      0 runs. Every tick is over 2 ms either way (the bar's own driver work). A first run gave the same: gc 3 runs off,
      0 on. So gc isn't more frequent or longer with the log on; the log's own work is.
- [x] Cost cut (6 Dec, profiled on the laptop, same bench, all 11 lights, 3 runs): the log's added time a tick fell
      from +133 to +80 us (firelight) and +148 to +105 us (music), 40-45% less. Scales worked out once a light, the
      bar summed in one numpy call, a light's last state kept with it, the desk's ask read only when a light goes
      dark.
      On the Pi 3B (6 Dec 23:50, lights off, desk idle, `nice -n 19`, old and new code run twice each in turn, 2700
      ticks a mode): firelight +715 to +427 us a tick (40% less), music +832 to +548 us (34% less); worst tick on
      8.4-9.7 ms firelight, 6.5-6.9 ms music (off 6.0-6.7 ms).
- [ ] After deploy: the next flash Peter sees, looked up in the log.
