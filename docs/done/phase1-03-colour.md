# Definition of done: Phase 1, PR 3

**Work:** One light registry, one colour pipeline (desk colour, one perception stage, one translator per light), colour
names that can't fail silently
&nbsp; **Branch:** `phase1/colour` &nbsp; **Builder:** Phase 1 builder session (slices A, B, C) &nbsp; **Date:** 1 Dec 2026

## 1. The goal, in Peter's terms
Every light is worked out once, from lights.json, in one place: what kind it is, how it's spoken to, which LEDs it has
(by name), and what it can do. Every colour starts as one real-world colour and brightness, goes through one stage that
adjusts it for the eye, and is then turned into what that light needs by that light's own translator. A new kind of
light (the RGBW vine) is a line of data, not new code. An unknown colour name never goes missing quietly: it's logged
and the light goes to the night-safe default.

## 2. What he'll notice
- In normal use, nothing. The reference day must not move; if it does, this file says exactly why.
- A mistyped colour name shows in the log, and the light goes to the night-safe default instead of white or nothing.

## 3. Tests that prove it
- [x] The registry: every installed light and no planned one; kinds, protocols, drivers, channels by name and flags;
      every light has the white range and an empty per-unit override; a light it can't run is refused at load, naming
      the light (`tests/test_registry.py` `TheRepoLights`, `Refused`).
- [x] The RGBW class as data: a made-up four-channel strip profile goes out as DDP RGBW (0x1B), 4 bytes a pixel; a
      colour leaves its white dark; its hold is RRGGBBWW (`tests/test_registry.py` `RgbwStrip`).
- [x] The RGBW white LED as data (profile `white_channel`, `white_pastel`): a least-drive solve gives whites and
      pastels to the white LED with the colour and its light unchanged, less drive, saturated colours leaving it dark,
      dimming never shifting the split, the power cap counting it (`tests/test_registry.py` `RgbwWhite`, synthetic).
- [x] `python -m lightdesk --dry-run` prints the registry, a line a light, and a lights.json it can't run says why
      (`DryRun`).
- [x] Desk colour (XYZ) round-trips today's numbers exactly; each translator's seed reproduces today's output for its
      kind; `translate.for_light` is the one place a translator is made, each driver passing its current model in
      as data (`tests/test_translate.py` `ForLight`; seeds checked against the retired
      renderers on 3,000+ colours, worst 3e-9). An older lights.json's unprofiled WLED light is given the one
      shipped profile its kind can send (`profiles.migrate`), or refused at load, naming it (`OlderShape`).
- [x] The flash limit acts on desk colour (BulbRenderer.seen gone), with the same cuts as PR 2's tests. FlashLimit
      is handed desk colour (XYZ) for bulbs and bars alike, and holds it back as desk colour; its red test reads red's
      share through colour.rgb_many, so PR 2's cuts are unchanged (`tests/test_flash_bursts.py`, `test_bar_numpy.py`).
      Its level is still the light's level (a bar LED's brightest channel), not luminance.
- [x] Names: `colournames.resolve` raises UnknownColour for an unknown name; each caller logs it and falls to the
      night-safe default.
- Dropped (Peter, 2 Dec, relayed by the manager): the lightness-contrast check on looks, the jobs' contrast search
  (MIN_STEP, ROLE_GAIN, ROLE_PAIRS) and the calm vibes' extra job split. They existed only for his colour vision;
  his rule: "If that wouldn't exist in a program that wasn't considering my eyes, we don't need to do it."
  Lights get no accommodations for his eyes; screens still do (ADR 0007).
- [x] Same light, any palette, without those rules (`tests/test_vibe_any_palette.py`, every vibe x palette):
  - Make-up (Peter: option A): when some lights stop at their top, the others rise so the room's light holds
    (`engine._make_up`), scaled by how even the vibe is: Ambient all of it, Chill some, Groove and up none (there the
    clipped light is a key the split put on top; making it up flattened Lavender haze's Party moves, 242 to 201).
  - A deep palette's hit stays as it is today (Peter, 2 Dec: "a"): the level lifts half way to the room's top at a
    full flash (`Perception.hit`). How strong it should be is set in PR 4 from the camera's measurements. Until
    then deep favez gives a little less light at Chill (89 against Lavender haze 100 and Neon night 102).
  - The flash guard's same-frame fix (091f998) was dropped: at the half-way hit it added holds (The Low 74 to 79 a
    minute, and room-full holds), so it was not neutral; it is for PR 4 to weigh with the hit's strength.
  - Ambient's spread is wider than the other vibes' (p10 0.32, p90 0.4): the bulbs' ceiling. Lavender haze's violet
    fill gives less light at full than the room wants, so the make-up lifts its other colours. The average holds to 8%.
  - The order test's range slack is relative (3%): without the role gains the ranges grew about 50%.
- [x] even_gain and Purkinje move unchanged into the perception stage; the reference day shows it.
- [x] The reference day matches without rewriting it.
- [ ] Muted, no windows, no network.
- [ ] Quiet full suite passes; ruff passes.

## 4. Structure check
- [x] Retired (slice A): `profiles.profile_for`, `colourprofile.load`/`resolve`/`profiles`/`migrate` (now
      `profiles.read`/`migrate`/`presets`/`colour_profiles`), the desk's `DRIVERS` picking, `profiles.WHITE_KELVIN`
      (now `colourprofile.WHITE_RANGE`, a registry field). The registry grew from `lightdesk/profiles.py`; no second
      registry module.
- [x] Kind branches become capability flags on the Profile: raw_channels, deep/fine, frame vs single, palette, findable,
      fallback_white, white range, and a per-unit override slot (empty until PR 4).
