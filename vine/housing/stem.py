"""The stem's shape, two-material version for the H2S (27 Nov, h2s-rethink PLAN section 2): a green bark shell with
a fused white lining, the strip hung on edge on a separate white carrier, glowing onto the wall through 3 mm slits on
both sides. make_pieces.py calls build() for every piece and writes the result as OpenSCAD data; stem.scad turns that
data into the parts (green, white, carrier, plug).

Cross-section axes: y across the stem on the wall (- is the near side the LEDs face, + the far side), z out from the
wall. A section point (y, z) at distance s lands at C(s) + y * N(s), height z, where N is the centre line's left-hand
normal on the wall as seen from the room.

The section (1-new-cross-section.png in the plan):
- The core: a fixed superellipse, HALF either side at the lip plane (z = WALL_GAP, upright there) and TOP high. The
  bark is laid on top of it, never below, so everything white or hollow inside stays at least GREEN from the outside.
- The lips are flat at z = WALL_GAP, |y| LIP[0]..HALF: white underneath out to where the lining meets them (LIP_IN),
  GREEN of green tip beyond, the same cover as everywhere else. Under them the 3 mm
  slits let the glow out onto the wall; the bottom is open between the lips. No chamfer.
- Near side: a white wall up to NEAR_ROOF[0], then a straight sloped white roof up to the strip's pocket.
- Far side: a white wall and a curved white roof (the core's own curve, then a circle) to the pocket.
- The strip's top edge sits in a green pocket; the carrier's barb snaps into a groove in the pocket's far wall.
- The white lining is LINING thick; at the top of the near roof it runs out against the GREEN limit.
Everything inside is the same along the whole stem and on every piece, so the lining, pocket and carrier line up at
every joint; only the bark varies, and it eases to the shared END_SHAPE over the last END mm of each end.

Nailing (no tabs): slim green posts under the lips (POST_LEN along the stem), one near each piece end and more between
so none is over POST_EVERY apart, alternating sides along a run. A panel pin goes down through a bark knot (the boss),
the lip and the post into the wall; its head sits in the boss's recess under a green plug pressed in flush. The lip's
white stops at the lining, so the pin goes through green only.

Options (PR 2, 1 Dec; OPTION below is the one switch, build() and make_pieces.py take it from there):
- liner 'lining' (A, above) or 'carrier' (B): a one-colour green shell (no purge, no colour swaps) with the lining's
  room left as air, and two loose white wings, near and far, in that room (WING_GAP clear of the green). Under the
  lips, where A's lining has its white lip, B's green fills the room's bottom up to LIP[1] (AOUT_B): a green ledge
  each wing stands on, WING_GAP above it. The wings can't grow from the carrier instead: the carrier is on the
  tape (+y) side, the near wing on the LED side, and the only way across under the strip is the near chamber's
  light path. The far wing stops where its roof leans past WING_LEAN, so it prints without supports.
- mount 'pins' (above) or 'clips': no posts, pins or plugs; a green clip per post station is nailed to the wall first
  (one nail through its base) and the stem snaps down into it: two arms hug the bark and hook over it. Each clip is
  made for its own station (it follows that bit of bark), so they go up in order. Clip and wing sizes are estimates
  until the test print.
"""
import bisect
import itertools
import math
import random
import zlib

# ---------- the section (mm) ----------
WALL_GAP = 3.0     # the lip plane: the light slits are the 3 mm between the wall and the flat lips
HALF = 10.0        # the core's half-width at the lip plane = the lip tips
TOP = 20.5         # the core's top, off the wall
EXP = 2.5          # the core's superellipse exponent
GREEN = 2.4        # least green between anything white or hollow inside and the outside (light-tight)
LINING = 1.2       # the white lining
BARK = 0.5         # bark over the core on a plain stretch: 0 at the lip tips, rising over the first BARK_RISE mm up
BARK_RISE = 3.0
END = 15.0         # over the last 15 mm each end eases to the shared end shape
N_T = 160          # points round the outside

STRIP = (-1.3, 1.2, 5.5, 17.5)      # the strip on edge (y0, y1, z0, z1); LEDs face -y, tape side +y on the carrier
POCKET = (-1.45, 2.55, 17.7)        # the green pocket over the strip's top edge: y0, y1, top (0.15 clear all round)
NEAR_ROOF = (7.0, 16.0)             # near side: upright wall to z 7, then a straight roof to the pocket at z 16
FAR_ROOF = 13.5                     # far side: the curved roof meets the pocket's far wall at this z
GROOVE = (3.2, 15.3, 17.2)          # the roof groove the barb snaps into: out to y, z0, z1
LIP = (6.4, 4.2)                    # open bottom |y| < 6.4; the lip's white underside goes up to 4.2
CUT = 2.9                           # cutters start here, just under the lip plane

# The carrier (white, printed on its own): a web the strip's tape sticks to, a barb that snaps into the groove, and
# on stretches where a power lead runs, a wire tube on its back (45-degree underside, so it prints without support).
WEB = (1.2, 2.4, 17.55)             # y0 (against the strip's tape), y1, top
BARB = (3.0, 15.45, 16.25, 17.05)   # out to y; flat catch at z 15.45, upright to 16.25, ramp back to the web at 17.05
TUBE = ((2.4, STRIP[2]), (5.2, 8.3), (5.2, 11.0), (2.4, 11.0))
TUBE_HOLE = ((3.0, 7.0), (4.6, 8.6), (4.6, 10.4), (3.0, 10.4))   # 1.6 x about 3 mm for the lead
CARRIER_GAP = 0.15                  # carrier ends short of a cap; half this short of a joint

# ---------- posts, pins, plugs, fences, caps ----------
POST_IN = 7.0        # post centre from a piece's end
POST_EVERY = 150.0   # most between posts in a piece
POST_LEN = 3.0       # along the stem
POST_Y = (7.0, 10.9) # across (|y|), from the wall up to the lip
PIN_Y = 8.7          # the pin's axis (|y|): 0.4 mm of green between its hole and the lining (the plan said about 8.3)
BORE = 1.4           # pin hole (panel pin about 1.25 x 40 mm)
RECESS = 3.3         # the head's recess in the knot
HEAD = 0.5           # the pin head's thickness
PLUG = (3.2, 2.0)    # the green plug: diameter, height (on the head, flush with the knot's top)
BOSS_R = 2.4         # the knot round the pin
FENCE_Y, FENCE_W, FENCE_GAP = 8.2, 1.2, 0.25   # snap-off fences under both lips: centre |y|, width, gap below the lip
NECK = (0.4, 0.6, 1.0)  # a fence stops 0.4 short of a post and joins it by a neck 0.6 wide, 1.0 high
CAP = 2.4            # green end cap on a free end (a run's start or end)
SLOT = (-1.6, 1.35, 5.35, 17.85)    # an 'open' cap's slot for the strip to pass (y0, y1, z0, z1; at least 0.15 clear). It runs
                                    # 0.15 past the pocket's near wall and top: no plane shared, no sliver left
TUBE_SLOT = 0.2      # an open cap on a piece with the wire tube also passes the tube's lead, this much clear
LABEL_SIZE, LABEL_Y = 1.6, 8.8   # the ID, cut into the near lip's green underside, clear of the near posts
LABEL_DEPTH = 0.4                # mm: how deep the ID is cut

