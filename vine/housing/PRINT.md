# Vine stem: printing and fitting

The stem is a dark green half-round bark, about 20 mm across, that follows the vine's route along the wall. Inside it
is fused to a 1.2 mm white PETG lining, printed in the same job on the H2S's AMS. The 12 mm COB strip hangs on edge
on a separate white carrier that snaps into a groove in the stem's roof, so the light bounces off the white and out
under both flat green lips, 3 mm off the wall, and the wall glows on both sides of the stem. You never see the strip
or the white: every line of sight into the slit ends on the wall.

Each piece touches the wall only on its slim 3 mm green posts, alternating under the two lips. A panel pin goes
through the lip and post into the wall; its head sits in a bark knot under a small green plug.

**Supports:** the pieces do have supports, but they're modelled into the part, not made by the slicer. Thin
snap-off fences run under both lips (0.25 mm clear of them), anchored on the posts. Leave **Enable support** off in
Bambu Studio and snap the fences off after printing.

| File | What it is |
|---|---|
| `stl/trip1_*.3mf` | Trip 1's six small plates, one filament each, printed before Print 1: things to test before the strip arrives (see **Trip 1**). |
| `stl/test_plate.3mf` | The test plate: the test coupon, test pair T (liner A, pins), test pair C (liner B, clips), both round a 40 mm radius bend, and C3: the bendiest real piece full length (shell and wings only). Print this first. If it needs more than one plate it's `test_plate_1.3mf`, `_2` and so on. |
| `stl/plates/shell_NN.3mf` | Shell plates: the green stems (with their white linings in liner A), plus one green plug per post. |
| `stl/plates/carrier_NN.3mf` | Carrier plates: the white strip carriers (and liner B's white wings), all white. |
| `stl/plates/clips_NN.3mf` | Clip plates (mount clips only): the green wall clips. |
| `stl/plates/*_held.3mf` | The held-back pieces (see below), numbered last. Print these last. |

Piece IDs are output.run.piece, so 2.2.4 is output 2, run 2, piece 4. The `stl` folder isn't kept in git: it's made
from source (see **Remaking the pieces**). Each run's last piece and the pieces next to the forest photo are held back
and printed last, once the wall shows their real size (print-to-fit, PIECE_PLAN.md section 3).

The pieces end at every wall corner. Where the route goes behind a picture there's no stem: the strip runs bare
behind the frame, and those LEDs stay off. Out 3 and Out 4 fork from Out 1 and Out 2: the branch's stem starts once
it's fully clear of the parent and butts against it (cut and butt).

## Settings

Printer: Bambu Lab H2S with the AMS, at the friend's. Bambu Studio opens the plate files ready to slice: each part is
already on its filament.

| Setting | Value |
|---|---|
| Printer | **Bambu Lab H2S**, 0.4 nozzle |
| Process | **0.20mm Standard** |
| Plate | **Textured PEI Plate** |
| Filament 1 | dark green PETG, the spool's own Bambu profile (the AMS reads it from the spool's tag) |
| Filament 2 | white PETG, the spool's own Bambu profile |
| Wall loops | 6 (about 2.4 mm of green) |
| Infill | 15% gyroid |
| Flushing | **Flush into objects' infill** on |
| Support | off (the fences are part of the model) |
| Chamber heater | off |

The prime tower sits in the back-right corner: the packer keeps a 50 x 50 mm corner clear for it.

## Trip 1: before the strip arrives

Six small plates, one filament each, made by `python trip1.py`. None of them holds the strip. Trip 1 comes before
Print 1 (the test plate below): it picks the temperature, finish, flow and mounting that Print 1 then uses.

Use the settings above, except:

- Bambu Studio 2.9.2 or later (the plates are saved for that version).
- One filament at a time, in AMS slot 1.
- Bed 65-75 °C, with a thin coat of glue stick on the plate.
- Keep the **0.20mm Standard** process: the towers' temperature changes are worked out from its layer heights.

The greens: Forest Green is **Bambu PETG HF Forest Green**. The other is the matte green PETG you have (exact
product not yet known). Open question: which product is the matte green? Its name decides which filament profile to
pick for it.

