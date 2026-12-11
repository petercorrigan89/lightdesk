# Definition of done: Phase 1, PR 1

**Work:** Reference tests (a fake light, the reference day) &nbsp; **Branch:** `phase1/reference-day` &nbsp;
**Builder:** Phase 1 builder session &nbsp; **Date:** 1 Dec 2026

## 1. The goal, in Peter's terms
Before Phase 1 rebuilds the desk's insides, record what every light does through a whole normal day, so each later
step can show what it changed in the room and prove what it left alone.

## 2. What he'll notice
Nothing in the house. This adds tests only; no code the desk runs changes.

## 3. Tests that prove it
- [x] `tests/test_reference_day.py`: the day matches the reference (`tests/data/reference_day.json`, every light
      every 15 minutes from 04:00 to 04:00, the house's place in November, house on in Follows the sun, nothing playing), and
      every light is heard (the bar, all nine bulbs, the lamps).
- [x] `tests/fakelights.py`: one fake light every test can share, recording at the last step before the wire
      (`WledDriver._transmit` for the bulbs and the bar, `WispDriver._write` for the lamps), with a socket and a port
      that send nothing.
- [x] `tests/helpers.py`: `pin_wall_clock` returns the clock it pins, so a test can move the time of day (and the
      date rolls over at midnight).
- [x] No bug fixed here, so no regression test is due.
- [x] Muted, no windows, no network: the real socket is closed and replaced before anything is sent.
- [x] Not tested automatically: music, the TV, the phone. The reference is the quiet day only; later PRs that change
      music or Theatre bring their own checks.
- [x] Quiet full suite passes; ruff passes.

## 4. Structure check
- [x] No second system deciding anything: the fake only records what the real drivers already send.
- [x] Nothing old to retire. Later PRs can move older ad-hoc fakes onto `fakelights.py` as they touch them.
- [x] No patch undoing an earlier tweak.
- [x] Nothing writes to the lights; the single-writer exception list didn't grow.

## 5. Review
- [x] Code review at high, findings fixed.
- [x] Rules check against the north star and the ADRs.

## 6. Demo
Not needed: nothing he can see changes.

## 7. Deploy plan
- [ ] Merged through a pull request with CI green (ticked by the merge, not before).
- [x] Tests only: the Pi's code doesn't change, so no deploy is needed.

## 8. Status
Tests only; nothing to test in the house.
