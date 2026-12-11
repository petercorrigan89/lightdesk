"""The two-material test plate for the H2S: makes stl/test_plate.3mf (green on extruder 1, white on 2; test_plate_1,
_2, ... if it needs more than one plate), checks it, and draws the plate(s) and both sections. It shows both options
of each kind (stem.OPTION), whatever the switch is set to.

On the plate:
  T1 + T2   a test pair round a 40 mm radius bend, joined mid-bend (one flush butt joint), each with one post a side:
            liner A (green shell with the white lining fused in), mount pins; T1's carrier has the wire tube, T2's
            hasn't
  C1 + C2   the same pair with liner B (one-colour green shell, two loose white wings) and mount clips (a green clip
            at each post station, nailed through its base; the stem snaps into them)
  C3        the bendiest real piece (the one whose centre line turns furthest in all; it must also hold the tightest
            real bend, if that's tighter than the pairs'), full length, as make_pieces builds it with the C pair's
            options and checks it fits a plate: its green shell and two white wings, to slide the wings in lengthwise
            round its bends. Which piece it is follows vine.json: the run prints it
  G1 + G2   the same pair all green (lining and carriers green too), to see how much the white lining matters
  bond      a straight 40 mm piece with the lining showing at both ends, to try to peel the lining off the green
  coupon    green 2.0, 2.4 and 3.0 mm over a white patch, to judge how much green stops the light, and LIP: a patch
            with the lip tips' green beside it, seen from the side (light through the walls, as at the tips)
  plugs     12 green plugs for the pin recesses (6 x 2)

    python test_plate.py         build, render (one OpenSCAD per core, a few minutes), pack, write, check, draw
"""
import math, os, re, sys
from concurrent.futures import ThreadPoolExecutor
import subprocess

import make_pieces
import plates
import stem
import threemf
from make_pieces import OPENSCAD, piece_groups, write_piece
from plates import BED, GREEN, KEEP_OUT, WHITE
from render_png import html_to_png

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'build', 'plate')
STLS = os.path.join(HERE, 'stl', 'plate')
OUT = os.path.join(HERE, 'stl', 'test_plate.3mf')   # test_plate_1.3mf, _2, ... if it takes more than one plate
PLATE_FILE = re.compile(r'test_plate(_\d+)?\.3mf')        # the plate files this script writes (and the old single one)
PICTURE_FILE = re.compile(r'test_plate_top(_\d+)?\.png')  # and the plate pictures
PAIRS = (('T', 'lining', 'pins'), ('C', 'carrier', 'clips'))   # the test pairs: (name, liner, mount)
BEND_R = 40.0   # mm: the test pairs' bend radius
PICS = sys.argv[1] if len(sys.argv) > 1 else HERE   # where the two pictures go


COUPON = """// the light test coupon: made by test_plate.py. Do not edit by hand.
part = "green";
W = 24; P = 16; B = 8; LN = %s;
T = [2.0, 2.4, 3.0]; NAMES = ["2.0", "2.4", "3.0"];
for (i = [0:2]) translate([i * W, 0, 0]) {
    if (part == "green") difference() {
        cube([W, W + B, LN + T[i]]);
        translate([(W - P) / 2, B + (W - P) / 2, -1]) cube([P, P, LN + 1]);
        translate([W / 2, B / 2, LN + T[i] - 0.4]) linear_extrude(1)
            text(NAMES[i], size = 4, halign = "center", valign = "center", font = "Liberation Sans:style=Bold");
    }
    if (part == "white") translate([(W - P) / 2, B + (W - P) / 2, 0]) cube([P, P, LN]);
}
// the lip tip: the patch TIP from the left face, which is the one to look at; 3 mm over it
TIP = %.3f;
translate([3 * W, 0, 0]) {
    if (part == "green") difference() {
        cube([W, W + B, LN + 3]);
        translate([TIP, B + (W - P) / 2, -1]) cube([P, P, LN + 1]);
        translate([W / 2, B / 2, LN + 3 - 0.4]) linear_extrude(1)
            text("LIP", size = 4, halign = "center", valign = "center", font = "Liberation Sans:style=Bold");
    }
    if (part == "white") translate([TIP, B + (W - P) / 2, 0]) cube([P, P, LN]);
}
""" % (stem.LINING, stem.HALF - stem.LIP_IN)