# Knobs (PIECE_PLAN section 3): 0-3 a piece (about 1 in 6 with none), 29 mm in from each end at least, 36 mm apart.
KNOB_IN, KNOB_APART, KNOB_POST = 29.0, 36.0, 20.0
BUD = ((2.8, 4.0), (6.0, 9.0), 0.40)    # height mm, length mm, angular half-width (radians) round the stem
KNOT = ((6.5, 9.0), (13.0, 19.0), 0.75)
LEAN = {'led': 0.25 * math.pi, 'top': 0.5 * math.pi, 'strip': 0.75 * math.pi}
THICKEN = 0.9      # mm at most, over about a quarter of the piece

# ---------- the options: what every piece is made as ----------
# The one place that decides it: build(), build_carrier(), parts() and make_pieces.py all read OPTION; test_plate.py
# passes its own liner/mount per piece to show the options side by side.
LINERS = ('lining', 'carrier')  # 'lining' (A): the white lining fused inside the green (two colours: purge, swaps)
#                                 'carrier' (B): a one-colour green shell with two loose white wings slid in its lining
#                                 room (no purge, no colour swaps); the strip carrier is the same in both
MOUNTS = ('pins', 'clips')      # 'pins': posts, panel pins through knots, green plugs over the heads
#                                 'clips': green clips nailed to the wall first, then the stem snaps on (no posts)
OPTION = {'liner': 'lining', 'mount': 'pins'}

# B's wings: the lining's room less WING_GAP all round (all estimates, for the test print to settle)
WING_GAP = 0.15      # clear of the green on every side
FOOT_MIN = 0.5      # a wing's flat foot is wider than this, so it stands on its ledge, not on a point
WING_LEAN = 45.0     # the far wing stops this far (degrees) up the far roof's circle: past it, printed foot-down, its
                     # underside would overhang more than 45 degrees from upright
WING_MIN = 0.6       # the wings' least thickness (two lines of a 0.4 mm nozzle less a little)

# The clips (all estimates, for the test print to settle): a green C on the wall, nailed through its base, whose two
# arms run up the stem's outside CLIP_GAP clear and hook HOOK over it where the stem narrows above its widest point;
# 45-degree lead-ins on top let the stem push the arms apart as it goes on. Pads under the lips hold it off the wall.
CLIP_LEN = 6.0       # along the stem (it shades the slits over this length)
CLIP_GAP = 0.1       # clear of the stem's bark all round
CLIP_ARM = 1.6       # the arms' thickness
CLIP_BASE = 1.2      # the base on the wall, under the stem's open bottom (the nail head sits on it)
PAD_IN = 7.0         # the pads under the lips start this far out (|y|); the base between is CLIP_BASE thick
HOOK = 0.5           # how far each hook reaches in over the stem (and how far each arm springs out going on)
CLIP_RAYS = 4        # rays (clip_room) per step of the stem's outline
CLIP_CHORD = 0.15    # the longest straight run of an arm's inner face between rays (shorter where it bends)
CLIP_REACH = math.hypot(CLIP_GAP, CLIP_CHORD / 2) + 0.005   # each ray stops this far past every stem point
CLIP_APART = 3.0     # between a piece's clips laid side by side on the plate


def need(ok, why):
    """Stop with why unless ok: the section and piece checks (a raise, so they still run under python -O)."""
    if not ok:
        raise ValueError(why)


def options(liner=None, mount=None):
    """(liner, mount): each as given, else OPTION's."""
    liner = OPTION['liner'] if liner is None else liner
    mount = OPTION['mount'] if mount is None else mount
    need(liner in LINERS, f'liner must be one of {LINERS}, not {liner!r}')
    need(mount in MOUNTS, f'mount must be one of {MOUNTS}, not {mount!r}')
    return liner, mount


def parts(liner=None, mount=None):
    """stem.scad's parts for each piece under these options (the pins' plug is one shared part, not per piece)."""
    liner, mount = options(liner, mount)
    return (('green', 'white', 'carrier') if liner == 'lining' else ('green', 'carrier', 'wing')) + \
        (('clips',) if mount == 'clips' else ())


def smooth(u):
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def ease(s, L):
    """0 at both ends, 1 from END mm in: everything that varies is scaled by this."""
    return smooth(min(s / END, (L - s) / END))


def window(x, half):
    """cos^2 bump: 1 at 0, 0 from +-half out."""
    return math.cos(math.pi / 2 * x / half) ** 2 if abs(x) < half else 0.0


def seed_of(pid):
    return zlib.crc32(pid.encode())


# ---------- 2D helpers ----------
def seg_dist(p, a, b):
    dx, dz = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dz * dz
    u = 0.0 if l2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dz) / l2))
    return math.hypot(p[0] - a[0] - u * dx, p[1] - a[1] - u * dz)


def line_dist(p, pts, closed=False):
    segs = zip(pts, pts[1:] + pts[:1]) if closed else zip(pts, pts[1:])
    return min(seg_dist(p, a, b) for a, b in segs)


def inside(p, poly):
    y, z = p
    c = False
    for (y0, z0), (y1, z1) in zip(poly, poly[1:] + poly[:1]):
        if (z0 > z) != (z1 > z) and y < y0 + (y1 - y0) * (z - z0) / (z1 - z0):
            c = not c
    return c


def hull(pts):
    """Convex hull, anticlockwise."""
    pts = sorted(set(pts))

    def turn(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p in pts:
        while len(lo) >= 2 and turn(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(up) >= 2 and turn(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]


def clip(subject, conv):
    """Sutherland-Hodgman: subject polygon clipped to the convex polygon conv (anticlockwise)."""
    out = subject
    for a, b in zip(conv, conv[1:] + conv[:1]):
        ex, ey = b[0] - a[0], b[1] - a[1]
        inp, out = out, []
        for p, q in zip(inp[-1:] + inp[:-1], inp):
            sp = ex * (p[1] - a[1]) - ey * (p[0] - a[0])
            sq = ex * (q[1] - a[1]) - ey * (q[0] - a[0])
            if (sp < 0) != (sq < 0):
                f = sp / (sp - sq)
                out.append((p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f))
            if sq >= 0:
                out.append(q)
    return tidy(out)


def tidy(poly, eps=1e-4):
    out = []
    for p in poly:
        if not out or math.dist(p, out[-1]) > eps:
            out.append(p)
    while len(out) > 1 and math.dist(out[0], out[-1]) <= eps:
        out.pop()
    return out


def segs_cross(a, b, c, d):
    """True if segments ab and cd cross or touch."""
    def cr(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    if (max(a[0], b[0]) < min(c[0], d[0]) or max(c[0], d[0]) < min(a[0], b[0]) or
            max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1])):
        return False
    return cr(a, b, c) * cr(a, b, d) <= 0 and cr(c, d, a) * cr(c, d, b) <= 0


def simple(poly):
    """True if no two non-neighbouring edges of the polygon cross or touch."""
    n = len(poly)
    e = list(zip(poly, poly[1:] + poly[:1]))
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if segs_cross(*e[i], *e[j]):
                return False
    return True


def poly_gap(a, b):
    """Least distance between two polygons' outlines (0 if they cross)."""
    return min(min(line_dist(p, b, True) for p in a), min(line_dist(p, a, True) for p in b))


def edge_pts(pts, closed=True, step=0.25):
    """Points every step mm or less along an outline (closed) or a line."""
    out = []
    for a, b in zip(pts, pts[1:] + pts[:1] if closed else pts[1:]):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n)]
    return out if closed else out + pts[-1:]


