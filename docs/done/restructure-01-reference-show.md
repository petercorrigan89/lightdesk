# Definition of done: restructure step 1

**Work:** A reference show, the output tick's real frame rate, the HPSS timing probe, bar seeds, docs fixes
&nbsp; **Branch:** `step1-reference` &nbsp; **Builder:** restructure step 1 session &nbsp; **Date:** 4 Dec 2026

## 1. The goal, in Peter's terms
Before the restructure changes how the desk decides and sends, record what every light does through a whole music
show, so each later step can show exactly what it changed (and prove what it left alone). Measure how much time each
stage takes on the Pi, so later steps can show they made it faster, not slower.

## 2. What he'll notice
Nothing in the house. The bar's patterns start the same way after every restart (ENG-05), and /api/health shows the
output tick's real frames a second.

## 3. Tests that prove it
- [x] `tests/test_reference_show.py`: a whole song through the real desk and output path, house on, matches
      `tests/data/reference_show.json.gz` at three layers (intent, the flash limit's change, the wire) plus the
      flash limit's answers to retriggers; the compare reports what moved by light and layer.
- [x] `tests/test_outputs.py`: the frame-rate counter (frames a second, late and dropped slots).
- [x] `tests/test_light_seed.py`: regression test for ENG-05 (the bar's seed was different on every start).
- [x] `tests/test_hpss_lag.py`: the probe measures the HPSS lag through the real listener.
- [x] Muted, no windows, no network: fake lights, the song is synthesised, nothing is played.
- [x] Quiet full suite passes; ruff passes.

## 4. Structure check
- [x] No second system: the replay drives the desk's own boss, flash limit and output tick, unchanged.
- [x] Retired: `tools/pi_bench.py`'s own synthetic music (now `tools/synth_music.py`, shared); the reference day uses
      the shared compare.
- [x] Retired: `tools/pi_bench.py`'s own stage timer, its own bar fps and its numpy percentile. It reads the output
      tick's `TickStats` (one fps measure) and the desk's `_percentile` (one percentile definition); the per-stage
      breakdown is `python -m tests.reference show --bench`.
- [x] No patch undoing an earlier tweak.
- [x] Nothing new writes to the lights; the single-writer exception list didn't grow.

## 5. Review
- [x] Code review at high, findings fixed.
- [x] Rules check against the north star and the ADRs.

## 6. Demo
Not needed: nothing he can see changes.

## 7. Deploy plan
- [ ] Merged through a pull request with CI green (ticked by the merge, not before).
- [ ] Deployed when nothing is playing (small desk changes: the seed and the frame-rate counter).

## 8. Status
Not tested in the house yet.
