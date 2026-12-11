# Definition of done: restructure step 5

**Work:** One output stage, quicker per frame, with the flash guard (PR #20) folded in
&nbsp; **Branch:** `step5-output-stage` &nbsp; **Builder:** restructure step 5 session &nbsp; **Date:** 4 Dec 2026

## 1. The goal, in Peter's terms
Every light's frame goes out through one output stage: the room's look worked out once a frame, each colour
translated once and shared between the flash guard and the driver, and the flash guard (which judges what each light
really shows) as the one flash limit. The aim was 40 updates a second on the Pi 3B (a 25 ms tick).

## 2. What he'll notice
The flash guard's own changes (PR #20): pale and white flashes are caught, and a full on/off is a flash whatever its
colour. The bar's stage layer moves on 10 of 5,914 sends in the reference show, all from the guard (it judges the
bar's lit against its uncapped colour). The tick is quicker but not at 40 a second on the Pi; the numbers are in the
pull request.

## 3. Tests that prove it
- [x] `tests/test_flash_guard.py` (from PR #20): the guard on bulbs, the bar and the lamps.
- [x] `tests/test_output_stage_fast_paths.py`: the flash limit's bound on numbers matches its array form; the guard's
      colour compare matches numpy's; each light's look is the same worked out alone or with the room; a light of
      one colour keeps no frame and keeps what it was sent.
- [x] `tests/test_reference_show.py`: the re-recorded show (`tests/data/reference_show.json.gz`) matches at intent,
      stage and wire, and the retriggers. Only the bar's stage layer moved, explained above.
- [x] Muted, no windows, no network.
- [x] Quiet fast and slow tiers pass; ruff passes.

## 4. Structure check
- [x] One flash limit: the guard (`output_stage.FlashGuard`) puts every frame through `safety.FlashLimit`.
- [x] Retired: the boss's own per-light limit (`Boss._limit_one`, `Boss._limit_rows` and its colour memory).
- [x] One translation per send: the guard's measure and the driver share it (`translate.Recent`).
- [x] The room's look: worked out once a frame for every light (`Engine.home_base`), not once per light.
- [x] No patch undoing an earlier tweak. Nothing new writes to the lights.

## 5. Review
- [x] Code review at high, findings fixed.
- [x] Rules check against the north star and the ADRs.

## 6. Demo
The guard's look changes come with PR #20's demo; nothing else he can see changes.

## 7. Deploy plan
- [ ] Merged through a pull request with CI green (ticked by the merge, not before).
- [ ] Deployed when nothing is playing.

## 8. Status
Not tested in the house yet.
