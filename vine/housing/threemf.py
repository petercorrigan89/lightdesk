"""Two-material plate files for Bambu Studio: one 3MF per plate, each object made of parts (green shell, white lining,
carrier...) with every part assigned to its filament (extruder 1 green, 2 white), so the file opens ready to slice.

Written in Bambu Studio's own project layout (objects in 3D/Objects/, per-part extruders and the plate in
Metadata/model_settings.config). check() re-opens a written file and checks its structure; it can't stand in for
opening it in Bambu Studio itself.

A plate with per-layer G-code or an object's own settings also carries Metadata/project_settings.config (the whole
printer / process / filament set, from bambu_project): Bambu Studio's source shows it drops both without one. NOT YET
CONFIRMED IN BAMBU STUDIO: that both survive the load is checked against its source only; PRINT.md's Trip 1 has the
steps that confirm it. Such plates must be one filament on extruder 1 (the project settings name one filament).
project=True adds the project settings to a plate without either, so a set of plates all open with the same printer,
process and filament.

    write(path, objects, plate_name, layer_gcode, project)
                                       objects: [{'name', 'xy': (x, y), 'parts': [(name, verts, tris, extruder)]}],
                                       each with optional 'settings': {Bambu Studio key: value} for that object alone
                                       (as its own calibration does, e.g. print_flow_ratio; unconfirmed, see above);
                                       layer_gcode: [(z, G-code)]
    write_plates(folder, owned, plates, bed, keep_out, project)
                                       write and check a whole set of plates, swapped in only when every one passes
    read_stl(path)                     a binary or text STL as (verts, tris), shared corners merged
    check(path, bed, keep_out, project) the problems found, [] when none
"""
import collections, ctypes, os, shutil, struct, sys, tempfile, time, uuid, zipfile
from xml.sax.saxutils import escape
import xml.etree.ElementTree as ET

import bambu_project

CORE = 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
PROD = 'http://schemas.microsoft.com/3dmanufacturing/production/2015/06'
BBS = 'http://schemas.bambulab.com/package/2021'


def _attr(s):
    """A name made safe for a double-quoted XML attribute."""
    return escape(str(s), {'"': '&quot;'})
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
MODEL_REL = 'http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel'
APP = 'BambuStudio-' + bambu_project.APP_VERSION   # the release the project settings come from
IDENT = '1 0 0 0 1 0 0 0 1 0 0 0'
GCODE_FILE = 'Metadata/custom_gcode_per_layer.xml'   # per-layer custom G-code, as Bambu Studio names it
PROJECT_FILE = 'Metadata/project_settings.config'    # the project's printer / process / filament settings
OWNER = 'owner.pid'      # in each .writing_ folder: the process id of the run writing there
KEPT = 'KEPT.txt'        # in a folder kept after a failed swap: what it holds; never cleared by a later run
NO_OWNER_S = 60          # a .writing_ folder with no owner file older than this is from a run that died
STALE_S = 24 * 3600      # one older than this is cleared even if its process id is in use (ids get reused)
SHOWN_GREEN = '#2E6B30'   # dark green: only the colour the slicer draws filament 1 in, not the spool's measured colour
OWN = {'name', 'extruder'}   # object metadata every object has; any other key is that object's own setting


def read_stl(path):
    """(verts, tris) from an STL, corners shared by several triangles merged (exact match: rounding can pinch slivers)."""
    with open(path, 'rb') as f:
        data = f.read()
    raw = []
    if data[:5] == b'solid' and b'facet' in data[:400]:
        cur = []
        for line in data.decode('ascii').splitlines():
            w = line.split()
            if w and w[0] == 'vertex':
                cur.append(tuple(map(float, w[1:4])))
                if len(cur) == 3:
                    raw.append(cur)
                    cur = []
    else:
        for k in range(struct.unpack_from('<I', data, 80)[0]):
            v = struct.unpack_from('<9f', data, 84 + 50 * k + 12)
            raw.append([v[0:3], v[3:6], v[6:9]])
    index, verts, tris = {}, [], []
    for tri in raw:
        ids = []
        for p in tri:
            key = tuple(p)
            if key not in index:
                index[key] = len(verts)
                verts.append(key)
            ids.append(index[key])
        if len(set(ids)) == 3:
            tris.append(tuple(ids))
    return verts, tris


