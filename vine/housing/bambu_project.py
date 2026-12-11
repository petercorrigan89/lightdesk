"""The project settings Bambu Studio needs inside a plate file before it keeps the file's own settings.

Bambu Studio only keeps an object's own settings (a flow ratio) and the per-layer G-code (the temperature tower's
changes) when the 3MF also carries a valid Metadata/project_settings.config. Without one it resets every object's
config to its extruder alone and skips custom_gcode_per_layer.xml (Plater.cpp, load_files: the `!load_config`
branch and the plates_custom_gcodes step; same at tag v02.09.02.62 and on master). The project settings must also be
complete: Bambu Studio fills missing keys with its built-in defaults, not with the printer's profile.

So this builds the whole flattened set, the way Bambu Studio writes it when it saves a project (PresetBundle::
full_fff_config with one filament): the printer, process and filament system profiles each resolved (parent chain,
then its includes, then its own keys), merged process + printer + filament, then the project's own keys added.
The result is kept in SNAPSHOT (committed), so making the plates needs no Bambu Studio files.

Made from BambuStudio tag v02.09.02.62 (resources/profiles/BBL, profile version 02.09.00.89):
    Bambu Lab H2S 0.4 nozzle  /  0.20mm Standard @BBL H2S  /  Bambu PETG HF @BBL H2S

NOT YET CONFIRMED IN BAMBU STUDIO: checked against its source and profiles only. PRINT.md's Trip 1 has the steps
that confirm it (the tower's layer markers and the flow blocks' Flow ratio), and a fallback if it fails.

Remake the snapshot from a BambuStudio checkout or install (its resources/profiles folder):
    python vine/housing/bambu_project.py <profiles folder>
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SNAPSHOT = os.path.join(HERE, 'bambu_h2s_petg_hf_0.20.json')
APP_VERSION = '02.09.02.62'      # the BambuStudio release the profiles came from (goes in the 3MF's Application)
PRINTER, PROCESS, FILAMENT = 'Bambu Lab H2S 0.4 nozzle', '0.20mm Standard @BBL H2S', 'Bambu PETG HF @BBL H2S'
# Profile keys Bambu Studio reads as the preset's own details, not settings (Config.cpp load_from_json)
META = {'version', 'is_custom_defined', 'name', 'url', 'type', 'setting_id', 'filament_id', 'from', 'description',
        'instantiation', 'inherits', 'include'}
# Keys full_fff_config erases from the saved project settings
ERASED = {'compatible_prints', 'compatible_prints_condition', 'compatible_printers', 'compatible_printers_condition',
          'inherits', 'different_settings_to_system', 'filament_map_2'}


def flatten(profiles):
    """The whole project settings from a BambuStudio resources/profiles folder: {key: str or [str]}. Also returns
    the include keys that override a value the parent chain set (Bambu Studio skips an include's key when it equals
    the built-in default, which this can't see; any listed here need checking by hand)."""
    index = _load(os.path.join(profiles, 'BBL.json'))
    subs = {e['name']: e['sub_path'] for kind in ('machine_model_list', 'machine_list', 'process_list',
                                                    'filament_list') for e in index.get(kind, [])}
    clashes = []

    def raw(name):
        return _load(os.path.join(profiles, 'BBL', subs[name]))

    def resolve(name):
        j = raw(name)
        out = resolve(j['inherits']) if j.get('inherits') else {}
        for inc in j.get('include', []):
            own = {k: v for k, v in raw(inc).items() if k not in META}
            clashes.extend(f'{name}: {inc} sets {k}' for k, v in own.items() if k in out and out[k] != v)
            out.update(own)
        out.update({k: v for k, v in j.items() if k not in META})
        return out

    fil_id, name = None, FILAMENT   # the filament's id: its own, else the nearest one up its parent chain
    while not fil_id and name:      # an empty id ("") counts as none, like a missing one
        j = raw(name)
        fil_id, name = j.get('filament_id'), j.get('inherits')
    if not fil_id:
        sys.exit(f'{FILAMENT}: no filament_id anywhere up its parent chain')
    cfg = {}
    for name in (PROCESS, PRINTER, FILAMENT):
        cfg.update(resolve(name))
    for k in ERASED:
        cfg.pop(k, None)
    cfg.update({
        'print_settings_id': PROCESS, 'printer_settings_id': PRINTER, 'filament_settings_id': [FILAMENT],
        'filament_ids': [fil_id], 'filament_map': ['1'],
        'filament_self_index': ['1'] * len(cfg.get('filament_extruder_variant', [''])),
        'curr_bed_type': 'Textured PEI Plate'})
    return cfg, clashes


def settings(colour):
    """The project settings for a one-filament plate (filament 1, colour '#RRGGBB'), as Bambu Studio's
    project_settings.config text."""
    with open(SNAPSHOT, encoding='utf-8') as f:
        cfg = json.load(f)
    cfg['filament_colour'] = [colour]
    head = {'version': APP_VERSION, 'name': 'project_settings', 'from': 'project'}
    return json.dumps(head | cfg, indent=4, ensure_ascii=False) + '\n'


def layers():
    """(first layer height, layer height) in mm, from the process in the snapshot."""
    with open(SNAPSHOT, encoding='utf-8') as f:
        cfg = json.load(f)
    return float(cfg['initial_layer_print_height']), float(cfg['layer_height'])


def problems(text):
    """What would stop Bambu Studio loading these project settings (PresetBundle::check_project_config, and
    load_config_file_config's filament_colour test): [] when none."""
    try:
        cfg = json.loads(text)
    except ValueError as e:
        return [f'project settings do not parse: {e}']
    if not isinstance(cfg, dict):
        return ['project settings are not a JSON object']
    bad = []
    colours = cfg.get('filament_colour') or []
    if not colours:
        bad.append('project settings have no filament_colour')
    if 'extruder_variant_list' in cfg:
        variants, index = cfg.get('filament_extruder_variant', []), cfg.get('filament_self_index', [])
        if len(variants) != len(index) or len(variants) < len(colours):
            bad.append('project settings: filament variant lists do not line up')
    nozzles = cfg.get('nozzle_diameter', [])
    if isinstance(nozzles, list) and len(nozzles) > 1 and len(cfg.get('extruder_type', [])) != len(nozzles):
        bad.append('project settings: extruder_type does not match nozzle_diameter')
    for k in ('print_settings_id', 'printer_settings_id', 'filament_settings_id', 'layer_height',
              'initial_layer_print_height', 'machine_start_gcode'):
        if k not in cfg:
            bad.append(f'project settings are missing {k}')
    return bad


def _load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


if __name__ == '__main__':
    cfg, clashes = flatten(sys.argv[1])
    with open(SNAPSHOT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(cfg, f, indent=1, ensure_ascii=False, sort_keys=True)
        f.write('\n')
    print(f'{SNAPSHOT}: {len(cfg)} settings')
    for c in clashes:
        print('check by hand:', c)