Every plate opens with the **Bambu PETG HF @BBL H2S** filament profile: right for Forest Green, a stand-in for the
matte green until we know its product. The matte green's steps below include picking its own profile once it's known.
The colour the slicer draws the plates in is only a display colour, not either green.

Not yet seen in Bambu Studio: whether it asks about the file's project settings when you open a plate, and what the
box says. Its exact words aren't known, so the steps below don't quote them: write them down if it shows.

Each green gets its own tower, because a different PETG can have a different best temperature.

Not yet seen either: the wording in Bambu Studio's own **Calibration** windows (the fallbacks below). Where a step
names a box or button by what it does rather than in bold, its exact words aren't known: pick the closest match and
write its words down.

Not yet confirmed in Bambu Studio: the towers' temperature changes and the flow blocks' flow ratios were checked
against Bambu Studio's source only. The check steps below confirm them on screen, and say what to do if they're
missing.

### Plate 1: temperature tower, Forest Green

1. Load the **Bambu PETG HF Forest Green** into AMS slot 1.
2. Open **trip1_1_tower_forest_green.3mf** in Bambu Studio.
3. If a box about the file's project settings shows, write down its exact words.
4. If that box showed, click the button that keeps the file's settings.
5. Click **Slice plate**.
6. Look at the layer slider on the right of the preview: there should be a marker at each block's first layer, seven in all.
7. Hover over a marker: it should show **M109** and that block's temperature.
8. Click **Print plate**.

If the markers are missing, don't print this plate. Print Bambu Studio's own tower instead:

1. Click **Calibration** at the top of the window.
2. Click **Temperature**.
3. Pick **PETG** as the filament type.
4. Set the start temperature to **260**.
5. Set the end temperature to **230**.
6. Click the button that makes the tower.
7. If it asks whether to save the current project, choose not to save it.
8. Click **Slice plate**.
9. Click **Print plate**.
10. Tell us the markers were missing.

What to look at: each block has its temperature cut into the front, 260 at the bottom down to 230 at the top. Pick
the coolest block with a flat bridge underneath, a clean 45-degree overhang, no strings between the pillars, and
layers that don't split when you try to snap that block off. Note the number. A block may start with a small blob
where the printer paused to change temperature: ignore it when judging strings.

Not yet confirmed: the temperature goes down block by block, and the printer may not wait for the nozzle to cool
before carrying on. If it doesn't, each block's first few layers print hotter than its number, so judge each block
from its middle up.

### Plate 2: temperature tower, matte green

1. Load the matte green PETG into AMS slot 1.
2. Open **trip1_2_tower_matte_green.3mf**.
3. If a box about the file's project settings shows, write down its exact words.
4. If that box showed, click the button that keeps the file's settings.
5. If we know the matte green's product by now: in the left panel, click filament 1's profile dropdown and pick that product's profile.
6. Click **Slice plate**.
7. Look at the layer slider on the right of the preview: there should be a marker at each block's first layer, seven in all.
8. Hover over a marker: it should show **M109** and that block's temperature.
9. Click **Print plate**.

If the markers are missing, don't print this plate. Print Bambu Studio's own tower instead:

1. Click **Calibration** at the top of the window.
2. Click **Temperature**.
3. Pick **PETG** as the filament type.
4. Set the start temperature to **260**.
5. Set the end temperature to **230**.
6. Click the button that makes the tower.
7. If it asks whether to save the current project, choose not to save it.
8. Click **Slice plate**.
9. Click **Print plate**.
10. Tell us the markers were missing.

What to look at: the same as plate 1, blobs included. Note this green's own best number.

### Plate 3: Forest Green bark tile and light coupon

