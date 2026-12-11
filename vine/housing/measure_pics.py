"""The two wall spot-check pictures for PIECE_PLAN.md section 3.

Two tape measurements per wall (both done, with Peter's values),
drawn from the room plan (route.json: walls and frames) with the room plan's own value printed
beside each, so Peter can compare. Two points per wall fit a straight-line
correction (true = a + b x plan) for every frame on that wall. Also marks the
pieces make_pieces.cut() holds back to size on the wall (print-to-fit): the last piece of each run and the pieces
next to the forest photo (the frame the vine hugs).
The vine and its pieces come from make_pieces.cut() on the design (vine.json): the same
cutting the generator uses, at the plan's piece length (make_pieces.PLAN_LEN).

    python measure_pics.py      -> photos/piece_plan_measure_dj.png, photos/piece_plan_measure_dining.png (gitignored)
"""
import math, os
import make_pieces as mp
from render_png import html_to_png

DESIGN, R, ROOM = mp.load()
CEIL = ROOM['ceiling']['height']
CUT = mp.cut(DESIGN, R['art'], mp.PLAN_LEN)
ART = {a[0]: a for a in R['art']}
SC, ML, MT = 290, 70, 110          # px per metre, left and top margins
BG, PANEL, WHITE, VINE = '#151515', '#262626', '#ffffff', '#e0c49a'


def runs():
    """Each run of stem with its held-back pieces (sized on the wall), as make_pieces.cut() marks them."""
    out = []
    for o in CUT:
        pts = o['pts']
        for run in o['runs']:
            out.append((pts[run[0]['a']:run[-1]['b'] + 1], [pts[p['a']:p['b'] + 1] for p in run if p['held']]))
    return out


def inches(cm):
    v = round(cm / 2.54 * 8) / 8
    whole, eighths = int(v), round((v - int(v)) * 8)
    if eighths == 0:
        return f'{whole} in'
    g = math.gcd(eighths, 8)
    return f'{whole} {eighths // g}/{8 // g} in'


def poly(pts, X, Y, **kw):
    attrs = ' '.join(f'{k.replace("_", "-")}="{v}"' for k, v in kw.items())
    return f'<polyline fill="none" {attrs} points="' + ' '.join(f'{X(s):.1f},{Y(h):.1f}' for s, h in pts) + '"/>'


