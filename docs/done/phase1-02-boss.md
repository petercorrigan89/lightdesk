# Definition of done: Phase 1, PR 2

**Work:** One boss for every light, one room-wide flash limit, recording off the light loop, the TV holds the look
&nbsp; **Branch:** `phase1/boss` &nbsp; **Builder:** Phase 1 builder session &nbsp; **Date:** 1 Dec 2026

## 1. The goal, in Peter's terms
One place decides what each light does, in one fixed order: safety first, then what Peter sets by hand, then scenes
and music, then the normal day. Nothing else gets a say. The flash limit covers the whole room, not just each light
on its own, and covers every source: music, scenes and the test tools alike. Writing the recordings no longer
happens on the light loop. A film on the TV never pulls the room into Music.

## 2. What he'll notice
- In normal use, nothing. The reference day must not move; if it does, this file says exactly why.
- With music: never more than 3 whole-room flashes a second, whatever is making them.
- A film's score with the TV on no longer flips the room into Music; the room holds its look. Music by hand still
  works.

## 3. Tests that prove it
- [x] `tests/test_house.py` `TvHoldsTheLook`: the TV on with a video app (playing or not saying) holds the look;
      TV off, idle, a music app, a paused video, or no TV found lets sound pick Music as before (Peter, 1 Dec: a
      record on the speakers with the video paused still goes on after eight bars). Fails on main (3 of its 8 cases),
      passes here.
- [x] Room-wide flash test: every source (music, a scene, the colour test, the flash test tool) is cut to at most 3
      whole-room flashes a second; a chase (a few lights at a time) is never cut (`tests/test_flash_bursts.py`
      `RoomWide`, `OneLimitForEverySource`). Fails on main (the one limit doesn't exist there), passes here.
- [x] The boss's layer order: safety over manual over scenes/music over default, one test per step down
      (`tests/test_boss_layers.py`).
- [x] Recording: the light loop never waits on a file write, and the recordings land in one fixed folder whatever
      folder the desk was started from.
- [x] The reference day matches without rewriting it.
- [x] Muted, no windows, no network.
- [x] Quiet full suite passes (1676 tests); ruff passes.

## 4. Structure check
- [x] Retired: `FlashGate` and `FlashPlan.allow` become one room-wide limit (`flashplan.py` goes); the desk's
      `_raw_output`, the `_look_levels` copy and `_refresh_pool`; the scattered output layers (`_output`,
      `_hall_dim`, `_show_output`, `_look_output`, `_effect_output`, `_target`, the engine's home output) fold into
      the boss.
- [x] No second system deciding what each light does; the boss is the only one.
- [x] No patch undoing an earlier tweak.
- [x] The single-writer exception list didn't grow.
- [x] `CLUB_IN_VIDEO` retired with the rest of the club count in house.py (Peter, 1 Dec): a DJ set on the TV holds
      the look until Phase 3's set detection.

## 5. Review
- [x] Code review at high, findings fixed (6 found, 6 fixed).
- [x] Rules check against the north star and the ADRs.

## 6. Demo
Not needed for the quiet day (it must not move). The flash limit and the TV hold go in the watched session after
PR 9.

## 7. Deploy plan
- [ ] Merged through a pull request with CI green (ticked by the merge, not before).
- [ ] Deployed from main with `scripts/pi/pi-deploy.ps1`, through the manager, with nothing playing.

## 8. Status
Not tested yet (in the house). Checks on the PC done: quiet full suite, ruff, code review at high, rules and
structure check, muted scorecard run against main.
