# Learning from professional lighting designers

> Research notes, still in force. `lightdesk/show.py`, named below, was later replaced by `lightdesk/engine.py`, and the Govee and WiZ bulbs named below by WLED bulbs (Nov 2026).

Research notes, 15 Oct 2026, gathered at Peter's request ("go learn from the pros and let that guide
everything"). These are summaries in our own words, with sources at the bottom. Trade blogs and forum
posts are practical but not peer-reviewed. The timing figures come from perception research.

## 1. Restraint and contrast ("less is louder")
- Pros don't run every fixture at full all the time. They keep a **base look** on some fixtures and
  **reserve the rest for accents**. On small rigs they **switch some fixtures off** to create contrast.
- **Darkness is as powerful as light.** A blackout resets the audience's eyes so the next cue hits
  harder. Shadow and negative space stop a scene looking flat.
- **Hold back at key moments** so musical and lighting crescendos have room to land. Alternate
  high-intensity looks with minimal ones so each peak feels fresh. Use "breather" looks to rest eyes.
- Sometimes the strongest move is to **reduce** intensity.

## 2. Follow the song's structure, not every beat
- Cues are built around **musical moments** (drops, bridges, section changes), not fired on every beat.
- **Builds:** stay static or dim early, then ramp intensity gradually and **build in waves**. Keep the rig
  restrained so the drop lands harder.
- **Drops:** fire a big coordinated "macro" on the downbeat, such as a sweep and colour change together.
  Keep the brightest hits for the biggest beats only, and short. **A brief blackout into the drop** can hit
  harder than constant motion.
- **Breakdowns:** cut most movement and drop to a simpler look (a dim wash, one slow mover). Keep palettes
  calm. Hint at the next drop with a quick flash or chase.
- Each song usually gets **its own palette**, and **section breaks are the cues for colour changes**.

## 3. Layers: groups with different jobs
- Programmers group fixtures and give **each group its own intensity master**, plus separate **speed
  masters for intensity, movement and colour**.
- **Beat sync, as pros do it** (four-on-the-floor example):
  - **Kick (beat 1):** one group opens **instantly, then fades out slowly**. Fast attack, long decay. This is
    the "wobble with the bass" feel.
  - **Snare (beat 2):** another group goes on hard and **cuts off quickly**. Fast attack, short decay.
  - **Beat 4, sometimes only every 4th bar:** an accent group fires (a "blinder"). It acts as a gate.
  - Each group has its own shape and its own beat, and together they make a rhythmic pattern.
- **BPM sync** (speed matches tempo) isn't enough on its own. **Phase** matters: changes must land on the
  beat, not just at the right rate.

## 4. Symmetry and "fanning"
- Consoles "fan" a value evenly across a row of lights, giving **symmetrical** looks: **centre-out**,
  **outside-in** and **mirrored wings**, where the left and right halves move as mirror images.
- In Peter's room, left and right sconce are a natural mirrored pair, the light bar sits in the centre
  under the TV, and the two ceiling bulbs form a centre pair.

## 5. Colour
- Palettes come from the colour wheel: **monochromatic** (one hue, bold), **analogous** (neighbours, which
  blend smoothly), **complementary** (opposites, strong contrast), and triads. White plus one colour, or deep
  purple with red, are common.
- **Avoid saturated complementary colours on the same spot**, because they wash towards white. Put them
  on different lights instead.
- **Quick flips to a complementary colour** create a deliberate "vibrating" effect. Use them sparingly.
- **Dominance:** warm colours dominate cool ones, magenta is strong, and lavender recedes.
- Different fixture brands render colours differently, so **match colours across fixtures**.

## 6. Timing: early beats late
- People accept light that is **early** relative to sound much more readily than light that is **late**.
  The integration window is asymmetric. In one classic study, about 75 ms of audio lead (light late)
  went unnoticed, against about 188 ms of audio lag (light early). For flashes and beeps, the overall
  window is roughly 160-250 ms.
- So when unsure, fire lights slightly **early**. Our predictive beats should lean early, not late.

## What this means for our Show engine
1. **Roles for groups of lights**, like a pro rig, instead of every light doing the same thing:
   - **Bass group** (fast rise, long fall on every kick): the wobble Peter likes. It leans into the low end.
   - **Snare group** (hard on, quick off on the backbeat).
   - **Accent** (the 4th beat, or every 4th bar, on the biggest moments only).
   - **Base wash** (holds the colour and the mood, moves slowly).
