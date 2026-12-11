"""Cut the vine's four routes into printable stem pieces and make them.

Reads the design (vine.json in the virtual room's design folder, design.py's design_root(): each path's wall points,
the master for where the vine goes) and the frames (tools/virtual_room/room_model.json, as art boxes via route_data.py; each run also rewrites
route.json from the two, the file's one writer), follows the same curve the virtual
room draws (centripetal Catmull-Rom) and cuts it. cut() is the one place that decides runs, pieces and which pieces
are held back to be sized on the wall. Each piece is built by stem.py along its real centre line, with its
posts placed here and checked against the wall, and its end caps (open at a run's start and end, shut at the
output's last end), written as OpenSCAD data to build/<ID>.scad and made solid by stem.scad as separate parts (green
shell, white lining, white carrier) for a two-material print, then packed onto H2S plates (plates.py) as 3MFs: shell
plates (green shell with its white lining, and a green plug per post) and carrier plates (white only).

Rules it keeps:
- No stem behind art (the strip runs bare behind a frame, LEDs off). Nothing goes over art, and the stem's skin
  keeps ART_CLEAR from every frame (it stops with an error rather than move the route).
- A piece ends at each wall corner. Pieces in a run are near-equal, at most PLAN_LEN long.
- Forks (Out 3 leaves Out 1, Out 4 leaves Out 2): the parent gets a joint where the branch leaves it; the branch's
  stem starts, open, once its whole width is clear of the parent's stem (cut and butt), its strip bare until then.
- The LEDs face down: each run is built in whichever direction puts the LED side (the stem's right) below.
- Posts never on art, past the ceiling, at the floor or across a corner (it stops with an error rather than move one).
- Every piece, knots included, fits an empty H2S plate (clear of the prime tower corner).
- Held back (print-to-fit, sized on the wall): each run's last piece, and the pieces next to the forest photo. They go
  on their own plates, printed last.

IDs are output.run.piece, e.g. 2.2.4 (runs and pieces counted from 1 along the path).

Run from the repo root:  python vine/housing/make_pieces.py [--check | --changed] [--test]
  (no flags)  the whole regen: cut, build and check every piece, write build/<ID>.scad, render every part to
              stl/<ID>.<part>.stl (one OpenSCAD per core; takes a while), pack and write stl/plates/*.3mf, check
              them, and estimate filament (green, white, purge) and print time
  --changed   the same as no flags, but render only the STLs older than their build/<ID>.scad or stem.scad (or
              missing); build/<ID>.scad is only rewritten when its data changes, so a tweak re-renders what it touched
  --check     cut, build and check only, and count plates from the build data (no render; fast)
  --test      only the straight 150 mm test piece (ID "test"): build and check, no render
"""
import bisect
import json
import math
import os
import re
import struct
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import plates
import route_data
import stem
import threemf
from design import design_root   # tools/virtual_room/design.py (on the path via route_data): where designs live

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OPENSCAD = r'C:\Program Files\OpenSCAD\openscad.exe'
BUILD = os.path.join(HERE, 'build')   # per-piece OpenSCAD data, made from source (gitignored)
STL = os.path.join(HERE, 'stl')       # made from source (gitignored)
PLATES = os.path.join(STL, 'plates')  # the plate 3MFs

CORNERS = [3.785, 8.001, 10.947]   # wall corners on the unrolled run (tv|dj, dj|dining, dining|kitchen)
STEP = 0.002         # m between centre-line samples
PLAN_LEN = 0.300     # m: longest piece (PIECE_PLAN.md)
FORK_NEAR = 0.005    # m: a path whose first sample is this close to another path forks from it
FORK_CLEAR = 0.001   # m: a branch's stem starts once its whole width is this far clear of the parent's stem
END_GAP = 0.002      # m left between the stem and a frame it tucks behind
ART_CLEAR = 0.009    # m (26 Nov, was 15 mm): least gap between the stem's skin and any frame, except at a run's end that tucks behind one
TUCK_R = 0.025       # m: around such an end, the skin may come closer to the frame it tucks behind (only that one)
WIDTH = (min(y for y, _ in stem.END_SHAPE), 0.0, max(y for y, _ in stem.END_SHAPE))   # mm: LED side, centre, strip side
HUG_ART = 'forest-photo'   # the frame the vine hugs; pieces next to it are held back (PIECE_PLAN section 3)
HUG = (0.03, 0.02, 0.04)   # m: a piece with HUG[1] of centre line within HUG[0] of HUG_ART is held back, not counting
                           # its run's first and last HUG[2] (a run always starts and ends at a frame or a corner)
