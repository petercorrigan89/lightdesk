"""One picture per tape measurement (PIECE_PLAN.md section 3), drawn on Peter's own wall photos.

The photos are the virtual room's straightened wall photos, placed on their walls where the virtual room draws them
(tools/virtual_room/wallfit.py's fit to the tape, or the design's own photo setting), so every frame corner comes
straight from the room plan (route.json).

    python measure_steps.py      -> photos/measure_1.png .. photos/measure_5.png (gitignored)
"""
import base64, functools, os
import make_pieces as mp
from render_png import html_to_png

WALLS = str(mp.design_root() / 'walls')   # the virtual room's straightened wall photos
D, R, ROOM = mp.load()
ART = {a[0]: a for a in R['art']}
PLACE = mp.route_data.wallfit.placement(ROOM, D.get('photos') or {})   # each photo's place on its wall, m


@functools.lru_cache(maxsize=None)
def jpeg_width(path):
    """The photo's own pixel width, from its JPEG frame header."""
    b = open(path, 'rb').read()
    i = 2
    while i < len(b):
        mark, size = b[i + 1], int.from_bytes(b[i + 2:i + 4], 'big')
        if 0xC0 <= mark <= 0xCF and mark not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(b[i + 7:i + 9], 'big')
        i += 2 + size
    raise ValueError(f'no JPEG frame header in {path}')
W, PAD, TOP = 1000, 40, 124   # picture width, side margin, title band


ROWS = 980                    # every straightened wall photo is 980 rows, its bottom to its top


def pt(wall, s, h):
    """Room-plan position (s along the route, h above the floor) -> pixel in the wall's photo, from where the photo
    sits on the wall (PLACE: left and width along it, bottom and height up it)."""
    p = PLACE[wall]
    fw = jpeg_width(os.path.join(WALLS, f'{wall}-straight.jpg'))
    u = s - R['walls'][wall]['s0']
    return (u - p['left']) / p['width'] * fw, (p['bottom'] + p['height'] - h) * ROWS / p['height']


