# Rebuild step 3: the director (plan)

Written 24 Nov 2026 against main 862b239 (step 2 merged). Plan only: nothing built, nothing on the Pi, drivers untouched.

## Summary (for Peter)

Right now about twenty separate bits of code each decide something about what the lights do: who leads, when a hit fires, when it goes dark, which pattern the bar plays, when a chase runs. They don't talk to each other, so they fight, and since the bulb switch the beat hits, drops, builds, the dome, chases and strobes have gone soft or missing.

Step 3 replaces all of them with **one director**. Once a bar, on the music's count, it writes a plan for every light and every zone: what job it has this bar (lead, support, background, resting, dark), what move it plays, how hard it hits, and whether a drop or fill lands. Everything underneath just carries the plan out, frame by frame. The old deciders are deleted in the same branch, so there's never a second brain.

It brings back the six things that regressed. Each gets a pass mark on the scorecard and a captioned demo in the virtual room. Then you do one 20-minute session on the real lights to check them all at once. It also understands zones, so the vine's four parts, the sofa ring and the island pair get their own plans.

Honest estimate: **working after 3 build sessions; dialled in after your eyes check plus 1-2 tuning passes.** Two unmerged branches (step 1c and the WLED beat retune) get folded in as parts rather than merged.

---

## 1. Everything that decides light output today

Line numbers are on main 862b239. "Retire" means deleted in the step-3 branch, with its job moved into the director. "Keep" means it carries out a decision or is an input, and makes no musical choice. "Later" means it belongs to step 4 (brightness) or step 5 (colour), so step 3 leaves it alone.

### engine.py (the per-frame `update`, lines 951-1047, calls most of these)

| Where | What it decides | Fate |
|---|---|---|
| 172 `LEANS`, 181 `SECTION_TILT`, 872 `_lean_of` | each light's lean toward kick, snare or hat by section | **Retire**: becomes the plan's role and its part per light |
| 191 `RESTRAINT`, applied at 2453 | how much each section holds lights back | **Retire**: becomes the plan's level band per role |
| 291-299 `VOTES` (global) + `weighted()` | Peter's More/Less votes skew pattern picks | **Retire as a global**: becomes a director input held by the house (same votes, same effect) |
| 883 `_orchestrate` | who leads and who supports, per bar | **Retire**: the director's roles |
| 1049 `_motion` + motion.py:77 `Quantiser`, 100 `Motion`, 167 `choose`, 219 `fits`, 237 `phrases_held` | which movement mode runs and when it changes | **Retire the choosing**. motion.py's envelope code (`_gain` 271, `_env` 300, `level` 322) is **kept** as moves the renderer plays |
| 657, 1061-1089, 1150-1168 `demo_cue` / `motion_hold` | a demo forces a mode for N bars | **Retire**: becomes a director cue (same demo buttons) |
| 1116 `_build_tension`, 1830 `_build_pace`, 1860 `_build_sink`, 1868 `_build_step` | how builds climb | **Retire**: the director's build rules |
| 515, 1182-1222 `tm_hearing` inside `_presence` | its own "is music playing" for Theatre | **Retire tm_hearing**: reads MusicNow's is-music. The Theatre→Music glide stays (it's the house's) |
| 1300 `_job_for` | each light's job (key, fill...) | **Retire**: the plan's role. `_job_level` 1327 is **later** (step 4) |
| 1449 `_fixture_drift` | lamps wander on their own | **Retire**: a plan move |
| 1534 `_flow`, 1592 `_flow_step`, 1615 `_phrase`, 1656 `_swap` | *when* colours turn and cascade | **Retire the timing**: the plan says which bar a colour turn lands. *Which* colour stays with ColourPlan until step 5 |
| 1661 `_section_look`, 1714 `_allowed`, 1729 `_room_set`, 1733 `_bar_set`, 1737 `_on_section` | which pattern the room and the bar play per section | **Retire**: plan moves |
| 1744 `_chase_beats`, 1754 `_say_room`, 1764 `_turns` | chases and turns around the room | **Retire**: plan moves (chase = a move with an order and a speed in beats) |
| 1901 `_blackout`, 1969 `_breakdown_pick`, 2112 `_keeper` | going dark, who stays lit | **Retire**: plan roles "dark" and "keeper", plus the breath before a drop |
| 1985 `_accents`, 2036 `_ring`, 2047 `pick_lead`, 2052 `_accent_ring` | accent hits round a ring | **Retire**: plan accents |
| 2059 `_hats`, 2078 `_hat` | hat sparkles | **Retire**: plan accent "hat ticks" on the lights it names |
| 2086 `_wake`, 2096 `_drop_lift`, 2104 `_spark` | lifts out of dark, drop lift, sparks | **Retire**: plan accents and the drop |
| 977-984 contrast accent (`song.fire_accent`) | a peak accent every 2 or 4 bars | **Retire**: a plan accent |
| 1029-1038 burst timing + 621 `FlashPlan` (flashplan.py:19, also used at 1797) | when bursts fire and the burst/rest budget | **Retire the burst timing**. FlashPlan becomes the director's **one** flash budget (it books every flash in the plan) |
| 2296 `_rhythm`, 2292 `_drum_share` | which drum each light follows | **Retire the choice** (it's the plan's part per light). The hit envelope maths (`_beat` 1171, `_predicted` 1259, `_part_env` 2279) is **kept** in the renderer |
| 2555 `_pixel_pattern` | which pattern the bar plays | **Retire**: plan move per zone |
| 2324 `output`, 2444 `_music_output`, 2594 `pixel_shape`, 2665 `_kit_play`, 2738 `lamp_colours` | turn everything above into a frame | **Keep, slimmed**: becomes the renderer, reading the plan |
| 2305 `_swing`, presence floor, keeper special case | brightness shaping | **Later** (step 4) |
| 2815 `Show` | final lift check | **Keep**: it reads the plan's accent instead of `song.last_accent`. (`gate.allow_lift` was retired by the flash-guard PR: the output stage's FlashGuard judges every lift on the light it really gives.) |