PURGE_G = 69.0       # g of purge and prime tower per shell plate (two colours; carrier plates have none)
PETG = 1.27          # g/cm3
PRINT_CM3_PER_H = 20.0   # cm3 of PETG an hour on the H2S, walls and infill included (estimate, the audit's figure)
SWAP_H = 2.5         # h of colour changes per shell plate: about 75 layers x 2 changes x ~1 min (estimate)


def curve(pts):
    """Centripetal Catmull-Rom through the points, as vinekit.js curve() draws it (~1 cm samples)."""
    out = [tuple(pts[0])]

    def P(i):
        if i < 0:
            return (2 * pts[0][0] - pts[1][0], 2 * pts[0][1] - pts[1][1])
        if i >= len(pts):
            a, b = pts[-1], pts[-2]
            return (2 * a[0] - b[0], 2 * a[1] - b[1])
        return tuple(pts[i])

    def L(p, q, ta, tb, t):
        return (((tb - t) * p[0] + (t - ta) * q[0]) / (tb - ta), ((tb - t) * p[1] + (t - ta) * q[1]) / (tb - ta))

    for i in range(len(pts) - 1):
        p0, p1, p2, p3 = P(i - 1), P(i), P(i + 1), P(i + 2)
        n = max(2, min(240, math.ceil(math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / 0.01)))
        d = lambda p, q: max(1e-4, math.sqrt(math.hypot(q[0] - p[0], q[1] - p[1])))
        t1 = d(p0, p1); t2 = t1 + d(p1, p2); t3 = t2 + d(p2, p3)
        for k in range(1, n + 1):
            t = t1 + (t2 - t1) * k / n
            A1, A2, A3 = L(p0, p1, 0, t1, t), L(p1, p2, t1, t2, t), L(p2, p3, t2, t3, t)
            B1, B2 = L(A1, A2, 0, t2, t), L(A2, A3, t1, t3, t)
            out.append(L(B1, B2, t1, t2, t))
    return out


def resample(c, step):
    """Even samples every `step` metres along the polyline."""
    out, carry = [c[0]], 0.0
    for a, b in zip(c, c[1:]):
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        pos = step - carry
        while pos <= seg:
            f = pos / seg
            out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
            pos += step
        carry = seg - (pos - step)
    if math.hypot(out[-1][0] - c[-1][0], out[-1][1] - c[-1][1]) > step * 0.3:
        out.append(c[-1])
    return out


def in_box(s, h, a, m=0.0):
    return a[1] - m <= s <= a[2] + m and a[3] - m <= h <= a[4] + m


def wall_of(s):
    return sum(1 for c in CORNERS if s >= c)


def load(design=None):
    """The design (each path's wall points: the master for where the vine goes; read from vine.json in design_root()
    unless the caller already has it, as the tests do with their own copy), the route (walls, art boxes) derived from room_model.json and the design, and the room model
    itself, read fresh on every call (so a re-fit of the wall photos is never missed by a long-running caller). Only
    reads: route.json is written by main() alone (route_data.write), so a reader such as the virtual room's
    GET /api/vine/sides never rewrites a tracked file. Exits with the reason if a wall photo moved since the vine was
    drawn on it."""
    if design is None:
        with open(design_root() / 'vine.json', encoding='utf-8') as f:
            design = json.load(f)
    room = route_data.model()
    moved = route_data.wallfit.stale(design, room)
    if moved:
        sys.exit(f"make_pieces: the {', '.join(moved)} wall photo has moved since the vine was drawn on it; open the "
                 "virtual room once so it re-flows the vine onto the fitted photos, then run this again")
    return design, route_data.derive(room, design), room


def forks(paths):
    """{branch: (parent, parent sample)} for each path (by index) whose first sample lies on another path's middle,
    the parent being the path with the nearest sample (a path that starts where another ends carries on from it;
    that isn't a fork)."""
    out = {}
    for b, pb in enumerate(paths):
        near = min(((math.dist(pb[0], p), q, k) for q, pq in enumerate(paths) if q != b for k, p in enumerate(pq)),
                   default=None)   # None: a one-path design has nothing to fork from
        if near is None:
            continue
        d, q, f = near
        if d <= FORK_NEAR and 5 < f < len(paths[q]) - 6:
            out[b] = (q, f)
    return out


def fork_bare(pts, nrm, parent):
    """How many of a branch's first samples have no stem: until its whole width is FORK_CLEAR clear of the parent's
    stem (whose skin reaches the largest |WIDTH| from the parent's centre line). Sample x's skin is at most
    x*STEP + max|WIDTH| from the branch's start (samples are STEP apart along the line), so only parent samples
    within that plus the clearance of the start can be too close."""
    half = max(abs(y) for y in WIDTH) / 1000
    need = half + FORK_CLEAR
    by_dist = sorted((math.dist(pts[0], q), q) for q in parent)
    dists = [d for d, _ in by_dist]
    for x, ((s, h), (nx, ny)) in enumerate(zip(pts, nrm)):
        near = [q for _, q in by_dist[:bisect.bisect_right(dists, x * STEP + half + need)]]
        if all(math.dist((s + nx * y / 1000, h + ny * y / 1000), q) > need for y in WIDTH for q in near):
            return x
    sys.exit('a branch never clears the stem it forks from')