def _mesh_xml(oid, name, verts, tris):
    out = [f' <object id="{oid}" p:UUID="{uuid.uuid4()}" type="model" name="{_attr(name)}">\n  <mesh>\n   <vertices>\n']
    out += [f'    <vertex x="{x:.9g}" y="{y:.9g}" z="{z:.9g}"/>\n' for x, y, z in verts]   # full float32: rounding merges slivers
    out.append('   </vertices>\n   <triangles>\n')
    out += [f'    <triangle v1="{a}" v2="{b}" v3="{c}"/>\n' for a, b, c in tris]
    out.append('   </triangles>\n  </mesh>\n </object>\n')
    return ''.join(out)


def write(path, objects, plate_name='plate', layer_gcode=(), project=False):
    """One 3MF with every object on plate 1. Each object's parts keep their own coordinates; the object is moved so
    its lowest point is on the bed and its footprint's corner is at xy (bed mm). An object's 'settings' go in its
    config (Bambu Studio's reader loads every object metadata key but name and module into the object's config).
    layer_gcode [(z, G-code)]: custom G-code run before the layer whose top is at z, in Bambu Studio's
    Metadata/custom_gcode_per_layer.xml (type 4 = CustomGCode::Custom, the G-code in 'extra', as its reader takes it).
    Either one adds the project settings (see the top), as does project=True, so every part must then be on extruder
    1: the project settings name one filament, and the G-code's mode is SingleExtruder."""
    if not objects:
        raise ValueError(f'{plate_name}: no objects to write')
    project = project or bool(layer_gcode) or any(ob.get('settings') for ob in objects)
    if project and {e for ob in objects for *_, e in ob['parts']} != {1}:
        raise ValueError(f'{plate_name}: project settings (layer G-code, object settings or project=True) need every '
                         'part on extruder 1')
    head = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="{CORE}" '
            f'xmlns:BambuStudio="{BBS}" xmlns:p="{PROD}" requiredextensions="p">\n')
    meshes, comps, items, conf = [], [], [], ['<?xml version="1.0" encoding="UTF-8"?>\n<config>\n']
    plate = ['  <plate>\n   <metadata key="plater_id" value="1"/>\n',
             f'   <metadata key="plater_name" value="{_attr(plate_name)}"/>\n   <metadata key="locked" value="false"/>\n']
    nid = 1
    for ob in objects:
        allv = [v for _, vs, _, _ in ob['parts'] for v in vs]
        x0, y0, z0 = (min(v[i] for v in allv) for i in range(3))
        dx, dy = ob['xy'][0] - x0, ob['xy'][1] - y0
        parts = []
        for name, vs, ts, ext in ob['parts']:
            meshes.append(_mesh_xml(nid, name, [(x, y, z - z0) for x, y, z in vs], ts))
            parts.append((nid, name, ext))
            nid += 1
        oid = nid      # one counter for parts and objects, so ids never collide however many parts
        nid += 1
        comps.append(f' <object id="{oid}" p:UUID="{uuid.uuid4()}" type="model">\n  <components>\n' +
                     ''.join(f'   <component p:path="/3D/Objects/object_1.model" objectid="{pid}" '
                             f'p:UUID="{uuid.uuid4()}" transform="{IDENT}"/>\n' for pid, _, _ in parts) +
                     '  </components>\n </object>\n')
        items.append(f'  <item objectid="{oid}" p:UUID="{uuid.uuid4()}" '
                     f'transform="1 0 0 0 1 0 0 0 1 {dx:.3f} {dy:.3f} 0" printable="1"/>\n')
        conf.append(f'  <object id="{oid}">\n   <metadata key="name" value="{_attr(ob["name"])}"/>\n'
                    f'   <metadata key="extruder" value="{parts[0][2]}"/>\n' +
                    ''.join(f'   <metadata key="{_attr(k)}" value="{_attr(v)}"/>\n'
                            for k, v in ob.get('settings', {}).items()) +
                    ''.join(f'   <part id="{pid}" subtype="normal_part">\n'
                            f'    <metadata key="name" value="{_attr(name)}"/>\n'
                            '    <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
                            f'    <metadata key="extruder" value="{ext}"/>\n   </part>\n' for pid, name, ext in parts) +
                    '  </object>\n')
        plate.append(f'   <model_instance>\n    <metadata key="object_id" value="{oid}"/>\n'
                     f'    <metadata key="instance_id" value="0"/>\n    <metadata key="identify_id" value="{oid}"/>\n'
                     '   </model_instance>\n')
    model = (head + f' <metadata name="Application">{APP}</metadata>\n'
             ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n <resources>\n' + ''.join(comps) +
             f' </resources>\n <build p:UUID="{uuid.uuid4()}">\n' + ''.join(items) + ' </build>\n</model>\n')
    objfile = head + ' <resources>\n' + ''.join(meshes) + ' </resources>\n <build/>\n</model>\n'
    conf += plate + ['  </plate>\n</config>\n']
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml',
                   '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/content-types">\n <Default Extension="rels" ContentType="application/vnd.openxmlformats-'
                   'package.relationships+xml"/>\n <Default Extension="model" ContentType="application/vnd.ms-package.'
                   '3dmanufacturing-3dmodel+xml"/>\n <Default Extension="config" ContentType="text/xml"/>\n</Types>\n')
        z.writestr('_rels/.rels', f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="{REL}">\n'
                   f' <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="{MODEL_REL}"/>\n</Relationships>\n')
        z.writestr('3D/_rels/3dmodel.model.rels', f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships '
                   f'xmlns="{REL}">\n <Relationship Target="/3D/Objects/object_1.model" Id="rel-1" '
                   f'Type="{MODEL_REL}"/>\n</Relationships>\n')
        z.writestr('3D/3dmodel.model', model)
        z.writestr('3D/Objects/object_1.model', objfile)
        z.writestr('Metadata/model_settings.config', ''.join(conf))
        if layer_gcode:
            z.writestr(GCODE_FILE, '<?xml version="1.0" encoding="utf-8"?>\n<custom_gcodes_per_layer>\n <plate>\n'
                       '  <plate_info id="1"/>\n' +
                       ''.join(f'  <layer top_z="{z_:g}" type="4" extruder="1" color="" extra="{_attr(g)}" '
                               f'gcode="{_attr(g)}"/>\n' for z_, g in layer_gcode) +
                       '  <mode value="SingleExtruder"/>\n </plate>\n</custom_gcodes_per_layer>\n')
        if project:
            z.writestr(PROJECT_FILE, bambu_project.settings(SHOWN_GREEN))


