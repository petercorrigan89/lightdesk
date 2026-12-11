"""Trip 1's test plates for the H2S: what can be printed and judged before the LED strip arrives. Nothing here holds
the strip (no carrier, no pocket fits): those wait for the strip. Each plate is one filament on extruder 1, one 3MF
each, beside stl/test_plate.3mf, in the order they are printed:

  trip1_1_tower_forest_green.3mf  PETG temperature tower in Forest Green: seven 10 mm blocks, 260 C at the bottom down
                                  to 230 C at the top in 5 C steps, each with its temperature cut into the front, a
                                  bridge and a 45-degree overhang, on a tab reading FOREST GREEN. The temperature
                                  changes are custom G-code (M109 S: set the temperature and wait) at each block's
                                  first layer, the heights worked out from the process's layer heights
                                  (bambu_project.layers). NOT YET CONFIRMED: the temperatures step down, and in
                                  Marlin M109 S only waits when heating; if the H2S does the same, a block's first
                                  layers print hotter than its number (PRINT.md says to judge each block higher up)
  trip1_2_tower_matte_green.3mf   the same tower in the matte green, the tab reading MATTE GREEN. Its own tower, not
                                  Forest Green's result: a different PETG can have a different best temperature, and
                                  its tile and coupon must be printed at its own
  trip1_3_forest_green.3mf        bark tile and light coupon in Forest Green, at the temperature its tower picked: a
                                  70 mm straight stem stub with shut ends and a tab reading FOREST GREEN, and green
                                  2.0, 2.4 and 3.0 mm squares, labelled
  trip1_4_matte_green.3mf         the same in the matte green, the tab reading MATTE GREEN
  trip1_5_flow.3mf                flow test in the green chosen from plates 3 and 4: five 24 x 24 x 3 mm blocks at -10,
                                  -5, 0, +5 and +10 % flow, each its own object with its own flow ratio (as Bambu
                                  Studio's own flow calibration sets it), each labelled
  trip1_6_mounting.3mf            in the chosen green: a 60 mm stub with mount pins (two posts, panel pin holes) and a
                                  plug per post, and a 60 mm stub with mount clips and its clips: to try both ways of
                                  fixing to the wall. One-colour shells (liner B), so one filament does the plate

The towers' G-code and the flow blocks' flow ratios only survive the load because those plates carry project settings
(threemf / bambu_project). NOT YET CONFIRMED IN BAMBU STUDIO: checked against its source only. PRINT.md's Trip 1 has
the steps that confirm both, and the fallback if they don't show. Every plate carries the Bambu PETG HF profile
(bambu_project.FILAMENT) and only a display colour (threemf.SHOWN_GREEN), naming neither green: the matte green's own
profile is picked in Bambu Studio once its product is known (PRINT.md). Every plate carries the project settings
(threemf project=True), with or without a tower or flow ratios, so all six open with the same printer, process and
filament.

    python trip1.py         build, render (one OpenSCAD per core, a minute or two), write, check
"""
import math
import os
import sys

import bambu_project
import plates
import stem
import threemf
from make_pieces import write_piece
from plates import BED, GREEN, KEEP_OUT
from test_plate import render

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'build', 'trip1')
STLS = os.path.join(HERE, 'stl', 'trip1')
OUT = os.path.join(HERE, 'stl')
TEMPS = tuple(range(260, 229, -5))         # bottom block first
BASE, BLOCK = 1.0, 10.0                    # the tower's base and each block's height, mm
FLOWS = (-10, -5, 0, 5, 10)                # % on the flow test blocks
COLOURS = (('forest', 'FOREST GREEN'), ('matte', 'MATTE GREEN'))
TAB = (56.0, 10.0, 1.2)                    # the bark tile's name tab: length, width, thickness
TAB_IN = 1.5                               # how far the tab reaches in under the far lip (fuses to it)
BARK_L, MOUNT_L = 70.0, 60.0               # stub lengths, mm (knobs need 58 or more)

