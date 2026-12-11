# Step 3 handover for chunks D and E

Branch `claude/distracted-shtern-e8e473`. Not merged, pushed or deployed.

## Commits
- d844711, chunk A: director.py BarPlan, with roles planned once a bar.
- d524077 and fe553cf, chunk B: moves.py and blocks.py; the director picks motion, patterns, chases and colour turns.
- deaa62e and f607be2, chunk C: cues.py, which owns build, breath, accents, hats, sparks, drop lift, keeper and the one FlashPlan; plus club.py.
- 4a13d4e and f83c60a, C finish: the WLED retune, dome joining, call-response over white via soft_top, and per-light pixel patterns.
- 9df1553: main (ef53af4) merged in.

Detail per chunk is in `step3-build-notes.md` (side-session notes folder local_99ad9b83) (sections Chunk A, B, C, C finish). Progress lines are in `local_684c4f94-.../step3-progress.md`.

## State
- Retired deciders are deleted (see the notes).
- tests/test_one_director_guard.py has an allow-list that can only shrink. Its remaining entries are in the notes.
- Before the main merge: 1114 tests, failing only the known VineJavaScript.test_the_page_ran (already failing on main). Ruff is clean.

## Pass marks NOT met (two build rounds tried; these need design calls)
| Pass mark | main | now | target |
|---|---|---|---|
| On the line | 0.25 | 0.25 | 0.70 |
| Drop punch | 0.6 | 0.6 | 2.0 |
| Flash guard | 1/15 | 1/15 (median 12.44 → 10.06 holds/min) | pass |
| Movement, Rotten Bones (travel/variety) | | 155 / 4.81 | 1c's 256 / 5.24 |
| Movement, House | | 144 / 5.48 | 1c's 128 / 5.41 (pass) |
| Fighting | 0 | 0 | pass |

What the agents found, not yet verified by me:
- **On the line**: look changes aren't bar-locked; most events are beat hits and pattern steps. They say the scorecard measures correctly.
- **Drop punch**: drop_lift lasts only 2 beats, and the build tops out at peak level, so there's no contrast. Bastet's third drop lands a bar late.
- **Flash guard**: on Bastet, 98% of holds are pixel-bar LEDs. Booking kit hits through FlashPlan left them byte-identical. Next step: log which bar layer makes each held LED flash.
- **Movement, Rotten Bones**: the reel has one pixel light, so per-light patterns can't help. The gap is waterfall held through whole peaks, plus dim builds near LIT 0.12.

## Pass-mark fixes (25 Nov)
Scorecard medians over 15 songs (main → palette pin dc0c3ad → plus red hysteresis ba6aa2c):

| Pass mark | main | dc0c3ad | ba6aa2c | target |
|---|---|---|---|---|
| On the line | 0.25 | 0.27 | 0.27 (0/15) | 0.70 |
| Drop punch | 0.6 (0/14) | 1.2 (6/14) | 1.2 (6/14) | 2.0 |
| Flash guard (holds/min) | 12.44 (1/15) | 31.33 | 30.0 (1/15) | pass |
| Peak flashes (/s) | 69 (0/15) | 33 | 11 (1/15) | pass |
| Variety | 14/14 | 12/14 | 12/14 | pass |

- **Palette pin (dc0c3ad):** the scorecard used the Pi backup's palette, white-sun. That's a whites palette, so Music took the "over Living's look" path and the director never ran. Jobs now pin the reels' tune, palette mine-deep-favez and vibe hype (cli.py MUSIC_TUNE), so every song is scored under hype, whatever vibe it would get on the Pi. A test keeps it matched to demo.json. Bastet's weakest drop went 0.4 → 1.0. With real colour, the guard counts more holds (12 → 31/min), mostly the pixel bar.
- **Red hysteresis (ba6aa2c):** the red test now enters at ≥ 0.8 red share and leaves below 0.78 (narrowed from 0.7 after review, so red to red-orange flashing still counts), held per light and per LED. Peak flashes went 33 → 11 per second, and re-scored at 0.78 they stay at 11 (holds 31/min), so the narrower band lets no jitter back. Holds barely moved (31 → 30/min), so what's left is real bar movement the gate holds, not jitter. The next step is to trace which bar layer makes it.
- **On the line:** not a clock bug. On Bastet, the desk's bar lines match the grid's (median 0.016 s). On its own bar lines it still scores 0.25, because ~75% of counted changes are beat-scale texture. Only changes of size ≥ 0.3 score 0.71, big-only scores 0.48, and a ±1/4 bar window scores 0.53. Side findings: the grid's phrase offset (novelty) sits 1 bar before the drops. Offset 0 puts 2 of 3 drops on a phrase and lifts big_on_phrase 0.03 → 0.12. The desk's bar clock also slips a beat late at times (97 s, 234 s+; p90 0.45 s). The metric and target are a manager call.
- **Rotten Bones movement, 5 seeds:** travel min 156, median 240, max 285 (1c: 256). Variety min 4.22, median 4.45, max 4.79 (1c: 5.24). Travel is seed noise, but variety sits below 1c on every seed. Nothing changed.

## Chunk E: pass marks after step 3 (25 Nov)
Scorecard medians over 15 songs at e67a1cf (chunks A to D plus the delta fixes), main → now → target:

| Pass mark | main | now (e67a1cf) | target |
|---|---|---|---|
| On the line | 0.25 (0/15) | 0.26 (0/15) | 0.70 |
| Drop punch | 0.6 (0/14) | 1.2 (6/14) | 2.0 |
| Flash guard (holds/min) | 12.44 (1/15) | 31.14 (1/15) | pass |
| Peak flashes (/s) | 69 (0/15) | 11 (1/15) | pass |
| Variety | 14/14 | 12/14 | pass |
| Dark & still / fighting | 15/15, 15/15 | 15/15, 15/15 | pass |

- Against the red-hysteresis run (score_red78) the scores are the same on every song and mark except one: 01 harderjam's flash guard (31.31 → 31.28 holds/min). The scorecard pins hype and deep favez and has no zoned lights, so chunks A to D (zones, the vine, fixtures) don't move these marks. That's expected, not a regression and not a gain.
- No looks were tuned for this. The marks still short of target are the ones listed above: on the line, drop punch and the flash guard.
- Reel: director-rotten-bones now has a vine scene at 272.5 s. Render it with `--state` pointing at a copy that has the vine light and its zones. One bright spot runs up the climber, along the runner and out down both shoots in about 0.8 s (272.6 to 273.4). The page doesn't draw the desk's vine yet (vine.js plays the bar's frames on the design drawing), so this can be checked only in the rendered frames.

Held for Peter (look changes, each needs a demo):
- Hold the drop lift for the drop's first 1–2 bars → raises punch on short lifts (Bastet drop 2 dips back within ~3 steps); likely gets more songs to 2.0.
- Cap the build below drop level → gives late drops headroom (Bastet drop 3: no lift at all today); raises the weakest-drop punch.
- Re-pick a low-travel pixel pattern at a peak's 8-bar half → likely lifts Rotten Bones variety toward 5.24; more change on the bar.

## Gotchas
- Seeded random sequences differ from main.
- The phone's arrangement view now shows plan targets rather than the gliding weights.
- Nothing has been eyes-on tested. The Rotten Bones reel is re-captioned and rendered muted, from chunk C.

## Left for D and E
Everything from the plan's chunks D and E, plus the misses above. Code review at high and a structure check before any merge.
