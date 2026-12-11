# Definition of done

---

**Work:** Tick speed-up (40 Hz on the Pi 3B) &nbsp; **Branch:** `tick-speedup` &nbsp; **Builder:** tick speed-up session
&nbsp; **Date:** 5 Dec 2026

## 1. The goal, in Peter's terms

The lights run at 40 frames a second on the Pi without falling behind: every frame worked out inside its 25 ms.

## 2. What he'll notice

Smoother, steadier movement in Music, with fewer late or dropped frames. The phone keeps up as before.
**Must not change:** any colour, brightness or timing the lights are sent (the reference show stays identical), the
Music peak cap, and the flash limit's decisions.

## 3. Tests that prove it

- [x] `tests/test_colour_scalar.py`: one colour worked out on its own gives exactly the numbers the many-at-once path
      gives (XYZ and back, random and edge colours), and the white swatch kept per kelvin is the one worked out.
- [x] `tests/test_flash_steady.py`: a light holding still reuses the flash limit's last answer and ends in exactly the
      same state, and sends exactly the same output, as deciding every frame (one light, many LEDs, bulb, bar, lamps,
      40 random runs each); the bulb's kept frame is the one worked out, and a new translator works it out again.
- [x] `tests/test_reference_show.py`: the whole song matches the recorded show at all three layers, unchanged.
- [x] `tests/test_colour_scalar.py` Hundredths: the job memo's rounding is exactly as before (numpy's way for numpy's
      numbers, Python's for plain ones; 0.645 gives 0.65), the review's one real finding, test first.
- [x] `tests/test_colour_scalar.py`: the bulb's one-colour brightness (`colour_light`) is the plain sum on every
      platform and within a rounding step of the old numpy dot, whose last bit depends on the BLAS (Linux's can fuse a
      multiply-add; CI caught it). It matches the old dot except at one-ulp edges on the flash limit's STEP and DARK
      lines, where a level that close could land on the other side; the reference show still matches on Linux.
- [x] Tests are muted, open no windows and never touch real lights.
- [ ] Timing can't be a unit test: `tools/pi_bench.py` on the laptop (done: section 8), then on the Pi (idle desk,
      temperature and `vcgencmd get_throttled` with every number), waiting on Peter's yes for the Pi bench. Target:
      live tick p50 under 25 ms on the Pi, Music p95 much lower.
- [x] Quiet full suite passes (fast and slow tiers); ruff passes. Proven on CI (python-tests, python-tests-slow, scan).
- [x] `tests/test_flash_guard.py`: a light holding still measures nothing, and a frame that raises part way keeps
      nothing for the skip (the next frame decides again).

## 4. Structure check

- [x] No second system deciding: the flash limit still decides; a steady light only skips repeating a decision whose
      answer can't change (same input, nothing pending). The bulb's kept frame is its own `frame`, kept.
- [x] The new replaces the old: the single-colour path is the one path for one colour; the many path stays for arrays.
      Both colour paths in `colour.py` are kept on purpose: plain floats for a light of one colour, numpy for a
      bar's many LEDs. They run the same sums in the same order, and `tests/test_colour_scalar.py` checks them bit
      for bit, so neither can drift from the other unseen. The whole-number rounding they and the job memo share is
      one copy (`colour.round_whole`).
- [x] No patch that undoes an earlier tweak.
- [x] Only the output stage writes to the lights; the exception list didn't grow.

## 5. Review

- [x] Code review at high, findings fixed: one real (the memo rounding above); two nits checked and needing no
      change (outputs only ever carry tuples, and a bulb's translator and colour are set only when it's built).
- [x] Second code review at high (whole branch): no bugs; two nits fixed (the test above, and `FlashLimit.steady`'s
      docstring now ties it to `decide`/`commit`, which `tests/test_flash_steady.py` compares state for state).
- [x] Rules check against the north star and the ADRs (0001 one output stage, 0005 bug test first, 0006 PR only;
      deploy left to the manager per 0003 and 0008).
- [x] Manager's audit of PR 25: clean, seven nits fixed. The skip now keeps a frame's input only once decide and
      commit finish (a raise leaves nothing stuck); a test proves the skip measures nothing; the skip's reliance on
      `FlashLimit.steady` (not a subclass's `decide`/`commit`) is noted where it happens; one rounding copy;
      `seen_colour_one`'s "exactly" is for finite inputs only (no check: inputs are always finite and the path is
      hot); the colour-light and two-paths wording above.

## 6. Demo (if he'll see it)

Nothing to see beyond steadier movement; the bench numbers are the record.

## 7. Deploy plan

- [ ] Merged to main through a pull request with CI green (the manager merges).
- [ ] Deployed with `scripts/pi/pi-deploy.ps1` by the manager.
- [ ] Journal shows "Lighting desk ready" and "Listening to the line input".
- [ ] Smoothing fix, no look change: tell Peter in a line.

## 8. Status

**Fire case (the slow one).** In-process bench with the live desk's settings (Living, Follows the sun, the house's place),
clock pinned to 18:30 so the fire is lit: laptop tick p50 7.44 ms on main, 5.05-5.27 ms on this branch (about 31%
less); by day about 4.3 ms. Estimate for the Pi, scaling by the live Pi's 46 ms against the laptop's 7.44 ms (about
6.2x): about 32 ms in fire and about 27 ms by day. Still over 25 ms, so the Pi bench decides what's next.

**Flat profile.** After these changes no single part dominates a fire tick: the biggest self-time is the fire's own
noise, about 0.3 ms of an 11-12 ms profiled tick (about 3%; profiler overhead included). Every remaining small move
together is worth about 10-12% (estimate), leaving roughly 28-29 ms on the Pi (estimate). 25 ms needs a bigger change, not more trimming.

**Skipped: the boss skipping unchanged lights.** In fire every flicker light changes every frame, so it saves nothing
in the slow case; by day there's no way to know an input is unchanged without working it out first.

**Changed scope: the phone's white swatch.** The plan was to share the desk snapshot with the phone, but the snapshot
isn't safe to read from another thread, so the white swatch is kept per kelvin instead (same saving, no sharing).


**Laptop done, Pi bench to come.** Laptop (`tools/pi_bench.py` with per-part timers), Music: tick p50
8.92 ms, p95 11.02 ms (before about 10 ms p50); the other two phases 2.92 / 4.40 ms and 6.54 / 9.06 ms.