SCAD = """// trip 1's test shapes: made by trip1.py. Do not edit by hand.
part = "tower_forest";
FONT = "Liberation Sans:style=Bold";
TEMPS = [%(temps)s]; BASE = %(base)g; BLOCK = %(block)g;
FLOWS = [%(flows)s];
TAB = [%(tab)s];

module raised(s, size) linear_extrude(0.6) text(s, size = size, halign = "center", valign = "center", font = FONT);

// the tower: per block a 14 mm pillar with the temperature cut into its front (y = 0), a 10 mm bridge 2 mm thick to
// a 6 mm pillar, and a 45-degree overhang off that pillar's right side; 10 mm deep, on a 1 mm base, with a tab in
// front naming the filament
module tower(name) {
    translate([-2, -2, 0]) cube([43, 14, BASE]);
    translate([-2, -10, 0]) cube([43, 8.5, 1.2]);
    translate([19.5, -6, 1.2]) raised(name, 4);
    for (k = [0:len(TEMPS) - 1]) translate([0, 0, BASE + k * BLOCK]) {
        difference() {
            cube([14, 10, BLOCK]);
            translate([7, 0.6, BLOCK / 2]) rotate([90, 0, 0]) linear_extrude(1)
                text(str(TEMPS[k]), size = 4.5, halign = "center", valign = "center", font = FONT);
        }
        translate([14, 0, BLOCK - 2]) cube([10, 10, 2]);
        translate([24, 0, 0]) cube([6, 10, BLOCK]);
        translate([30, 10, 0]) rotate([90, 0, 0]) linear_extrude(10) polygon([[0, 1], [9, BLOCK], [0, BLOCK]]);
    }
}

// a flow block: 24 x 24 x 3 (the top is what's judged), its percentage raised on a tab in front
module flow(pct) {
    translate([0, 10, 0]) cube([24, 24, 3]);
    cube([24, 10.5, 1.2]);
    translate([12, 5, 1.2]) raised(str(pct > 0 ? "+" : "", pct, "%%"), 5);
}

// the bark tile's tab, the colour named on it
module tab(name) {
    cube(TAB);
    translate([TAB[0] / 2, TAB[1] / 2, TAB[2]]) raised(name, 5);
}

// the light coupon: green 2.0, 2.4 and 3.0 mm squares behind a 2 mm strip naming each and the colour
module coupon(name) {
    T = [2.0, 2.4, 3.0]; N = ["2.0", "2.4", "3.0"];
    cube([72, 14, 2]);
    for (i = [0:2]) {
        translate([i * 24, 14, 0]) cube([24, 24, T[i]]);
        translate([i * 24 + 12, 10, 2]) raised(N[i], 4);
    }
    translate([36, 4, 2]) raised(name, 4);
}

%(parts)s
"""


def shapes():
    """trip1.scad's parts, each with the OpenSCAD call that makes it."""
    out = {f'flow{p}': f'flow({p})' for p in FLOWS}
    for c, n in COLOURS:
        out |= {f'tower_{c}': f'tower("{n}")', f'tab_{c}': f'tab("{n}")', f'coupon_{c}': f'coupon("{n}")'}
    return out


def scad_text():
    return SCAD % {'temps': ', '.join(map(str, TEMPS)), 'base': BASE, 'block': BLOCK,
                   'flows': ', '.join(map(str, FLOWS)), 'tab': ', '.join(f'{v:g}' for v in TAB),
                   'parts': '\n'.join(f'if (part == "{p}") {call};' for p, call in shapes().items())}


def stubs():
    """The stem stubs: (pid, line, posts, liner, mount, the parts rendered)."""
    mount = stem.straight(MOUNT_L)
    posts, _ = stem.post_plan(mount.L, -1)
    return (('BK', stem.straight(BARK_L), [], 'carrier', 'pins', ('green',)),
            ('PN', mount, posts, 'carrier', 'pins', ('green',)),
            ('CL', mount, posts, 'carrier', 'clips', ('green', 'clips')))


def jobs():
    """The render jobs [(name, scad file, part)]: each makes <name>.stl."""
    return ([(f'{pid}.{p}', f'{pid}.scad', p) for pid, *_, ps in stubs() for p in ps] +
            [(s, 'trip1.scad', s) for s in shapes()])


def build_data():
    """Write the OpenSCAD data files; returns the render jobs."""
    os.makedirs(DATA, exist_ok=True)
    caps = ('shut', 'shut')
    for pid, line, posts, liner, mount, _ in stubs():
        write_piece(pid, stem.build(pid, line, posts, caps, False, liner, mount), stem.build_carrier(line, caps), DATA)
    with open(os.path.join(DATA, 'trip1.scad'), 'w', encoding='utf-8') as f:
        f.write(scad_text())
    return jobs()