def pic(key, corner_l, corner_r, names, m, lines, fname):
    wd = R['walls'][key]; s0 = wd['s0']; ww = wd['w']; s1 = s0 + ww
    X = lambda s: ML + (s - s0) * SC
    Y = lambda h: MT + (CEIL - h) * SC
    W = int(ML * 2 + ww * SC)
    o = ['<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">'
         f'<path d="M0,0L10,5L0,10z" fill="{WHITE}"/></marker></defs>']
    o.append(f'<text x="{W/2}" y="30" font-size="24" font-weight="700" text-anchor="middle">{wd["label"]}, seen from the room: two tape checks</text>')
    o.append(f'<rect x="{X(s0)}" y="{Y(CEIL)}" width="{ww*SC}" height="{CEIL*SC}" fill="{PANEL}" stroke="#9a9a9a" stroke-width="2"/>')
    o.append(f'<text x="{X(s0)+6}" y="{Y(CEIL)-8}" font-size="15" fill="#bdbdbd">ceiling</text>')
    o.append(f'<text x="{X(s0)+6}" y="{Y(0)+20}" font-size="15" fill="#bdbdbd">floor</text>')
    o.append(f'<text x="{X(s0)}" y="{Y(CEIL)-34}" font-size="15" fill="#bdbdbd">&#8592; {corner_l}</text>')
    o.append(f'<text x="{X(s1)}" y="{Y(CEIL)-34}" font-size="15" fill="#bdbdbd" text-anchor="end">{corner_r} &#8594;</text>')
    for n, a0, a1, h0, h1 in R['art']:
        if a1 < s0 or a0 > s1: continue
        o.append(f'<rect x="{X(a0)}" y="{Y(h1)}" width="{(a1-a0)*SC}" height="{(h1-h0)*SC}" fill="#3a3a3a" stroke="#cfcfcf" stroke-width="1.2"/>')
        if n in names:
            o.append(f'<text x="{(X(a0)+X(a1))/2}" y="{(Y(h0)+Y(h1))/2+28}" font-size="16" font-weight="700" text-anchor="middle">{names[n]}</text>')
    for path in DESIGN['paths']:
        pts = [(s, h) for s, h in mp.resample(mp.curve(path['wall_points']), 0.01) if s0 - 1e-3 <= s <= s1 + 1e-3]
        if pts:
            o.append(poly(pts, X, Y, stroke='#c9a77c', stroke_width=2, stroke_dasharray='5 5'))
    for r, held in runs():
        if mp.wall_of(r[0][0]) != mp.wall_of(s0 + ww / 2): continue
        o.append(poly(r, X, Y, stroke=VINE, stroke_width=7, stroke_linecap='round'))
        for lp in held:   # held back: drawn hollow (light outline, dark inside)
            o.append(poly(lp, X, Y, stroke=WHITE, stroke_width=11, stroke_linecap='round'))
            o.append(poly(lp, X, Y, stroke='#111111', stroke_width=5, stroke_linecap='round'))
    # the checks: dimension lines, end dots, a numbered tag with the room plan's value
    # (done check: dashed line, its tag also shows Peter's tape; new check: solid line)
    for k, c in enumerate(m, 1):
        a, b, h, lift = c['from'], c['to'], c['h'], c.get('lift', 0)
        hl = h + lift
        dash = ' stroke-dasharray="12 7"' if c.get('tape') else ''
        if lift:   # drawn above its real height so it doesn't sit on top of another check: ticks show where it really is
            for s in (a, b):
                o.append(f'<line x1="{X(s)}" y1="{Y(h)}" x2="{X(s)}" y2="{Y(hl)-8}" stroke="{WHITE}" stroke-width="1.5"/>')
        o.append(f'<line x1="{X(a)}" y1="{Y(hl)}" x2="{X(b)}" y2="{Y(hl)}" stroke="{WHITE}" stroke-width="3.5"{dash} '
                 'marker-start="url(#ah)" marker-end="url(#ah)"/>')
        for s in (a, b):
            o.append(f'<circle cx="{X(s)}" cy="{Y(h)}" r="6" fill="{WHITE}"/>')
        c['cm'] = abs(b - a) * 100
        tag = (f'{k} done: plan {c["cm"]:.1f}, tape {c["tape"][0]:.1f} cm' if c.get('tape')
               else f'{k} new: plan {c["cm"]:.1f} cm')
        tw = len(tag) * 11 + 26
        mx, my = (X(a) + X(b)) / 2, Y(hl)
        tx, ty = mx + c.get('tag_dx', 0), my + c.get('tag_dy', 0)
        if c.get('tag_dy'):
            o.append(f'<line x1="{mx}" y1="{my}" x2="{tx}" y2="{ty}" stroke="{WHITE}" stroke-width="2"/>')
        o.append(f'<rect x="{tx-tw/2}" y="{ty-17}" width="{tw}" height="34" rx="5" fill="{WHITE}"/>'
                 f'<text x="{tx}" y="{ty+7}" font-size="20" font-weight="800" fill="#111" text-anchor="middle">{tag}</text>')
    # words underneath: each check; the done one with Peter's tape, the new one with a blank box
    y = Y(0) + 62
    for k, c in enumerate(m, 1):
        done = c.get('tape')
        o.append(f'<text x="{ML}" y="{y}" font-size="22" font-weight="800">Check {k}: {"done" if done else "new, still to measure"}</text>')
        for ln in c['say']:
            y += 30; o.append(f'<text x="{ML}" y="{y}" font-size="20">{ln}</text>')
        y += 40
        o.append(f'<text x="{ML}" y="{y}" font-size="21" font-weight="800">Room plan says: {c["cm"]:.1f} cm ({inches(c["cm"])})</text>')
        if done:
            y += 34
            o.append(f'<text x="{ML}" y="{y}" font-size="21" font-weight="800">Your tape: {done[1]} ({done[0]:.1f} cm)</text>')
            y += 56
        else:
            y += 18
            o.append(f'<text x="{ML}" y="{y+32}" font-size="21" font-weight="800">Your tape:</text>'
                     f'<rect x="{ML+130}" y="{y}" width="260" height="48" fill="none" stroke="{WHITE}" stroke-width="2.5"/>')
            y += 82
            o.append(f'<text x="{ML}" y="{y}" font-size="19">Read it to the nearest 1/8 in.</text>')
            y += 50
    o.append(f'<text x="{ML}" y="{y}" font-size="19">Together the two checks show whether this wall\'s frames are all shifted, all stretched,</text>')
    y += 27
    o.append(f'<text x="{ML}" y="{y}" font-size="19">or just off here and there, and the room plan is corrected from them.</text>')
    y += 44
    o.append(f'<text x="{ML}" y="{y}" font-size="19" font-weight="700">How to read the picture</text>')
    for ln in lines:
        y += 27; o.append(f'<text x="{ML}" y="{y}" font-size="17" fill="#d0d0d0">{ln}</text>')
    H = int(y + 30)
    svg = (f'<svg width="{W}" height="{H}" xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI,Arial" fill="#e8e8e8">'
           + ''.join(o) + '</svg>')
    html = f'<!doctype html><meta charset=utf-8><style>html,body{{margin:0;background:{BG}}}</style>{svg}'
    os.makedirs(os.path.join(mp.HERE, 'photos'), exist_ok=True)   # drawn on the home's wall photos: gitignored
    out = os.path.join(mp.HERE, 'photos', fname)
    html_to_png(html, out, W, H)
    return [c['cm'] for c in m]