def pair_lines():
    """The test pair's two centre lines: 50 mm straight, a 120-degree left bend of radius 40, 50 mm straight, split
    mid-bend. Points about 1 mm apart, normals to the left of the way along."""
    r, turn, n = BEND_R, math.radians(120), 84
    pts = [(float(x), 0.0) for x in range(51)]
    pts += [(50 + r * math.sin(turn * k / n), r - r * math.cos(turn * k / n)) for k in range(1, n + 1)]
    ex, ey = pts[-1]
    pts += [(ex + k * math.cos(turn), ey + k * math.sin(turn)) for k in range(1, 51)]
    tang = []
    for i in range(len(pts)):
        (x0, y0), (x1, y1) = pts[max(0, i - 1)], pts[min(len(pts) - 1, i + 1)]
        m = math.hypot(x1 - x0, y1 - y0)
        tang.append(((x1 - x0) / m, (y1 - y0) / m))
    for i in (0, len(pts) - 1, 50, 50 + n):   # exact tangents at the ends and where the bend meets the straights
        tang[i] = (1.0, 0.0) if i <= 50 else (math.cos(turn), math.sin(turn))
    nrm = [(-ty, tx) for tx, ty in tang]
    j = 50 + n // 2   # the joint, mid-bend
    return stem.Line(pts[:j + 1], nrm[:j + 1]), stem.Line(pts[j:], nrm[j:])


def turning(line):
    """How far line's centre line turns in all (radians, left and right bends both counted), sampled every mm."""
    ang = [math.atan2(n[1], n[0]) for n in (line.at(float(s))[1] for s in range(int(line.L) + 1))]
    return sum(abs((b - a + math.pi) % (2 * math.pi) - math.pi) for a, b in zip(ang, ang[1:]))


def tightest(line, span=5.0):
    """line's tightest bend: (radius mm, where along it mm), each bend measured over span mm, every mm along."""
    best = (math.inf, 0.0)
    for s in range(int(line.L - span) + 1):
        a, b = line.at(float(s))[1], line.at(s + span)[1]
        turn = abs((math.atan2(b[1], b[0]) - math.atan2(a[1], a[0]) + math.pi) % (2 * math.pi) - math.pi)
        if turn > 1e-9:
            best = min(best, (span / turn, float(s)))
    return best


def real_pieces(design=None):
    """make()'s arguments for every real piece (its own id, line, posts and caps), cut with the C pair's options, from
    design (vine.json's content; None reads the real one, as make_pieces.load() does)."""
    _, liner, mount = next(p for p in PAIRS if p[0] == 'C')
    design, route, room = make_pieces.load(design)
    arts = route['art']
    jobs = make_pieces.piece_jobs(make_pieces.cut(design, arts), arts, room['ceiling']['height'], liner, mount)
    return [a for a, _ in jobs]


def bendiest(design=None):
    """C3: make()'s arguments for the real piece whose centre line turns furthest in all. Stops if the tightest real
    bend is tighter than the pairs' and on another piece, as then the test plate wouldn't show it."""
    pieces = real_pieces(design)
    c3 = max(pieces, key=lambda a: turning(a[1]))
    r, s, pid = min((*tightest(a[1]), a[0]) for a in pieces)
    print(f'tightest real bend: radius {r:.0f} mm (over 5 mm) on piece {pid}, {s:.0f} mm along; the test pairs bend '
          f'at {BEND_R:.0f} mm')
    if r < BEND_R and pid != c3[0]:
        sys.exit(f"Stopped: the tightest real bend ({pid}, radius {r:.0f} mm) is tighter than the test pairs' "
                 f'{BEND_R:.0f} mm and not on C3 ({c3[0]}), so the test plate would not show it.')
    return c3