def render(n, wall, photo, crop, start, end, labels, rect=None, note='Read the tape at END to the nearest 1/8 inch.'):
    x0, y0, x1, y1 = crop
    k = (W - 2 * PAD) / (x1 - x0)
    ph = (y1 - y0) * k
    H = int(TOP + ph + 74)
    X = lambda x: PAD + (x - x0) * k
    Y = lambda y: TOP + (y - y0) * k
    img = base64.b64encode(open(os.path.join(WALLS, photo), 'rb').read()).decode()
    fw = jpeg_width(os.path.join(WALLS, photo))
    svg = []
    line = lambda ax, ay, bx, by, w: (f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" stroke="#000" stroke-width="{w + 6}" stroke-linecap="round"/>'
                                      f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" stroke="#fff" stroke-width="{w}" stroke-linecap="round"/>')
    if rect:   # the outlet's estimated area: dashed box
        rx0, ry0, rx1, ry1 = rect
        for c, w in (('#000', 9), ('#fff', 4)):
            svg.append(f'<rect x="{X(rx0)}" y="{Y(ry0)}" width="{(rx1-rx0)*k}" height="{(ry1-ry0)*k}" fill="none" stroke="{c}" stroke-width="{w}" stroke-dasharray="{"" if c == "#000" else "12 8"}"/>')
    # leader lines from each label to its point (drawn first, under the labels)
    for lb in labels:
        if lb.get('to'):
            svg.append(line(X(lb['at'][0]), Y(lb['at'][1]), X(lb['to'][0]), Y(lb['to'][1]), 3))
    # the tape: a level line from START to END, with an arrowhead at END
    sx, sy, ex, ey = X(start[0]), Y(start[1]), X(end[0]), Y(end[1])
    svg.append(line(sx, sy, ex, ey, 6))
    d = 1 if ex > sx else -1
    for c, w in (('#000', 5), ('#fff', 0)):
        svg.append(f'<polygon points="{ex},{ey} {ex - d*30},{ey - 14} {ex - d*30},{ey + 14}" fill="#fff" stroke="{c}" stroke-width="{w}"/>')
    # START: big ring; END: ring with crosshair on the exact corner
    for c, w in (('#000', 14), ('#fff', 7)):
        svg.append(f'<circle cx="{sx}" cy="{sy}" r="26" fill="none" stroke="{c}" stroke-width="{w}"/>')
    svg.append(f'<circle cx="{sx}" cy="{sy}" r="7" fill="#fff" stroke="#000" stroke-width="3"/>')
    for c, w in (('#000', 9), ('#fff', 4)):
        svg.append(f'<circle cx="{ex}" cy="{ey}" r="20" fill="none" stroke="{c}" stroke-width="{w}"/>')
        svg.append(f'<path d="M{ex-32},{ey}H{ex+32}M{ex},{ey-32}V{ey+32}" stroke="{c}" stroke-width="{w - 1}"/>')
    divs = ''.join(
        f'<div class="lb{" big" if lb.get("big") else ""}" style="left:{X(lb["at"][0])}px;top:{Y(lb["at"][1])}px">{lb["text"]}</div>'
        for lb in labels)
    html = f'''<!doctype html><meta charset=utf-8><style>
html,body{{margin:0;background:#151515;color:#fff;font-family:"Segoe UI",Arial,sans-serif;width:{W}px;height:{H}px;overflow:hidden}}
.n{{position:absolute;left:{PAD}px;top:12px;width:100px;height:100px;background:#fff;color:#000;border:4px solid #000;outline:3px solid #fff;box-sizing:border-box;font-size:84px;font-weight:900;line-height:92px;text-align:center}}
.t{{position:absolute;left:{PAD+124}px;top:30px;font-size:40px;font-weight:700}}
.t span{{font-weight:400;color:#d8d8d8;font-size:26px}}
.ph{{position:absolute;left:{PAD}px;top:{TOP}px;width:{W-2*PAD}px;height:{ph}px;overflow:hidden;outline:3px solid #fff}}
.ph img{{position:absolute;left:{-x0*k}px;top:{-y0*k}px;width:{fw*k}px}}
svg{{position:absolute;left:0;top:0}}
.lb{{position:absolute;transform:translate(-50%,-50%);background:rgba(0,0,0,.88);border:3px solid #fff;border-radius:6px;
padding:6px 12px;font-size:21px;font-weight:600;line-height:1.25;text-align:center;width:max-content;max-width:360px}}
.lb.big{{font-size:25px;font-weight:800;border-width:4px}}
.f{{position:absolute;left:{PAD}px;top:{TOP+ph+16}px;font-size:28px;font-weight:700}}
</style>
<div class="n">{n}</div><div class="t">Measurement {n} of 5 <span>&nbsp;{R["walls"][wall]["label"]}</span></div>
<div class="ph"><img src="data:image/jpeg;base64,{img}"></div>
<svg width="{W}" height="{H}">{"".join(svg)}</svg>{divs}
<div class="f">{note}</div>'''
    os.makedirs(os.path.join(mp.HERE, 'photos'), exist_ok=True)   # drawn on the home's wall photos: gitignored
    out = os.path.join(mp.HERE, 'photos', f'measure_{n}.png')
    html_to_png(html, out, W, H)


TAPE = 'keep the tape level'

# 1. DJ wall: dining-wall corner -> big painting, top-left corner
big = ART['large-painting-eye-did']
c = pt('dj', big[1], big[4]); corner = (2104, c[1])
render(1, 'dj', 'dj-straight.jpg', (1100, 0, 2108, 600), corner, c, [
    dict(at=(1905, 345), to=corner, big=1, text='START: in the corner with the dining wall, tape end here'),
    dict(at=(1690, 42), text=TAPE),
    dict(at=(1420, 215), to=c, big=1, text="END: top-left corner of the big painting's frame"),
    dict(at=(1510, 470), text='Frame: the big painting (yellow eye, D.I.D)')])

# 2. DJ wall: TV-wall corner (above the record cabinet) -> MURGE print, top-left corner
mu = ART['murge-print']
c = pt('dj', mu[1], mu[4]); corner = (4, c[1])
render(2, 'dj', 'dj-straight.jpg', (0, 0, 900, 620), corner, c, [
    dict(at=(215, 470), to=corner, big=1, text='START: in the corner with the TV wall, above the record cabinet, tape end here'),
    dict(at=(175, 28), text=TAPE),
    dict(at=(700, 40), to=c, big=1, text="END: top-left corner of the MURGE frame"),
    dict(at=(440, 300), text='Frame: the MURGE print (wood frame, word MURGE at the top)')])

# 3. Dining wall: DJ-wall corner -> forest photo, top-left corner
fp = ART['forest-photo']
c = pt('dining', fp[1], fp[4]); corner = (4, c[1])
render(3, 'dining', 'dining-straight.jpg', (0, 0, 1000, 540), corner, c, [
    dict(at=(200, 475), to=corner, big=1, text='START: in the corner with the DJ wall, tape end here'),
    dict(at=(195, 92), text=TAPE),
    dict(at=(600, 52), to=c, big=1, text='END: top-left corner of the forest photo frame'),
    dict(at=(755, 470), text='Frame: the forest photo (big, light wood frame)')])

# 4. Dining wall: same start and line as 3 -> eye and roses print, top-right corner
er = ART['eye-and-roses-print']
c = pt('dining', er[2], er[4])
render(4, 'dining', 'dining-straight.jpg', (0, 0, 1473, 700), corner, c, [
    dict(at=(270, 560), to=corner, big=1, text='START: same as Measurement 3, in the corner with the DJ wall'),
    dict(at=(720, 95), text=TAPE + ', same line as Measurement 3'),
    dict(at=(1120, 470), to=c, big=1, text='END: top-right corner of the eye and roses frame'),
    dict(at=(1220, 630), text='Frame: the eye and roses print (white frame, last one before the kitchen)')])

# 5. DJ wall: dining-wall corner along the floor -> the outlet behind the dog bed (estimated 0.65-0.8 m)
s1 = R['walls']['dj']['s0'] + R['walls']['dj']['w']
ox0, oy = pt('dj', s1 - 0.80, 0.0)[0], 968
ox1 = pt('dj', s1 - 0.65, 0.0)[0]
corner, c = (2104, oy), ((ox0 + ox1) / 2, oy)
render(5, 'dj', 'dj-straight.jpg', (1100, 330, 2108, 980), corner, c, [
    dict(at=(1900, 560), to=corner, big=1, text='START: in the corner with the dining wall, tape end on the floor here'),
    dict(at=(1968, 870), text=TAPE + ',<br>along the floor or baseboard'),
    dict(at=(1480, 900), to=c, big=1, text='END: straight under the middle of the outlet'),
    dict(at=(1560, 720), to=((ox0 + ox1) / 2, 790), text='outlet is about here, behind the dog bed (move the bed)'),
    dict(at=(1510, 420), text='Frame above: the big painting (D.I.D)')],
    rect=(ox0, 760, ox1, 960), note='Read the tape at the middle of the outlet, to the nearest inch.')
print('done')
