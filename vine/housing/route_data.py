"""route.json, derived: the art boxes from room_model.json (the frames' master, placed by
wallfit.py's fit to the tape) and the strands from vine.json (the
paths' master), on the unrolled wall run the virtual room uses (vinekit.js wallRun / artOf).

derive() is the one place route.json's content comes from: make_pieces.load() derives it (only reading the masters; the
virtual room's GET /api/vine/sides and measure_pics.py / measure_steps.py use it this way), and a make_pieces.py run
is the one writer of the file (write(), after its checks), so route.json always matches the two masters and is never
edited by hand. It's kept as a file for the old mock-up's build_mockup.py. The same masters give the same bytes, so a
second run changes nothing.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'virtual_room'))
import wallfit  # noqa: E402

ROUTE = os.path.join(ROOT, 'tools', 'virtual_room', 'plans', 'vine-redesign', 'route.json')

WALLS = {'dj': 'DJ wall', 'dining': 'Dining wall'}   # the walls the vine is on (room_model wall ids)
STRANDS = [   # the old mock-up's labels for each output, and where its label sits (u0, m along its wall)
    {'out': 1, 'name': 'Climber and top runner (DJ wall)', 'u0': 0},
    {'out': 2, 'name': 'Top runner, round the corner (dining wall)', 'u0': 4.0},
    {'out': 3, 'name': 'Gallery shoot (DJ wall)', 'u0': 1.6},
    {'out': 4, 'name': 'Gallery shoot (dining wall)', 'u0': 6.0},
]
NOTE = ('Planned vine route. Wall coordinates in metres: s along the unrolled wall run, h height. Ceiling {:g} m. '
        'Written by vine/housing/route_data.py (every make_pieces.py run) from room_model.json (art) and vine.json '
        '(strands); do not edit by hand.')


def model():
    """The room model with each wall photo's place and the frames on it in metres, from the fit to Peter's tape
    (tools/virtual_room/wallfit.py, its one reader of room_model.json for the vine)."""
    return wallfit.load_model()


def frame_on(segs, b):
    """The wall segment a flat frame hangs on, its centre's u along it and the frame's width along it (artOf)."""
    if min(b['w'], b['d']) > 0.05:
        return None
    for g in segs:
        dist = (b['x'] - g['a'][0]) * g['n'][0] + (b['y'] - g['a'][1]) * g['n'][1]
        if -0.01 <= dist <= 0.08:
            u = (b['x'] - g['a'][0]) * g['dir'][0] + (b['y'] - g['a'][1]) * g['dir'][1]
            return g, u, (b['w'] if abs(g['dir'][0]) > 0.5 else b['d'])
    return None


def slug(t):
    return re.sub(r'^-|-$', '', re.sub(r'[^a-z0-9]+', '-', t.lower()))[:40] or 'art'


def art_name(what):
    t = re.sub(r'\s*\(photo\)\s*$', '', what or 'art')
    t = re.sub(r'^(DJ|dining) wall:\s*', '', t, flags=re.I)
    return re.sub(r',\s*(yellow top|black bottom)$', '', t, flags=re.I)


def art_of(segs, extras):
    """vinekit.js artOf(): frames as boxes on the unrolled walls, touching boxes merged."""
    art = []
    for b in extras:
        f = frame_on(segs, b)
        if not f:
            continue
        g, u, w = f
        box = {'seg': g['id'], 'what': art_name(b['what']), 's0': g['s0'] + u - w / 2, 's1': g['s0'] + u + w / 2,
               'h0': b.get('from') or 0, 'h1': (b.get('from') or 0) + b['h']}
        touch = next((a for a in art if a['seg'] == box['seg'] and box['s0'] <= a['s1'] + 0.02 and box['s1'] >= a['s0'] - 0.02
                      and box['h0'] <= a['h1'] + 0.02 and box['h1'] >= a['h0'] - 0.02), None)
        if touch:
            for k, fn in (('s0', min), ('s1', max), ('h0', min), ('h1', max)):
                touch[k] = fn(touch[k], box[k])
        else:
            base, k, aid = slug(box['what']), 2, slug(box['what'])
            while any(a['id'] == aid for a in art):
                aid, k = f'{base[:36]}-{k}', k + 1
            art.append({'id': aid, **box})
    return art


def derive(model, design):
    """route.json's content from the two masters."""
    segs = wallfit.wall_run(model)
    paths = {p['name']: p for p in design['paths']}
    return {
        'note': NOTE.format(model['ceiling']['height']),
        'walls': {g['id']: {'s0': round(g['s0'], 3), 'w': round(g['len'], 3), 'label': WALLS[g['id']]}
                  for g in segs if g['id'] in WALLS},
        'over': sorted({k for p in design['paths'] for k, v in (p.get('picks') or {}).items() if v.get('mode') == 'over'}),
        'art': [[a['id'], round(a['s0'], 3), round(a['s1'], 3), round(a['h0'], 3), round(a['h1'], 3)]
                for a in art_of(segs, model['extras']['list']) if a['seg'] in WALLS],
        'strands': [{**st, 'pts': paths[f"Out {st['out']}"]['wall_points']} for st in STRANDS
                    if f"Out {st['out']}" in paths],   # a design still being drawn may not have all four yet
    }


def route_text(route):
    """route.json in its compact layout: one wall or art box per line, each strand's points on one line."""
    def j(v):
        return json.dumps(v, ensure_ascii=False, separators=(', ', ': '))

    def jp(v):
        return json.dumps(v, separators=(',', ':'))
    walls = ',\n'.join(f'    {j(k)}: {j(v)}' for k, v in route['walls'].items())
    art = ',\n'.join(f'    {j(a)}' for a in route['art'])
    strands = ',\n'.join('    {' + ', '.join(f'{j(k)}: {j(v)}' for k, v in st.items() if k != 'pts')
                         + f',\n     "pts": {jp(st["pts"])}}}' for st in route['strands'])
    return (f'{{\n  "note": {j(route["note"])},\n  "walls": {{\n{walls}\n  }},\n  "over": {j(route["over"])},\n'
            f'  "art": [\n{art}\n  ],\n  "strands": [\n{strands}\n  ]\n}}\n')


def write(route):
    """Write route.json (route: derive()'s result) if it changed. Only a make_pieces.py run calls this."""
    text = route_text(route)
    old = open(ROUTE, encoding='utf-8').read() if os.path.exists(ROUTE) else None
    if text != old:
        with open(ROUTE, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