# ---------- the core and its insets ----------
def core_pt(t):
    """The core at t: t = 0 is the far lip tip (HALF, WALL_GAP), pi the near one, round over the top."""
    c, s = math.cos(t), math.sin(t)
    return HALF * math.copysign(abs(c) ** (2 / EXP), c), WALL_GAP + (TOP - WALL_GAP) * abs(s) ** (2 / EXP)


def core_frame(t):
    """(point, outward unit normal) on the core at t."""
    if t <= 0:
        return core_pt(0.0), (1.0, 0.0)
    if t >= math.pi:
        return core_pt(math.pi), (-1.0, 0.0)
    a, b = core_pt(max(0.0, t - 1e-6)), core_pt(min(math.pi, t + 1e-6))
    dy, dz = b[0] - a[0], b[1] - a[1]
    m = math.hypot(dy, dz)
    return core_pt(t), (dz / m, -dy / m)


def inset(t, d):
    (y, z), (ny, nz) = core_frame(t)
    return y - d * ny, z - d * nz


CORE = [core_pt(math.pi * k / 360) for k in range(361)]   # far tip, over the top, near tip
CORE_RIGHT = CORE[:181]
CORE_LEFT = CORE[180:]


def depth_in(p):
    """How far p is inside the core (negative outside), measured to the curved outside only."""
    d = line_dist(p, CORE_RIGHT if p[0] >= 0 else CORE_LEFT)
    if abs(p[0]) < 1.5:
        d = min(d, line_dist(p, CORE[150:211]))
    return d if inside(p, CORE) else -d


def solve(f, a, b, n=50):
    """x in [a, b] where f changes sign (bisection)."""
    fa = f(a)
    for _ in range(n):
        m = (a + b) / 2
        fm = f(m)
        if (fm > 0) == (fa > 0):
            a, fa = m, fm
        else:
            b = m
    return (a + b) / 2


def arc_ts(t0, t1, step=0.4):
    """Core parameters from t0 to t1, about step mm apart along the core (both ends included)."""
    n = max(2, math.ceil(math.dist(core_pt(t0), core_pt(t1)) / step * 1.3))
    pts = [t0 + (t1 - t0) * k / n for k in range(n + 1)]
    return pts


def section():
    """Work out the fixed inner section once: the polygons and the numbers the checks need."""
    gl = GREEN + LINING
    # near side: the wall (the core inset by GREEN + LINING) up to NEAR_ROOF[0], then the straight roof
    t1 = solve(lambda t: inset(t, gl)[1] - NEAR_ROOF[0], math.pi / 2, math.pi)
    p1 = inset(t1, gl)
    pn = (POCKET[0], NEAR_ROOF[1])
    need(depth_in(pn) >= gl, 'the near roof leaves the core')
    dy, dz = pn[0] - p1[0], pn[1] - p1[1]
    m = math.hypot(dy, dz)
    dy, dz = dy / m, dz / m
    nc = (-dz, dy)                                   # the roof's outward normal (up and out)
    # far side: the biggest circle, flat on top at (POCKET[1], FAR_ROOF), that stays inside the inset core
    angles = [math.pi / 2 - math.pi * k / 120 for k in range(121)]

    def circle_room(r):
        c = (POCKET[1], FAR_ROOF - r)
        return min(depth_in((c[0] + r * math.cos(a), c[1] + r * math.sin(a))) for a in angles) - gl
    r = solve(circle_room, 0.3, 8.0, 27) - 0.001   # 27 halvings: r to 1e-7 mm
    cc = (POCKET[1], FAR_ROOF - r)
    a_t = min(angles, key=lambda a: depth_in((cc[0] + r * math.cos(a), cc[1] + r * math.sin(a))))
    tp = (cc[0] + r * math.cos(a_t), cc[1] + r * math.sin(a_t))
    t_t = min((math.pi / 2 * k / 2000 for k in range(2001)), key=lambda t: math.dist(inset(t, gl), tp))
    circ = [math.pi / 2 + (a_t - math.pi / 2) * k / 24 for k in range(25)]
    tb_near = solve(lambda t: inset(t, GREEN)[1] - LIP[1], math.pi / 2, math.pi)
    tb_far = solve(lambda t: inset(t, GREEN)[1] - LIP[1], 0.0, math.pi / 2)

    # the air inside (chambers, pocket, groove), from the near slit round to the far one
    air = ([(-LIP[0], CUT)] + [inset(t, gl) for t in arc_ts(math.pi, t1)] + [pn, (POCKET[0], POCKET[2]),
           (POCKET[1], POCKET[2]), (POCKET[1], GROOVE[2]), (GROOVE[0], GROOVE[2]), (GROOVE[0], GROOVE[1]),
           (POCKET[1], GROOVE[1])] +
           [(cc[0] + r * math.cos(a), cc[1] + r * math.sin(a)) for a in circ] +
           [inset(t, gl) for t in arc_ts(t_t, 0.0)][1:] + [(LIP[0], CUT)])
    # the white lining's outside plus the air (what the green is cut by), clipped to GREEN inside the core
    rl = r + LINING
    ang0, ang1 = math.atan2(*reversed(core_frame(t1)[1])), math.atan2(nc[1], nc[0])
    q1 = (p1[0] + LINING * nc[0], p1[1] + LINING * nc[1])
    qe_z = q1[1] + (POCKET[0] - q1[0]) * dz / dy
    need(qe_z > POCKET[2], 'the near roof lining must run out above the pocket')
    lo, hi = inset(tb_near, GREEN), inset(tb_far, GREEN)            # where the lining meets the lips' underside
    mid = ([inset(t, GREEN) for t in arc_ts(tb_near, t1)] +
           [(p1[0] + LINING * math.cos(ang0 + (ang1 - ang0) * k / 8),
              p1[1] + LINING * math.sin(ang0 + (ang1 - ang0) * k / 8)) for k in range(1, 9)] +
            [(POCKET[0], qe_z), (POCKET[0], POCKET[2]), (POCKET[1], POCKET[2]), (POCKET[1], GROOVE[2]),
             (GROOVE[0], GROOVE[2]), (GROOVE[0], GROOVE[1]), (POCKET[1], GROOVE[1])] +
            [(cc[0] + rl * math.cos(a), cc[1] + rl * math.sin(a)) for a in circ] +
            [inset(t, GREEN) for t in arc_ts(t_t, tb_far)][1:])
    keep = hull([inset(math.pi * k / 400, GREEN) for k in range(401)] +
                [(lo[0], CUT), (hi[0], CUT)])
    # the clip leaves slivers between the hull and the curve; specks break CGAL
    aout = tidy(clip(tidy([(lo[0], CUT)] + mid + [(hi[0], CUT)]), keep), 0.05)
    # B: the same, but the room's bottom under the lips (A's white lip, below LIP[1]) is green: a ledge each side for
    # a wing to stand on (the room's inner wall up to LIP[1], then flat across to its outer wall, which on the far
    # side is the hull's straight line by then, so the crossing is found on AOUT itself)
    def at_lip(lo_t, hi_t):
        return inset(solve(lambda t: inset(t, gl)[1] - LIP[1], lo_t, hi_t), gl)

    def wall_at_lip(sign):
        ys = [a[0] + (b[0] - a[0]) * (LIP[1] - a[1]) / (b[1] - a[1]) for a, b in zip(aout, aout[1:] + aout[:1])
              if (a[1] - LIP[1]) * (b[1] - LIP[1]) < 0]
        return (max(ys, key=lambda y: sign * y), LIP[1])

    ledge_near = ([(-LIP[0], CUT)] + [inset(t, gl) for t in arc_ts(math.pi, t1) if inset(t, gl)[1] < LIP[1] - 0.01] +
                  [at_lip(math.pi / 2, math.pi), wall_at_lip(-1)])
    ledge_far = ([wall_at_lip(1), at_lip(0.0, math.pi / 2)] +
                 [inset(t, gl) for t in arc_ts(t_t, 0.0) if inset(t, gl)[1] < LIP[1] - 0.01] + [(LIP[0], CUT)])
    # (the room's own wall points within 0.05 of the ledge would be tidied in place of the ledge's corner)
    aout_b = tidy(clip(tidy(ledge_near + [p for p in mid if p[1] > LIP[1] + 0.05] + ledge_far), keep), 0.05)
    air = tidy(air)
    white = [(y, WALL_GAP if z == CUT else z) for y, z in aout]     # the white part stops at the lip plane
    lip_in = abs(lo[0])
    near_post = clip(aout, [(-lip_in, -10.0), (lip_in, -10.0), (lip_in, 40.0), (-lip_in, 40.0)])

    # B (liner 'carrier'): the lining's room as two loose white wings, each WING_GAP clear of the green (the same
    # lines as the lining's outside, WING_GAP further in), standing WING_GAP above the green ledges
    g, g2 = WING_GAP, GREEN + WING_GAP
    keep2 = hull([inset(math.pi * k / 400, g2) for k in range(401)] + [(g2 - HALF, 0.0), (HALF - g2, 0.0)])
    qw = (p1[0] + (LINING - g) * nc[0], p1[1] + (LINING - g) * nc[1])
    yw = POCKET[0] - g                               # the near wing stops g short of the pocket's near wall
    near_out = ([inset(t, g2) for t in arc_ts(math.pi, t1)] +
                [(p1[0] + (LINING - g) * math.cos(ang0 + (ang1 - ang0) * k / 8),
                  p1[1] + (LINING - g) * math.sin(ang0 + (ang1 - ang0) * k / 8)) for k in range(1, 9)] +
                [(yw, qw[1] + (yw - qw[0]) * dz / dy)])
    near_in = [(yw, p1[1] + (yw - p1[0]) * dz / dy)] + [inset(t, gl) for t in arc_ts(t1, math.pi)]
    a_end = math.radians(WING_LEAN)
    need(a_t < a_end, 'the far wing has no curved roof to stand up')

    def arc(rr, a0, a1, n=16):
        return [(cc[0] + rr * math.cos(a0 + (a1 - a0) * k / n), cc[1] + rr * math.sin(a0 + (a1 - a0) * k / n))
                for k in range(n + 1)]
    far_out = [inset(t, g2) for t in arc_ts(0.0, t_t)] + arc(rl - g, a_t, a_end)
    far_in = arc(r, a_end, a_t) + [inset(t, gl) for t in arc_ts(t_t, 0.0)][1:]
    sides = ((near_out, near_in), (far_out, far_in))
    zf = LIP[1] + g
    wings = [tidy(clip(clip(tidy(o + i), keep2), [(-20.0, zf), (20.0, zf), (20.0, 40.0), (-20.0, 40.0)]), 0.05)
             for o, i in sides]
    return {'air': air, 'aout': aout, 'aout_b': aout_b, 'white': white, 'near_post': near_post, 'lip_in': lip_in, 'far_r': r,
            'near_roof_deg': math.degrees(math.atan2(dz, dy)), 'wings': wings, 'wing_sides': sides}


