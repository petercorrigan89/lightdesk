# Definition of done

---

**Work:** Follows the sun test from a chosen hour &nbsp; **Branch:** `sun-test-from` &nbsp; **Builder:** sun-test-from
session &nbsp; **Date:** 6 Dec 2026

## 1. The goal, in Peter's terms

Watch the afternoon, sunset and evening on the real lights at any time of day, not only before about 16:15
(approved 6 Dec). The sped-up run can start from an hour he picks.

## 2. What he'll notice

`POST /api/follow-sun-test {"action": "start", "from": "13:00"}` (or `scripts\follow-sun-test.ps1 -From 13:00`): the
lights glide from where they are to 13:00 (up to 30 s, the same glide as a held hour, the nearer way round), then play
exactly the run that starts at 13:00 (today's sunset), then glide back to the real time by themselves.
**Must not change:** a start without "from" (the same run as before), its refusals (lights off, music playing, colour
test running, a run already going, not on Follows the sun), nothing saved or learned, the house on the real clock.

## 3. Tests that prove it

- [x] `tests/test_clock.py` StartFrom: it glides to the chosen hour then plays the very run started then; the whole way
      is a glide, forward only after the glide there; the glide goes the nearer way round; from the real hour is the
      plain run; one run at a time, and stop glides back; the typed hours are read one way (`clock.parse_clock`).
- [x] `tests/test_clock.py` OnTheDesk: from 13:00 on the desk (dry run, Living for the run, the mode found put back,
      nothing saved); every refusal kept with "from", and a bad "from" is a 400.
- [x] Tests are muted, open no windows and never touch real lights.
- [ ] Not automatic: how it looks on the real lights. Nearest check: Peter's eye test tonight (the runbook's Part 2).
- [x] Quiet full suite passes; ruff passes.

## 4. Structure check

- [x] No second system: the chosen start goes through the one clock (`Clock.start_run`, `_parts`), and the glide there
      is the held hour's glide (`_glide_s`, shared). "HH:MM" is read in one place (`clock.parse_clock`), now used by
      the colour test's `sun_step` too, instead of a second reader.
- [x] Nothing old to retire: it extends the existing run.
- [x] Only the output stage writes to the lights; the single-writer list didn't grow.

## 5. Review

- [x] Code review at high, findings fixed.
- [x] Rules check against the north star and the ADRs.

## 6. Demo

- [ ] Peter's eye test tonight, laid out in the Living look runbook.