### Other files

| Where | What it decides | Fate |
|---|---|---|
| director.py:195 `Director` (`_choose` 387, `pick_lead` 428, `gains` 446, `lift` 455) | the lead per phrase (bar only) | **Grows into the one director** |
| director.py:127 `PhraseCounter` | the musical count | **Keep** (it's the clock, already read through MusicNow) |
| motion.py:27 `HIT_RISE` | a Govee-era hit delay | **Retire**: the bulb profile's latency covers it |
| song.py:407 `fire_accent`, 136 accent fade | song-level accents | **Retire as a decider**. song.py keeps sections, tension and drops as inputs |
| pixels.py:94 `PixelPatterns`, 283 `Kit` | pattern drawing | **Keep** as the pattern library. Any random pick inside moves to the plan; the guard test enforces this |
| colourplan.py:61 `ColourPlan` | colour choice | **Later** (step 5); an input for now |
| desk.py:717-736 `_show_output`, outputs.py:73 tick / 98 `send` | gain, master, sending | **Keep** (step 2's output loop, unchanged) |
| safety.py:76 `FlashGate` | the last-ditch 3-flashes/s cap | **Keep** as the safety net only. It should rarely trip, because the plan already books flashes |
| house.py, scenes.py, fire.py, `_home_output` 2517 | Home/Living looks, fire | **Keep**: not musical, out of scope |

**Structure check:** after step 3, only director.py picks roles, moves, accents, drops and flash bookings. A guard test fails the build if any other module does. motion.py, pixels.py, club.py and blocks.py become libraries the renderer plays, with no choosing.

---

## 2. The director's design

### Inputs (read once a bar, plus instant events)
- **Clock**: MusicNow, which carries the bar, the beat in the bar, the phrase position and size, and whether the next bar is a phrase line.
- **Music features**: section, tension, energy, drops (armed and committed), is-music, and which drums are present.
- **Hits**: MusicNow's kick, snare and hat (fading) plus `new_hit` / `new_hat` (fresh triggers). The renderer uses these every frame; the director uses their density per bar.
- **Room plan**: room.json positions (order for chases, centre-out for the drop, left/right for mirrors).
- **Zones**: each light's profile lists its zones (see below). A plain bulb is one zone.
- **Peter's choices** (from the house): mode, vibe and its dials (pulse, contrast, fade), palette, pins and nudges, More/Less votes, and "Let the house decide again".
- **Memory**: the last few bars' plans, this song's moves and the last 3 songs' moves. This gives the same song similar moves, and the next song different treatments.

### Output: the BarPlan
Once a bar (big changes only on phrase lines, quantised to about 2 beats), the director writes one entry per light, and per zone for multi-zone lights:
- **role**: lead / support / bed (background) / rest / dark / keeper (stays lit in a breakdown)
- **move**: which pattern and treatment (pulse, chase, mirror, call-and-answer, blocks, wobble treatments, club strobe or blinder), with its aim, speed in beats, and order
- **part**: which drum it rides (kick, snare, hat or none)
- **level band**: low / mid / high (step 4 turns this into real brightness)
- **colour slot**: which pool slot, and whether a colour turn lands this bar (the pick itself stays ColourPlan's)
- **accents**: hits to land on given beats (e.g. beat 1 and 3), a fill bar, the drop's downbeat, the breath before it
- **flash share**: its slice of the bar's flash budget

The renderer reads the plan every frame (40 fps, step 2's loop) and turns plan + live hits into level, colour and white per zone and pixel. It never decides; it only plays.

### How looks and effects plug in
Each move is a small piece of code with one interface: "given the plan entry, the beat position and live hits, give level and colour per pixel". The motion modes, step 1c's blocks and wobble treatments, club.py's strobe and blinder, chases and hat ticks all become moves. The director picks moves by weighted chance (yes/and: nothing is ever never), shaped by section, vibe, votes and the recent-history penalty. Adding a look later means adding a move; there's no new decider.

### Zones
- Fixture profiles gain a `zones` list: a name, a pixel range (which may span outputs), and where it branches from.
- The vine gets Z1 Climber, Z2 Top runner, Z3 DJ gallery shoot and Z4 Dining shoot, with flow from runner px 35 into px 159 and from px 121 into px 209. The pixels behind the art stay forced dark in the profile, as already agreed.
- The sofa ring and island pair get their own zones.
- The director plans each zone like a small light: a chase can run up the climber, along the runner, then out the shoots.
- Lights without zones are unchanged.
- **The vine manager signs off on the zone format before merge.**

### Manual override and hand-back
- Peter's choice changes only what he chose. Pin a light or zone and the director plans around it. Change the vibe or palette and only that input changes; the plan adapts on the next bar line, with house changes gliding over about 8 bars.
- Hand-back happens only on a situation change, a switch-on, or "Let the house decide again". There is never a timer.
- This is how the house works today. The director just reads it, and nothing new is added.

### What it reports
`arrangement()` returns the current BarPlan, so the app's "what and why" line and the analyser read the director directly.

---

## 3. What comes back, and how each is proven

Every item gets director unit tests (fixed seed), a scorecard pass mark on the recorded test songs, and a captioned demo in the virtual room.

| Regressed | How it returns | Proof (scorecard / test) |
|---|---|---|
| **Beat hits on the bulbs** | lead and support lights ride their drum with the retune's timing (rise 0.04 s, fade 0.45 beat), sized by beat slot | "on the line" median ≥ 0.70 (step 1: 0.24) |
| **Drops** | the build arms the predicted downbeat. The breath before goes nearly dark. The drop commits on beat 1, with everything at once from the centre out, a white flash and a colour turn. A fake drop eases off with no flash | "drop punch" median ≥ 2.0 (step 1: 0.5); tests for a real drop, a fake drop and an off-grid kick (from step 1c) |
| **Builds with tension** | each bar of a build steps up: more lights joining, faster subdivisions (bars → beats → half-beats), level band up, and the sink at the very end | unit test: density and speed rise every bar of a build, never fall. Reel caption shows the climb |
| **The dome** | at a peak the dome joins the hits on beats 1 and 3; at a drop or big peak in a lively vibe, on every beat | unit test: dome in the plan at peaks. Reel caption |
| **Chases** | chase moves follow room.json order (and zone order on the vine), with speed set in beats | movement score ≥ step 1c's; "variety" up |
| **Strobes** | club strobe and blinder as moves, weighted by music and vibe, booked in the one flash budget | "flash guard" passes (≤ 3/s, bursts ≤ about 1 bar then ≥ about 2 bars rest); FlashGate trips about 0 times |
| (structure) | no fighting | "fighting" near 0; guard test: only director.py decides |

**Demo reel**: one captioned reel, 1-2 min, in the virtual room, covering hits, a build into a drop, the dome at a peak, a chase and a strobe moment. Captions describe brightness and movement, never colour alone (e.g. "beat 1: every light flashes white from the middle out").

**Peter's eyes session**: one batched session of about 20 min on the real lights, at the end, with 3 songs chosen to cover groove, build-drop and breakdown. He gets a short numbered list of what to watch for, with timestamps, and marks each one yes or no. Not tested on real lights until then.

---

## 4. Build order (testable chunks)

All in one branch off main. The old deciders are deleted as each chunk takes over their job, so the branch never has two brains for the same thing.

| Chunk | What | Done when | Session |
|---|---|---|---|
| **A. Skeleton** | the BarPlan type; the director writes a plan every bar for every light; the renderer reads roles and level bands; retire `_orchestrate`, LEANS, SECTION_TILT, RESTRAINT, `_job_for`, `tm_hearing`, HIT_RISE; the guard test | unit tests: every light planned every bar, and changes land only on lines and fills; the scorecard is no worse than main | 3a |
| **B. Moves** | motion modes, step 1c's blocks and wobble, chases and turns become moves; the director picks with history; retire `_motion`/Quantiser/choose, `_section_look`, `_pixel_pattern`, `_chase_beats`, `_turns`, `_fixture_drift`, `demo_cue`/`motion_hold` | movement score ≥ step 1c's; variety up; the demo buttons still work | 3a-3b |
| **C. Hits, builds, drops, dome, strobes** | the retune's hit timing; build rules; the drop on beat 1 (from step 1c); the breath; the dome joining; club strobe and blinder; FlashPlan as the one budget; retire `_build_*`, `_blackout`, `_accents`, `_hats`, `_wake`, `_spark`, the burst timing, `song.fire_accent` | on the line ≥ 0.70, drop punch ≥ 2.0, flash guard pass, fighting about 0 | 3b |
| **D. Zones** | `zones` in profiles; per-zone plans; vine flow and branch order; sofa ring and island pair | zone unit tests; the vine manager OKs the format | 3c |
| **E. Prove it** | full scorecard run, demo reel, code review at high + rules + structure check, then Peter's eyes session | all marks pass; review clean | 3c |

**Estimate**: roughly −1,100 / +1,000 lines (bigger than the fresh-eyes guess because step 1c's parts and zones fold in).
- **Working**: 3 build sessions (3a, 3b, 3c).
- **Dialled in**: after Peter's eyes session plus 1-2 tuning passes on numbers (hit size, build steepness, strobe weighting). Expect the tuning, because the bulbs on real songs always show something the reels don't.

---

## 5. Risks and questions for Peter

**Risks**
- *A big branch touches engine.py heavily.* Chunks A-C land in order, with the scorecard run after each, so a slip shows up in the chunk that caused it.
- *Step 1c's own flash gate in safety.py clashes with step 2's FlashGate.* We take club.py's effects but book them through step 2's gate and FlashPlan, and drop step 1c's gate code.
- *The mode-7 warmth fix is running elsewhere.* Step 3 doesn't touch drivers or brightness maths, so the two shouldn't collide; we rebase on it if it merges first.
- *The demo reels can't show real bulb lag.* That's why the eyes session closes it out.

**Proposals (need your OK)**
1. **Fold the two waiting branches in, don't merge them.** I'd take step 1c's blocks, club effects and drop-on-beat-one, plus the WLED retune's hit timing and dome rules, as parts of the director, then close both branches unmerged. Merging them first would mean adding to the very deciders we're about to delete. The retune's demo that was waiting for you gets replaced by the step-3 reel and your eyes session.
2. **Zones built now for every multi-zone light, with the vine's format signed off by the vine manager before merge.** The desk-vine link is theirs to agree, and building zones once for everything avoids a second system later.
3. **One eyes session at the very end, not one per chunk.** I'd batch all six checks into one 20-minute session with 3 songs and a numbered watch list, because the scorecard and reels catch most problems between chunks and this saves you three separate sit-downs.

No extras: no new buttons, names or looks beyond what's listed. Anything new gets asked first.