def write_plates(folder, owned, plates, bed, keep_out, project=False):
    """Write a whole set of plates [(file name, objects, plate name, layer G-code)] into folder, all or nothing:
    each is written to a temporary folder inside it (.writing_*, holding this run's process id) and checked; only
    when every one passes are last run's files (the names in folder that owned(name) accepts) moved aside and the
    new ones moved in. If a move fails (a file open in Bambu Studio, say), the new ones are taken out again, last
    run's put back, and the error raised; if any can't be put back, the temporary folder is kept as kept_* with a
    KEPT.txt, and the error names it. Otherwise folder is left as it was on any problem. project=True gives every
    plate the project settings (see write). Returns the problems, [] when written. Temporary folders left by a run
    that died are cleared first (see _dead); a running one's are left alone."""
    names = [p[0] for p in plates]
    if len(names) != len(set(names)) or not all(owned(n) for n in names):
        raise ValueError(f'plate file names repeat or are not ones owned() accepts: {names}')
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(folder):
        if f.startswith('.writing_') and _dead(os.path.join(folder, f)):
            shutil.rmtree(os.path.join(folder, f), ignore_errors=True)
    tmp = tempfile.mkdtemp(prefix='.writing_', dir=folder)
    try:
        with open(os.path.join(tmp, OWNER), 'w') as fh:
            fh.write(str(os.getpid()))
        bad = []
        for fname, obs, title, gcode in plates:
            path = os.path.join(tmp, fname)
            write(path, obs, title, gcode, project)
            bad += [f'{fname}: {b}' for b in check(path, bed, keep_out, project)]
        if not bad:
            _swap(folder, tmp, names, owned)
        return bad
    finally:
        if not os.path.exists(os.path.join(tmp, KEPT)):
            shutil.rmtree(tmp, ignore_errors=True)


def _dead(path):
    """Whether a .writing_ folder is from a run that's gone: not a folder kept after a failed swap, and either its
    owner's process isn't running, it has no owner file and is over NO_OWNER_S old (a live run writes the file
    straight after making the folder), or it's over STALE_S old (process ids get reused)."""
    if not os.path.isdir(path) or os.path.exists(os.path.join(path, KEPT)):
        return False
    age = time.time() - os.path.getmtime(path)
    try:
        with open(os.path.join(path, OWNER)) as fh:
            pid = int(fh.read().strip())
    except (OSError, ValueError):
        return age > NO_OWNER_S
    return age > STALE_S or not _running(pid)