KEY = ['Thick solid line: the vine. Thin dashed line: its path where there is no stem piece (behind or across a frame).',
       'Grey boxes: frames, from the room plan. White arrows: the tape checks (dashed: done).',
       'Hollow stretch (white outline, black inside): a held-back piece: the last of a run, or one next to the forest photo.',
       'It is printed after the rest are up, sized by one tape measurement of the gap left.']

big, mu = ART['large-painting-eye-did'], ART['murge-print']
dj = pic('dj', 'corner with the TV wall', 'corner with the dining wall',
         {'large-painting-eye-did': 'big painting', 'murge-print': 'MURGE'},
         [dict(**{'from': 8.001, 'to': big[1], 'h': big[4]}, tape=(182.6, '71 7/8 in'),
               say=['From the corner with the dining wall, level along the top edge of the big painting,',
                    "to the painting frame's top-left corner (the end furthest from the corner)."]),
          dict(**{'from': R['walls']['dj']['s0'], 'to': mu[1], 'h': mu[4]}, tag_dx=90, tag_dy=120, tape=(57.2, '22 1/2 in'),
               say=['Start in the corner with the TV wall, above the record cabinet. Hold the tape level',
                    'along the top edge of the MURGE print (the high frame nearest that corner),',
                    "and read it at the MURGE frame's top-left corner (the end nearest the corner)."])],
         KEY, 'piece_plan_measure_dj.png')

fp, er = ART['forest-photo'], ART['eye-and-roses-print']
dn = pic('dining', 'corner with the DJ wall', 'corner with the kitchen',
         {'forest-photo': 'forest photo', 'eye-and-roses-print': 'eye and roses'},
         [dict(**{'from': 8.001, 'to': fp[1], 'h': fp[4]}, tag_dy=230, tag_dx=40, tape=(121.0, '47 5/8 in'),
               say=['From the corner with the DJ wall, level along the top edge of the forest photo,',
                    "to the forest photo frame's top-left corner."]),
          dict(**{'from': 8.001, 'to': er[2], 'h': er[4]}, lift=0.10, tag_dx=200, tag_dy=-50, tape=(270.5, '106 1/2 in'),
               say=['Same start, same level line: from the corner with the DJ wall, along the top edge of the',
                    'forest photo, then carry on to the eye and roses print (the last frame, by the kitchen).',
                    "Read it at that frame's top-right corner (the end furthest from the corner).",
                    "The tape can lie across the other frames on the way (the vine itself never goes over any art)."])],
         KEY + ['The pieces next to the forest photo (the vine hugs its frame) are held back too.',
                'Check 2 is drawn a little higher than it really is, so it does not cover check 1.'],
         'piece_plan_measure_dining.png')
print('dj', [f'{v:.1f}' for v in dj], 'dining', [f'{v:.1f}' for v in dn])