SEC = section()
AIR, AOUT, WHITE, LIP_IN, WINGS = SEC['air'], SEC['aout'], SEC['white'], SEC['lip_in'], SEC['wings']
AOUT_B = SEC['aout_b']   # liner B: what the one-colour green is cut by (AOUT with green ledges under the lips)

CARRIER = [(WEB[0], STRIP[2]), (WEB[1], STRIP[2]), (WEB[1], BARB[1]), (BARB[0], BARB[1]), (BARB[0], BARB[2]),
           (WEB[1], BARB[3]), (WEB[1], WEB[2]), (WEB[0], WEB[2])]
CARRIER_TUBE = CARRIER[:2] + list(TUBE[1:]) + CARRIER[2:]


def recess_z():
    """The lowest the pin's head (the recess's floor) can sit with GREEN between the recess and anything inside."""
    for k in range(80, 200):
        z = k / 10
        rect = [(PIN_Y - RECESS / 2, z), (PIN_Y + RECESS / 2, z), (PIN_Y + RECESS / 2, 40.0), (PIN_Y - RECESS / 2, 40.0)]
        if all(poly_gap([(sg * y, zz) for y, zz in rect], AOUT) >= GREEN for sg in (-1, 1)):
            return z
    raise AssertionError('no room for the pin head')


RECESS_Z = recess_z()
BOSS_TOP = RECESS_Z + HEAD + PLUG[1]


def wing_seated(wings=None):
    """True if each wing has a real flat foot (the edges along its lowest z, together more than FOOT_MIN long, not a
    point or two corners far apart) and every point of it has green just under it, WING_GAP down: inside the core and
    outside B's room (0.02 mm of slack: the curved wall the foot's inner corner follows leans in a hair over the
    ledge's)."""
    for w in WINGS if wings is None else wings:
        z0 = min(z for y, z in w)
        edges = [(a, b) for a, b in zip(w, w[1:] + w[:1]) if max(a[1], b[1]) <= z0 + 1e-6]   # lying flat along z0
        if sum(math.dist(a, b) for a, b in edges) <= FOOT_MIN:
            return False
        foot = [p for a, b in edges for p in edge_pts([a, b], closed=False, step=0.1)]
        for y, z in foot:
            p = (y, z - WING_GAP - 0.05)
            if not inside(p, CORE) or (inside(p, AOUT_B) and line_dist(p, AOUT_B, True) > 0.02):
                return False
    return True


