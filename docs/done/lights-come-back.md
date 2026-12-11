# Definition of done

---

**Work:** Lights come back by themselves (Part B) &nbsp; **Branch:** `lights-come-back` &nbsp; **Builder:**
lights-come-back session &nbsp; **Date:** 7 Dec 2026

## 1. The goal, in Peter's terms

A networked light (the WLED bulbs or the bar) that drops off, gets switched off at the wall, or gets a new address
from the router comes back on its own within seconds, showing the look, with no restart and no hand edits. While
it's gone, the app says so in words. Plan approved 7 Dec (lights-come-back-plan.md).

## 2. What he'll notice

- A bulb switched off and on at the wall comes back and matches within about 15 s (Claude's estimate: the next
  health check, every 10 s, plus the reply).
- After the router moves a light, the desk finds it at its new address within seconds, at start or while running,
  with no 60 s wait and no wait that grows longer the more it misses.
- The app shows "Not responding · looking for it" for a light the desk is looking for, in text and never by colour
  alone.

**Must not change:** lights that answer are never probed or swept, nothing new runs on the output tick, sweeps stay
in their executor thread, and a slow but present light is never mistaken for a moved one.

## 3. Tests that prove it

- [x] `tests/test_bar_check.py`: one MAC check (`WledDriver._is_me`) for the health check and the start read.
      Another light at the address is lost and moved on the first check. A late start read never marks an answering
      light moved (regression from the review).
- [x] `tests/test_restart_reads.py`: a findable light whose start read fails or is late is marked lost, and so is
      the bar. A moved light is marked moved. The desk's describe and health report show `finding`.
- [x] `tests/test_finder.py`: `from_neighbours` reads /proc/net/arp, keeps complete entries only, and returns {}
      without one. `find_wled_nearby` probes only the addresses that table names, skips lights that answer and the
      lost light's own address, and trusts only the light's own MAC. One light's old address can be another's new one
      (the two islands swapping).
- [x] `tests/test_wled_bulb.py`: `_relocate` checks the neighbours first and acts on a hit at once. It sweeps
      straight away for a proven move and 60 s after a drop. The cadence is a steady 300 s with no doubling, a sweep
      is booked only while a light is missing, and a newly missing light never waits out an old booking.
- [x] `app/test/not_answering_test.dart`: the not-answering text for one light, and for a fixture where any light
      is being looked for (regression from the review).
- [x] Tests are muted, open no windows and never touch real lights.
- [ ] Not automatic: the real lights. Nearest check is Peter's test 1 (wall switch) and test 2 (one wrong address in
      addresses.json).
- [x] The quiet fast tier, ruff, `flutter analyze` and `flutter test` all pass.

## 4. Structure check

- [x] No second system: one MAC check (`_is_me`) serves both the start read and the health check. A network light
      goes lost one way (`Driver.lose`). The not-answering text is written in one place (`notAnswering` and
      `notAnsweringOf` in desk.dart).
- [x] The old system is retired: the doubling sweep wait is gone, replaced by the steady cadence, and the start-only
      lost marking for bulbs is replaced by the rule for every findable light.
- [x] No patch undoes an earlier tweak: the 60 s wait after a drop is kept for drops and skipped only for a proven
      move.

## 5. Review

- [x] Code review at high, findings fixed, each with a test where it could have one.
- [x] Rules check against the project CLAUDE.md, including dark UI, never colour alone, and the reason behind each
      constant.

## 6. Demo

- [ ] Test 1 (wall switch) and test 2 (one wrong address), both laid out in the report to the manager.

## 7. Deploy plan

The desk change goes in with the usual deploy, with Peter's OK through the manager. The lights.json change (island
.124, island2 .132) reaches the Pi only through `scripts/pi/pi-config.ps1 -Push` with Peter's yes, then a -Pull.

## 8. Status

Not tested yet.
