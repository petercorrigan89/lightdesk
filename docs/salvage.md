# Parked branches (salvage)

Work that's wanted later but isn't on main. Every branch below is pushed to GitHub (`origin`) and **not merged**.
Each one is an input to a later phase of the fix plan, not something to merge as it is.

**Don't merge any of these blind.** Main has moved on (the output stage, 9fd8846). Re-review each one against main
first: take only what the phase needs, through a normal pull request with tests, the structure check and a code review.

The phases are from the fix plan (`Lighting Desk/plan/fix-plan.md` in Peter's notes, approved 30 Nov 2026):
Phase 0 "lock the doors", Phase 1 "one boss, starting with the everyday house", Phase 2 "the edges",
Phase 3 "music, playing and TV onto the same boss", Phase 4 "the app redesign".

| Branch | Tip | What it is | Used in |
|---|---|---|---|
| `salvage/pi-live-0f04b13` | 0f04b13 | Exactly the code the Pi ran until Phase 0: "One fire colour" (bulbs, lamps and the bias light show the bar's pixel fire seen whole, decided once in `fire.fire_light`). Sits on 7e0ea76 (the bulbs' firelight green-row refit). The Pi's DEPLOYED file wrongly said 7e0ea76. | Phase 0 (rollback reference while the Pi moves onto main). Keep until the Pi has run main for a while. |
| `salvage/fire-colour` | 6d16cd7 | "Bulbs start from the bar": the bulbs' colour profile is applied to what the bar's LEDs get. Includes 7e0ea76 and 0f04b13 beneath it. | Phase 1, item 5 (one fire model at 1800-2000K) and item 3 (the colour pipeline). |
| `salvage/capture-tooling` | f33724d | Six capture-script fixes on top of the fire colour: a second all-dark frame, a slow-speed pass 2, the phone kept awake on any charger, retries over a brief USB drop, resuming a stopped round (`-StartAt`). | Phase 1, item 4 (measuring every light kind). Note: the plan is to measure with a colour meter, not the phone camera, so this may only be needed for photos. |
| `salvage/house-colour-capture` | 51ce10f | One commit: capture tooling for the whole-house colour system (Track A's capture fixes and a characterisation round). | Phase 1, items 3 and 4 (colour pipeline, measuring). |
| `salvage/bar-cap` | c728a85 | The bar's colour cap per LED (c0fad5b): each colour held to its share of the current and never brighter than the bar's white at that level, plus its tests. | Phase 1, items 2-3 (the safety stage and colour pipeline in front of the output stage). |
| `salvage/plan-e-brightness` | fdcfc20 | The bar cap merged into the output stage (8e7571d, the pixel renderer as the one cap), then Plan E batch 1: one brightness model and one look-target choice. | Phase 1, items 2-3. Reference only: earlier notes say never merge this one. |
| `salvage/beat-round4` | c3e6d74 | Beat clock round 4: the tempo comb undoes the autocorrelation's fade and gathers split peaks, so noise no longer reads as a confident beat. Not a clear win when tested. | Phase 3, items 2 and 4 (re-tuning the music, timing). |
| `salvage/beat-round5` | f0fc66f | Beat clock round 5: beat confidence is 0 while the tempo comb's lead is no clearer than noise's. Not a clear win when tested. Sits straight on main, **not** on round 4, though it mentions round 4's tempo comb: check whether it needs round 4 first. | Phase 3, items 2 and 4. |
| `salvage/anchor-fit` | db47fd5 | Wall photos fitted to measured tape anchors (ce6ea6c), then batch 2: the TV wall, DJ painting bottom, tiger wall, hallway, lantern and dome; vine refitted. Also carries an older merge of the bar colour cap (3466b24, c0fad5b). | Phase 0 item 3 and Phase 1 item 3 (room files as truth, the light registry). Also the vine (own manager). |

To look at one: `git log --oneline -5 origin/salvage/<name>`. To compare with main:
`git diff origin/main...origin/salvage/<name> --stat`.