1. Load the **Bambu PETG HF Forest Green** into AMS slot 1.
2. Open **trip1_3_forest_green.3mf**.
3. If a box about the file's project settings shows, write down its exact words.
4. If that box showed, click the button that keeps the file's settings.
5. Click the edit (pencil) icon beside filament 1 in the left panel.
6. Open the **Filament** tab.
7. Under **Print temperature**, set **Nozzle** **Initial layer** to Forest Green's tower number.
8. Set **Nozzle** **Other layers** to Forest Green's tower number.
9. Close the window.
10. Click **Slice plate**.
11. Click **Print plate**.

### Plate 4: matte green bark tile and light coupon

1. Load the matte green PETG into AMS slot 1.
2. Open **trip1_4_matte_green.3mf**.
3. If a box about the file's project settings shows, write down its exact words.
4. If that box showed, click the button that keeps the file's settings.
5. If we know the matte green's product by now: in the left panel, click filament 1's profile dropdown and pick that product's profile.
6. Click the edit (pencil) icon beside filament 1 in the left panel.
7. Open the **Filament** tab.
8. Under **Print temperature**, set **Nozzle** **Initial layer** to the matte green's tower number.
9. Set **Nozzle** **Other layers** to the matte green's tower number.
10. Close the window.
11. Click **Slice plate**.
12. Click **Print plate**.

What to look at on plates 3 and 4: each has a short bark tile, its tab reading FOREST GREEN or MATTE GREEN, and a
light coupon with three squares marked 2.0, 2.4 and 3.0 (mm thick). Hold the tiles against the wall in daylight and
lamplight and pick a finish. In a dark room, hold each coupon over a phone torch: the thinnest square that lets no
light through is enough (the stem uses 2.4).

### Plate 5: flow

1. Load the chosen green into AMS slot 1.
2. Open **trip1_5_flow.3mf**.
3. If a box about the file's project settings shows, write down its exact words.
4. If that box showed, click the button that keeps the file's settings.
5. If the chosen green is the matte one and we know its product: in the left panel, click filament 1's profile dropdown and pick that product's profile.
6. Click the edit (pencil) icon beside filament 1 in the left panel.
7. Open the **Filament** tab.
8. Under **Print temperature**, set **Nozzle** **Initial layer** to the chosen green's tower number.
9. Set **Nozzle** **Other layers** to the chosen green's tower number.
10. Close the window.
11. In the object list on the left, click the small arrow beside **flow -10%**.
12. Check a settings line shows under it with **Object flow ratio** at **0.9**.
13. Click **Slice plate**.
14. Click **Print plate**.

If no flow ratio shows under the blocks, don't print this plate. Print Bambu Studio's own flow test instead:

1. Click **Calibration** at the top of the window.
2. Click **Flow rate**.
3. If it offers more than one pass, pick the first.
4. Click the button that makes the test.
5. If it asks whether to save the current project, choose not to save it.
6. Click **Slice plate**.
7. Click **Print plate**.
8. Tell us the flow ratio was missing.

What to look at: the tops of the five blocks, labelled -10%, -5%, 0%, +5% and +10%. Gaps between the top lines mean
too little; ridges and rough edges mean too much. Note the smoothest one's label and pass it back.

### Plate 6: mounting

1. Load the chosen green into AMS slot 1.
2. Open **trip1_6_mounting.3mf**.
3. If a box about the file's project settings shows, write down its exact words.
4. If that box showed, click the button that keeps the file's settings.
5. If the chosen green is the matte one and we know its product: in the left panel, click filament 1's profile dropdown and pick that product's profile.
6. Click the edit (pencil) icon beside filament 1 in the left panel.
7. Open the **Filament** tab.
8. Under **Print temperature**, set **Nozzle** **Initial layer** to the chosen green's tower number.
9. Set **Nozzle** **Other layers** to the chosen green's tower number.
10. Close the window.
11. Click **Slice plate**.
12. Click **Print plate**.
13. Snap the fences off the pins stub.

What to look at: on a scrap of wood or plasterboard, pin the pins stub through its two posts and press a plug over
each head; nail a clip down and snap the clips stub in and out. Say which holds better and which is easier. Both
stubs are one-colour green, so they're a little less stiff than the white-lined stems will be.

## Print 1: the test plate