def check_section():
    """The fixed section's own checks (the bark is checked piece by piece in build()). Returns its numbers."""
    for name, p in (('air', AIR), ('lining+air', AOUT), ('B room+air', AOUT_B), ('white', WHITE),
                    ('carrier', CARRIER_TUBE)):
        need(len(p) > 3 and simple(p), f'the {name} outline crosses itself')
    cover = min(depth_in(p) for p in AOUT if p[1] >= WALL_GAP)       # the lip tips included
    tip = HALF - max(abs(y) for y, z in WHITE if z <= LIP[1] + 0.05)  # sideways through the lip tips (upright at HALF)
    need(cover >= GREEN - 1e-3, f'only {cover:.2f} mm of green over the lining')
    need(tip >= GREEN - 1e-2, f'only {tip:.2f} mm of green at the lip tips')
    for name, room in (('the lining', AOUT), ("B's room", AOUT_B)):
        need(all(inside(p, room) or line_dist(p, room, True) < 1e-6 for p in AIR), f'the air pokes out of {name}')
    strip = [(STRIP[0], STRIP[2]), (STRIP[1], STRIP[2]), (STRIP[1], STRIP[3]), (STRIP[0], STRIP[3])]
    for name, p in (('strip', strip), ('carrier', CARRIER_TUBE)):
        need(all(inside(q, AIR) for q in p), f'the {name} hits the stem')
    bore = [(PIN_Y - BORE / 2, 0.0), (PIN_Y + BORE / 2, 0.0), (PIN_Y + BORE / 2, RECESS_Z), (PIN_Y - BORE / 2, RECESS_Z)]
    pin_gap = min(poly_gap([(sg * y, z) for y, z in bore], SEC['near_post']) for sg in (-1, 1))
    need(pin_gap >= 0.4 - 1e-3, f'only {pin_gap:.2f} mm between a pin and the lining')
    thin = min(line_dist(p, AOUT, True) for p in AIR if LIP[1] + 0.5 < p[1] < 14.0)   # the lining on walls/roofs

    # B: the wings fill the room WING_GAP clear of the green and leave the air (strip, carrier) alone
    for name, w in zip(('near wing', 'far wing'), WINGS):
        need(len(w) > 3 and simple(w), f'the {name} outline crosses itself')
    edge = [p for w in WINGS for p in edge_pts(w)]
    need(all(inside(p, AOUT_B) or line_dist(p, AOUT_B, True) < 1e-6 for p in edge), "a wing pokes out of B's room")
    need(not any(inside(p, AIR) and line_dist(p, AIR, True) > 1e-6 for p in edge), 'a wing pokes into the air')
    wing_gap = min(line_dist(p, AOUT_B, True) for p in edge)
    need(wing_gap >= WING_GAP - 1e-2, f'a wing is only {wing_gap:.3f} mm from the green')   # 0.01: the curves' chords
    wing_seat = wing_seated()
    need(wing_seat, 'a wing has no green ledge under its foot')
    wing_strip = min(poly_gap(w, strip) for w in WINGS)
    need(wing_strip >= 0.15, f'a wing is only {wing_strip:.2f} mm from the strip')
    wing_carrier = min(poly_gap(w, CARRIER_TUBE) for w in WINGS)
    need(wing_carrier >= 0.15, f'a wing is only {wing_carrier:.2f} mm from the carrier')
    wing_min = min(line_dist(p, i) for o, i in SEC['wing_sides'] for p in edge_pts(o, closed=False))
    need(wing_min >= WING_MIN - 1e-3, f'a wing is only {wing_min:.2f} mm thick')

    # the clips: the nail head clear under the stem, and a test clip round the shared end shape on a straight line
    need(CLIP_BASE + HEAD <= WALL_GAP - CLIP_GAP, 'a clip nail head would hit the stem')
    straight = Line([(0.0, 0.0), (100.0, 0.0)], [(0.0, 1.0), (0.0, 1.0)])
    ring, clip_gap = clip_ring(straight, 50.0, lambda s: END_SHAPE)
    return {'cover': cover, 'pin_gap': pin_gap, 'lining_min': thin, 'lip_tip_green': tip,
            'pocket_cover': TOP - POCKET[2], 'far_roof_r': SEC['far_r'], 'near_roof_deg': SEC['near_roof_deg'],
            'recess_z': RECESS_Z, 'boss_top': BOSS_TOP, 'lip_in': LIP_IN,
            'wing_gap': wing_gap, 'wing_seat': wing_seat, 'wing_strip': wing_strip, 'wing_carrier': wing_carrier, 'wing_min': wing_min,
            'clip_gap': clip_gap, 'clip_width': max(y for y, z in ring) - min(y for y, z in ring),
            'clip_height': max(z for y, z in ring)}


# ---------- the outside ----------
def make_grooves(rng, L):
    """Fixed base angles (so they line up across joins), random runs and wander."""
    grooves = []  # (base angle, wander phase, [(s0, s1), ...])
    for j in range(7):
        th = math.pi * (0.16 + 0.68 * j / 6)
        runs, s0 = [], rng.uniform(-20, 25)
        while s0 < L:
            s1 = s0 + rng.uniform(35, 90)
            runs.append((s0, s1))
            s0 = s1 + rng.uniform(8, 25)
        grooves.append((th, rng.uniform(0, 6.28), runs))
    return grooves


def make_knobs(rng, L, post_sides):
    """Seeded knobs: [(centre s, kind, height, length, lean angle)]. post_sides = ((s, side), ...) of the posts, side
    'led' or 'strip', or of the clips, side 'all'; a knob leaning to a side stays KNOB_POST mm from a post (and its
    pin knot) on that side, and from a clip on either side (it may still lean up, over the clip's hooks)."""
    count = rng.choices((0, 1, 2, 3), weights=(1, 1.67, 1.67, 1.67))[0]
    knobs = []
    for _ in range(count):
        for _try in range(60):
            c = rng.uniform(KNOB_IN, L - KNOB_IN)
            if L - 2 * KNOB_IN < 0 or any(abs(c - k[0]) < KNOB_APART for k in knobs):
                continue
            kind = rng.choice(('bud', 'knot'))
            (h0, h1), (l0, l1), _w = BUD if kind == 'bud' else KNOT
            sides = [x for x in LEAN if x == 'top' or all(abs(c - ps) >= KNOB_POST or side not in (x, 'all')
                                                          for ps, side in post_sides)]
            knobs.append((c, kind, rng.uniform(h0, h1), rng.uniform(l0, l1), LEAN[rng.choice(sides)]))
            break
    return sorted(knobs)


# the core under each outline point (a = 0 at the near lip tip, pi at the far one, as the grooves and knobs count)
FRAMES = [core_frame(math.pi * (1 - k / N_T)) for k in range(N_T + 1)]
ARC = [max(1e-6, math.dist(FRAMES[max(0, k - 1)][0], FRAMES[min(N_T, k + 1)][0]) /
           (math.pi / N_T * (min(N_T, k + 1) - max(0, k - 1)))) for k in range(N_T + 1)]


class Shape:
    """One piece's outside, seeded by its ID (the same ID always gives the same piece)."""

    def __init__(self, pid, L, post_sides):
        rng = random.Random(seed_of(pid))
        self.L = L
        self.grooves = make_grooves(rng, L)
        self.knobs = make_knobs(rng, L, post_sides)
        self.thick = (rng.uniform(0, THICKEN), rng.uniform(0.25 * L, 0.75 * L), 0.125 * L)  # mm, centre, half-length

    def outline(self, s):
        """The outside at s: points (y, z) from the near lip tip round over the top to the far one. The bark is laid
        along the core's normal and is never below the core."""
        e = ease(s, self.L)
        T, tc, th_half = self.thick
        tk = e * T * window(s - tc, th_half)
        bumps = []
        for c, kind, H, ln, lean in self.knobs:
            a = e * H * window(s - c, ln / 2)
            if a > 0:
                bumps.append((a, lean, (BUD if kind == 'bud' else KNOT)[2]))
        pts = []
        for k in range(N_T + 1):
            t = math.pi * k / N_T
            (y, z), (ny, nz) = FRAMES[k]
            rise = smooth((z - WALL_GAP) / BARK_RISE)
            side = 0.3 * (1 + math.sin(s / 23 + 1)) if t < math.pi / 2 else 0.3 * (1 + math.sin(s / 17 + 2))
            bark = BARK + e * (abs(math.cos(t)) * side + math.sin(t) * 0.4 * (1 + math.sin(s / 19)) +
                               0.25 * (1 + math.sin(2 * t + s / 30))) + tk
            bark += sum(a * window(t - lean, w) for a, lean, w in bumps)   # knobs only add to the outside
            cut = 0.0
            for th0, ph, runs in self.grooves:
                a = 0.0
                for s0, s1 in runs:
                    if s0 <= s <= s1:
                        a = min(1.0, (s - s0) / 6, (s1 - s) / 6)   # grooves fade in and out
                a = max(a, 1 - e)                                  # every groove runs out to the ends
                if a <= 0:
                    continue
                th = th0 + e * 0.05 * math.sin(s / 11 + ph)        # grooves wander
                w = 0.55 / ARC[k]                                  # ~1.1 mm wide
                dt = abs(t - th)
                if dt < w:
                    depth = 0.8 * (0.45 + 0.55 * math.sin(th))     # shallower on the steep lower sides
                    cut = max(cut, depth * a * 0.5 * (1 + math.cos(math.pi * dt / w)))
            r = max(0.0, rise * (bark - cut))                      # never below the core
            pts.append((y + r * ny, z + r * nz))
        return pts