def build_data(design=None):
    """Write the OpenSCAD data files; returns the render jobs [(name, scad file, part)]. C3 comes from design (see
    real_pieces())."""
    os.makedirs(DATA, exist_ok=True)
    jobs = []
    a, b = pair_lines()
    for name, liner, mount in PAIRS:
        for pid, line, caps, tube in ((f'{name}1', a, ('open', None), True), (f'{name}2', b, (None, 'open'), False)):
            posts, _ = stem.post_plan(line.L, -1)
            stem.need(sorted(s for _, s in posts) == [-1, 1], f'{pid}: want one post a side')
            write_piece(pid, stem.build(pid, line, posts, caps, tube, liner, mount),
                        stem.build_carrier(line, caps, tube), DATA)
            jobs += [(f'{pid}.{p}', f'{pid}.scad', p) for p in stem.parts(liner, mount)]
            print(f'{pid}: {line.L:.1f} mm, liner {liner}, mount {mount}, '
                  f'{"clips" if mount == "clips" else "posts"} at {", ".join(f"{s:.0f}" for s, _ in posts)} mm, '
                  f'caps {caps}, wire tube {"yes" if tube else "no"}')
    pid, line, _, posts, _, _, caps, tube, liner, mount = bendiest(design)   # C3: the real piece, its own knobs and all
    b = stem.build(pid, line, posts, caps, tube, liner, mount)
    write_piece('C3', b, make_pieces.plate_fit(pid, line, b, caps, tube)[1], DATA)   # as make() checks it
    jobs += [(f'C3.{p}', 'C3.scad', p) for p in C3_PARTS]
    print(f'C3: real piece {pid}, {line.L:.1f} mm, turns {math.degrees(turning(line)):.0f} degrees in all, liner '
          f'{liner}, mount {mount}, caps {caps}')
    bond = stem.straight(40)
    write_piece('B', stem.build('B', bond, [], (None, None), liner='lining', mount='pins'), stem.build_carrier(bond),
                DATA)
    jobs += [('B.green', 'B.scad', 'green'), ('B.white', 'B.scad', 'white')]
    with open(os.path.join(DATA, 'coupon.scad'), 'w', encoding='utf-8') as f:
        f.write(COUPON)
    jobs += [('coupon.green', 'coupon.scad', 'green'), ('coupon.white', 'coupon.scad', 'white')]
    return jobs


def render(jobs, data=DATA, stls=STLS):
    """Render each job (name, scad file in data, part) to <stls>/<name>.stl, one OpenSCAD per core."""
    os.makedirs(stls, exist_ok=True)

    def one(job):
        name, scad, part = job
        out = os.path.join(stls, f'{name}.stl')
        if os.path.exists(out):
            os.remove(out)
        r = subprocess.run([OPENSCAD, '--export-format', 'binstl', '-o', out, '-D', f'part="{part}"', os.path.join(data, scad)],
                           capture_output=True, text=True)
        if r.returncode or not os.path.exists(out):
            return f'{name}: openscad failed\n{r.stderr[-1500:]}'
        return None

    with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
        failed = [e for e in pool.map(one, jobs) if e]
    if failed:
        sys.exit('\n'.join(failed))


def objects():
    """The plate's objects, parts in their own coordinates (packed later)."""
    names = [f'{name}{k}.{p}' for name, liner, mount in PAIRS for k in (1, 2) for p in stem.parts(liner, mount)]
    m = {n: threemf.read_stl(os.path.join(STLS, f'{n}.stl')) for n in
         names + [f'C3.{p}' for p in C3_PARTS] + ['B.green', 'B.white', 'coupon.green', 'coupon.white']}
    obs = []
    for name, liner, mount in PAIRS:
        for k in (1, 2):
            obs += pair_objects(m, f'{name}{k}', stem.parts(liner, mount), ' (wire tube)' if k == 1 else '')
            if liner == 'lining':   # the same all green, to see how much the white lining matters
                obs += pair_objects(m, f'{name}{k}', stem.parts(liner, mount), ' (wire tube)' if k == 1 else '',
                                    f'G{k}')
    obs += pair_objects(m, 'C3', C3_PARTS, '')
    obs += [{'name': 'bond check', 'parts': [('bond green shell', *m['B.green'], GREEN),
                                             ('bond white lining', *m['B.white'], WHITE)]},
            {'name': 'coupon 2.0 2.4 3.0 lip', 'parts': [('coupon green', *m['coupon.green'], GREEN),
                                                     ('coupon white patches', *m['coupon.white'], WHITE)]}]
    if any(mount == 'pins' for _, _, mount in PAIRS):   # a green plug per pin
        obs.append(plates.plugs(12))
    return obs


