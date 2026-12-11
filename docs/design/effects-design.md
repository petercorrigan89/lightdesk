# Effects design principles (Phase 4)

> Design record from 15 Oct 2026, written for the first effects engine. That engine has since been replaced (`lightdesk/engine.py`), but these principles still guide it, and `lightdesk/palettes.py` refers here.

Peter's brief (15 Oct 2026): the lights should **add to the environment and make it immersive**.
They must never look janky, strobey or blinky, or pull people out of the moment. Presets come from
established lighting practice, not guesswork. Palettes can hold any number of colours.

## Energy levels (added 15 Oct 2026, at Peter's request: "some movement and excitement is good")
- **Calm** (default): the original rules below. Slow and immersive.
- **Lively:** colour changes from 0.6 s, breaths from 1.2 s, livelier flicker.
- **Party:** colour changes from 0.34 s, plus a "Pulse" brightness mode (quick rise, slower fall,
  like a beat) from 0.34 s.
- Party's 0.34 s floor keeps every effect at or under **3 flashes per second** (WCAG 2.3.1). A
  simulated check of the most extreme Party slider settings measured 3. That limit stays, whatever
  the energy level.
- Next: in Phase 5, the music's energy chooses where between Calm and Party the effect sits.

## Hard rules (Calm)
1. **No flashing.** Never more than 3 flashes in any second. That's WCAG 2.3.1 "Three Flashes or
   Below Threshold" (W3C), the accepted line for photosensitive seizure risk. Red flashing is treated
   more strictly, so saturated red never flashes at all. In practice, normal effects stay far below
   this: large brightness swings take seconds, not fractions of a second.
2. **Slow by default.** Colour cycles default to tens of seconds to minutes. Brightness "breaths"
   default to several seconds each. Speed sliders can't reach strobe territory.
3. **Smooth always.** Every change eases in and out (no linear ramps that start or stop suddenly).
   We send at each light's measured comfortable rate (`max_rate` in lightdesk/drivers.py), and
   small, frequent steps blend into a smooth change.
4. **Natural motion is irregular.** Fire and water never repeat exactly. Organic effects use
   smooth random noise, not fixed cycles.
5. **Colour by name.** Every colour carries a name, and palettes carry a mood description
   (Peter is colour blind).

## Reference points
- **Candle/fire:** real candle brightness wanders slowly, with peak-crossing rates of about
  0.1–0.4 Hz (Nagoya Inst. of Tech., 1997, linked with a calming effect). Fast flame flicker is
  around 2–10 Hz, but our bulbs can't render that cleanly, and it would read as jitter. So:
  slow, irregular wander, with only a gentle trace of quicker movement, kept small.
  Electronic-candle patents vary the intervals so the pattern doesn't look periodic.
- **Stage colour vocabulary:** palette colours are named after well-known theatre lighting gels
  (Lee Filters numbers) where that fits. Examples: 105 Orange, 134 Golden Amber, 777 Rust,
  079 Just Blue, 721 Berry Blue, 181 Congo Blue, 180 Dark Lavender, 142 Pale Violet, 126 Mauve,
  328 Follies Pink, 116 Medium Blue-Green, 089 Moss Green, 201/202 CT Blue.
  Sources: On Stage Lighting's straw poll of lighting designers. The RGB values are our
  approximations, because gels are filters on tungsten light and bulbs are RGB LEDs. They're
  not exact matches.
- **Designer notes worth keeping:** lavender reads warm or cold depending on what's around it.
  Deep blues and ambers need less intensity than you'd expect. Green is used sparingly because it
  makes people look ill.

## More references (second round of research)
- **Smart-home scene libraries:** Philips Hue's gallery groups scenes by mood and place (e.g. a
  Lush category with Amber bloom, Painted sky, Orange fields, Blue planet; a party set with Ibiza,
  Osaka, Soho, Tokyo). Its dynamic scenes have each light cycle slowly through the scene's palette.
  LIFX themes are named moods (hygge, romance, spacey, stardust, autumn, halloween and so on).
  Our palettes borrow the *idea*: mood-named, place-named, slow palette cycling. The colours are ours.
- **Festival practice:** magenta/cyan/green as a three-colour look for big moments; amber for lift
  against magenta for mood (Chauvet Professional, "The Chemistry of Color"); cyan, purple and
  amber at Lockn' Festival (PLSN); amber-rich palettes flatter faces (Ticket Fairy).
- **"Barely there" effects:** gradual changes with no visual break are very hard to notice
  (change blindness without disruption, Simons, Franconeri and Reimer 2000, *Perception* 29).
  David et al. (2006) found only about 15% of observers noticed a gradual change. So the Second guess
  presets spend 4–5 minutes per colour, using neighbouring colours, with lights offset from each other.
  The biggest change in any second is 1/255 per colour channel.

## Sources
- W3C, Understanding WCAG 2.1, SC 2.3.1 Three Flashes or Below Threshold:
  https://www.w3.org/WAI/WCAG21/Understanding/three-flashes-or-below-threshold
- On Stage Lighting, "Band lighting gels: best filter colours":
  https://onstagelighting.co.uk/band-lighting/band-lighting-gels-best-filter-colours-to-light-your-gig/
- Flickering candle flames and their collective behaviour (arXiv 2207.02019):
  https://arxiv.org/pdf/2207.02019
- Nagoya Institute of Technology bulletin, 1997, candle brightness fluctuation:
  https://nitech.repo.nii.ac.jp/record/2146/files/bnit1997_189.pdf