def tower_gcode():
    """The tower's temperature changes [(z, G-code)]: each block's temperature set with M109 S before the block's
    first layer, whose top z comes from the process's first-layer and layer heights. NOT YET CONFIRMED whether the
    H2S waits for the nozzle to cool to it (Marlin's M109 S doesn't; see the top)."""
    first, layer = bambu_project.layers()
    out = []
    for k, t in enumerate(TEMPS):
        start = BASE + k * BLOCK                                      # where the block starts
        n = math.floor((start - first) / layer + 1e-9) + 1            # layers above the first that end at or below it
        out.append((round(first + n * layer, 3), f'M109 S{t} ; temperature tower block {k + 1}: {t} C'))
    return out


def under_far_lip(tab, stub):
    """The tab's vertices moved to sit on the bed beside the stub's far (+y) lip, reaching TAB_IN under it, centred
    along the stub, so the two fuse into one piece."""
    vs = stub[0]
    z0 = min(v[2] for v in vs)
    y1 = max(v[1] for v in vs if v[2] < z0 + 0.01)
    xm = (min(v[0] for v in vs) + max(v[0] for v in vs)) / 2
    return [(x + xm - TAB[0] / 2, y + y1 - TAB_IN, z + z0) for x, y, z in tab[0]], tab[1]


def plate_sets():
    """[(3MF file name, plate name, objects, layer G-code)], each one plate's worth, parts on extruder 1, in print
    order."""
    m = {n: threemf.read_stl(os.path.join(STLS, f'{n}.stl')) for n, _, _ in jobs()}
    gcode = tower_gcode()
    sets = []
    for k, (c, n) in enumerate(COLOURS, 1):
        name = n.lower()
        sets.append((f'trip1_{k}_tower_{name.replace(" ", "_")}.3mf', f'Trip 1 temperature tower {name}', [
            {'name': f'temperature tower {name} {TEMPS[0]} to {TEMPS[-1]} C',
             'parts': [(f'temperature tower {name}', *m[f'tower_{c}'], GREEN)]}], gcode))
    for k, (c, n) in enumerate(COLOURS, len(sets) + 1):
        name = n.lower()
        sets.append((f'trip1_{k}_{name.replace(" ", "_")}.3mf', f'Trip 1 {name}', [
            {'name': f'bark tile {name}', 'parts': [(f'bark {name}', *m['BK.green'], GREEN),
                                                    (f'{name} tab', *under_far_lip(m[f'tab_{c}'], m['BK.green']),
                                                     GREEN)]},
            {'name': f'light coupon {name} 2.0 2.4 3.0',
             'parts': [(f'coupon {name}', *m[f'coupon_{c}'], GREEN)]}], ()))
    sets.append(('trip1_5_flow.3mf', 'Trip 1 flow test', [
        {'name': f'flow {p:+d}%', 'settings': {'print_flow_ratio': f'{1 + p / 100:g}'},
         'parts': [(f'flow {p:+d}% block', *m[f'flow{p}'], GREEN)]} for p in FLOWS], ()))
    posts = stubs()[1][2]
    sets.append(('trip1_6_mounting.3mf', 'Trip 1 mounting', [
        {'name': 'pins stub', 'parts': [('pins stub green shell', *m['PN.green'], GREEN)]},
        plates.plugs(len(posts)),
        {'name': 'clips stub', 'parts': [('clips stub green shell', *m['CL.green'], GREEN)]},
        {'name': 'clips', 'parts': [('green clips', *m['CL.clips'], GREEN)]}], ()))
    return sets


def main():
    stem.check_section()
    render(build_data(), DATA, STLS)
    packed = []
    for fname, title, obs, gcode in plate_sets():
        ps = plates.pack(obs)
        stem.need(len(ps) == 1, f'{fname}: needs {len(ps)} plates, not one')
        packed.append((fname, ps[0].obs, title, gcode))
    # all or nothing: last run's trip 1 plates stay until every new one passes
    bad = threemf.write_plates(OUT, lambda f: f.startswith('trip1_') and f.endswith('.3mf'), packed, BED, KEEP_OUT,
                               project=True)
    if bad:
        sys.exit('3MF check failed (last run\'s plates left as they were):\n' + '\n'.join(bad))
    for fname, obs, _, gcode in packed:
        print(f'{os.path.join(OUT, fname)}: {len(obs)} objects, check passed' +
              (f', {len(gcode)} temperature changes' if gcode else ''))
        for o in obs:
            print(f'  {o["name"]}: ' + ', '.join(f'{n} (extruder {e})' for n, _, _, e in o['parts']) +
                  ''.join(f', {k} {v}' for k, v in o.get('settings', {}).items()))


if __name__ == '__main__':
    main()