def green_cover(o):
    """Least green between the lining/air and this outside (one section). Exact, but only the segments that could beat
    the nearest outside point are measured: no point of a segment is nearer than its nearer end less half its length,
    so only segments with an end within the nearest point's distance plus the longest half-segment can win."""
    n = len(o) - 1
    h = max(math.dist(a, b) for a, b in zip(o, o[1:])) / 2
    best = math.inf
    for p in COVER_PTS:
        ends = list(map(math.dist, itertools.repeat(p), o))
        d = min(ends)
        if d - h >= best:
            continue
        lim = d + h
        for k in {j for i, e in enumerate(ends) if e < lim for j in (i - 1, i) if 0 <= j < n}:
            d = min(d, seg_dist(p, o[k], o[k + 1]))
        best = min(best, d)
    return best


def _cover_pts():
    return [p for p in edge_pts(AOUT) if p[1] >= WALL_GAP and depth_in(p) < GREEN + 1.5]


COVER_PTS = _cover_pts()


# ---------- the centre line ----------
class Line:
    """A piece's centre line: points (mm) with unit normals, s (arc length) from 0 to L. Past the ends it carries on
    straight along the end tangent (for the cutters, which run 1 mm past each end)."""

    def __init__(self, pts, normals):
        self.p, self.n = pts, normals
        self.s = [0.0]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            self.s.append(self.s[-1] + math.hypot(x1 - x0, y1 - y0))
        self.L = self.s[-1]

    def at(self, s):
        """(point, normal) at s."""
        if 0 <= s <= self.L:
            i = min(len(self.p) - 2, max(0, bisect.bisect_right(self.s, s) - 1))
            f = (s - self.s[i]) / ((self.s[i + 1] - self.s[i]) or 1.0)
            (x0, y0), (x1, y1) = self.p[i], self.p[i + 1]
            (a0, b0), (a1, b1) = self.n[i], self.n[i + 1]
            nx, ny = a0 + (a1 - a0) * f, b0 + (b1 - b0) * f
            m = math.hypot(nx, ny)
            return (x0 + (x1 - x0) * f, y0 + (y1 - y0) * f), (nx / m, ny / m)
        # past an end: straight on along the end's tangent (the normal turned a quarter clockwise)
        j, g = (0, s) if s < 0 else (len(self.p) - 1, s - self.L)
        (px, py), (nx, ny) = self.p[j], self.n[j]
        return (px + ny * g, py - nx * g), (nx, ny)

    def place(self, s, y, z):
        (px, py), (nx, ny) = self.at(s)
        return (px + nx * y, py + ny * y, z)

    def turn(self, s):
        """Degrees that turn +y onto the normal at s (for things placed by OpenSCAD)."""
        _, (nx, ny) = self.at(s)
        return math.degrees(math.atan2(-nx, ny))


def straight(mm, step=1.0):
    """A straight centre line mm long along +x from 0, a point every step mm (mm a whole number of steps)."""
    n = round(mm / step)
    need(n >= 1 and abs(n * step - mm) < 1e-9, f'a straight line of {mm} mm is not a whole number of {step} mm steps')
    return Line([(k * step, 0.0) for k in range(n + 1)], [(0.0, 1.0)] * (n + 1))


def stations(s0, s1, every):
    n = max(1, math.ceil((s1 - s0) / every - 1e-9))
    return [s0 + (s1 - s0) * i / n for i in range(n + 1)]


def ear_clip(ring):
    """Triangles [i, j, k] (indices into ring, same winding as ring) covering a simple 2D polygon."""
    area = sum(ring[i][0] * ring[i - 1][1] - ring[i - 1][0] * ring[i][1] for i in range(len(ring)))
    sense = 1 if area < 0 else -1          # +1 when ring runs anticlockwise
    idx, tris = list(range(len(ring))), []
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    while len(idx) > 3:
        for n in range(len(idx)):
            i, j, k = idx[n - 1], idx[n], idx[(n + 1) % len(idx)]
            a, b, c = ring[i], ring[j], ring[k]
            if cross(a, b, c) * sense <= 1e-12:
                continue
            if any(cross(a, b, ring[q]) * sense >= 0 and cross(b, c, ring[q]) * sense >= 0 and cross(c, a, ring[q]) * sense >= 0
                   for q in idx if q not in (i, j, k)):
                continue
            tris.append([i, j, k]); del idx[n]; break
        else:
            raise ValueError('ear_clip: polygon is not simple')
    tris.append(idx)
    return tris


def sweep(line, ss, section_at):
    """A closed polyhedron: the ring of section points section_at(s) placed at every s in ss, capped at both ends.
    Returns (points, faces, volume mm3), faces wound the way OpenSCAD wants (clockwise seen from outside)."""
    rings = [section_at(s) for s in ss]
    m = len(rings[0])
    pts = [line.place(s, y, z) for s, r in zip(ss, rings) for (y, z) in r]
    faces = []
    for i in range(len(ss) - 1):
        for k in range(m):
            a, b = i * m + k, i * m + (k + 1) % m
            faces += [[a, b, b + m], [a, b + m, a + m]]   # triangles: on a bend a slanted edge's quad isn't flat
    last = (len(ss) - 1) * m
    for tri in ear_clip(rings[0]):   # caps as triangles too: rounded to 0.001 mm, a slanted cap's corners aren't flat
        faces.append(list(reversed(tri)))
        faces.append([last + k for k in tri])
    vol = 0.0
    for f in faces:
        p0 = pts[f[0]]
        for q in range(1, len(f) - 1):
            p1, p2 = pts[f[q]], pts[f[q + 1]]
            vol += (p0[0] * (p1[1] * p2[2] - p1[2] * p2[1]) - p0[1] * (p1[0] * p2[2] - p1[2] * p2[0])
                    + p0[2] * (p1[0] * p2[1] - p1[1] * p2[0])) / 6
    if vol > 0:
        faces = [f[::-1] for f in faces]
    return pts, faces, abs(vol)


def box(y0, y1, z0, z1):
    y0, y1 = min(y0, y1), max(y0, y1)
    return lambda s: [(y0, z0), (y0, z1), (y1, z1), (y1, z0)]


def post_plan(L, first):
    """[(s, side)] for one piece's posts: one POST_IN from each end and more between so none is over POST_EVERY apart,
    sides alternating from first (-1 near, +1 far). Also returns the side the next piece in the run starts with."""
    n = max(1, math.ceil((L - 2 * POST_IN) / POST_EVERY - 1e-9))
    posts = [(POST_IN + (L - 2 * POST_IN) * i / n, first * (-1) ** i) for i in range(n + 1)]
    return posts, -posts[-1][1]


def between(ss, a, b):
    """The stations of ss strictly between a and b, with a and b themselves."""
    return [a] + [x for x in ss if a + 1e-6 < x < b - 1e-6] + [b]


