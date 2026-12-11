# Lighting knowledge: what the research says, and what it means for this rig

> Research notes, still in force: the code refers to them. The rig described below is as it was on 15 Oct 2026. The room now has 11 lights, and the Bluetooth bar these notes mention was replaced by a WLED bar, and the Govee and WiZ bulbs by WLED bulbs (Nov 2026).

Research notes gathered 15 Oct 2026 for Peter's home rig (6 lights: 4 Govee H6006 bulbs, a WiZ bulb, a
MELK light bar; living room and kitchen; hi-fi with sub; music, films, YouTube, everyday living).
Companion to [lighting-pros.md](lighting-pros.md) (show-engine research) and
[listening-plan.html](../design/listening-plan.html) (how the system hears). Each section ends with
**For our rig**: concrete things to build or tune. Sources are at the end.

---

## 1. The lighting designer's toolkit

**Four things you can control** (Stanley McCandless, *A Method of Lighting the Stage*, 1932, still the
foundation): **intensity, colour, distribution** (where light falls and from which direction) and
**movement**. Movement isn't a separate control; it is the other three changing over time.

**Five jobs light does** (ETC's teaching summary): visibility, revealing form, composition (where the eye
goes), mood, and information (time of day, place, what's about to happen).

Practical rules from ETC's series:
- Brighter areas pull the eye. Over-lighting scatters attention; shadow gives shape.
- Bright reads cheerful/day; dim reads moody/night. Warm (amber, pink, yellow) reads happy or firelit;
  cool (blue, green) reads sad or sombre.
- Saturated or dark colours cut visibility, so they need more intensity to read.
- Rapid, repeated changes tire the eye. Quick changes say urgency; slow changes say calm, passing time,
  or a reveal. A slowly darkening room builds foreboding.
- Slow crossfades near the bottom of the dimming range can leave the room too dark for too long.

**For our rig:** this is already the backbone of the show engine (roles = distribution, levels and
restraint = intensity, harmony colours = colour, patterns and sections = movement). The "slow fades near
the bottom" warning matters for our new darker quiet sections: fades into darkness should be quicker than
fades within mid levels.

## 2. Concert craft: base looks, layers, punctuation

What working designers keep repeating (TicketFairy festival guides, EMH Productions, vendor guides; treat as
practitioner wisdom, not research):

- **Build a base look first, then layer effects on top.** Effects are for climaxes, not wallpaper.
- **Contrast is the whole game.** Don't light everything evenly; darkness is a tool. "If everything is at
  full blast all the time, nothing stands out."
- **Punctuation, not wallpaper.** Strobes and blinders lose impact when overused; save them for the
  biggest beats.
- **Bridges and breakdowns change the visual language:** cut most fixtures, switch colour family, stop
  movement, or make a silhouette.
- **Builds hold back.** Keep fixtures static or dim through intros and builds, ramp intensity bar by bar,
  maybe a brief chase as a warning. **At the drop, one coordinated full-rig move on the downbeat.**
- **A brief blackout then a synced hit can land harder than constant effects.** Musicians use the same
  trick in sound: half a bar or a bar of silence before the drop.
- **After a heavy section, a "reset" look** (static wash, slow move, dim backlight) rests the eye so the
  next peak feels fresh.
- **Reserve most of the rig.** One festival example keeps ~50 of 200 movers as the base and holds the rest
  back for accents. With a small rig, hold some lights static or off between peaks.
- **Colour per song:** follow the song's mood; if a song holds one tone, hold the palette steady. Keep the
  palette small ("don't use 20 colours in one song"). Think of a set as a colour story that evolves.

**For our rig:**
- Already built: restraint by section, drops that hit everything, blackouts on pauses and breakdowns,
  3-flashes-a-second cap.
- Next: a deliberate **reset look after a peak** (a few bars of calm wash after a long drop) and
  **holding some lights back** in grooves so peaks have somewhere to go (the "space" control does part
  of this).
- Later, with song memory: **blackout on the last beat before a known drop**, then everything on the
  downbeat. (Peter, 15 Oct 2026: "a purposeful black out can be really powerful.")

## 3. How we see light (the perception facts that matter)

- **Brightness isn't linear.** Perceived brightness grows roughly like the square root (some sources say
  cube root) of measured light. Linear dimming spends most of its visible change in the bottom half
  (lighting-control literature: Lighting Controls Association, LD+A). *Implication:* evenly spaced
  brightness steps should be spaced on a curve, and small changes near the bottom are very visible.
