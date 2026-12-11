// Shape this vibe: the five dials, patterns, colours at once, and Listening (what each light follows, with
// nudges, pins, how freely roles move and what each kind of light leans towards).
// Listening is live on the desk. The dials, patterns and saving vibes wait on a desk update, and say so.
import 'dart:convert';

import 'package:flutter/material.dart';

import 'desk.dart';
import 'theme.dart';
import 'widgets.dart';

// The desk's built-in vibes (lightdesk/vibes.py BUILT_IN), shown as they are.
const builtInDials = {
  'ambient': [30, 5, 10, 30, 20],
  'chill': [45, 30, 25, 45, 30],
  'groove': [70, 60, 50, 60, 45],
  'party': [85, 80, 70, 80, 65],
  'hype': [100, 95, 90, 90, 85],
};
const dialKeys = ['contrast', 'pulse', 'motion', 'colour', 'darkness', 'attack', 'fade'];
const dials = [
  ('Contrast', 'Even', 'Big quiet-to-loud difference'),
  ('Pulse', 'Glides', 'Hits with the drums'),
  ('Motion', 'Together', 'Moves round the room'),
  ('Colour', 'Steady and soft', 'Lively and vivid'),
  ('Darkness', 'Always a glow', 'Real blackouts'),
  ('Attack', 'Snappy', 'Soft'),   // how fast light rises on a hit
  ('Fade', 'Short', 'Long'),      // how long it takes to die away
];
const barPatterns = [
  ('shimmer', 'Shimmer'), ('field', 'Field'), ('edge', 'Edge'), ('pacifica', 'Ocean'), ('embers', 'Embers'), ('twinkle', 'Twinkle'),
  ('phaser', 'Phaser'), ('waterfall', 'Waterfall'), ('meter', 'Meter'), ('spectrum', 'Spectrum'), ('ripples', 'Ripples'), ('stack', 'Build-up'),
];
const roomPatterns = [
  ('mirror', 'Mirror'), ('ping-pong', 'Ping-pong'), ('call-response', 'Call and response'), ('centre-out', 'Centre out'),
  ('outside-in', 'Outside in'), ('sweep', 'Sweep'), ('rising', 'Rising'), ('sparkle', 'Sparkle'),
];
// The music's parts and where each kind of light starts leaning (lightdesk/director.py ORCH_PARTS, LEANS).
const parts = [('kick_bass', 'Kick and bass'), ('snare_hats', 'Snare and hats'), ('held', 'Held notes'), ('voice', 'Voice'), ('mix', 'Whole mix')];
const kinds = {
  'wall': 'Eye-level lamps',
  'table': 'Table lamps',
  'ceiling': 'Ceiling lights',
  'floor': 'Strips (the light bar)',
  'far': 'Far-off lights',
};
const defaultLeans = {
  'wall': {'kick_bass': 0.55, 'snare_hats': 0.10, 'held': 0.15, 'voice': 0.05, 'mix': 0.15},
  'table': {'kick_bass': 0.50, 'snare_hats': 0.10, 'held': 0.20, 'voice': 0.05, 'mix': 0.15},
  'ceiling': {'kick_bass': 0.05, 'snare_hats': 0.05, 'held': 0.45, 'voice': 0.30, 'mix': 0.15},
  'floor': {'kick_bass': 0.10, 'snare_hats': 0.45, 'held': 0.20, 'voice': 0.05, 'mix': 0.20},
  'far': {'kick_bass': 0.15, 'snare_hats': 0.00, 'held': 0.30, 'voice': 0.00, 'mix': 0.55},
};
String partName(String k) => parts.firstWhere((p) => p.$1 == k, orElse: () => (k, k)).$2;

class VibePage extends StatefulWidget {
  final Desk desk;
  final String vibe;
  final bool asNew;
  const VibePage({super.key, required this.desk, required this.vibe, this.asNew = false});
  @override
  State<VibePage> createState() => _VibePageState();
}

class _VibePageState extends State<VibePage> {
  String? openLight;
  bool kindsOpen = false;
  final t = Throttle(120);
  final tryT = Throttle(150);
  J? draft;            // the vibe being shaped: dials (0-1), bar, room, colours
  String? editing;     // the vibe's id; null for a new one
  bool tried = false;  // something has been shown on the lights
  late final Desk d = widget.desk;