1. Load the dark green PETG into AMS slot 1.
2. Load the white PETG into AMS slot 2.
3. Open **test_plate.3mf** in Bambu Studio.
4. Check filament 1 shows green and filament 2 shows white.
5. Click **Slice plate**.
6. Click **Print plate**.
7. Snap the fences off.

## Test it (once the strip arrives)

1. Stick a strip offcut onto a carrier.
2. Snap the carrier into the roof groove.
3. Hold the piece against the wall in a dark room, lips to the wall.
4. Light it.

What to look at:
- How far the glow spreads up and down the wall, on both sides.
- Whether the LED dots show as spots, or blend into one soft line.
- Whether you can see the strip, the white or any LED light from where you'd normally stand or sit.
- Whether the green blocks the light (cut the coupon open: no glow through the bark).
- How big a shadow each post casts.
- Pair C against pair T: whether the wings slide in lengthwise on their green ledges (under the lips) and stay put, and whether they glow as well as the fused lining.
- C3 (the bendiest real piece, full length; test_plate.py prints which piece and how long): whether both wings slide in from one end all the way along, round every bend, without jamming or popping out.
- Pair C's clips: whether the stem snaps in firmly and comes out again, and how big a shadow each clip casts next to a post.

## Print 2 onwards: the plates

Print the shell and carrier plates in number order, then the held plates last.

1. Open the next plate file in Bambu Studio.
2. Check filament 1 shows green and filament 2 shows white.
3. Click **Slice plate**.
4. Click **Print plate**.
5. Snap the fences off.

## Fitting

1. Start at the first piece of a run (**1.1.1**, **2.1.1** …) and go in number order.
2. Stick the strip onto each piece's carrier, flat, on the bench.
3. Snap the carrier into the stem's roof groove.
4. Hold the piece on its line on the wall.
5. Tap a panel pin through each knot's hole, through the post, into the wall.
6. Press a green plug into the knot over the pin's head.

Pins: panel pins about 1.25 x 40 mm, one per post. Only the test pieces T1 and G1 have the carrier's wire tube so far.
make_pieces.py has no lead data yet, so no vine piece gets one (`make()` in make_pieces.py); that
needs sorting before the plates where a lead runs get printed.

## Known compromises

- **Next to the forest photo:** the stem hugs the frame and never goes over it. The pieces there are held back and
  sized on the wall.
- **Glow:** how wide and bright the wall glow is hasn't been tried yet. The test plate settles it.
- **Heat:** the strip in a closed PETG stem needs checking on the test pair.
- **Tight curves:** the strip is bent sideways round the route's curves, the tightest a 25 mm radius (5 cm across, on
  piece 2.2.11). The strip's minimum sideways bend isn't known (BTF's spec hasn't been checked for one), so this may be
  too tight. Bend an offcut round a 25 mm radius to check it doesn't kink.
- **Filament:** about 2.74 kg dark green, 1.24 kg white and 0.55 kg purge (4.5 kg in all). About 177 h on the H2S: about 157 h of printing (PETG at about 20 cm³ an hour) plus about 20 h of colour changes (about 2.5 h a shell plate). Estimates, from the final pieces as if solid, so real use comes in under this.

## Options

`OPTION` near the top of `stem.py` picks the liner (`'lining'` A or `'carrier'` B) and the mount (`'pins'` or
`'clips'`) for every piece; PIECE_PLAN.md section 5b describes them. It's set to A with pins. Change it there, then
remake the pieces. Nothing else needs changing.

## Remaking the pieces

Trip 1's plates: `python trip1.py` (a minute or two) remakes `stl/trip1_*.3mf`.

If the route changes in the virtual room, run this one command from the repo root. It recuts every piece, exports
them, packs and writes every plate file into `stl/plates` and checks each one, then prints the filament estimate.
It takes about 5 hours (OpenSCAD renders 135 parts).

```
python vine/housing/make_pieces.py
```

`--changed` does the same but only re-renders the parts whose data changed since their STLs were made (a small tweak
takes minutes, not hours). `--check` cuts and checks every piece and counts plates without exporting anything
(under 2 minutes).