PART_NAMES = {'green': 'shell', 'white': 'lining', 'wing': 'wings'}   # what a piece part is called on the plate
C3_PARTS = ('green', 'wing')   # the bendiest real piece: only what the wing slide needs (no carrier or clips)


def pair_objects(m, pid, parts, tube, green=None):
    """One test piece's objects (pid's STLs in m, the parts given), made up as make_pieces makes up a piece's plates
    (make_pieces.piece_groups): the stem (shell, plus the fused lining with liner A) one object, each loose part its
    own. green: the all-green copy's name (every part green)."""
    obs, who = [], green or pid
    for kind in make_pieces.KINDS:
        for g in piece_groups(parts, kind):
            ps = [(f'{who} {"green" if green or e == GREEN else "white"} {PART_NAMES.get(p, p)}', *m[f'{pid}.{p}'],
                   GREEN if green else e) for p, e in g]
            if kind == 'shell':
                name = f'{who} stem' + (' all green' if green else '' if len(g) > 1 else ' one colour')
            else:
                name = f'{who} {PART_NAMES.get(g[0][0], g[0][0])}' + (tube if g[0][0] == 'carrier' else '')
                name += ' green' if green else ''
            obs.append({'name': name, 'parts': ps})
    return obs


def pack(obs):
    """As few plates as it takes (plates.pack decides where): [(3MF path, the plate's objects)]."""
    ps = plates.pack(obs)
    if len(ps) == 1:
        return [(OUT, ps[0].obs)]
    return [(OUT.replace('.3mf', f'_{k}.3mf'), p.obs) for k, p in enumerate(ps, 1)]


def placed(ob):
    """The object's parts as they sit on the bed (what threemf.write does)."""
    allv = [v for _, vs, _, _ in ob['parts'] for v in vs]
    x0, y0, z0 = (min(v[i] for v in allv) for i in range(3))
    dx, dy = ob['xy'][0] - x0, ob['xy'][1] - y0
    return [(n, [(x + dx, y + dy, z - z0) for x, y, z in vs], ts, e) for n, vs, ts, e in ob['parts']]


DARK, INK = '#121212', '#e8e8e8'
G_FILL, W_FILL, W_LINE = '#2f6e36', '#d9d9d9', '#8c8c8c'
DEFS = (f'<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" '
        f'patternTransform="rotate(45)"><rect width="6" height="6" fill="{W_FILL}"/>'
        f'<line x1="0" y1="0" x2="0" y2="6" stroke="{W_LINE}" stroke-width="2.4"/></pattern></defs>')
TEXT = f'font-family="Segoe UI, Arial" fill="{INK}" paint-order="stroke" stroke="{DARK}" stroke-width="3"'


def legend(x, y):
    return (f'<rect x="{x}" y="{y}" width="26" height="18" fill="{G_FILL}" stroke="{INK}"/>'
            f'<text x="{x + 36}" y="{y + 14}" font-size="16" {TEXT}>green: extruder 1 (solid, darker)</text>'
            f'<rect x="{x + 330}" y="{y}" width="26" height="18" fill="url(#hatch)" stroke="{INK}"/>'
            f'<text x="{x + 366}" y="{y + 14}" font-size="16" {TEXT}>white: extruder 2 (light, striped)</text>')