  @override
  void initState() {
    super.initState();
    editing = widget.asNew || widget.vibe == 'auto' ? null : widget.vibe;
    d.onVibeSaved = (id) {
      if (!mounted || id == null) return;
      if (editing == null) {
        // A new vibe: play it, and keep shaping it under its own name.
        d.tune('music', {'vibe': id});
        setState(() => editing = id);
        toast(context, 'New vibe', '${d.vibe(id)?['name'] ?? 'It'} is saved and playing.');
      }
    };
  }

  @override
  void dispose() {
    if (tried) d.vibeTry(editing, null); // the room goes back to the chosen vibe
    d.onVibeSaved = null;
    super.dispose();
  }

  String get _from => widget.vibe == 'auto' ? (d.mode['vibeNow'] as String? ?? 'groove') : widget.vibe;

  /// The settings saved for this vibe (or for the one a new vibe starts from).
  J? _saved() {
    final v = d.vibe(editing ?? _from);
    if (v == null) return null;
    return {
      'dials': Map<String, dynamic>.from(v['dials'] as Map),
      'bar': List<String>.from(v['bar']),
      'room': List<String>.from(v['room']),
      'colours': v['colours'],
    };
  }

  void _change(void Function(J draft) edit) {
    setState(() => edit(draft!));
    tried = true;
    tryT(() => d.vibeTry(editing, draft, from: editing == null ? _from : null));
  }

