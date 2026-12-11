"""The H2S's plates: the bed, the prime tower's corner and the one packer every plate (test plate and vine) uses.

An object is {'name', 'parts': [(name, verts, tris, extruder)]}; packing turns it flat (about z) and gives it 'xy',
the front-left corner threemf.write() moves it to.
"""
import math
import sys

import stem

BED = (5.0, 5.0, 335.0, 315.0)          # the H2S's 340 x 320 bed, 5 mm kept clear round the edge
KEEP_OUT = (285.0, 265.0, 335.0, 315.0)  # back right: room for the prime tower (it can be dragged in Bambu Studio)
GAP = 8.0                               # between objects on the plate
GREEN, WHITE = 1, 2                     # extruders


def turn_flat(ob):
    """Turn the object about z to its smallest footprint that fits the bed (1-degree steps, long side along x);
    returns its size (w, d)."""
    pts = stem.hull([(v[0], v[1]) for _, vs, _, _ in ob['parts'] for v in vs])
    best = None
    for k in range(180):
        t = math.radians(k)
        c, s = math.cos(t), math.sin(t)
        xs = [x * c - y * s for x, y in pts]
        ys = [x * s + y * c for x, y in pts]
        w, d = max(xs) - min(xs), max(ys) - min(ys)
        if w < d:
            continue
        key = (w > BED[2] - BED[0] or d > BED[3] - BED[1], w * d)
        if best is None or key < best[0]:
            best = (key, k, w, d)
    t = math.radians(best[1])
    c, s = math.cos(t), math.sin(t)
    ob['parts'] = [(n, [(x * c - y * s, x * s + y * c, z) for x, y, z in vs], ts, e) for n, vs, ts, e in ob['parts']]
    return best[2], best[3]


class Plate:
    """Shelves from the front left, each as deep as its first (deepest) object, clear of the prime tower corner."""

    def __init__(self):
        self.obs, self.shelves, self.top = [], [], BED[1]   # shelves: [y, depth, next x]

    def copy(self):
        p = Plate()
        p.obs, p.shelves, p.top = list(self.obs), [list(sh) for sh in self.shelves], self.top
        return p

    @staticmethod
    def right_end(y, d):
        return KEEP_OUT[0] - GAP if y + d > KEEP_OUT[1] - GAP else BED[2]

    def place(self, ob, w, d):
        """Put the object on the plate if it fits: True if it did."""
        for sh in self.shelves:
            if d <= sh[1] and sh[2] + w <= self.right_end(sh[0], sh[1]):
                ob['xy'] = (sh[2], sh[0])
                sh[2] += w + GAP
                self.obs.append(ob)
                return True
        if self.top + d <= BED[3] and BED[0] + w <= self.right_end(self.top, d):
            self.shelves.append([self.top, d, BED[0] + w + GAP])
            ob['xy'] = (BED[0], self.top)
            self.top += d + GAP
            self.obs.append(ob)
            return True
        return False


def pack(obs, extra=None):
    """Pack the objects onto as few plates as it can (deepest first, first plate with room): the plates, each a
    Plate. extra(objects on a plate): one more object that plate must hold (a shell plate's plugs), or None; an
    object only goes on a plate if that plate's extra still fits with it, and each plate's extra is placed last.
    Stops if an object (with its extra) won't fit an empty plate."""
    sizes = {id(o): turn_flat(o) for o in obs}

    def fits(p, o):
        trial = p.copy()
        if not trial.place(o, *sizes[id(o)]):
            return False
        return extra is None or add(trial, extra(trial.obs))

    plates = []
    for o in sorted(obs, key=lambda o: -sizes[id(o)][1]):
        p = next((p for p in plates if fits(p, o)), None)
        if p is None:
            p = Plate()
            if not fits(p, o):
                w, d = sizes[id(o)]
                sys.exit(f'{o["name"]} ({w:.0f} x {d:.0f} mm) does not fit an empty plate'
                         + (' with its extra' if extra else ''))
            plates.append(p)
        p.place(o, *sizes[id(o)])
    if extra:
        for p in plates:
            if not add(p, extra(list(p.obs))):   # fits() proved it fits after the plate's last object
                sys.exit('a plate lost the room for its extra')
    return plates


def add(plate, ob):
    """Put one more object on a packed plate (turned flat): True if it fit."""
    return plate.place(ob, *turn_flat(ob))


def plugs(n, name='plugs'):
    """n green plugs (one per post) in rows of 6, as one object."""
    d, h = stem.PLUG
    seg, verts, tris = 32, [], []
    for k in range(n):
        cx, cy = (k % 6) * (d + 3), (k // 6) * (d + 3)
        b = len(verts)
        for z in (0.0, h):
            verts += [(cx + d / 2 * math.cos(2 * math.pi * i / seg), cy + d / 2 * math.sin(2 * math.pi * i / seg), z)
                      for i in range(seg)]
        verts += [(cx, cy, 0.0), (cx, cy, h)]
        c0, c1 = b + 2 * seg, b + 2 * seg + 1
        for i in range(seg):
            j = (i + 1) % seg
            tris += [(b + i, b + j, b + seg + j), (b + i, b + seg + j, b + seg + i),   # side, outward
                     (c0, b + j, b + i), (c1, b + seg + i, b + seg + j)]               # bottom, top
    return {'name': f'{name} x{n}', 'parts': [(name, verts, tris, GREEN)]}