def draw_plate(obs, out):
    """Top view of the plate: each object's upward faces, green solid and white striped, named."""
    k, m = 3.0, 30
    W, H = int(340 * k + 2 * m), int(320 * k + 2 * m + 84)
    X = lambda x: m + x * k
    Y = lambda y: m + (320 - y) * k
    paths = {GREEN: [], WHITE: []}
    labels = []
    for ob in obs:
        parts = placed(ob)
        for _, vs, ts, e in sorted(parts, key=lambda p: p[3] == GREEN):
            for a, b, c in ts:
                (ax, ay, _), (bx, by, _), (cx, cy, _) = vs[a], vs[b], vs[c]
                if (bx - ax) * (cy - ay) - (by - ay) * (cx - ax) <= 0:
                    continue
                paths[e].append(f'M{X(ax):.1f} {Y(ay):.1f}L{X(bx):.1f} {Y(by):.1f}L{X(cx):.1f} {Y(cy):.1f}Z')
        allv = [v for _, vs, _, _ in parts for v in vs]
        cx = (min(v[0] for v in allv) + max(v[0] for v in allv)) / 2
        cy = max(v[1] for v in allv)
        labels.append(f'<text x="{X(cx):.0f}" y="{Y(cy) - 6:.0f}" font-size="15" text-anchor="middle" {TEXT}>'
                      f'{ob["name"]}</text>')
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}">', DEFS,
           f'<rect width="{W}" height="{H}" fill="{DARK}"/>',
           f'<rect x="{X(0)}" y="{Y(320)}" width="{340 * k}" height="{320 * k}" fill="#1e1e1e" stroke="#555"/>',
           f'<rect x="{X(BED[0])}" y="{Y(BED[3])}" width="{(BED[2] - BED[0]) * k}" height="{(BED[3] - BED[1]) * k}" '
           f'fill="none" stroke="#444" stroke-dasharray="4 4"/>',
           f'<rect x="{X(KEEP_OUT[0])}" y="{Y(KEEP_OUT[3])}" width="{(KEEP_OUT[2] - KEEP_OUT[0]) * k}" '
           f'height="{(KEEP_OUT[3] - KEEP_OUT[1]) * k}" fill="none" stroke="{INK}" stroke-dasharray="10 6"/>',
           f'<text x="{X(310)}" y="{Y(292)}" font-size="14" text-anchor="middle" {TEXT}>prime tower</text>']
    for e, fill in ((WHITE, 'url(#hatch)'), (GREEN, G_FILL)):   # white first: green is on top where both show
        if paths[e]:
            stroke = W_FILL if e == WHITE else G_FILL
            svg.append(f'<path d="{"".join(paths[e])}" fill="{fill}" stroke="{stroke}" stroke-width="0.4"/>')
    svg += labels
    svg.append(f'<text x="{m}" y="{H - 64}" font-size="18" {TEXT}>Test plate, H2S bed 340 x 320 mm, seen from above '
               f'(front at the bottom).</text>')
    svg.append(f'<text x="{m}" y="{H - 40}" font-size="18" {TEXT}>Stems print wall side down; '
               f'their white lining is inside, under the green.</text>')
    svg.append(legend(m, H - 26))
    svg.append('</svg>')
    html_to_png(f'<html><body style="margin:0;background:{DARK}">{"".join(svg)}</body></html>', out, W, H)