  bool get _dirty => draft != null && jsonEncode(draft) != jsonEncode(_saved());

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: ListenableBuilder(
        listenable: widget.desk,
        builder: (context, _) {
          final vibes = Map<String, dynamic>.from(d.mode['vibes'] ?? const {});
          final auto = widget.vibe == 'auto' && !widget.asNew;
          final live = d.vibeBook != null;
          draft ??= live ? _saved() : null;
          final id = editing ?? _from;
          final isNew = editing == null && !auto;
          final name = vibes[id] as String? ?? id;
          final mine = editing != null && d.isMine(editing!);
          final saved = d.vibe(id);
          final motion = (((draft?['dials'] as Map?)?['motion'] as num?) ?? ((builtInDials[id] ?? builtInDials['groove']!)[2] / 100)) * 100;
          final children = <Widget>[
            PageHead(
              back: 'Music',
              title: isNew ? 'New vibe' : (auto ? 'Auto' : name),
              note: isNew ? 'starting from ${vibes[_from] ?? _from}' : auto ? 'moves with each song' : mine ? 'yours' : 'built in',
            ),
            const SizedBox(height: 6),
            const Why('Changes show on the lights as you make them, so shape it by watching the room.'),
          ];
          if (auto) {
            children.add(Group(title: 'How Auto works', children: [
              Why("Auto doesn't have its own settings: it moves between the vibes with each song. Lean it towards a vibe and set its range "
                  'on the Music page, or shape the vibes it moves between: '
                  '${vibes.entries.where((e) => e.key != 'auto').map((e) => e.value).join(', ')}.'),
            ]));
          } else if (!live || draft == null) {
            final values = builtInDials[widget.vibe] ?? builtInDials['groove']!;
            children.add(Group(title: 'Feel', note: 'the five dials', children: [
              NotYet("Vibes can't be reshaped on this desk yet. These are $name's settings as built in."),
              for (final (i, (label, lo, hi)) in dials.take(values.length).indexed)
                Dial(label: label, value: values[i].toDouble(), low: lo, high: hi, enabled: false, onChanged: (_) {}),
            ]));
          } else {
            final dl = Map<String, dynamic>.from(draft!['dials'] as Map);
            final bar = List<String>.from(draft!['bar']), room = List<String>.from(draft!['room']);
            final barList = List<List>.from(d.vibeBook?['barPatterns'] ?? barPatterns.map((p) => [p.$1, p.$2, '']));
            final roomList = List<List>.from(d.vibeBook?['roomPatterns'] ?? roomPatterns.map((p) => [p.$1, p.$2, '']));
            void toggle(String key, String p) => _change((x) {
                  final l = List<String>.from(x[key]);
                  l.contains(p) ? l.remove(p) : l.add(p);
                  x[key] = l;
                });
            children.addAll([
              Group(title: 'Feel', note: dl.containsKey('attack') ? 'how it moves' : 'the five dials', children: [
                for (final (i, (label, lo, hi)) in dials.indexed)
                  if (dl.containsKey(dialKeys[i]))
                  Dial(
                    label: label,
                    value: ((dl[dialKeys[i]] as num?) ?? 0) * 100.0,
                    low: lo,
                    high: hi,
                    onChanged: (v) => _change((x) => (x['dials'] as Map)[dialKeys[i]] = (v * 10).round() / 1000),
                  ),
                if (dl.containsKey('attack'))
                  const Why('Attack: how fast light rises on a hit. Fade: how long it takes to die away. 50% is how the vibe '
                      'has always been. They matter most in Music; Living and Theatre stay calm.', size: 12),
              ]),
              Group(title: 'Bar patterns', note: '${bar.length} of ${barList.length}', children: [
                Pills(children: [
                  for (final p in barList) Pill(p[1] as String, on: bar.contains(p[0]), height: 36, onTap: () => toggle('bar', p[0] as String)),
                ]),
              ]),
              Group(title: 'Room patterns', note: room.isEmpty ? 'none: the room moves together' : '${room.length} in use', children: [
                Pills(children: [
                  for (final p in roomList) Pill(p[1] as String, on: room.contains(p[0]), height: 36, onTap: () => toggle('room', p[0] as String)),
                ]),
              ]),
              Group(title: 'Colour', children: [
                const SideRow(title: 'Colours at once', sub: 'more colours in the room at its peaks', trailing: SizedBox.shrink()),
                Pills(children: [
                  for (final n in [1, 2, 3, 4]) Pill('$n', on: draft!['colours'] == n, height: 36, onTap: () => _change((x) => x['colours'] = n)),
                ]),
              ]),
            ]);
          }
          children.add(_listening(d, motion.round()));
          if (!auto && live && draft != null) {
            final builtIn = editing != null && !mine;
            children.add(Row(children: [
              if (builtIn)
                Expanded(
                  child: WideButton('Reset', onTap: (saved?['changed'] == true || _dirty)
                      ? () {
                          d.vibeReset(editing!);
                          setState(() => draft = null); // picks up the built-in settings again
                          tried = false;
                          toast(context, 'Reset', '$name is back to how it started.');
                        }
                      : null),
                ),
              if (mine) Expanded(child: WideButton('Delete', onTap: () => _confirmDelete(name))),
              if (editing == null) Expanded(child: WideButton('Cancel', onTap: () => Navigator.of(context).maybePop())),
              const SizedBox(width: 8),
              Expanded(child: WideButton('Save as new', onTap: _saveAsNew)),
              const SizedBox(width: 8),
              Expanded(
                child: WideButton('Save', primary: true, onTap: editing == null
                    ? _saveAsNew
                    : _dirty
                        ? () {
                            d.vibeSave(editing, draft!);
                            tried = false;
                            toast(context, 'Saved', '$name keeps these settings.');
                          }
                        : null),
              ),
            ]));
          }
          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 40),
            children: [for (final c in children) Padding(padding: const EdgeInsets.only(bottom: 12), child: c)],
          );
        },
      ),
    );
  }

  String get _vibeWord {
    final vibes = Map<String, dynamic>.from(widget.desk.mode['vibes'] ?? const {});
    return vibes[editing ?? _from] as String? ?? _from;
  }

  void _saveAsNew() {
    final name = TextEditingController();
    String? error;
    showSheet(context, (ctx) => StatefulBuilder(builder: (ctx, set) {
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
            Text('Name your vibe', style: display(19)),
            const SizedBox(height: 10),
            TextField(
              controller: name,
              autofocus: true,
              maxLength: 24,
              style: body(16),
              decoration: InputDecoration(hintText: 'Sunday records', counterText: '', errorText: error),
              onChanged: (_) {
                if (error != null) set(() => error = null);
              },
            ),
            const SizedBox(height: 6),
            const Why('It appears next to the other vibes, marked as yours. You can change or delete it any time.', size: 12),
            const SizedBox(height: 12),
            Row(children: [
              Expanded(child: WideButton('Cancel', onTap: () => Navigator.of(ctx).pop())),
              const SizedBox(width: 8),
              Expanded(
                child: WideButton('Save vibe', primary: true, onTap: () {
                  final n = name.text.trim();
                  final names = Map<String, dynamic>.from(d.mode['vibes'] ?? const {}).values;
                  final taken = names.any((v) => (v as String).toLowerCase() == n.toLowerCase());
                  if (n.isEmpty || taken) return set(() => error = n.isEmpty ? 'Give it a name first' : "That name's taken");
                  d.vibeSave(null, draft!, name: n, from: editing ?? _from);
                  tried = false;
                  setState(() => editing = null); // the desk's reply (vibe_saved) switches to the new one
                  Navigator.of(ctx).pop();
                }),
              ),
            ]),
          ]);
        }));
  }

  void _confirmDelete(String name) {
    showSheet(context, (ctx) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
          Text('Delete $name?', style: display(19)),
          const SizedBox(height: 8),
          const Why("It can't be brought back. If it's playing, Auto takes over.", size: 13),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(child: WideButton('Keep it', onTap: () => Navigator.of(ctx).pop())),
            const SizedBox(width: 8),
            Expanded(
              child: WideButton('Delete', primary: true, onTap: () {
                d.vibeDelete(editing!);
                tried = false;
                Navigator.of(ctx).pop();
                Navigator.of(context).maybePop();
                toast(context, 'Deleted', '$name is gone.');
              }),
            ),
          ]),
        ]));
  }

  /// Each light's kind, which sets where it starts leaning: its mount on the plan, or far-off if it isn't on it.
  String kindOf(Desk d, String id) {
    final onPlan = Map<String, dynamic>.from(d.room['lights'] ?? const {})[id];
    if (onPlan == null) return 'far';
    final m = onPlan['mount'] as String? ?? 'ceiling';
    return kinds.containsKey(m) ? m : 'ceiling';
  }

  Widget _listening(Desk d, int motion) {
    final o = d.roleSettings;
    final fluid = o['fluidity'] as num?;
    final arr = Map<String, dynamic>.from(d.running?['arrangement'] ?? const {});
    final nudges = Map<String, dynamic>.from(o['nudges'] ?? const {});
    final pins = Map<String, dynamic>.from(o['pins'] ?? const {});
    // One row per light, with a fixture's bulbs as one light.
    final rows = <(String, List<String>)>[];
    final seen = <String>{};
    for (final id in d.allIds) {
      if (seen.contains(id)) continue;
      final f = d.fixtureOf(id);
      if (f != null) {
        final bulbs = List<String>.from(f['bulbs']).where(d.allIds.contains).toList();
        seen.addAll(bulbs);
        rows.add((f['name'] as String, bulbs));
      } else {
        seen.add(id);
        rows.add((d.lightName(id), [id]));
      }
    }
    final out = <Widget>[
      const Why("Each light follows a blend of the music's parts. Parts that are playing get more of the room; the blend reshapes at "
          'musical moments and comes back when a section returns. Where a light sits is a lean, not a lock.', size: 12),
      SideRow(
        title: 'How freely roles move',
        sub: fluid == null ? 'the vibe decides ($motion% for $_vibeWord)' : 'your setting',
        trailing: SmallButton(fluid == null ? 'Vibe decides' : 'Set by you', on: fluid != null, onTap: () {
          d.roleSettingsTune({'fluidity': fluid == null ? motion / 100 : null});
        }),
      ),
      if (fluid != null)
        Dial(label: 'Roles move', value: fluid * 100.0, low: 'Settled', high: 'Free', onChanged: (v) => t(() => d.roleSettingsTune({'fluidity': v / 100}))),
    ];
    for (final (name, ids) in rows) {
      final first = ids.first;
      final a = arr[first] as Map?;
      final pinned = pins[first] as String?;
      final nudged = (nudges[first] as Map?)?.values.any((v) => (v as num) != 0) ?? false;
      final now = a == null
          ? 'starts when Music plays'
          : (a['parts'] as List).map((p) => '${p[0]} ${((p[1] as num) * 100).round()}%').join(' · ');
      out.add(SideRow(
        title: '$name${ids.length > 1 ? ' (${ids.length} bulbs)' : ''}${pinned != null ? ' · pinned' : nudged ? ' · nudged' : ''}',
        sub: 'now: $now',
        button: openLight == name ? 'Done' : 'Adjust',
        onTap: () => setState(() => openLight = openLight == name ? null : name),
      ));
      if (openLight == name) out.add(_adjust(d, name, ids, nudges, pinned));
    }
    out.add(LinkText(kindsOpen ? 'Hide what each kind of light leans towards' : 'What each kind of light leans towards ›',
        onTap: () => setState(() => kindsOpen = !kindsOpen)));
    if (kindsOpen) {
      final leans = Map<String, dynamic>.from(o['leans'] ?? const {});
      for (final e in kinds.entries) {
        out.add(Group(title: e.value, note: 'a starting lean', colour: C.card2, children: [
          for (final (k, label) in parts)
            Dial(
              label: label,
              value: (((leans[e.key] as Map?)?[k] as num?) ?? defaultLeans[e.key]![k]!) * 100.0,
              low: 'None',
              high: 'Most',
              onChanged: (v) => t(() => d.roleSettingsTune({'lean': {'kind': e.key, 'part': k, 'amount': v / 100}})),
            ),
        ]));
      }
    }
    return Group(title: 'Listening', note: 'moves with the music', children: out);
  }

  Widget _adjust(Desk d, String name, List<String> ids, Map<String, dynamic> nudges, String? pinned) {
    final kind = kindOf(d, ids.first);
    final lean = defaultLeans[kind]!;
    final top = lean.entries.reduce((a, b) => a.value >= b.value ? a : b).key;
    final n = Map<String, dynamic>.from(nudges[ids.first] ?? const {});
    void nudge(String part, double amount) {
      for (final id in ids) {
        d.roleSettingsTune({'nudge': {'light': id, 'part': part, 'amount': amount}});
      }
    }

    void pin(String? part) {
      for (final id in ids) {
        d.roleSettingsTune({'pin': {'light': id, 'part': part}});
      }
    }

    return Group(
      title: name,
      note: '${kinds[kind]!.toLowerCase()} lean towards ${partName(top).toLowerCase()}',
      colour: C.card2,
      children: [
        Row(children: [
          const SizedBox(width: 104),
          Expanded(child: Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
            Text('less', style: body(11, color: C.label)),
            Text('more', style: body(11, color: C.label)),
          ])),
          const SizedBox(width: 50),
        ]),
        for (final (k, label) in parts)
          Row(children: [
            SizedBox(width: 104, child: Text(label, style: body(12))),
            Expanded(
              child: DragBar(
                value: (((n[k] as num?) ?? 0) + 1) * 50.0,
                height: 30,
                radius: 10,
                centreMark: true,
                semantic: '$label nudge',
                text: (_) => '',
                onChanged: (v) => t(() => nudge(k, (v / 50 - 1))),
              ),
            ),
            SizedBox(
              width: 50,
              child: Builder(builder: (_) {
                final v = (((n[k] as num?) ?? 0) * 50).round();
                return Text(v == 0 ? 'even' : v > 0 ? '+$v' : '$v', textAlign: TextAlign.right, style: body(12, color: C.muted));
              }),
            ),
          ]),
        Row(children: [
          Text('Pin', style: body(13, weight: FontWeight.w700)),
          const SizedBox(width: 8),
          Text('for a special case: always this part', style: body(12, color: C.muted)),
        ]),
        Pills(children: [
          Pill('Not pinned', on: pinned == null, height: 36, onTap: () => pin(null)),
          for (final (k, label) in parts) Pill(label, on: pinned == k, height: 36, onTap: () => pin(k)),
        ]),
        LinkText('Back to how it starts', onTap: () {
          for (final (k, _) in parts) {
            nudge(k, 0);
          }
          pin(null);
        }),
      ],
    );
  }
}