2. **Restraint by default:** not everything lit at once. Peaks are earned by holding back in builds and verses.
3. **Proper drops:** a short dip to dark just before (when a gap is detected), then a coordinated hit with a
   colour change on the downbeat. Breakdowns simplify to one slow-moving wash.
4. **Symmetry patterns** around Peter's room: centre-out, outside-in and mirrored left/right.
5. **Palette schemes:** each palette is labelled monochrome, analogous or complementary. Complementary
   colours go on different lights, never blended on one.
6. **Timing:** shift beat timing slightly earlier, which is within the tolerance people don't notice.

## Sources
- Freud & Light, Beat Sync (BPM sync vs beat sync; kick/snare/beat-4 groups): https://freudundlight.de/Beat-Sync/
- Ticket Fairy, Kinetic festival lighting without chaos: https://www.ticketfairy.com/blog/kinetic-festival-lighting-without-chaos-movement-cues-for-drops
- Ticket Fairy, Lighting for BPM festivals: timecode vs busking: https://www.ticketfairy.com/blog/lighting-for-bpm-festivals-timecode-vs-busking
- HARMAN Professional, Color theory for concert lighting design: https://pro.harman.com/insights/performing-arts/color-theory-for-concert-lighting-design/
- Chauvet Professional, Getting more from less (negative space): https://chauvetprofessional.com/getting-more-from-less-positive-usage-of-negative-space/
- Litelees, Concert lighting 2026 (blackouts reset the eye): https://www.litelees.com/blogs/concert-lighting-immersive-experience-2026/
- XMLITE, Stage lighting design principles (hierarchy, timing): https://www.xmlitelighting.com/stage-lighting-design-explained-core-principles-and-professional-tools-by-xmlite/
- Vellolight, Programming chases and cues for live shows: https://www.vellolight.com/article/programming-chases-cues-live-shows/
- Blue Room forum, Busking techniques (intensity masters, speed masters per layer): https://www.blue-room.org.uk/topic/45505-busking-techniques/
- PLSN, fanning: https://plsn.com/?p=234713
- ETC community, wings / centre-out effects: https://community.etcconnect.com/control_consoles/hog-lighting-controls/f/hog-os-software-discussion/46150/how-do-i-create-from-grandma-terms-a-wings-effect-on-a-fullboar-4
- Audiovisual temporal binding window (asymmetry, Dixon & Spitz figures): https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2015.00736/full
- Temporal binding window, simple stimuli and EEG study: https://pmc.ncbi.nlm.nih.gov/articles/PMC11543760

## Built (15 Oct 2026)
All six upgrades are in lightdesk/show.py:
- Roles by room place: sconces BASS (the wobble, with a "Bass wobble" control), bar SNARE, ceiling WASH, kitchen ACCENT.
- Restraint: per-section role weights. Verses hold back, peaks open up, breakdowns simplify to the wash.
- Drops: builds are recognised when the bass thins while the energy rises, and survive a short gap. The drop is a
  coordinated hit (all lights, colour swap, accent), which then settles.
- Symmetry patterns: ping-pong, mirror, outside-in, centre-out, sweep. Chosen per section and moved on by hits.
  The wash dips only gently, and lights that aren't in the pattern carry on as normal.
- Colour: big hue changes dip through darkness. Palettes are labelled by scheme (monochrome, analogous, complementary, multi).
- Timing: the predicted beat grid drives bass and snare when the beat is clear ("Lock to the beat"), and fires early
  (Govee 0.2 s, bar and WiZ 0.1 s).
Simulated song (Hype): groove → build → drop → peak → breakdown → drop all detected; at most 3 flashes a second.

## Vibe characters (15 Oct 2026)
Peter couldn't see much difference between Groove and Hype. Two causes: Tune the vibes was saving
every slider move, so his experiments had made Groove nearly the same as Hype (both now reset); and
vibes only differed in slider strengths. Tuning now previews until "Save changes". Each vibe also has
a **character** that changes how the rig behaves (show.py CHARACTERS):
- **Ambient:** every light is wash. No pulses, no patterns, soft drops.
- **Chill:** the sconces glow with the bass, the rest is wash. Mirror swaps on chord changes.
- **Groove:** bass/snare/wash/accent rig. Ping-pong and mirrors on hits. The accent only joins on drops.
- **Party:** plus sweeps at peaks and an accent every 4th bar.
- **Hype:** a ceiling bulb joins the snare, sweeps everywhere, an accent every 2nd bar, and drops swap
  colours to their opposites.
Simulated peak (same song): Ambient steady ~43%; Chill sconces 33-48%, others steady; Groove bar 23-48%
with the snare; Party sconces 14-53%; Hype high contrast, 2-58%.