def draw_section(out, liner='lining'):
    """The stem's cross-section: green shell, white lining (liner A) or the white wings and a clip round the shared
    end shape (liner B, mount clips), air, the carrier (with the wire tube dashed), the strip."""
    k, ox, oz = 28.0, 640, 690
    P = lambda pts: ' '.join(f'{ox + y * k:.1f},{oz - z * k:.1f}' for y, z in pts)
    s = stem.STRIP
    strip = [(s[0], s[2]), (s[1], s[2]), (s[1], s[3]), (s[0], s[3])]
    W, H = 1180, 820
    lab = lambda x, y, t, a='start': f'<text x="{x}" y="{y}" font-size="17" text-anchor="{a}" {TEXT}>{t}</text>'
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}">', DEFS,
           f'<rect width="{W}" height="{H}" fill="{DARK}"/>',
           f'<line x1="40" y1="{oz}" x2="{W - 40}" y2="{oz}" stroke="{INK}" stroke-width="2"/>',
           lab(48, oz + 26, 'wall (prints on the bed)'),
           f'<polygon points="{P(stem.END_SHAPE)}" fill="{G_FILL}" stroke="{INK}" stroke-width="1"/>']
    if liner == 'lining':
        svg += [f'<polygon points="{P(stem.WHITE)}" fill="url(#hatch)"/>',
                f'<polygon points="{P(stem.AIR)}" fill="{DARK}"/>',
                lab(ox - 15.5 * k, oz - 8 * k, f'white lining {stem.LINING} mm', 'end'),
                lab(ox - 15.5 * k, oz - 7.2 * k, '(light, striped)', 'end'),
                lab(W / 2, 40, 'Stem cross-section, liner A, wall at the bottom, LEDs face left', 'middle')]
    else:
        ring, _ = stem.clip_ring(stem.straight(100), 50.0, lambda _s: stem.END_SHAPE)
        svg += [f'<polygon points="{P(stem.AOUT_B)}" fill="{DARK}"/>']
        svg += [f'<polygon points="{P(w)}" fill="url(#hatch)" stroke="{INK}" stroke-width="1"/>' for w in stem.WINGS]
        svg += [f'<polygon points="{P(ring)}" fill="{G_FILL}" stroke="{INK}" stroke-width="2" stroke-dasharray="6 4"/>',
                lab(ox - 15.5 * k, oz - 8 * k, 'loose white wings', 'end'),
                lab(ox - 15.5 * k, oz - 7.2 * k, '(light, striped), on green ledges', 'end'),
                lab(ox - 13 * k, oz - 1.0 * k, 'green clip (dashed edge), nailed', 'end'),
                lab(W / 2, 40, 'Stem cross-section, liner B with a clip, wall at the bottom, LEDs face left', 'middle')]
    svg += [
           f'<polygon points="{P(strip)}" fill="none" stroke="{INK}" stroke-width="1.5" stroke-dasharray="3 3"/>',
           f'<polygon points="{P(stem.CARRIER)}" fill="url(#hatch)" stroke="{INK}" stroke-width="1"/>',
           f'<polygon points="{P(stem.CARRIER_TUBE)}" fill="none" stroke="{INK}" stroke-width="1.5" '
           f'stroke-dasharray="8 4"/>',
           f'<polygon points="{P(stem.TUBE_HOLE)}" fill="none" stroke="{INK}" stroke-width="1"/>',
           lab(ox - 12.5 * k, oz - 19 * k, f'green shell, {stem.GREEN} mm (solid, darker)', 'start'),
           lab(ox - 2.5 * k, oz - 11 * k, 'LED strip', 'end'),
           lab(ox - 2.5 * k, oz - 10.2 * k, '(dotted)', 'end'),
           lab(ox + 11 * k, oz - 15 * k, 'white carrier (striped)'),
           lab(ox + 11 * k, oz - 9.5 * k, 'wire tube, T1/G1 only'),
           lab(ox + 11 * k, oz - 8.7 * k, '(dashed outline)'),
           legend(40, H - 40), '</svg>']
    html_to_png(f'<html><body style="margin:0;background:{DARK}">{"".join(svg)}</body></html>', out, W, H)


def main():
    stem.check_section()
    render(build_data())
    sets = pack(objects())
    # all or nothing: last run's plate files (however many) stay until every new one passes
    bad = threemf.write_plates(os.path.dirname(OUT), PLATE_FILE.fullmatch,
                               [(os.path.basename(path), obs, 'H2S test plate' + (f' {k}' if len(sets) > 1 else ''), ())
                                for k, (path, obs) in enumerate(sets, 1)], BED, KEEP_OUT)
    if bad:
        sys.exit('3MF check failed (last run\'s plates left as they were):\n' + '\n'.join(bad))
    for f in os.listdir(PICS):                   # last run's plate pictures (one per plate)
        if PICTURE_FILE.fullmatch(f):
            os.remove(os.path.join(PICS, f))
    for k, (path, obs) in enumerate(sets, 1):
        print(f'{path}: {len(obs)} objects, {sum(len(o["parts"]) for o in obs)} parts, check passed')
        for o in obs:
            print(f'  {o["name"]}: ' + ', '.join(f'{n} (extruder {e})' for n, _, _, e in o['parts']))
        draw_plate(obs, os.path.join(PICS, 'test_plate_top' + (f'_{k}' if len(sets) > 1 else '') + '.png'))
    draw_section(os.path.join(PICS, 'test_plate_section.png'))
    draw_section(os.path.join(PICS, 'test_plate_section_b.png'), 'carrier')
    print('pictures in', PICS)


if __name__ == '__main__':
    main()