def build(pid, line, posts, caps=(None, None), tube=False, liner=None, mount=None):
    """Everything stem.scad needs for one piece, as polyhedra in the piece's own mm frame: the skin, the lining+air
    the green is cut by, the white part (liner 'lining') or the two wings (liner 'carrier'), the air, posts, fences,
    the knot bosses' pin points (mount 'pins') or the clips' sections (mount 'clips') and the label, plus the knobs
    and the least green over the inside. liner and mount default to OPTION. posts from post_plan(): where the posts
    go, or the clips (their sides unused); caps: (start, end), each None (a joint), 'open' (a green end cap with a slot
    the strip, and the tube's lead if tube, passes through: where the strip carries on behind art or comes in from
    the feed) or 'shut' (a plain green end cap: the end of the line)."""
    liner, mount = options(liner, mount)
    L = line.L
    clip_at = [s for s, _ in posts] if mount == 'clips' else []
    if mount == 'clips':
        posts = []
    shape = Shape(pid, L, [(s, 'all') for s in clip_at] + [(s, 'led' if side < 0 else 'strip') for s, side in posts])
    need(shape.outline(0.0) == shape.outline(L) == END_SHAPE, f'{pid}: ends must match so pieces butt up flush')
    ss = stations(0.0, L, 1.0)
    outs = {s: shape.outline(s) for s in ss}
    cover = min(green_cover(outs[s]) for s in ss[::3] + [ss[-1]])
    need(cover >= GREEN - 0.01, f'{pid}: only {cover:.2f} mm of green over the inside')
    w0, w1 = (CAP if caps[0] else 0.0), (L - CAP if caps[1] else L)
    inner = between(ss, w0, w1)
    # the cutters run 1 mm past an open end with no ring on the end plane itself (rounded points there pinch the skin)
    ext = ([] if caps[0] else [-1.0]) + inner[(0 if caps[0] else 1):(None if caps[1] else -1)] + \
          ([] if caps[1] else [L + 1.0])
    post_solids, pins = [], []
    slots = []
    for end, cap in enumerate(caps):
        if cap == 'open':
            a, b = (-1.0, CAP + 0.5) if end == 0 else (L - CAP - 0.5, L + 1.0)
            slots.append(sweep(line, [a, b], box(SLOT[0], SLOT[1], SLOT[2], SLOT[3])))
            if tube:
                ys, zs = [q[0] for q in TUBE_HOLE], [q[1] for q in TUBE_HOLE]
                slots.append(sweep(line, [a, b], box(min(ys) - TUBE_SLOT, max(ys) + TUBE_SLOT,
                                                     min(zs) - TUBE_SLOT, max(zs) + TUBE_SLOT)))
    for s, side in posts:
        post_solids.append(sweep(line, between(ss, s - POST_LEN / 2, s + POST_LEN / 2),
                                 box(side * POST_Y[0], side * POST_Y[1], 0.0, WALL_GAP)))
        x, y, _ = line.place(s, side * PIN_Y, 0.0)
        pins.append((x, y))
    fences = []
    fz = WALL_GAP - FENCE_GAP
    for side in (-1, 1):
        mine = sorted(s for s, sd in posts if sd == side)
        stops = [-1e9] + mine + [1e9]
        for a, b in zip(stops, stops[1:]):
            f0 = max(0.0, a + POST_LEN / 2 + NECK[0])
            f1 = min(L, b - POST_LEN / 2 - NECK[0])
            if f1 - f0 > 1.0:
                fences.append(sweep(line, between(ss, f0, f1),
                                    box(side * (FENCE_Y - FENCE_W / 2), side * (FENCE_Y + FENCE_W / 2), 0.0, fz)))
        for s in mine:   # the necks tying the fence to the post, 0.1 into each so no faces only touch
            for a, b in ((s - POST_LEN / 2 - NECK[0] - 0.1, s - POST_LEN / 2 + 0.1),
                         (s + POST_LEN / 2 - 0.1, s + POST_LEN / 2 + NECK[0] + 0.1)):
                if a >= 0 and b <= L:
                    fences.append(sweep(line, [a, b], box(side * (FENCE_Y - NECK[1] / 2),
                                                          side * (FENCE_Y + NECK[1] / 2), 0.0, NECK[2])))
    near = [0.0] + sorted(clip_at + [s for s, sd in posts if sd == -1]) + [L]  # the label goes mid-way along the
    ls = max(((a + b) / 2 for a, b in zip(near, near[1:])),                    # widest stretch between the near-side
             key=lambda m: min(abs(m - q) for q in near))                      # posts, or between the clips
    lx, ly, _ = line.place(ls, -LABEL_Y, 0.0)
    loose = stations(*loose_span(L, caps), 1.0)
    return {'skin': sweep(line, ss, lambda s: outs[s]),
            'aout': sweep(line, ext, lambda s: AOUT if liner == 'lining' else AOUT_B),
            'white': sweep(line, inner, lambda s: WHITE) if liner == 'lining' else None,
            'wings': [sweep(line, loose, lambda s, w=w: w) for w in WINGS] if liner == 'carrier' else [],
            'air': sweep(line, ext, lambda s: AIR),
            'posts': post_solids, 'fences': fences, 'pins': pins,
            'clips': [clip_ring(line, s, shape.outline)[0] for s in clip_at],
            'clip_at': clip_at,
            'slots': slots, 'label': (lx, ly, line.turn(ls)),
            'knobs': shape.knobs, 'cover': cover, 'liner': liner, 'mount': mount}


def loose_span(L, caps):
    """(start, end) of a loose white part (the carrier, B's wings): CARRIER_GAP short of a cap, half that short of a
    joint, so it never stops two pieces butting up."""
    return (CAP + CARRIER_GAP if caps[0] else CARRIER_GAP / 2), L - (CAP + CARRIER_GAP if caps[1] else CARRIER_GAP / 2)


def build_carrier(line, caps=(None, None), tube=False):
    """The white carrier for one piece (the same under every option): (body, tube hole or None) polyhedra in the
    piece's frame."""
    c0, c1 = loose_span(line.L, caps)
    ss = stations(c0, c1, 1.0)
    body = sweep(line, ss, lambda s: CARRIER_TUBE if tube else CARRIER)
    hole = sweep(line, [c0 - 1.0] + ss + [c1 + 1.0], lambda s: list(TUBE_HOLE)) if tube else None
    return body, hole


# ---------- the clips (mount 'clips') ----------
def clip_ring(line, cs, outline):
    """One clip's section (y, z), in the frame of the stem's section at cs, made round the stem's real outside there
    (outline(s), every 0.5 mm over the clip's length and 0.5 mm past each end, bends included): each arm stands
    CLIP_GAP clear of it, up past its widest point on that side, and hooks HOOK in over it. Returns (ring, the least
    gap between the clip and the stem, which is checked)."""
    (x0, y0), (nx0, ny0) = line.at(cs)
    seen = []                      # the stem's outside near cs, in the clip's frame (outline index k: core t)
    for s in stations(max(0.0, cs - CLIP_LEN / 2 - 0.5), min(line.L, cs + CLIP_LEN / 2 + 0.5), 0.5):
        (px, py), (nx, ny) = line.at(s)
        seen.append([((px + nx * y - x0) * nx0 + (py + ny * y - y0) * ny0, z) for y, z in outline(s)])
    ts, room = clip_room(seen)
    ring = ring_at(room, min(range(len(ts)), key=lambda i: abs(ts[i] - math.pi / 2)))
    top = max(z for y, z in ring) + 0.5
    near = []      # each outline's runs below top, split where it rises over top (so no false chord) and each run
    for q in seen:  # cut off exactly at top on the segments that cross it, so no part of the stem under top is missed
        run = []
        for a, b in zip([None] + q, q + [None]):
            if b is not None and b[1] < top:
                if not run and a is not None:      # coming down from over top: start where it crosses
                    run.append(cut_at(a, b, top))
                run.append(b)
            elif run:
                if b is not None:                  # going up over top: end where it crosses
                    run.append(cut_at(run[-1], b, top))
                near.append(run)
                run = []
    # a run that doesn't cross the clip (curve_gap is 0 if one does) is wholly in or out: its first point says
    need(not any(inside(q[0], ring) for q in near), 'a clip cuts into the stem')
    gap = curve_gap(ring, near)
    need(gap >= CLIP_GAP - 1e-3, f'a clip is only {gap:.3f} mm off the stem')
    return ring, gap