def _running(pid):
    """Whether a process with this id is running. On Windows it asks for the process's exit code (os.kill there
    would end it); elsewhere it sends signal 0, which only checks."""
    if pid == os.getpid():
        return True
    if sys.platform == 'win32':
        k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5          # access denied: it exists, owned by someone else
        try:
            code = ctypes.c_ulong()
            return bool(k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))) and code.value == 259
        finally:                                         # 259: STILL_ACTIVE
            k.CloseHandle(ctypes.c_void_p(h))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _swap(folder, tmp, names, owned):
    """Move last run's owned files from folder into tmp/old, then the new files (names, in tmp) into folder; on any
    failure undo both, each move tried on its own, and raise. If any file can't be moved back, tmp is kept (renamed
    kept_<time> in folder, with a KEPT.txt saying what's in it) and the error raised names it."""
    old = os.path.join(tmp, 'old')
    os.makedirs(old)
    moved, placed = [], []
    try:
        for f in sorted(os.listdir(folder)):
            if owned(f) and os.path.isfile(os.path.join(folder, f)):
                os.replace(os.path.join(folder, f), os.path.join(old, f))
                moved.append(f)
        for fname in names:
            os.replace(os.path.join(tmp, fname), os.path.join(folder, fname))
            placed.append(fname)
    except BaseException as e:
        stuck = []
        for fname in placed:
            try:
                os.replace(os.path.join(folder, fname), os.path.join(tmp, fname))
            except OSError as e2:
                stuck.append(f'{fname}: this run\'s new file, left in {folder} ({e2})')
        for f in moved:
            try:
                os.replace(os.path.join(old, f), os.path.join(folder, f))
            except OSError as e2:
                stuck.append(f'{f}: last run\'s file, not put back ({e2})')
        if not stuck:
            raise
        with open(os.path.join(tmp, KEPT), 'w', encoding='utf-8') as fh:
            fh.write('A plate swap failed and these could not be moved back. Last run\'s files are in old/, this '
                     'run\'s new ones beside it.\n' + '\n'.join(stuck) + '\n')
        kept = os.path.join(folder, 'kept_' + time.strftime('%Y%m%d_%H%M%S'))
        try:
            os.replace(tmp, kept)
        except OSError:
            kept = tmp                                   # KEPT.txt still stops it being cleared
        msg = (f'plate swap failed ({e!r}) and could not be fully undone; last run\'s files are kept in {kept}:\n'
               + '\n'.join(stuck))
        if not isinstance(e, Exception):                 # Ctrl+C and the like stay what they are, after saying where
            print(msg, file=sys.stderr)
            raise
        raise RuntimeError(msg) from e


def _xml(z, name, bad):
    """A file in the 3MF parsed, or None (and the problem added to bad) when it doesn't parse."""
    try:
        return ET.fromstring(z.read(name))
    except ET.ParseError as e:
        bad.append(f'{name} does not parse: {e}')
        return None