- **Saturated colours look brighter than white at the same output** (Helmholtz–Kohlrausch effect), more so
  in dark rooms, less for yellows and greens. *Implication:* when the engine moves from a pastel to a full
  colour at the same level, it will feel like a brightness jump; drops already exploit this.
- **In dim light, reds fade and blues hold** (Purkinje shift). A geranium is bright red at noon and almost
  black at dusk. *Implication:* in our darker quiet passages, red and amber accents will look weaker than
  the numbers suggest, and blues and violets relatively stronger.
- **Apparent motion:** two lights switching in turn read as one light *moving* when the gap is roughly
  30–60 ms (best near 60 ms), partial motion up to ~200 ms, separate flashes beyond that (Wertheimer's
  phi; Korte's law: bigger distances want longer gaps). *Implication:* our sweeps step on musical hits
  (hundreds of ms apart), so they read as "taking turns", not as motion. A true *travelling* sweep
  would overlap neighbours' fades with 60–150 ms offsets. The Govee bulbs' built-in fade (~0.1–0.3 s)
  actually helps here.
- **Eyes adapt.** After a few minutes in a dim colour field, it starts to look neutral; Turrell's dark
  rooms take 10–15 minutes to reveal faint light. *Implication:* very long holds of one colour lose
  their colour; slow drifts keep a room alive.

## 4. Colour and emotion

- **Saturation and brightness matter more than hue** for emotion (Valdez & Mehrabian 1994; confirmed by
  Wilms & Oberfeld 2018): brighter colours feel more pleasant and calmer, more saturated colours feel more
  arousing (energising).
- **Music to colour goes through emotion** (Palmer et al. 2013, PNAS): fast, major-key music is matched
  with lighter, more saturated, yellower colours; slow, minor-key music with darker, less saturated,
  bluer ones. The emotional match was strong (correlations 0.89–0.99), and it held across the US and Mexico.
- **Loudness and pitch to lightness** (Marks; Spence's reviews): louder and higher sounds are matched with
  lighter colours; adults and five-year-olds both match louder sounds to lighter greys. Pitch-to-hue
  mappings ("C is red") are not reliable and newer research questions them.

**For our rig:**
- Built: energy drives saturation (soft pastels when quiet, vivid at peaks); brighter timbre tints paler.
- Next: **major/minor mood** (lighter and warmer versus deeper and cooler, within the effect's palette),
  and **arousal through saturation**: Chill and Ambient run less saturated overall, Hype more.
- Avoid: fixed note-to-colour mappings. Keep colour tied to feeling, harmony *changes* and the effect's
  palette.

## 5. Light at home: layers, heights, warmth, rhythm

- **Layer it:** ambient (base), task, accent. A ceiling-only room feels clinical; mixing sources at
  **different heights and directions** makes it cosy, with "small pockets and pools of light". One
  designer suggests accents about **3× brighter than the ambient** around them (Rituals interviews,
  Heathfield & Co.).
- **Warm when dim** (Kruithof curve, 1941): at home light levels (~75 lux), people tend to prefer warm
  light, about 2400–2700K. Cool light at low levels looks bluish, flat and dull. Later studies question
  the exact curve, but the rule of thumb matches practice.
- **Evening light and sleep** (Brown et al. 2022, PLOS Biology consensus): from about 3 hours before
  bedtime, keep light at the eye low (at most 10 lux melanopic EDI, which in practice means dim and warm,
  with reduced blue); in the day, plenty of bright light (at least 250 melanopic EDI lux), daylight first.
- **Shadow is part of warmth** (Tanizaki, *In Praise of Shadows*, 1933): softer, lower, diffused light with
  real shadow feels more intimate than even brightness.

**For our rig:**
- The room already has three heights: ceilings (high), sconces (wall, eye level), bar (floor, under the
  TV), plus the kitchen pendant. Everyday looks should use them **as layers**: low ceilings and brighter
  sconces in the evening, so the room glows from the walls, not from above.
- **Daily rhythm** (Everyday living in the plan): bright and neutral by day; from sunset, warmer and lower;
  from about 3 hours before bed, warm (2700K or warmer on the Govee bulbs, 2200K on the WiZ) and dim, with
  ceilings mostly off. The WiZ is the warmest white in the room, so it leads the late evening.
- Music shows at night can still be dark and colourful; that's a chosen experience, not background light.

## 6. Home theatre

- **Bias lighting:** a soft, even, **neutral white (about 6500K, D65) glow behind the screen**, around
  **10% of the screen's peak white** (often quoted from SMPTE; enthusiasts quote 10–15%, and a lower
  absolute level for HDR), with the source hidden so the wall glows evenly. It deepens perceived contrast
  and eases eye strain in a dark room.
- Coloured light near the screen fights the picture; keep the room behind the viewer dim and unobtrusive.

**For our rig:**
- The light bar sits on the floor under the TV, so it can wash the wall behind it. An RGB-mixed white
  won't be a calibrated D65, but a dim, near-neutral glow is still the right move for films.
- Movie presets (from the plan): every preset keeps a bias glow, a dim room, and calm under dialogue.
  Casual viewing (YouTube) is the everyday one: steady, comfortable, barely moving.

## 7. Immersive art: what makes light feel like a place

- **Turrell:** light itself is the material. Uniform fields of slowly shifting colour remove depth cues
  until viewers "see themselves see". Timed, very slow colour cycles create a sense of motion, "like
  swimming in light".
- **Eliasson:** a single-wavelength yellow room reduces everything to yellow and black and heightens
  contrast. Coloured lights from different angles give **coloured shadows**: each shadow is the mix of the
  lights *not* blocked.
- **teamLab:** the work responds to people's presence, changes slowly, and is never the same twice.

**For our rig:**
- **Ambient vibe as a Turrell-style field:** one slow, room-wide colour drift, minutes per cycle. Already
  close; make Ambient slower and more uniform.
- **Coloured shadows are free:** two lights of different colours hitting the same wall or person from
  different directions (ceilings plus sconces) make coloured shadows. Palettes with two clearly different
  colours on the ceiling versus the walls will paint the room this way.
- **Never quite the same twice:** small, slow random drift within a look (already in classic effects as
  "noise") keeps static looks alive.

## 8. Safety and accessibility

- **Flash limit** (WCAG 2.3.1): no more than **3 flashes in any one second**. A flash is a pair of opposite
  changes of at least 10% in relative luminance where the darker state is below 0.8.
- **Saturated red flashing is treated as more dangerous.** WCAG has a separate red-flash test: a transition
  counts when one state is saturated red (R/(R+G+B) ≥ 0.8) and the colour changes markedly, even if the
  brightness change is small.
- **Colour blindness (Peter can't tell blue from purple):** blue and purple merge for many colour-blind
  viewers because purple's red part is weakened or missing. Safe palettes separate colours by **lightness
  and saturation**, not by hue alone, and never rely on colour alone to carry meaning.

**For our rig:**
- Built: a hard per-light guard, at most 3 brightness flashes a second.
- **To add (audit):** count **saturated-red colour changes** as flashes too, so red-to-other-colour
  chases also obey the 3-per-second limit.
- Palettes for Peter: a blue-and-purple pair will look like one colour to him. Contrast pairs should
  differ in lightness (for example deep blue with amber, magenta with pale cyan). The palette picker could
  flag pairs that look the same to colour-blind eyes.

## 9. These lights specifically

- RGB-mixed "white" and pastels tend to look washed out or bluish compared with bulbs that have dedicated
  white LEDs (RGBWW); the H6006's white temperatures come from its white LEDs, its colours from RGB.
  *Implication:* our soft-colour tinting mixes RGB towards white, which can look a little chalky; for the
  softest moments, a real warm-white base with a little colour may look richer (worth a visible test).
- Govee fades every change and can't be made to snap (tested 15 Oct 2026); WiZ is fast; the bar is
  Bluetooth. The rig's strength is swells, glows and colour movement.

---

## Ideas backlog from this research (in rough priority)

1. Red-flash rule in the flash guard (safety; small).
2. Fades into darkness quicker than fades between mid levels (stage practice; small).
3. Reset look after a long peak (stage practice; small).
4. Major/minor mood colouring and saturation-as-arousal per vibe (research-backed; medium; better on the
   clean line feed).
5. Overlapping sweep timing for true travelling motion (perception; medium).
6. Daily rhythm for everyday living, layered by height (home lighting; medium).
7. Movie presets with bias glow; Casual viewing (planned; medium).
8. Colour-blind check in the palette picker (accessibility; small).
9. Warm-white base for the softest pastels (needs a visible test).
10. Blackout on the beat before a known drop (needs song memory; later).

## Sources

- McCandless, *A Method of Lighting the Stage* (1932), via [ControlBooth wiki](https://www.controlbooth.com/wiki/Collaborative+Articles:McCandless+Method)
- [ETC, Stage Lighting Design Part 3: Controllable Properties of Light](https://blog.etcconnect.com/stage-lighting-design-part-3)
- [TicketFairy, Kinetic festival lighting: movement cues for drops](https://www.ticketfairy.com/blog/kinetic-festival-lighting-without-chaos-movement-cues-for-drops)
- [EMH Productions, How to design concert lighting for maximum impact](https://emhproductions.com/how-to-design-concert-lighting-for-maximum-impact/)
- [Shehds, Rock concert lighting design](https://shehds.com/blogs/news/rock-concert-lighting-design)
- [Blue Room forum, concert colour combinations](https://www.blue-room.org.uk/topic/62226-concert-color-combinations/)
- [Lighting Controls Association, Steve Mesh on dimming curves](https://lightingcontrolsassociation.org/steve-mesh-talks-dimming-curves-part-1/)
- [Helmholtz–Kohlrausch effect (Wikipedia)](https://en.wikipedia.org/wiki/Helmholtz%E2%80%93Kohlrausch_effect)
- [Purkinje effect (Wikipedia)](https://en.wikipedia.org/wiki/Purkinje_effect)
- [Phi phenomenon (Wikipedia)](https://en.wikipedia.org/wiki/Phi_phenomenon) and [McGill thesis on apparent motion timing](https://escholarship.mcgill.ca/downloads/41687j20x)
- [Valdez & Mehrabian 1994, Effects of color on emotions](https://pubmed.ncbi.nlm.nih.gov/7996122/); [Wilms & Oberfeld 2018](https://pubmed.ncbi.nlm.nih.gov/28612080/)
- [Palmer et al. 2013, Music–color associations are mediated by emotion](https://pmc.ncbi.nlm.nih.gov/articles/PMC3670360)
- [Spence & Di Stefano 2022, Coloured hearing and colour music](https://iris.cnr.it/retrieve/9f6817c1-d363-4cdf-b945-4d2f8d192b1f/spence-di-stefano-2022-coloured-hearing-colour-music-colour-organs-and-the-search-for-perceptually-meaningful.pdf)
- [Kruithof curve (Wikipedia)](https://en.wikipedia.org/wiki/Kruithof_curve)
- [Brown et al. 2022 consensus, PLOS Biology](https://doaj.org/article/176552a604a8464c9fc720ac32072fe8); [CIE TN 015:2023](https://files.cie.co.at/CIE_TN_015_2023.pdf)
- [Rituals, lighting tricks for a cosy home](https://www.rituals.com/en-gb/mag-home-lighting-tricks-that-will-make-your-home-more-cosy.html); [Heathfield & Co, layering light](https://heathfield.co.uk/stories/layering-light)
- [Tanizaki, In Praise of Shadows (EAHN journal article)](https://journal.eahn.org/article/id/7620/)
- [CinemaQuest, D65 video bias lighting](https://cinemaquestinc.com/blb.htm); [Bias lighting (Wikipedia)](https://en.wikipedia.com/wiki/Ambilight)
- [Turrell at Ekebergparken](https://ekebergparken.com/en/artworks/skyspace-the-color-beneath-ganzfeld-double-vision); [The Art Story on Turrell](https://theartstory.org/amp/artist/turrell-james/)
- [The Collector, Eliasson's colourful installations](https://www.thecollector.com/olafur-eliasson-colorful-installations/)
- [Science Buddies, coloured shadows](https://www.sciencebuddies.org/stem-activities/colored-shadows)
- [ARC magazine on teamLab](https://www.arc-magazine.com/teamlab/)
- [W3C, Understanding SC 2.3.1](https://www.w3.org/WAI/WCAG22/Understanding/three-flashes-or-below-threshold.html)
- [Lyssna, colour-blind-friendly palettes](https://www.lyssna.com/blog/color-blind-friendly-palette/)
- [Ulanzi, RGBWW explained](https://www.ulanzi.com/blogs/knowledges/rgbww-explained-white-chips-color-accuracy)