- Hueblog, dynamic scenes: https://hueblog.com/2021/07/09/all-about-the-dynamic-scenes-in-philips-hue/
- TechHive, new Hue scenes: https://www.techhive.com/article/611218/philips-hue-unleashes-a-dozen-new-lighting-scenes.html
- Home Assistant LIFX themes: https://www.home-assistant.io/integrations/lifx/
- Chauvet Professional, The Chemistry of Color: https://chauvetprofessional.com/news/the-chemistry-of-color/
- PLSN (Lockn' Festival): https://plsn.com/?p=296337
- Ticket Fairy, warm festival looks: https://www.ticketfairy.com/blog/lighting-for-faces-not-flash-warm-festival-looks-that-read.md
- Simons et al. 2000, gradual change blindness: https://visualcognition.psych.northwestern.edu/publications/Simons_etal_gradual.pdf
- David et al. 2006, gradual changes in facial expressions: https://pubmed.ncbi.nlm.nih.gov/17446088

## Music reaction principles (Phase 5, Peter's brief 15 Oct 2026)
"Not simple. It should read the whole song and not suddenly or wildly change energy. A high-class,
immersive light show."
- Track energy on several timescales: the song's overall range (learned as it plays, so quiet and
  loud songs both use the full range), sections (verse, build, chorus, drop), and phrases/beats.
- Sections drive the overall energy, eased over several seconds. Beats only add subtle accents on top.
- Use hysteresis so the energy doesn't flip-flop when the music hovers between levels.
- A rising build lifts the lights with it, which reads as anticipation. With live audio we can't
  see the future, so a drop is met with a smooth lift, not a slam.
- The microphone only measures levels and frequency bands. It never records or stores audio.

## Show engine (15 Oct 2026)
Peter: none of the timer-based or smoothed effects felt like they moved with the music. Measured
cause: the classic intensity barely moved (71-79% over 20 s on a real song), and beat accents were
about 3% brightness. Inspired by MaestroDMX (autonomous, music-event driven, relaxes in quiet parts)
and SoundSwitch (phrase/section detection: intro, build, drop, breakdown), the Show engine
(then lightdesk/show.py, retired in b718845; its successors are lightdesk/engine.py and
lightdesk/director.py) works like a lighting operator:
- **Beat tracker** (lightdesk/beats.py): log-compressed spectral flux, comb-filtered autocorrelation
  tempo with a 120 BPM prior, folded to 80-160 BPM, and a phase-locked beat grid with a confidence
  score. On Peter's music it locked to a steady 140 BPM within ~6 s.
- **Predictive pulses:** each light fires early by its own delay (`latency` in lightdesk/drivers.py).
- **Structure, read per bar:** quiet / groove / build / peak / breakdown / silence. Drops (bass returns hard
  after a build or breakdown) land with a quick colour change. Breakdowns hold until the bass returns.
  Tier changes need two bars of agreement.
- **Colour changes happen on events** (phrases every 8/4/2 bars by style, and on drops), never on timers.
- **Styles:** Elegant, Club and Festival set accent strength, chase sections and phrase length.
- **Safety:** accents at most 3 a second, with an 80 ms swell. A simulated song with a build, drop and
  breakdown produced the expected sections.

### Show engine, revised the same day (Peter: "the music should change the colours", "organic, not a timer, the nervous system can feel that")
- **Colours follow the harmony.** A 12-note chroma profile (80 Hz-2 kHz, ~1.5 s) is mapped onto the
  palette, so each colour stands for a group of neighbouring notes. The strongest colours sit round the room.
  A new harmony must hold briefly (Colours slider) before colours blend over, and a big harmonic change
  moves them straight away. On Peter's music it heard F# major chord tones (C#, F#, A#), and a clear
  harmonic change about 20 s in.
- **Brightness follows the real sound, per light:** sconces follow bass/kick, the bar the mids, the ceiling
  overall energy, the kitchen the highs. Each has a quick-rise, slow-release envelope. The fixed beat grid
  pulse is off by default (it reads as a metronome), and is optional via Beat pulses.
- **Controls:** Excitement, Depth, Smoothness, Colours follow the harmony, Colours at once, Beat pulses and Chase.
  Elegant, Club and Festival are starting points that set them.
- **Any effect can follow the music (Peter, 15 Oct 2026).** A room-wide "React to music" switch picks a
  vibe (Ambient, Chill, Groove, Party, Hype). Tapping any preset or your own effect then runs it as a
  show with that effect's colours. Turning it off returns to the effect as chosen. The place-named
  music presets were removed. Vibes are mood names, as Peter prefers.
- **Loudness and hits, together (Peter: "listen to both loudness and sound and use both").** Each part's
  loudness over ~2 s sets how bright its stretch of the room glows (louder passages glow brighter). On top
  of that, the light moves with whichever is more informative right now: the loudness if it's swinging
  (wide ~3 s range), or the hits (rises above the recent level, measured on the raw sound) if the loudness
  is flat, as in loud, dense songs. Excitement leans the balance towards hits. Simulated results (loud and
  dense / dynamic song): Hype 26-51% / chorus 32% vs verse 20%; Ambient 49-56% / 44% vs 36%.
- **Measured on real music (debug probe, 15 Oct 2026):** Hype had been running its "quiet" look,
  because fixed section thresholds didn't suit microphone levels. The lights moved only 4-7% per half
  second. Fixes: quiet/groove/peak are now judged against the song's own ~45 s average and spread;
  the Govee bulbs of the time dimmed their colours through the colour values (bulb held at 100%), which goes darker than 1%; and
  **lights take turns** (Peter's idea). Each hit moves a spotlight round the room order, a big hit in
  a peak jumps across the room, and the other lights dim by the "Lights take turns" amount (Hype 0.85,
  Ambient 0). At most 3 moves a second. On real music: half-second swings of 13-19% before turns were
  added, and with turns the brightest and dimmest lights differ by a median of 25% at any moment.