def cut(design, arts, max_len=PLAN_LEN):
    """The one place the vine is cut into runs and pieces, and the pieces to hold back are marked.

    For each path (output): its samples and its runs, each a list of pieces {'id', 'a', 'b', 'held'}, with a and b the
    first and last sample index, held None or why the piece is held back, and tucks the frames its ends tuck behind
    as (art id, end point). A run is stem on one wall, broken behind art and at corners. Where a branch forks off, the
    parent's run gets a joint there (pieces near-equal on each side of it) and the branch's stem starts once it's clear.
    """
    near, need, skip = HUG[0], round(HUG[1] / STEP), round(HUG[2] / STEP)
    paths = [resample(curve(path['wall_points']), STEP) for path in design['paths']]
    fork = forks(paths)
    joints = {q: [] for q in range(len(paths))}
    for q, f in fork.values():
        joints[q].append(f)
    outs = []
    for out_no, pts in enumerate(paths, 1):
        n = len(pts)
        nrm = normals(pts)
        behind = [any(in_box(s + nx * y / 1000, h + ny * y / 1000, a, END_GAP) for a in arts for y in WIDTH)
                  for (s, h), (nx, ny) in zip(pts, nrm)]   # the stem's full width, not just its centre line
        bare = fork_bare(pts, nrm, paths[fork[out_no - 1][0]]) if out_no - 1 in fork else 0
        hug = [next((a[0] for a in arts if a[0] == HUG_ART and in_box(s, h, a, near)), None) for s, h in pts]

        def tucked(x, end):   # (frame, end point) for each frame the stem is behind just past a run's end
            if not (0 <= x < n and behind[x]):
                return []
            (s, h), (nx, ny) = pts[x], nrm[x]
            return [(a[0], pts[end]) for a in arts if any(in_box(s + nx * y / 1000, h + ny * y / 1000, a, END_GAP)
                                                          for y in WIDTH)]
        mine, joined = joints[out_no - 1], set()   # this path's fork joints, and those a run has taken
        runs, i = [], bare
        while i < n:
            if behind[i]:
                i += 1
                continue
            j = i
            while j + 1 < n and not behind[j + 1] and wall_of(pts[j + 1][0]) == wall_of(pts[i][0]):
                j += 1
            if j - i >= 5:
                # a fork inside the run gets a joint; one within 5 samples (1 cm) of the run's end uses that end
                ends = [i] + sorted(f for f in mine if i + 5 <= f <= j - 5) + [j]
                joined.update(f for f in mine if i <= f <= j)
                cuts = [i]
                for a, b in zip(ends, ends[1:]):   # near-equal pieces between the run's ends and any fork joint
                    count = max(1, math.ceil((b - a) * STEP / max_len - 1e-9))
                    cuts += [a + round((b - a) * k / count) for k in range(1, count + 1)]
                count = len(cuts) - 1
                pieces = []
                for k, (a, b) in enumerate(zip(cuts, cuts[1:]), 1):
                    hugged = [hug[x] for x in range(max(a, i + skip), min(b, j - skip) + 1) if hug[x]]
                    held = ('last of its run' if k == count else
                            f'hugs the {hugged[0]}' if len(hugged) >= need else None)
                    tucks = (tucked(i - 1, i) if k == 1 else []) + (tucked(j + 1, j) if k == count else [])
                    pieces.append({'id': f'{out_no}.{len(runs) + 1}.{k}', 'a': a, 'b': b, 'held': held,
                                   'tucks': tucks})
                runs.append(pieces)
            i = j + 1
        for f in sorted(set(mine) - joined):
            sys.exit(f'Out {out_no}: a branch forks off at {pts[f][0]:.3f}, {pts[f][1]:.3f} m, where Out {out_no} '
                     'has no stem to put its joint in (behind art or a run too short); move the fork')
        outs.append({'out': out_no, 'pts': pts, 'runs': runs, 'bare': bare,
                     'fork': (fork[out_no - 1][0] + 1, fork[out_no - 1][1]) if out_no - 1 in fork else None})
    return outs


