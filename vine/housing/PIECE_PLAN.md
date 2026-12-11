# Vine stem: from test piece E to the real thing

**Summary**
- Every piece gets its own knobs (0 to 3 buds or gnarly knots, a different lean each time), but every piece still ends on the same 15 mm flush end, so joins and grooves stay matched.
- Material: **PETG, dark green bark outside, a 1.2 mm white PETG lining inside**, fused in one print on the H2S's AMS (27 Nov). The white bounces the light, so the outside colour no longer tints the glow. PLA+ softens too close to what an enclosed LED strip can reach.
- The whole route (12.6 m of path; parts of it pass behind art) cuts into **45 pieces of 178-300 mm** (make_pieces.cut() at about 300 mm, for the H2S's 330 x 310 bed), on **8 shell plates and 5 carrier plates** (estimates from make_pieces.py). Out 3 and Out 4 fork from Out 1 and Out 2: the branch's stem starts once it's clear of the parent and butts against it.
- **Stem thickness: thicker, about 22% (Peter's pick, 25 Nov).** About 20 mm across. Filament: **about 2.7 kg green, 1.2 kg white, 0.55 kg purge** (estimates, section 3).
- **Wall mount: slim posts and panel pins (27 Nov, replaces the nail tabs).** 3 mm green posts under the lips, alternating sides about every 125-150 mm, one near each end. A panel pin (about 1.25 x 40 mm) goes through the lip and post; its head sits in a bark knot under a small green plug, so nothing sticks out. Section 5 has the details.
- **Options to try (1 Dec, section 5b):** the generator now also makes liner B (a one-colour green shell with loose white wings, no purge) and clip mounting (a green clip nailed to the wall per station, the stem snaps in). One switch, `stem.OPTION`, picks them; the default is still A with posts and pins, and the test plate prints both side by side.
- **Knobs: the mix of knots and buds is approved as drawn** (Peter, 25 Nov).
- **Forest photo: the vine no longer crosses it.** It hugs tight along the frame's edge, so the vine never goes over any art, only behind it.
- **Both walls are fitted** to Peter's tape (section 3), and Out 4's new line round the forest photo is worked out.
- **One controller under the dog bed (new, 25 Nov):** it runs all four outputs, with the leads going up a slim cord cover beside the big painting to the Out 1/Out 2 join. Every join is on one unit, no booster, and the stem never carries more than one lead (section 3).
- Before the print run: the tuning prints and the test plate (section 4). Each run's last piece is printed to fit, once the rest are up.

Status: the generator (make_pieces.py, with the cross-section in stem.py) builds every piece described here. Nothing has been printed yet. The strip and the controller are ordered (section 6).

---

## 1. Varied knobs

**Approved by Peter (25 Nov): the mix of knots and buds as drawn below.**

What piece E does now: two fixed knobs at 35 and 118 mm, both wrapping the whole stem. What changes: each piece gets a seed, and the seed decides everything below.

| What varies | Range | Rule that keeps it safe |
|---|---|---|
| Number of knobs | 0, 1, 2 or 3 | about 1 piece in 6 has none, so the vine has quiet stretches |
| Position | anywhere from 29 mm in to 29 mm before the end | at least 36 mm apart from each other |
| Kind | **bud**: 2.8-4 mm high, 6-9 mm long. **knot**: big and gnarly, 6.5-9 mm high, 13-19 mm long, so it reads side-on from across the room | |
| Which side it leans | top, strip side, or LED side | a knob leaning to the LED or strip side stays at least 20 mm from a post (and its pin knot) on that side |
| Gentle thickening | 0 to 0.9 mm over about a quarter of the piece | none |

The rules that stay fixed for every piece:
- **Ends.** Every knob, the thickening and the groove wander get multiplied by the same 15 mm ease that E uses. The last 15 mm of every piece is therefore identical, so the pieces butt up flush and the grooves line up across the join. The test generator checks this for every piece.
- **Inside.** Knobs only ever add to the outside. The inside is one fixed cross-section on every piece (stem.py section(): the white lining, the strip's pocket, the carrier groove, the two 3 mm light slits), and it and the wall posts are cut afterwards, so a knob can't block the light or the strip.
- **Kinks: left out.** A real kink would bend the outside while the strip channel inside stays straight, which thins the wall on one side. The thickening and the side lean give the same "not a tube" look without that weak spot.

The test plate (section 4) shows real pieces with their knobs.

## 2. Material

**PETG, two colours in one print (27 Nov):** dark green bark outside, fused to a 1.2 mm white PETG lining inside, both printed in the same job on the H2S's AMS. The green is Peter's pick: Bambu dark green PETG (the exact product gets confirmed from the spool's label).

| | PLA+ | **PETG (picked)** | ASA / ABS |
|---|---|---|---|
| Softens at | about 55-60 °C | **about 75-80 °C** | about 95-100 °C |
| Look | slightly shiny | slightly shiny; bark detail a touch softer | matte |
| Downsides | softens too close to what the strip can reach (below) | strings; bridges over the light gaps sag a little more | fumes; PETG already has the heat margin it needs |

**Why PETG.** The earlier 5 mm strip was about 10 W/m at full white (the ordered 24 V RGBW strip's figure gets checked when it arrives). Inside a closed stem against the wall, that can push the plastic to about 50-60 °C. PLA starts to soften right there, and a long thin piece that softens on the wall sags between its pins. That's the one failure we can't fix after printing. PETG has about 20 °C of margin over that.

PETG's real downsides, said plainly:
- **Stringing.** Fine hairs between the bark grooves. Dial it out with retraction, or brush them off.
- **Detail.** The grooves come out a little less crisp than in PLA.
- **Sag.** Bridges over the 22-30 mm light gaps sag a little more. They sag towards the wall, where nobody sees them.
- **Tuning.** The tuning prints (temperature tower and flow test) set it for this spool before the pieces print. PRINT.md has the settings.

**Colour (27 Nov: settled by the white lining).** The light bounces off the white lining inside, so the outside is Peter's dark green with no effect on the glow.

## 3. Cutting the route into prints

**Bed (27 Nov).** The Bambu Lab H2S: 340 x 320 mm, used as 330 x 310 with a 50 x 50 mm corner kept clear for the prime tower. Pieces are cut at about 300 mm.

**Piece length: up to about 300 mm.** Each run gets cut into equal pieces using the smallest count that fits (make_pieces.cut()), so a run never ends in a stubby offcut: 45 pieces of 178-300 mm on 8 shell plates and 5 carrier plates (estimates from make_pieces.py). Fewer plates matters more than fewer joins, because every join is already designed to be invisible (the flush ends).

**What each piece and joint needs:**
- **Curves.** The route's tightest bend has a radius of about 25 mm (measured over 5 mm of the cut centre line, on piece 2.2.11; test_plate.py prints it each run). The stem follows the curve and the slot stays the same width. The strip bends on its flat (sideways on edge). Its minimum sideways bend radius is not known: it isn't recorded anywhere in the project (BTF's spec for the 12 mm FCOB WS2814 hasn't been checked for one), and the virtual room's 5 cm for flat strips is a rough setting, not this strip's spec. So 25 mm may be too tight. Try it with an offcut round a 25 mm radius before printing; if it kinks, open that bend up in the route.
- **Branch points (27 Nov).** Out 3 forks from Out 1 and Out 4 from Out 2. Each branch's stem starts once its whole width is clear of the parent, cut square and butted against it. LEDs per output: Out 1 637 (pixels 63 down to 0, 3.98 m), Out 2 648 (pixels 64-128, 4.05 m), Out 3 431 (129-171, 2.70 m), Out 4 405 (172-212, 2.53 m). Dark pixels (behind art): 132-138, 158-160, 164-167, 176-179, 201-204.
- **Wall mount: posts and panel pins (section 5).**
  - **Snap-off fences.** Thin print supports modelled into each piece run under both lips, 0.25 mm clear of them (PETG fuses hard to itself through a one-layer gap) and anchored on the posts. They hold the lips up while printing and snap off before mounting, leaving the 3 mm light gap open.
- **Strip entry and power.** Each run is fed once, at its fed end (every run is 4 m or less, under the 5 m a feed covers), so the 24 V strip has 4 feed points in total. With the controller under the dog bed (section 3), all four leads arrive at the Out 1/Out 2 join: Out 1 is fed at that end, Out 2, 3 and 4 at their starts. The leads ride inside the stem in a wire chase in the strip-side wall, never more than one lead in any stretch, and the piece at each fed end gets a notch where its lead turns into the chamber.
- **End caps.** Where a run stops (art gaps, corners, ceiling, run ends), the last piece gets a closed, rounded end. Its last 15 mm tapers into a bud instead of the flat joint end. Without that, the open chamber would shine a bright spot.
- **Strip and carrier: the 12 mm strip on edge (Peter's pick, 25 Nov).** The ordered strip is the BTF FCOB WS2814 RGBW 24 V, 12 mm wide, cut in 62.5 mm sections. It stands on edge from 5.5 to 17.5 mm off the wall, its tape stuck to a white carrier whose barb snaps into a groove in the stem's roof. Its top edge sits in a green pocket, 0.15 mm clear. The bottom is open between the lips, so the light reaches both 3 mm slits.
  - **Strip thickness: 2.5 mm is assumed, not confirmed** (stem.py STRIP). Measure the strip when it arrives; the pocket and carrier are re-sized to it in PR 4.
  - **White lining, 1.2 mm.** On the near (LED) side an upright wall up to 7 mm, then a straight roof to 16 mm; on the far side a curved roof. It bounces the light down to the slits.
  - **Shell.** **20.5 mm off the wall** at the core and 20 mm across at the lips, with at least 2.4 mm of green over the white everywhere.
  - **What's checked, every run.** stem.check_section(): the outlines don't cross themselves; at least 2.4 mm of green over the lining and at the lip tips; the air stays inside the lining; the strip and the carrier sit inside the air; at least 0.4 mm between each pin's bore and the lining. Then build() checks the green over the inside on every finished piece, grooves and knobs included, and prints the least it found ("least green over the inside").
- **Labels.** Every piece carries its ID (e.g. 2.2.4), cut into the near lip's green underside clear of the posts, so they go up in order.

**Stem thickness: thicker (Peter's pick, 25 Nov).** About 19.5-20 mm across the wall and 20.5 mm out from it (deepened 1.5 mm for the 12 mm strip).

**Filament and time (estimates).** make_pieces.py estimates green, white and purge separately from the real pieces as if solid, plus about 69 g of purge per shell plate: **green 2.74 kg, white 1.24 kg, purge 0.55 kg**. Walls and 15% infill bring the real use in somewhat under this. Print time (30 Nov) at about 20 cm³ an hour plus about 2.5 h of colour changes per shell plate: **about 177 h** (157 h printing + 20 h colour changes).

**Wall checks: two tape measurements, not a full survey.** The route comes from the room plan. The walls' widths and the ceiling are already Peter's tape (16 Nov); the frames were placed from photos scaled to those walls, so the frames are what needs checking. Two tape measurements per wall, plus the outlet (all taped by Peter, 25 Nov; the dining wall's check 2 re-read the same day):

| Picture | Check | Tape from | To | Room plan says | Peter's tape (25 Nov) |
|---|---|---|---|---|---|
| `photos/piece_plan_measure_dj.png` (DJ wall) | 1, done | the corner with the dining wall, level along the top edge of the big painting | the big painting frame's top-left corner | 173.0 cm (68 1/8 in) | 71 7/8 in (182.6 cm): 9.6 cm long |
| | 2, done | the corner with the TV wall, above the record cabinet, level along the top edge of the MURGE print | the MURGE frame's top-left corner (the end nearest the corner) | 69.0 cm (27 1/8 in) | 22 1/2 in (57.2 cm): 11.9 cm short |
| `photos/piece_plan_measure_dining.png` (dining wall) | 1, done | the corner with the DJ wall, level along the top edge of the forest photo | the forest photo frame's top-left corner | 124.0 cm (48 7/8 in) | 47 5/8 in (121.0 cm): 3.0 cm short |
| | 2, done | same start, same level line, carried on past the forest photo | the eye and roses print's top-right corner (the last frame, by the kitchen) | 277.0 cm (109 in) | 106 1/2 in (270.5 cm): 6.5 cm short (the 96 1/2 in was a misread) |
| (no picture) | outlet | the corner with the dining wall, along the DJ wall | the outlet behind the dog bed | about 26-31 in (0.65-0.8 m) | 18 in (45.7 cm) |

**Wall photos fitted to the tape (27 Nov; replaces the 25 Nov fits).** Each wall photo's place is now fitted to measured points: `tools/virtual_room/wall_anchors.json` lists, per photo, points picked in the photo and where they really are (Peter's tape, or an assumption, each with its source), and `tools/virtual_room/wallfit.py` fits a scale and offset per axis and refuses to run if any taped point lands more than 1.5 cm off its fit. The frames are kept as boxes in their photo, so they move with it; the 25 Nov stretch/squeeze multipliers, the forest-photo patch and "every photo's top row is the ceiling" are gone. Run `python tools/virtual_room/wallfit.py` for the residuals.

| Wall | Along the wall | Up the wall | Worst taped point |
|---|---|---|---|
| DJ | the two 25 Nov tape checks (MURGE, big painting) | the ceiling line and the big painting's top (77 in) and bottom (34 1/4 in) taped | under 1 cm |
| dining | forest left and right edges, eye and roses right edge, taped | forest top 70 in and bottom 53 1/4 in, eye and roses top 70 1/4 in and bottom 55 1/2 in, taped (27 Nov) | 0.85 cm |
| kitchen back | assumed (starts at the dining wall's end, square pixels) | worktop taped (0.959 m), the ceiling line assumed | exact |
| TV | the bookshelf moulding's two edges, the right sconce and the TV's centre taped (27 Nov) | the TV's top (70 1/4 in) and bottom (42 in) taped | 0.72 cm |

The forest frame now measures 42.5 cm tall between Peter's 27 Nov heights (53 1/4 in to 70 in), 6 mm more than the 41.9 cm taped on 26 Nov; within a tape's reading, and the fit takes the 27 Nov heights. Where frames moved (old room model -> fit): forest photo 1.210-1.737 m along (was 1.210-1.737), bottom 1.354 m (was 1.313), top 1.780 m (was 1.764); eye and roses right edge 2.706 m (was 2.705), bottom 1.409 m (was 1.366), top 1.782 m (was 1.764). The DJ wall moved by 2 cm at most. The vine's points drawn over the photos moved with them (the virtual room does this itself and records each photo's place in `vine.json` `placed`); Out 4 round the forest photo rose about 4 cm with it.

Still on assumptions: the kitchen back wall along it and its ceiling line.

**Out 4's new line round the forest photo.** Out 4 drops off Out 2 above the photo's left side, runs straight down 2.5 cm out from the frame's left edge, turns the bottom-left corner on a 40 mm radius (the same as the tightest bends elsewhere on the route, so the bend check covers it), follows 2.5 cm under the bottom edge for about 22 cm, then curves down and away into its old swoop past the pink figure and back up beside the full moon triangle. 2.53 m, 405 LEDs (27 Nov, after the anchor fit).

**Outlet behind the dog bed:** 18 in from the dining-wall corner and 14 in (35.6 cm) up to its middle (Peter's tape, 27 Nov), not the 26-31 in the room plan guessed. So it's **not under the big painting**: it's about 28 cm closer to the corner than the painting's edge, below the gold frame and the safe space sign.

**Outlet behind the futon (dining wall):** 64.5 in (1.638 m) from the DJ-wall corner, 14 in up (Peter's tape, 27 Nov). Neither outlet shows in its wall photo (the dog bed and the futon cover them), so they aren't fit points for the photos; the vine picture draws them from the tape.

How two checks correct a wall: every frame's real position is a straight line from its room plan position, real = shift + stretch x plan, fitted to that wall's two checks. Both off by about the same means a shift; off in proportion to how far they reach means a stretch; neither means I tape each frame the vine touches instead of trusting a fit.

**Print-to-fit.** Each run prints from its start. The last piece of each run, plus the pieces right next to the forest photo frame, are held back until the rest of that run is on the wall. Then one tape measurement of the gap left sizes them, and they print. Small differences between the room plan and the wall end up in those pieces instead of in the whole run. The pictures show each run's last piece hollow (white outline, black inside). The pieces hugging the forest photo are held back too; the generator marks them in step 2.

**Controller and power: one controller, under the dog bed, feeding the vine from the big painting (picked 25 Nov, replaces the two-controller pick from earlier the same day).** Peter's rule still holds: no cutting into walls, ever. The controller is ordered (QuinLED Dig-Octa); Peter is sourcing the power supply and cord himself. New facts from Peter: the gap behind the record cabinet is big, the dog bed is raised and vented so things can sit under it with air round them and out of the dog's way, and a Deco unit sits in the record cabinet's corner.

The vine has three visible joins: Out 1 flowing into Out 2 above the big painting (a continuous line, the one where a timing slip would show most), Out 3 forking off Out 1 near MURGE, and Out 4 forking off Out 2 near the forest photo. Out 3 and Out 4 never touch the runners again: Out 3 ends hidden behind the painting's top-left, Out 4 beside the full moon triangle. So every join shares a unit only if all four runs share one controller. The question is where it goes.

| | One behind the record cabinet | Two: A behind the cabinet (Out 1, 3), B under the dog bed (Out 2, 4) | Split (b): A has Out 1, 2; B has Out 3, 4 | **One under the dog bed, all four, fed at the painting (picked)** |
|---|---|---|---|---|
| Leads, estimates | 0.5, 2.2, 4.4, 6.7 m | 0.5, 2.2, 2.3, 4.5 m | 0.5, 4.4, 4.7, 4.5 m | Out 1 2.3, Out 2 2.3, Out 3 4.7, Out 4 4.5 m |
| Booster | needed (6.7 m) | no | no | **no**: longest 4.7 m, inside QuinLED's about 5 m rating (often 10 m); the bench test proves it |
| Leads in the stem, worst stretch | 3 (tight) | 1 | 2, along Out 1 | **1**: Out 3's inside Out 1's runner, Out 4's inside Out 2's |
| Cord cover showing | none | about 0.6-0.75 m + 10 cm | about 0.6-0.75 m + 10 cm | **about 0.6-0.75 m + 10 cm**, a bit wider (four leads: about 20 x 10 mm instead of about 15 x 8) |
| Worst voltage drop at full white (old 12 V strip figures) | about 0.6 V (5%) | about 0.34 V | about 0.6 V (5%), Out 2 | **about 0.41 V (3.4%)**, Out 3 |
| Joins on one unit | all | **Out 1/Out 2 seam split across Wi-Fi** | forks split | **all** |
| Cost | less expensive | more expensive | more expensive | **less expensive**: one controller, one brick, one cord, plus the cord cover |

**Pick: one controller under the dog bed.** It's the only layout that has every join on one unit and still needs no booster with at most one lead in any stretch of stem. The two-controller split put the most visible seam across two boxes, one on Wi-Fi: a built-in weak spot. Here any network hiccup can only delay the whole vine by a frame, all of it together, which reads as a tiny stutter, never a break in the line (and it's on Ethernet, below). Its real downsides: the cord cover is a bit wider than before (four leads); everything lives under the dog bed, so it has to be fixed down out of the dog's way (the enclosure is Peter's call); Out 3's lead is the longest at 4.7 m (bench-tested); and Out 1 is fed at its far end, so its strip goes in pointing back towards the cabinet (the desk's zone setting handles the direction).

**Ethernet: on.** A 7.5 m Cat6 cable runs from the Deco to the controller under the dog bed; Peter gets the cable.

- **Where it goes:** under the dog bed, on the wall about 10 cm up, plugged into the outlet 18 in from the dining-wall corner. The enclosure for the supply and controller is Peter's call; mains cord and leads tucked behind, nothing loose to chew. Getting at it: lift the bed.
- **Leads:** all four leave the controller together, go left behind the bed to the big painting's right edge (about 7.24 m along the route, not a wall distance), up a slim paintable cord cover to the painting's bottom edge, up behind the painting, and out its top through 10 cm of cover to the Out 1/Out 2 join (s 7.05). There they split: Out 1's lead feeds Out 1's end piece and Out 3's carries on inside Out 1's runner to where Out 3 branches off near MURGE; Out 2's lead feeds Out 2's first piece and Out 4's carries on inside Out 2's runner to where Out 4 branches off. Each lead is three wires: 24 V and ground in 18 AWG silicone, plus a thin data wire kept right beside its ground. No plug anywhere on the power path: at the strip end all three wires are soldered straight to the strip's pads and covered in heat-shrink (the strip's factory plug is cut off); at the controller end they go into the Dig-Octa's screw terminals, which are the place to disconnect. Each output is one unbroken strip piece, so there are no power joins inside the stem.
- **Power:** every run is 4 m or less, so each is fed once: 4 feed points, no extra injection. Out 1 is fed at the join end and runs backwards towards the cabinet; Out 2, 3 and 4 are fed at their starts. The climber carries no lead at all, and Out 1's first piece behind the cabinet gets a plain end cap.
- **Brick:** **Mean Well GST360A24-C6P** (24 V) with a C13 mains cord; Peter is sourcing both himself. The full-white load gets worked out from the new strip's spec (the old 125 W figure was for the earlier 12 V strip).
- **Fuses:** check the Dig-Octa (Brainboard 32-8L V4 + Power-7) fusing when it arrives. Which screw terminals each output uses comes from the board's own labels.
- **The desk:** one WLED unit with a fixed address in the Deco app, on Ethernet. The counts below are from the earlier 160/m strip and get redone for the new strip (62.5 mm sections, RGBW): about 2,021 LEDs, sent every frame by DDP at about 40 a second (about 6 kB a frame, about 2 Mbit/s, estimate). In lights.json it's one light with four zones: Out 1 0-631 (reversed, so it still flows from the cabinet), Out 2 632-1258, Out 3 1259-1669, Out 4 1670-2020 (estimates; exact counts come from the generator). Pixels kept dark where the vine passes behind a frame, estimate: 1292-1351, 1538-1566, 1595-1635, 1666-1669, 1907-1952.
- **Print-to-fit:** Out 1 goes up from the join towards the cabinet, so its held-back piece is the one behind the cabinet. None of the held-back pieces needs a wire notch.

Still needed from Peter: nothing.

**How each run ends: settled from the room plan and the wall photos, no new photos needed.** Out 1 runs straight into Out 2 above the big painting (a flush join, no end; both join pieces take a lead). Out 1's other end, behind the record cabinet, gets a plain end cap. Out 3 ends behind the big painting's top-left corner and Out 4 ends tucked beside the full moon triangle, so both get a plain end cap. Out 2 stops about 15 cm short of the kitchen end, curled down past the eye and roses print, with a rounded bud end cap.

## 4. Next steps, with honest estimates

| Step | Work | Printer time | Note |
|---|---|---|---|
| 1. Tuning prints, then the test plate | The tuning prints first (temperature tower and flow, bark colour/finish tiles, light-tightness coupons, the mounting test). Then the test plate (`make_pieces.py --test`, PRINT.md) | not estimated yet | Check by eye: flush join, glow colour, sag, stringing, how warm it gets after an hour at full white. Do the fences snap off cleanly and does the scar show |
| 2. Generator | Done: make_pieces.py builds every piece and plate from the route | none | Re-run after any route change |
| 3. Print run | 8 shell plates and 5 carrier plates. Each run's last piece and the pieces next to the forest photo are held back (print-to-fit, section 3) | about 177 h, about a week back to back (estimate) | If a plate fails late, every piece on it is lost. If that keeps happening, put fewer pieces on a plate |
| 4. Fit | Pin pieces up run by run. Tape each run's leftover gap, print its held-back pieces to fit, pin them up. Strip in, test each output | | |

The test plate's test pair also proves the wire chase with one lead in it. Once parts arrive, a bench test runs alongside the print run: the controller on its real-length leads (Out 3's 4.7 m and Out 4's 4.5 m) into strip offcuts, driven by the desk.

## 5. Wall mount: posts and panel pins (27 Nov)

Slim 3 mm green posts under the lips, alternating sides about every 125-150 mm, one near each end (stem.post_plan()). A panel pin (about 1.25 x 40 mm) goes through the lip and post into the wall; its head sits in a bark knot under a small green plug, so nothing sticks out.

Considered and not chosen (25 Nov): nail tabs beside the stem, and a plain stem in square wall clips, which looked too inorganic.

## 5b. Options to try on the test plate (1 Dec)

One switch in stem.py, `OPTION = {'liner': ..., 'mount': ...}`, decides what every piece is made as; make_pieces.py reads it once and hands it to every piece. The test plate ignores it and shows both of each.

- **Liner A, `'lining'` (default):** the green shell with the white lining fused in, as above (two colours: purge and colour swaps).
- **Liner B, `'carrier'`:** a one-colour green shell (no purge, no swaps) with the lining's room left open, and two loose white wings, near and far, 0.15 mm clear of the green. Where A has its white lip under each lip, B's green fills the room's bottom up to the lip's top, so each wing stands on a green ledge (0.15 mm above it) and prints flat on its foot with no supports. The wings can't grow from the carrier instead: the carrier is on the tape side and the near wing on the LED side, and the only way across is the near chamber's light path. They print with the carriers on the white plates. The far wing stops where its roof leans past 45°, so it needs no supports, and the green above that is bare.
- **Mount pins, `'pins'` (default):** the posts, panel pins and plugs in section 5.
- **Mount clips, `'clips'`:** no posts or pins. At each post station there's a 6 mm green clip, built round that piece's real outside (bends and knobs included), 0.1 mm clear of it. Its arms hook over the stem's widest point, and one nail goes through its base under the stem. The clips print on their own green plates, one piece's clips side by side, so they go up in order.

With B and clips, `make_pieces.py --check` counts 7 shell, 10 carrier and 2 clip plates for the 45 pieces (135 clips); with A and pins it's 8 shell and 5 carrier plates.

Still open, for the test print to settle: whether the wings slide in lengthwise over the ledges and stay put, round the test pair's 40 mm radius bend (C1 and C2, about 92 mm each) and all the way along the bendiest real piece (C3 on the test plate, chosen by test_plate.py from vine.json as the piece that turns furthest, currently piece 2.2.11: the run prints which, its length and turning, and the tightest real bend, which is tighter than the pair's 40 mm and must sit on C3); whether the clips snap on firmly (arm and hook sizes); whether one nail per clip is enough; how much a 6 mm clip shades the slits. All the wing and clip sizes are estimates.

## 6. Frame check and parts list (25 Nov)

**Frame check.** Every run was checked against every frame on both walls, using both walls' corrections (the DJ wall's 1.3% stretch and the dining wall's 2.3% squeeze, section 3). Peter's rule: no LEDs over photos, only behind. One problem turned up and is fixed: Out 3's end sat just past the big painting's left edge, so its last few LEDs would have shown on the wall beside the painting. Its end now moves to (6.195, 1.70), tucked behind the painting. Out 3 becomes 2.57 m and about 411 LEDs (was 2.52 m and 403), and the vine about 12.63 m and 2,021 LEDs (was 12.58 m and 2,013). Every other run stays clear of every frame or passes behind it.

The lengths, LED counts, zones and the diagram in this plan and in PROJECT_PLAN.html now use the corrected positions. The data files have them too (put in once on 25-26 Nov by two one-off scripts, since retired; git history keeps them):

- `room_model.json`: the frames (the master for where the art is).
- `vine.json` in the virtual room's design folder (`design_root()` in `tools/virtual_room/design.py`: `LIGHTDESK_DESIGN` if set, else `Documents\LightDesk\virtual-room\design`): the path points (the master for where the vine goes), with Out 4 now hugging the forest photo instead of crossing it.
- `tools/virtual_room/plans/vine-redesign/route.json`: a derived copy (art boxes and strands) for the housing tools and the old mock-up. `route_data.py` rewrites it from the two masters every time `make_pieces.py` runs; never edit it by hand.
- The Pi's `room.json` has no frames, so it needs nothing.

**Parts list.** Ordered: the strip (BTF FCOB WS2814 RGBW 24 V, 12 mm, 3 x 5 m) and the controller (QuinLED Dig-Octa: Brainboard 32-8L V4 + Power-7, from Jerem's). Peter is sourcing the power supply (Mean Well GST360A24-C6P), the C13 mains cord and the 7.5 m Cat6 cable. Still to buy, one pick per item, prices and stock checked on the shop pages 25 Nov:

| Item | Options to select | Qty | Price | Link |
|---|---|---|---|---|
| 18 AWG silicone wire, red and black (BNTECHGO) | Size: **silicone wire 100ft red and 100ft black** | 1 | CA$49.59 | https://www.amazon.ca/dp/B091GHDSH8 |
| 22 AWG silicone wire, data (BNTECHGO) | Size: **silicone wire 100ft**; Colour: **22 Gauge Silicone Wire White** | 1 | CA$19.11 | https://www.amazon.ca/dp/B01K4RPAZ8 |
| Heat-shrink kit, 2:1, 580 pieces (Ginsco) | none | 1 | CA$10.99 | https://www.amazon.ca/dp/B01MFA3OFA |
| Solder, no-clean 63/37, 0.032 in, pocket pack (MG Chemicals 4860-18G) | none | 1 | CA$6.48 | https://www.amazon.ca/dp/B004258YDE |
| Cord cover, Legrand Wiremold CordMate II C50, paintable (Home Depot) | none | 1 | CA$21.94 | https://www.homedepot.ca/product/legrand-wiremold-plastic-cordmate-ii-cord-channel-white/1000435525 |
| **Total still to buy** | | | **CA$108.11** before tax and shipping | |
| Soldering station, Hakko FX-888DX, **if you don't have one** (not in the total) | FX888DX-010BY | 1 | CA$184.92 | https://www.amazon.ca/dp/B0D4DJW54S |

Notes, where they matter:

- **Fuses:** check the Dig-Octa's fusing when it arrives.
- **No plugs on power (changed 25 Nov):** Out 1 and Out 2 draw about 3.3 A at full white and small 3-pin plugs are rated 3 A, so the plugs are gone. Leads are soldered to the strip pads and go into the controller's screw terminals. The real downside: swapping a strip piece means unsoldering at its fed end.
- **18 AWG wire:** the 100 ft pack gives 30 m of each colour. The 50 ft pack (15.2 m) is under the about 16 m needed, and running short mid-job means a redo. Only 3 left in stock.
- **PETG:** Peter's Bambu dark green plus white, about 2.74 kg green, 1.24 kg white and 0.55 kg purge at most (estimates, section 3). The exact green gets confirmed from the spool's label. Buy each colour together so the shade matches.
- **Cord cover:** about 25 x 13 mm outside, fits the about 20 x 10 mm the four leads need, 1.52 m long (about 1 m needed), paintable.
- **Panel pins (27 Nov):** about 1.25 x 40 mm, one per post, heads hidden under green plugs. No screws or anchors.
