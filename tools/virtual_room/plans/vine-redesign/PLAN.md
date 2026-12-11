# Vine redesign plan (19 Nov 2026), waiting for Peter's approval

Pictures: https://claude.ai/artifact/2G1EKD2nRCKQpLRp1TJazn (built from this folder:
`python -I build_mockup.py <walls_dir> <before_dir> <out.html>`).

## Summary
- The glow looks fake because of how the room draws it, not because of the vine: it fades in a straight line and stops dead at about 17 cm, folds back on itself on tight bends (the spikes), and is added on top of the photo instead of lighting the wall.
- Fix: draw the light the way a strip a centimetre off the wall really falls off (bright near, a long soft tail, no edge), and light the wall photo with it, with frames casting soft shadows.
- New route: four outputs on the Dig-Quad. A climber and top runner across both walls, plus one "gallery shoot" per wall that weaves through the frames, tucking behind most (LEDs off there, strip stays whole) and crossing over one on purpose (forest photo). Out 3 frames the flower panel in an L (down its left side, along under it) instead of crossing it (20 Nov).
- About 12.5 m of strip needed; buy about 14 m, not 17.

## Why it looked amateur (now in `vine/vine.js`, buildCove)
1. **Hard stop:** three offset rows weighted 1 / 0.3 / 0 with a linear fade that ends at 0.06 + glow x 0.22 m (17 cm at glow 0.5). Real light has no edge.
2. **Spikes:** the offset rows cross over on bends tighter than the offset (about 6 cm on the current route); additive blending doubles the overlap.
3. **Hard edges at frames:** glow is skipped for whole segments touching hidden LEDs, so it snaps off.
4. **Pasted-on:** light is added over the photo, so the wall never gets darker away from the vine.
5. **Route:** loops float beside frames instead of touching them.

## Rendering plan (to build after approval)
- Light map on ~1 cm cells per wall, filled from the LED samples with a falloff of E ~ d*h/(d^2+h^2)^1.5 (h ~ 1 cm) plus a broad bounce tail, smooth window to 60 cm so nothing ends in an edge.
- Frames: block 90% of light passing under them, faces get 5% plus a slightly brighter 2 cm rim.
- Final colour = photo (linear) x (ambient + exposure x light), soft tone map, back to sRGB. No additive layer.
- Mock-up values that looked right: exposure 2.6/reference, ambient 0.006, bounce 0.05 x mean, tone map 1 - exp(-1.3 v).
- Retires the 3-row cove mesh and the per-segment skip; no second glow system left behind.

## Route (`route.json`)
| Out | What | Length | LEDs (160/m) | Behind art |
|---|---|---|---|---|
| 1 | Climber + top runner, DJ wall | 3.96 m | 634 | 0 |
| 2 | Top runner round the corner, dining wall | 4.00 m | 640 | 0 |
| 3 | Gallery shoot, DJ wall | 2.38 m | 381 | 0.78 m |
| 4 | Gallery shoot, dining wall | 2.18 m | 349 | 0.28 m |
| | **Total** | **12.52 m** | **2003** | |

- WS2812 data can't fork, so each branch is its own output; colour keeps flowing because each shoot starts where it leaves the runner.
- About 50 fps worst case per output (theory), fine for music.
- Power: ~125-150 W at full white, so a ~200 W 12 V supply; inject at each output's start and at the far ends of Out 1 and 2.

## Housing
`vine/housing/` untouched. Once the stem session's plain rounded stem with fake greenery is approved, the room draws that stem and those leaves along this route.

## Open questions for Peter
1. Is this route right (climber start, controller spot near the start of Out 1)?
2. Are the tuck/over picks right (over: forest photo; flower panel framed in an L since 20 Nov; behind: the rest it meets)?
3. Buy ~14 m instead of 17? And 12 V (planned) vs 24 V (fewer injection points, coarser cut)?
4. OK for data leads up to ~5 m hidden in the stem from the controller to Out 3 and 4?

His current vine stays in Earlier versions when this is built.