def normals(pts):
    """Unit left-hand normal at every sample, from the whole path (so neighbouring pieces share their end normal)."""
    out = []
    for i in range(len(pts)):
        a, b = pts[max(0, i - 1)], pts[min(len(pts) - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        m = math.hypot(dx, dy)
        out.append((-dy / m, dx / m))
    return out


def piece_line(pts, nrm, a, b, back=False):
    """The piece's centre line in its own mm frame (origin at the corner of its samples' box) and that origin (m).
    back: built from b to a (its left normal turns round with it)."""
    o = (min(p[0] for p in pts[a:b + 1]), min(p[1] for p in pts[a:b + 1]))
    idx = range(b, a - 1, -1) if back else range(a, b + 1)
    return stem.Line([((pts[x][0] - o[0]) * 1000, (pts[x][1] - o[1]) * 1000) for x in idx],
                     [(-nrm[x][0], -nrm[x][1]) if back else nrm[x] for x in idx]), o


def build_order(run, nrm, last_run):
    """The run's pieces in the order they're built, each with its (start, end) caps, and whether the run is built
    back to front. The LED side is the stem's right (WIDTH[0]): the run is built whichever way puts it below on the
    whole (the left normal pointing up), so the LEDs face down."""
    order = [(p, caps_of(k, len(run), last_run)) for k, p in enumerate(run, 1)]
    back = sum(nrm[x][1] for p in run for x in range(p['a'], p['b'] + 1)) < 0
    return ([(p, (c[1], c[0])) for p, c in reversed(order)] if back else order), back


def led_sides(design, arts):
    """Which side of each run the LEDs are on, for the virtual room's glow (GET /api/vine/sides). build_order() is
    the one rule; this only reports what it decided. By path name: [s0, s1, side] per run, with s0..s1 the run's span
    in metres along the path as drawn (from its first wall point) and side +1 for the LEDs on the right of the drawn
    direction, -1 for its left."""
    out = {}
    for path, o in zip(design['paths'], cut(design, arts)):
        nrm = normals(o['pts'])
        out[path.get('name') or f'Out {o["out"]}'] = [
            [round(run[0]['a'] * STEP, 4), round(run[-1]['b'] * STEP, 4),
             -1 if build_order(run, nrm, r == len(o['runs']))[1] else 1]
            for r, run in enumerate(o['runs'], 1)]
    return out


def post_problems(pid, line, origin, posts, arts, ceil):
    """Why any post (its pin and knot) can't go where it is on the wall: on art, past the ceiling, at the floor or
    across a corner. ceil: the room's ceiling height, m."""
    out = []
    r = stem.BOSS_R / 1000
    for s, side in posts:
        x, y, _ = line.place(s, side * stem.PIN_Y, 0.0)
        ws, wh = origin[0] + x / 1000, origin[1] + y / 1000
        why = ([f'on the {a[0]}' for a in arts if in_box(ws, wh, a, r)] +
               (['past the ceiling'] if wh + r >= ceil - 0.002 else []) +
               (['at the floor'] if wh - r < 0.02 else []) +
               (['across a wall corner'] if any(abs(ws - c) < r for c in CORNERS) or
                wall_of(ws) != wall_of(origin[0] + line.at(s)[0][0] / 1000) else []))
        if why:
            out.append(f'{pid}: the {"near" if side < 0 else "far"}-side post at {s:.0f} mm is {", ".join(why)}')
    return out


def run_posts(pieces, arts, ceil):
    """Posts for a whole run of (id, line, origin), from stem.post_plan(): sides alternate all along the run. The run
    starts near side first unless a post would then land somewhere it can't go, in which case the whole run starts far
    side first. If neither works it stops: moving a post is a decision, not something to do quietly."""
    tried = []
    for first in (-1, 1):
        plan, nxt = [], first
        for _, line, _ in pieces:
            posts, nxt = stem.post_plan(line.L, nxt)
            plan.append(posts)
        why = [w for (pid, line, origin), p in zip(pieces, plan) for w in post_problems(pid, line, origin, p, arts, ceil)]
        if not why:
            return plan
        tried.append(why)
    sys.exit('No post layout fits this run.\nNear side first: ' + '; '.join(tried[0]) +
             '\nFar side first: ' + '; '.join(tried[1]))


def poly(pts, faces):
    return ('polyhedron(points=[' + ','.join(f'[{x:.3f},{y:.3f},{z:.3f}]' for x, y, z in pts) + '],faces=[' +
            ','.join('[' + ','.join(map(str, f)) + ']' for f in faces) + ']);')



def mods(name, polys):
    return f'module {name}() {{ ' + ' '.join(poly(*g[:2]) for g in polys if g) + ' }\n'


def write_piece(pid, b, carrier, folder=BUILD):
    """<folder>/<ID>.scad: the piece's data, then stem.scad makes each part from it (-D 'part="..."'). Parts its
    options don't make get empty modules (stem.parts() says which parts a piece has)."""
    os.makedirs(folder, exist_ok=True)
    lx, ly, turn = b['label']
    clips, nails = stem.clip_print(b['clips'])
    text = (f'// {pid}: made by make_pieces.py from stem.py. Do not edit by hand.\n'
            f'ID = "{pid}"; part = "green";\n'
            f'wall_gap = {stem.WALL_GAP}; label = [{lx:.3f},{ly:.3f},{turn:.3f}]; label_size = {stem.LABEL_SIZE}; '
            f'label_depth = {stem.LABEL_DEPTH};\n'
            'pins = [' + ','.join(f'[{x:.3f},{y:.3f}]' for x, y in b['pins']) + '];\n'
            f'boss_r = {stem.BOSS_R}; boss_top = {stem.BOSS_TOP:.3f}; bore = {stem.BORE}; recess = {stem.RECESS}; '
            f'recess_z = {stem.RECESS_Z:.3f}; plug = [{stem.PLUG[0]},{stem.PLUG[1]}];\n'
            'nails = [' + ','.join(f'{x:.3f}' for x in nails) + f']; clip_len = {stem.CLIP_LEN}; '
            f'clip_base = {stem.CLIP_BASE};\n'
            + mods('skin', [b['skin']]) + mods('aout', [b['aout']]) + mods('white_body', [b['white']])
            + mods('air', [b['air']]) + mods('posts', b['posts'])
            + mods('fences', b['fences']) + mods('slots', b['slots'])
            + mods('carrier_body', [carrier[0]]) + mods('tube_hole', [carrier[1]])
            + mods('wing_body', b['wings']) + mods('clips_body', clips) +
            f'include <{os.path.relpath(os.path.join(HERE, "stem.scad"), folder).replace(os.sep, "/")}>\n')
    path = os.path.join(folder, f'{pid}.scad')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            if f.read() == text:
                return   # unchanged: keep its date, so --changed knows its STLs are still current
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def art_gap(s, h, a):
    """m from a wall point to an art box (0 on or inside it)."""
    return math.hypot(max(a[1] - s, 0.0, s - a[2]), max(a[3] - h, 0.0, h - a[4]))


def caps_of(k, count, last_run):
    """(start, end) caps of piece k of count in a run. A run's start is open (the strip comes in from behind art,
    round a corner or from the feed); its end is open too unless it is the output's last run (shut: the end of the
    line). Joints between pieces have no cap."""
    return ('open' if k == 1 else None, ('shut' if last_run else 'open') if k == count else None)


def make(pid, line, origin, posts, arts, tucks=(), caps=(None, None), tube=False, liner=None, mount=None):
    """Build, check and write one piece: its record for the summary. tucks: (art id, end point) for each run end of
    this piece that tucks behind a frame (from cut()). tube: the carrier's wire tube, only where a power lead runs
    (off everywhere for now: there is no lead data yet). liner, mount: the options (stem.OPTION when None)."""
    liner, mount = stem.options(liner, mount)
    b = stem.build(pid, line, posts, caps, tube, liner, mount)
    ws = [(origin[0] + x / 1000, origin[1] + y / 1000) for x, y, _ in b['skin'][0] + clip_footprint(line, b)]
    c = ART_CLEAR
    near = [a for a in arts if a[1] - c <= max(s for s, _ in ws) and min(s for s, _ in ws) <= a[2] + c and
            a[3] - c <= max(h for _, h in ws) and min(h for _, h in ws) <= a[4] + c]
    close, over = {}, set()
    for a in near:
        ends = [e for aid, e in tucks if aid == a[0]]
        pts = [(s, h) for s, h in ws if in_box(s, h, a, c)]   # only skin within c of the frame can be too close
        if any(in_box(s, h, a) for s, h in pts):
            over.add(a[0])
        gaps = [art_gap(s, h, a) for s, h in pts if not any(math.dist((s, h), e) <= TUCK_R for e in ends)]
        if gaps and min(gaps) < c:
            close[a[0]] = min(gaps)
    if over:
        sys.exit(f'{pid}: the stem is over the {", ".join(sorted(over))}')
    if close:
        sys.exit(f'{pid}: the stem comes within {c * 1000:.0f} mm of art (route unchanged; fix the route in vine.json): '
                 + ', '.join(f'{k} {v * 1000:.1f} mm' for k, v in sorted(close.items())))
    outlines, carrier = plate_fit(pid, line, b, caps, tube)
    write_piece(pid, b, carrier)
    return {'id': pid, 'len': line.L, 'knobs': b['knobs'], 'cover': b['cover'], 'liner': liner, 'mount': mount,
            'parts': stem.parts(liner, mount), 'posts': len(b['pins']), 'clips': len(b['clips']),
            'outlines': outlines}


def plate_fit(pid, line, b, caps=(None, None), tube=False):
    """Built piece b's flat outlines, one per kind it prints as ({kind: hull or None}), and its carrier. Stops if any
    is too big for an empty H2S plate."""
    # the shell's footprint: skin, posts, fences and the knot bosses (the knots are the only part past the lips)
    outline = [(x, y) for g in [b['skin']] + b['posts'] + b['fences'] if g for x, y, _ in g[0]]
    for px, py in b['pins']:
        outline += [(px + stem.BOSS_R * math.cos(k * math.pi / 8), py + stem.BOSS_R * math.sin(k * math.pi / 8))
                    for k in range(16)]
    outline = stem.hull(outline)
    carrier = stem.build_carrier(line, caps, tube)
    flat = lambda polys: stem.hull([(x, y) for g in polys for x, y, _ in g[0]]) if polys else None
    outlines = {'shell': outline, 'carrier': flat([carrier[0]]), 'wing': flat(b['wings']),
                'clips': flat(stem.clip_print(b['clips'])[0])}
    for kind, pts in outlines.items():
        if pts and not plates.Plate().place({'name': pid}, *plates.turn_flat(
                {'parts': [(pid, [(x, y, 0.0) for x, y in pts], [], 0)]})):
            sys.exit(f'{pid}: the {kind} is too big for an empty H2S plate (clear of the prime tower corner)')
    return outlines, carrier


def clip_footprint(line, b):
    """Piece b's clips (mount 'clips') on the wall, in the piece's frame (mm, z 0): each clip's section every mm
    along its straight CLIP_LEN run across the stem at its station, ends and middle (as the skin is sampled). The
    clips stand past the skin, so they count for the art clearance too."""
    pts = []
    for s, ring in zip(b['clip_at'], b['clips']):
        (px, py), (nx, ny) = line.at(s)
        for d in stem.stations(-stem.CLIP_LEN / 2, stem.CLIP_LEN / 2, 1.0):
            pts += [(px + nx * y - ny * d, py + ny * y + nx * d, 0.0) for y, _ in ring]
    return pts


def make_job(args):
    return make(*args)


# every part stem.parts() makes under any options, so a part the current options don't make is still known as ours
ALL_PARTS = sorted({p for liner in stem.LINERS for mount in stem.MOUNTS for p in stem.parts(liner, mount)})
PIECE_FILE = (re.compile(r'(\d+\.\d+\.\d+|test)\.scad'),   # build/<ID>.scad
              re.compile(r'(\d+\.\d+\.\d+|test)(\.(' + '|'.join(map(re.escape, ALL_PARTS)) + r'))?\.stl'))
#                                                     stl/<ID>.<part>.stl, old one-part stl/<ID>.stl
RETIRED = ({'hole_test.scad'}, {'hole_test.stl'})   # by name: files this script made once and no longer does


def clear_stale(pieces, build=BUILD, stl=STL):
    """Remove the piece files (build/<ID>.scad, stl/<ID>.<part>.stl and old one-part stl/<ID>.stl) that aren't a part
    of a piece in pieces ({ID: its parts}): pieces the current cut no longer has, parts the current options don't
    make, old one-part STLs. Also the RETIRED files by name. Nothing else is touched: other files in those folders
    (the test plates' 3MFs, anything put there by hand) and the sub-folders are left."""
    for folder, pattern, retired, keep in (
            (build, PIECE_FILE[0], RETIRED[0], {f'{i}.scad' for i in pieces}),
            (stl, PIECE_FILE[1], RETIRED[1], {f'{i}.{p}.stl' for i, ps in pieces.items() for p in ps})):
        if os.path.isdir(folder):
            for f in os.listdir(folder):
                path = os.path.join(folder, f)
                if os.path.isfile(path) and f not in keep and (pattern.fullmatch(f) or f in retired):
                    os.remove(path)


def export(pieces, changed_only=False):
    """Render each piece's parts ({ID: its parts}) to stl/<ID>.<part>.stl, one OpenSCAD per core. changed_only:
    skip any STL newer than both its build/<ID>.scad and stem.scad."""
    os.makedirs(STL, exist_ok=True)
    jobs = [(pid, part) for pid, ps in pieces.items() for part in ps]
    total = len(jobs)
    if changed_only:
        def current(pid, part):
            out = os.path.join(STL, f'{pid}.{part}.stl')
            src = max(os.path.getmtime(os.path.join(BUILD, f'{pid}.scad')), os.path.getmtime(os.path.join(HERE, 'stem.scad')))
            return os.path.exists(out) and os.path.getmtime(out) >= src
        jobs = [j for j in jobs if not current(*j)]
        print(f'{len(jobs)} of {total} STLs to render (the rest are newer than their build data)')

    def one(job):
        pid, part = job
        out = os.path.join(STL, f'{pid}.{part}.stl')
        if os.path.exists(out):
            os.remove(out)
        r = subprocess.run([OPENSCAD, '--export-format', 'binstl', '-o', out, '-D', f'part="{part}"', os.path.join(BUILD, f'{pid}.scad')],
                           capture_output=True, text=True)
        if r.returncode or not os.path.exists(out):
            return job, r.stderr[-1500:]
        return job, None

    t0 = time.time()
    with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
        failed = [(j, e) for j, e in pool.map(one, jobs) if e]
    if failed:
        sys.exit('\n'.join(f'{p}.{q}: openscad failed\n{e}' for (p, q), e in failed))
    print(f'exported {len(jobs)} STLs in {(time.time() - t0) / 60:.1f} min')


def stl_volume(path):
    """cm3 of a binary STL (supports included)."""
    with open(path, 'rb') as f:
        data = f.read()
    v = 0.0
    for k in range(struct.unpack_from('<I', data, 80)[0]):
        x0, y0, z0, x1, y1, z1, x2, y2, z2 = struct.unpack_from('<9f', data, 84 + 50 * k + 12)
        v += x0 * (y1 * z2 - z1 * y2) - y0 * (x1 * z2 - z1 * x2) + z0 * (x1 * y2 - y1 * x2)
    return abs(v) / 6000


# Plate kinds: the shell (green, plus the fused white lining with liner A) with a green plug per pin; the loose white
# parts (the carrier, and liner B's wings); the green clips (mount 'clips'). Each kind: (piece part, extruder).
KINDS = {'shell': (('green', plates.GREEN), ('white', plates.WHITE)),
         'carrier': (('carrier', plates.WHITE), ('wing', plates.WHITE)),
         'clips': (('clips', plates.GREEN),)}


def piece_groups(parts, kind):
    """How a piece's parts (those its options make) go onto a plate of kind (KINDS): [[(part, extruder)], ...], one
    list per object. The shell is one object (its parts fused); loose parts are one object each."""
    got = [(p, e) for p, e in KINDS[kind] if p in parts]
    return ([got] if kind == 'shell' else [[pe] for pe in got]) if got else []


def plate_objects(m, kind, full):
    """One piece's objects for a plate of kind (KINDS, grouped by piece_groups). full: from its STLs; otherwise
    outlines from the build data (enough to count plates)."""
    obs = []
    for g in piece_groups(m['parts'], kind):
        name = f'{m["id"]} {kind if kind == "shell" else g[0][0]}'
        if full:
            obs.append({'name': name, 'posts': m['posts'] if kind == 'shell' else 0,
                        'parts': [(f'{m["id"]} {p}', *threemf.read_stl(os.path.join(STL, f'{m["id"]}.{p}.stl')), e)
                                  for p, e in g]})
        else:
            pts = m['outlines'][kind if kind == 'shell' else g[0][0]]
            obs.append({'name': name, 'posts': m['posts'] if kind == 'shell' else 0,
                        'parts': [(m['id'], [(x, y, 0.0) for x, y in pts], [], g[0][1])]})
    return obs


def plate_sets(made, full):
    """Pack the pieces onto plates of each kind (KINDS; shell plates hold a green plug per pin on them), the held
    pieces on their own plates after the rest. full: write stl/plates/<kind>_NN.3mf (held plates marked _held,
    numbered last) and check each. Returns {kind: [(name, plate)]}, only the kinds the pieces have."""
    out = {}
    for kind in KINDS:
        out[kind] = []
        for held in (False, True):
            group = [o for m in made if bool(m['held']) == held for o in plate_objects(m, kind, full)]
            extra = ((lambda obs: plates.plugs(sum(o.get('posts', 0) for o in obs)))
                     if kind == 'shell' and any(o['posts'] for o in group) else None)
            for p in plates.pack(group, extra) if group else []:   # shell plates keep room for a plug per post
                out[kind].append((f'{kind}_{len(out[kind]) + 1:02d}{"_held" if held else ""}', p))
        if not out[kind]:
            del out[kind]
    if full:   # all or nothing: last run's plates stay until every new one passes
        bad = threemf.write_plates(PLATES, lambda f: f.endswith('.3mf'),
                                   [(f'{name}.3mf', p.obs, f'vine {name.replace("_", " ")}', ())
                                    for ps in out.values() for name, p in ps], plates.BED, plates.KEEP_OUT)
        if bad:
            sys.exit('3MF check failed (last run\'s plates left as they were):\n' + '\n'.join(bad))
    return out


def estimate(made, sets):
    """Filament (green, white, purge) and print time, from the STLs (solid upper bound). Only shell plates with
    white on them (liner A) purge and change colour; every other plate is one colour."""
    vol = lambda *parts: sum(stl_volume(os.path.join(STL, f'{m["id"]}.{p}.stl')) for m in made for p in parts
                             if p in m['parts'])
    d, h = stem.PLUG
    green = vol('green', 'clips') + sum(m['posts'] for m in made) * math.pi * (d / 2) ** 2 * h / 1000
    white = vol('white', 'carrier', 'wing')
    two = sum(1 for _, p in sets.get('shell', []) if any(e == plates.WHITE for o in p.obs for *_, e in o['parts']))
    purge = PURGE_G * two
    print(f'filament (estimate, solid upper bound): green {green * PETG / 1000:.2f} kg, white {white * PETG / 1000:.2f}'
          f' kg, purge {purge / 1000:.2f} kg ({PURGE_G:.0f} g per two-colour shell plate, {two} of them); '
          f'print time (estimate): {(green + white) / PRINT_CM3_PER_H + SWAP_H * two:.0f} h '
          f'({(green + white) / PRINT_CM3_PER_H:.0f} h printing at {PRINT_CM3_PER_H:.0f} cm3/h, '
          f'{SWAP_H * two:.0f} h of colour changes)')


def piece_jobs(outs, arts, ceil, liner, mount):
    """Every piece of the cut (outs, from cut()) as make() builds it, in cut order: [(make()'s arguments, held)],
    each built in its run's direction with its run's posts and its caps."""
    jobs = []
    for o in outs:
        nrm = normals(o['pts'])
        for r, run in enumerate(o['runs'], 1):
            order, back = build_order(run, nrm, r == len(o['runs']))
            pieces = [(p['id'], *piece_line(o['pts'], nrm, p['a'], p['b'], back)) for p, _ in order]
            for (p, caps), (pid, line, origin), posts in zip(order, pieces, run_posts(pieces, arts, ceil)):
                jobs.append(((pid, line, origin, posts, arts, p['tucks'], caps, False, liner, mount), p['held']))
    return jobs


def main():
    stem.check_section()   # the fixed section, before any piece is built on it
    if '--test' in sys.argv:   # the straight 150 mm test piece, both ends open
        line = stem.straight(150, 2.0)
        made = [make('test', line, (0.0, 0.0), stem.post_plan(line.L, -1)[0], [], caps=('open', 'open'))
                | {'held': None}]
        print(f'test: {made[0]["len"]:.0f} mm, liner {made[0]["liner"]}, mount {made[0]["mount"]}, '
              f'{made[0]["posts"]} posts, {made[0]["clips"]} clips, fits a plate')
        return
    design, route, room = load()
    route_data.write(route)   # route.json, the file's one writer
    arts, ceil = route['art'], room['ceiling']['height']
    liner, mount = stem.options()   # read once here and passed to every worker, so they all build the same option
    outs = cut(design, arts)
    for o in outs:
        if o['fork']:
            print(f'Out {o["out"]} forks from Out {o["fork"][0]}: stem starts {o["bare"] * STEP * 1000:.0f} mm along '
                  '(cut and butt)')
    jobs = piece_jobs(outs, arts, ceil, liner, mount)
    with ProcessPoolExecutor(os.cpu_count() or 2) as pool:   # one piece per core; a failure stops the run
        made = [m | {'held': held} for m, held in zip(pool.map(make_job, [j for j, _ in jobs]), [h for _, h in jobs])]
    made.sort(key=lambda m: [int(x) for x in m['id'].split('.')])
    clear_stale({m['id']: m['parts'] for m in made} | {'test': stem.parts(liner, mount)})   # keep the test piece
    lens = [m['len'] for m in made]
    print(f'{len(made)} pieces (liner {liner}, mount {mount}), {min(lens):.0f}-{max(lens):.0f} mm, '
          f'{sum(m["posts"] for m in made)} posts, {sum(m["clips"] for m in made)} clips, '
          f'{sum(len(m["knobs"]) for m in made)} knobs ({sum(1 for m in made if not m["knobs"])} pieces without), '
          f'least green over the inside {min(m["cover"] for m in made):.2f} mm')
    held = [f'{m["id"]} ({m["held"]})' for m in made if m['held']]
    if held:
        print('held back to size on the wall:', ', '.join(held))
    full = '--check' not in sys.argv
    if full:
        export({m['id']: m['parts'] for m in made}, '--changed' in sys.argv)
    sets = plate_sets(made, full)
    for kind, ps in sets.items():
        print(f'{kind} plates: {len(ps)} ({sum(1 for n, _ in ps if n.endswith("_held"))} held, printed last)'
              + (f' in {os.path.relpath(PLATES, ROOT)}' if full else ' (counted from the build data)'))
    if full:
        estimate(made, sets)


if __name__ == '__main__':
    main()