def check(path, bed, keep_out, project=False):
    """Re-open a written 3MF and check it: every file is there and parses; every component points at a mesh in the
    object file; every mesh is closed (each edge used once each way) with valid corners; every part has an extruder
    of 1 or 2; every object sits on the bed (z from 0), inside bed = (x0, y0, x1, y1) and clear of keep_out (same
    form), and clear of every other object. A plate with layer G-code or an object's own settings, or any plate when
    project=True, must carry project settings Bambu Studio would load, and be all extruder 1. Returns the problems
    found."""
    bad = []
    ns = {'m': CORE, 'p': PROD}
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        for need in ('[Content_Types].xml', '_rels/.rels', '3D/_rels/3dmodel.model.rels', '3D/3dmodel.model',
                     '3D/Objects/object_1.model', 'Metadata/model_settings.config'):
            if need not in names:
                bad.append(f'missing {need}')
        if bad:
            return bad
        model = _xml(z, '3D/3dmodel.model', bad)
        objs = _xml(z, '3D/Objects/object_1.model', bad)
        conf = _xml(z, 'Metadata/model_settings.config', bad)
        _xml(z, '[Content_Types].xml', bad)
        rels = _xml(z, '_rels/.rels', bad)
        if bad:
            return bad
        own = any(m.get('key') not in OWN for o in conf.iterfind('object') for m in o.iterfind('metadata'))
        if GCODE_FILE in names:
            codes = _xml(z, GCODE_FILE, bad)
            layers = codes.findall('plate/layer') if codes is not None else []
            if codes is not None and (codes.tag != 'custom_gcodes_per_layer' or codes.find('plate/plate_info') is None
                                      or not layers):
                bad.append(f'{GCODE_FILE} is not laid out as Bambu Studio reads it')
            try:
                zs = [float(c.get('top_z')) for c in layers]
            except (TypeError, ValueError):
                bad.append(f'{GCODE_FILE}: a layer has no top_z or one that is not a number')
                zs = []
            if zs != sorted(set(zs)) or any(c.get('type') != '4' or not c.get('extra') for c in layers):
                bad.append(f'{GCODE_FILE}: layers out of order, repeated, or not custom G-code')
        if project or GCODE_FILE in names or own:
            if PROJECT_FILE not in names:
                bad.append(f'missing {PROJECT_FILE}: Bambu Studio drops layer G-code and object settings without it, '
                           'and opens the plate without the printer, process and filament')
            else:
                bad += bambu_project.problems(z.read(PROJECT_FILE).decode('utf-8', 'replace'))
            if any(m.get('value') != '1' for o in conf.iterfind('object') for p in o.iterfind('part')
                   for m in p.iterfind('metadata') if m.get('key') == 'extruder'):
                bad.append('project settings on a plate with a part not on extruder 1')
    if not any(r.get('Target') == '/3D/3dmodel.model' for r in rels):
        bad.append('_rels/.rels does not point at the model')
    ids = [o.get('id') for o in [*objs.iterfind('m:resources/m:object', ns), *model.iterfind('m:resources/m:object', ns)]]
    if len(ids) != len(set(ids)):
        bad.append('object ids are used twice')
    meshes = {}
    for o in objs.iterfind('m:resources/m:object', ns):
        vs = [tuple(float(v.get(a)) for a in 'xyz') for v in o.iterfind('m:mesh/m:vertices/m:vertex', ns)]
        ts = [tuple(int(t.get(a)) for a in ('v1', 'v2', 'v3')) for t in o.iterfind('m:mesh/m:triangles/m:triangle', ns)]
        oid = o.get('id')
        if not vs or not ts:
            bad.append(f'mesh {oid} is empty')
            continue
        if any(not 0 <= i < len(vs) for t in ts for i in t):
            bad.append(f'mesh {oid} has a triangle corner out of range')
            continue
        edges = collections.Counter((t[i], t[(i + 1) % 3]) for t in ts for i in range(3))
        open_ = sum(1 for (a, b), n in edges.items() if n != 1 or edges.get((b, a)) != 1)
        if open_:
            bad.append(f'mesh {oid} ({o.get("name")}) is not closed: {open_} edges')
        meshes[oid] = vs
    ext = {}
    for o in conf.iterfind('object'):
        for p in o.iterfind('part'):
            e = [m.get('value') for m in p.iterfind('metadata') if m.get('key') == 'extruder']
            if e[:1] not in (['1'], ['2']):
                bad.append(f'object {o.get("id")} part {p.get("id")} has no extruder 1 or 2')
            ext[p.get('id')] = e[:1]
    on_plate = {m.get('value') for i in conf.iterfind('plate/model_instance') for m in i.iterfind('metadata')
                if m.get('key') == 'object_id'}
    boxes = []
    items = {i.get('objectid'): i for i in model.iterfind('m:build/m:item', ns)}
    for o in model.iterfind('m:resources/m:object', ns):
        oid = o.get('id')
        if oid not in items:
            bad.append(f'object {oid} is not in the build')
            continue
        if oid not in on_plate:
            bad.append(f'object {oid} is not on plate 1')
        t = [float(v) for v in items[oid].get('transform').split()]
        pts = []
        for c in o.iterfind('m:components/m:component', ns):
            pid = c.get('objectid')
            if c.get(f'{{{PROD}}}path') != '/3D/Objects/object_1.model' or pid not in meshes:
                bad.append(f'object {oid} has a component that points at nothing')
                continue
            if pid not in ext:
                bad.append(f'object {oid} part {pid} is missing from model_settings.config')
            pts += [(x + t[9], y + t[10], z + t[11]) for x, y, z in meshes[pid]]
        if not pts:
            bad.append(f'object {oid} has no parts')
            continue
        bx = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
        zmin = min(p[2] for p in pts)
        if abs(zmin) > 0.01:
            bad.append(f'object {oid} starts at z {zmin:.2f}, not on the bed')
        if bx[0] < bed[0] - 0.01 or bx[1] < bed[1] - 0.01 or bx[2] > bed[2] + 0.01 or bx[3] > bed[3] + 0.01:
            bad.append(f'object {oid} is off the usable bed: {bx}')
        if bx[0] < keep_out[2] and keep_out[0] < bx[2] and bx[1] < keep_out[3] and keep_out[1] < bx[3]:
            bad.append(f'object {oid} is in the prime tower corner')
        boxes.append((oid, bx))
    for i, (a, p) in enumerate(boxes):
        for b, q in boxes[i + 1:]:
            if p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]:
                bad.append(f'objects {a} and {b} overlap')
    return bad