def cut_at(a, b, z):
    """The point at height z on the segment a-b (one end below z, the other at or over it)."""
    f = (z - a[1]) / (b[1] - a[1])
    return (a[0] + (b[0] - a[0]) * f, z)


def clip_room(seen):
    """The points a clip's inner face keeps to, round the stem's outsides seen (polylines in the clip's frame, index k
    at core t = pi (1 - k / N_T)): rays out from the core along its normals, CLIP_RAYS to each step of the outline and
    more where the room bends sharply, each stopped CLIP_REACH past every stem point (seen, filled in every 0.05 mm).
    Any straight run between neighbouring room points no longer than CLIP_CHORD then stays CLIP_GAP clear of every
    stem point (the nearer end of such a run is at most CLIP_CHORD / 2 along it). Returns (ts, room)."""
    buckets = [[] for _ in range(N_T)]
    for q in seen:
        for k, (a, b) in enumerate(zip(q, q[1:])):
            n = max(1, math.ceil(math.dist(a, b) / 0.05))
            buckets[k] += [(a[0] + (b[0] - a[0]) * j / n, a[1] + (b[1] - a[1]) * j / n) for j in range(n)]
        buckets[-1].append(q[-1])
    g2 = CLIP_REACH ** 2

    def ray(t):
        c, n = core_frame(t)
        u = int((1 - t / math.pi) * N_T)
        r = 0.0
        for k in range(max(0, u - 3), min(N_T, u + 4)):
            for p in buckets[k]:
                dy, dz = p[0] - c[0], p[1] - c[1]
                side = dy * n[1] - dz * n[0]
                if side * side < g2:
                    r = max(r, dy * n[0] + dz * n[1] + math.sqrt(g2 - side * side))
        return c[0] + r * n[0], c[1] + r * n[1]

    m = N_T * CLIP_RAYS
    ts = [math.pi * (1 - j / m) for j in range(m + 1)]
    room = [ray(t) for t in ts]
    for _ in range(6):                               # halve the steps where the room still bends sharply
        nts, nroom = ts[:1], room[:1]
        for t0, t1, a, b in zip(ts, ts[1:], room, room[1:]):
            if math.dist(a, b) > CLIP_CHORD:
                nts.append((t0 + t1) / 2)
                nroom.append(ray(nts[-1]))
            nts.append(t1)
            nroom.append(b)
        if len(nts) == len(ts):
            break
        ts, room = nts, nroom
    return ts, room


def curve_gap(ring, curves):
    """Least distance between a closed outline (ring) and open polylines (curves): 0 if any of their segments cross
    or touch, otherwise each vertex to the other's segments (exact for straight segments), looked up on a 1 mm grid;
    capped at 1 mm."""
    def grid(lines):
        cells = {}
        for pts, closed in lines:
            for a, b in zip(pts, pts[1:] + pts[:1] if closed else pts[1:]):
                for i in range(math.floor(min(a[0], b[0])), math.floor(max(a[0], b[0])) + 1):
                    for j in range(math.floor(min(a[1], b[1])), math.floor(max(a[1], b[1])) + 1):
                        cells.setdefault((i, j), []).append((a, b))
        return cells

    def least(pts, cells):
        best = 1.0
        for p in pts:
            i, j = math.floor(p[0]), math.floor(p[1])
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    for a, b in cells.get((i + di, j + dj), ()):
                        best = min(best, seg_dist(p, a, b))
        return best

    cells = grid([(ring, True)])
    for q in curves:     # a crossing has no vertex near the other outline, so look for one first
        for a, b in zip(q, q[1:]):
            for i in range(math.floor(min(a[0], b[0])), math.floor(max(a[0], b[0])) + 1):
                for j in range(math.floor(min(a[1], b[1])), math.floor(max(a[1], b[1])) + 1):
                    if any(segs_cross(a, b, c, d) for c, d in cells.get((i, j), ())):
                        return 0.0
    return min(least([p for q in curves for p in q], cells), least(ring, grid([(q, False) for q in curves])))


def ring_at(room, mid):
    """A clip's outline (y, z) from room, the points its inner face keeps to (near lip tip first; room[mid] on the
    core's top)."""
    def arm(ks):
        """One side's arm, ks from its lip tip up: (the inner face's |y|, its path (|y|, z) from the widest point up
        over the hook to the hook's tip)."""
        pts = [(abs(room[k][0]), room[k][1]) for k in ks]
        w = max(range(len(pts)), key=lambda i: pts[i][0])
        xi, path = pts[w][0], [pts[w]]
        need(pts[w][1] > WALL_GAP, 'a clip arm has no widest point to hook over')
        for a, b in zip(pts[w:], pts[w + 1:]):
            if b[0] <= xi - HOOK:
                f = (a[0] - (xi - HOOK)) / (a[0] - b[0])
                return xi, path + [(xi - HOOK, a[1] + f * (b[1] - a[1]))]
            path.append(b)
        raise ValueError('a clip hook finds no stem to hook over')

    zp = WALL_GAP - CLIP_GAP
    xn, near = arm(range(0, mid + 1))
    xf, far = arm(range(len(room) - 1, mid - 1, -1))
    on, of = xn + CLIP_ARM, xf + CLIP_ARM            # the outer faces; 45-degree lead-ins from each hook tip up to them
    ring = ([(-on, 0.0), (of, 0.0), (of, far[-1][1] + of - far[-1][0])] + far[::-1] +
            [(xf, zp), (PAD_IN, zp), (PAD_IN, CLIP_BASE), (-PAD_IN, CLIP_BASE), (-PAD_IN, zp), (-xn, zp)] +
            [(-y, z) for y, z in near] + [(-on, near[-1][1] + on - near[-1][0])])
    ring = tidy(ring, 0.005)
    need(simple(ring), 'a clip outline crosses itself')
    return ring


class Flat:
    """Lays a clip's section flat on the bed at x0 ((y, z) -> (x0 + y, z)), its length (s) upward: the arms print
    along their layers, so they spring without splitting."""

    def __init__(self, x0):
        self.x0 = x0

    def place(self, s, y, z):
        return (self.x0 + y, z, s)


def clip_print(rings):
    """A piece's clips as printed, side by side in order along the stem (first first): (polyhedra, the x of each
    clip's nail, which goes through its base at y = 0 of the section, half way along)."""
    polys, nails, x = [], [], 0.0
    for ring in rings:
        x0 = x - min(y for y, z in ring)
        polys.append(sweep(Flat(x0), [0.0, CLIP_LEN], lambda s, r=ring: r))
        nails.append(x0)
        x = x0 + max(y for y, z in ring) + CLIP_APART
    return polys, nails


END_SHAPE = Shape('end', 100.0, ()).outline(0.0)   # the one end shape every piece shares