- [x] Channels are named per colour profile; the WLED driver sends N channels (DDP type follows N).
- [x] Left for slice B: the renderer construction in drivers.py and `boss.py:88`'s `isinstance(renderer,
      BulbRenderer)` (both go with the translators and the desk-colour flash limit). Retired with PixelRenderer,
      BulbRenderer (seen, handover), PLAIN, under_share/fade_white_share, the drivers' second mix (_whole_warm,
      two_channels_exact, lamp_level) into `lightdesk/translate.py`: one translator per profile.
- [x] Retired into desk blends: BulbRenderer.handover, Output.under/fade_white, looks.blend's kelvin mixing,
      boss._brighter/_lamp_show_palette, Engine.lamp_colours, `_pixel/_strip/_bar_frame` (one boss frame of desk colour).
      Done in B3: Boss.frame is the one frame (strips and lamps, desk colour; drivers.flat_frame is translate.desk_rows);
      looks.blend mixes by light (XYZ); the lamps' fire is Engine.lamp_fire (kelvins, KEEP data) made desk colour by
      the boss. Kept: under/fade_white still ride on Output for the bulbs' white-LED share (BulbTranslator.handover,
      the bulb's realisation: pure XYZ would move the reference day's dusk bytes); strips and lamps blend colour only.
- [ ] Also retired: drivers.rgb_to_hs and the second mix (into colour.py); kelvin_to_rgb/_exact as device whites (one
      `from_kelvin` keeps today's numbers for the fire curve).
- [x] Also retired: colourprofile WHITE_NEAR/WHITE_FIRE/_white_curve/bar_whites, now strip profile data
      (white_near/white_fire, read by StripTranslator.whites; a non-strip profile with whites is refused at load);
      tools/bar_match.py.
- [x] Duplicates retired: colourplan EVEN_GAIN vs palettes ROLE_GAIN (one copy, in the perception stage).
- [x] Names: PaletteStore.rgb's white fallback, the silent drop at :292 and desk.py:1649's hard-coded RGBs go; one
      named night-safe constant.
- [ ] No second system deciding what another already decides; no patch undoing an earlier tweak.

### The 10 review points
- [ ] 1. Lamp raw hold: raw passthrough is the registry's `raw_channels`, so lamps can get one (slice A has the flag;
      the lamp passthrough comes with its translator).
- [ ] 2. Lamp dark hold (16,16,16) becomes lamp profile data.
- [ ] 3. Character rounds iterate the registry, not hard-coded ids or kinds.
- [x] 4. Per-unit override slot in the registry (`Profile.override`, empty; PR 4 fills it).
- [ ] 5. WLED bri ladder constants move to data (the choice is PR 4).
- [x] 6. rawpy: PR 4 (tooling only); nothing here.
- [x] 7. `--dry-run` prints the registry and each light's channels by name (Peter's steps are PR 4).
- [x] 8. Lamps as a black-box profile; an unprofiled WLED light is refused at load (translate.LampTranslator,
      profiles._colour).
- [x] 9. Lamp palette paths, handover, under and fade_white into desk blends; _whole_warm/warm_on_colour_leds into the
      translator. (Handover, under and fade_white stay the bulb translator's realisation, as above.)
- [x] 10. The brightness reference stays today's light amounts (seeds); the strips-only lightness floor is a named seam
      in the perception stage, scoped by registry flag, not kind. white_under goes to PR 5b.

## 5. Review
- [ ] Code review at high, findings fixed.
- [ ] Rules and structure check against the north star and the ADRs.

## 6. Demo
Not needed for the quiet day (it must not move). Muted scorecard run against main before merge
(`python -m tools.scorecard run --src here` vs `git:main`, compare).

## 7. Deploy plan
- [ ] Merged through a pull request with CI green (ticked by the merge, not before).
- [ ] Deployed from main with `scripts/pi/pi-deploy.ps1`, through the manager, with nothing playing. Before the deploy,
      `python -m lightdesk --dry-run` on the Pi's live lights.json (the master, ADR 0004) must print every light.

## 8. Status
Slice A (the registry) built and tested on the PC; slices B and C to come.

## Open questions for Peter (not blocking)
The three white-LED taste calls for the RGBW vine. They're profile settings with defaults; the manager brings them up
when the vine is wired.
- (a) The white LED in colours: whites only, whites and pastels, or wherever it saves drive. Default: whites and
  pastels, below a saturation threshold (profile `white_pastel`, default colourprofile.WHITE_PASTEL (0.35, 0.6), an
  estimate not yet seen on the vine; [0, 1] would be wherever it saves drive).
- (b) The vine's whites match the bulbs' whites, or give the most light. Default: match (built: the white LED only
  stands in for colour LEDs, so the colour and its light stay exactly what the profile asks; "most light" not built).
- (c) The low end: the white LED alone, or RGB. Not built: it goes with the smooth low end, PR 4.

On the Dig-Octa, WLED's own auto-white must be set to None, so the desk alone decides the white channel.

## Left for PR 4
- Camera fits replacing the seeds; Planckian whites (the `white_k` side field goes then).
- The smooth low end (no hard cut below 0.6, engine.py:1667/:1903) and dithering per kind.
- The lamps' floor and rate (gap 1); the WLED bri ladder choice.
- A continuous least-drive solve replacing the `_Table` QP; rawpy for the captures.
- profiles.py's delay guesses.
- Re-test even_gain once the measured translators are in; retire each that only made up for the
  bar-as-reference error. Purkinje stays (named step in plan/phase1-plan.md, PR 4).
- Filling the per-unit override slot (bulb unit spread).
- Peter's dry-run steps.
- white_under is PR 5b (one fire).
