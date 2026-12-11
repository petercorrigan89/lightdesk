// Vine stem: one printed piece, as separate parts for a two-material print. Do not run this file on its own:
// make_pieces.py / test_plate.py write one data file per piece (build/<ID>.scad) that sets the piece's data and
// includes this file. All sizes come from stem.py. Pick the part with -D 'part="green"' (or white, carrier, wing,
// clips, plug). Which parts a piece has depends on stem.OPTION (stem.parts()).
//
//   green    the shell: skin, posts and knots, minus the lining and air; the pin holes, head recesses, cap slots and
//            the ID; plus the snap-off fences under both lips (extruder 1)
//   white    liner A: the lining fused inside the green; it stops at the lips' green tips, so the pins pass through
//            green only (extruder 2)
//   wing     liner B: the two loose white reflector wings, near and far, inside the one-colour green shell, each
//            standing on a green ledge under its lip (printed on their own, white)
//   carrier  the white strip carrier that snaps into the roof groove (printed on its own, white)
//   clips    mount 'clips': the piece's clips side by side, each standing on its end, with its nail hole through the
//            base (printed on their own, green)
//   plug     one green plug for a pin head's recess (mount 'pins')
//
// The data file sets:
//   ID, part, wall_gap, label = [x, y, turn], label_size, label_depth
//   pins = [[x, y], ...]   each pin's axis; boss_r, boss_top, bore, recess, recess_z, plug = [diameter, height]
//   nails = [x, ...], clip_len, clip_base   each clip's nail x on the clips part, the clips' length and base height
//   skin(), aout(), white_body(), air(), posts(), fences(), slots(), carrier_body(), tube_hole(), wing_body(),
//   clips_body()
//                          the swept polyhedra stem.py builds (some may be empty)
//
// Print wall side down (Z = 0 on the bed). The fences are thin walls 0.25 mm under the lips that snap off.
$fn = 40;

module label()      // the ID in the near lip's green underside, reads right from behind
    translate([label[0], label[1], wall_gap - 0.01]) rotate(label[2]) linear_extrude(label_depth + 0.01)
        mirror([1, 0, 0]) text(ID, size = label_size, halign = "center", valign = "center",
                               font = "Liberation Sans:style=Bold");

module knots() for (p = pins) translate([p[0], p[1], wall_gap]) cylinder(r = boss_r, h = boss_top - wall_gap);

module pin_holes() for (p = pins) translate([p[0], p[1], 0]) {
    translate([0, 0, -1]) cylinder(d = bore, h = recess_z + 2);
    translate([0, 0, recess_z]) cylinder(d = recess, h = boss_top - recess_z + 1);
}

if (part == "green") {
    difference() {
        union() { skin(); posts(); knots(); }
        aout();
        pin_holes();
        slots();
        label();
    }
    fences();
}
if (part == "white")
    difference() { white_body(); air(); slots(); }
if (part == "carrier")
    difference() { carrier_body(); tube_hole(); }
if (part == "wing")
    wing_body();
if (part == "clips")
    difference() {
        clips_body();
        for (x = nails) translate([x, -1, clip_len / 2]) rotate([-90, 0, 0]) cylinder(d = bore, h = clip_base + 2);
    }
if (part == "plug")
    cylinder(d = plug[0], h = plug[1]);
