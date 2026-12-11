// What you're controlling: All, a room, a group or a bulb. Lights that share a fixture (the Sofa light, the
// Island light) show as one light you can tap, with their bulbs inside it.
import 'package:flutter/material.dart';

import 'desk.dart';
import 'theme.dart';
import 'widgets.dart';

class ScopeButton extends StatelessWidget {
  final Desk desk;
  const ScopeButton({super.key, required this.desk});
  @override
  Widget build(BuildContext context) {
    final n = desk.idsIn(desk.scope).length;
    return GestureDetector(
      onTap: () => showSheet(context, (_) => ScopeSheet(desk: desk)),
      child: Container(
        height: 38,
        padding: const EdgeInsets.symmetric(horizontal: 14),
        decoration: BoxDecoration(color: C.card, borderRadius: BorderRadius.circular(19), border: Border.all(color: C.line)),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 120),
            child: Text(desk.scopeName(desk.scope), overflow: TextOverflow.ellipsis, style: body(13, weight: FontWeight.w700)),
          ),
          Text(' · $n light${n == 1 ? '' : 's'}', style: body(13)),
          const Icon(Icons.arrow_drop_down, size: 20, color: C.ink),
        ]),
      ),
    );
  }
}

class ScopeSheet extends StatefulWidget {
  final Desk desk;
  const ScopeSheet({super.key, required this.desk});
  @override
  State<ScopeSheet> createState() => _ScopeSheetState();
}

class _ScopeSheetState extends State<ScopeSheet> {
  late String tab = switch (widget.desk.scope.kind) { 'group' => 'groups', 'bulb' || 'fixture' => 'bulbs', _ => 'rooms' };
  final open = <String>{};

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.desk,
      builder: (context, _) {
        final d = widget.desk;
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
          Text("What you're controlling", style: display(19)),
          const SizedBox(height: 10),
          Seg(items: const [('rooms', 'Rooms'), ('groups', 'Groups'), ('bulbs', 'Bulbs')], current: tab, onPick: (v) => setState(() => tab = v)),
          const SizedBox(height: 10),
          Flexible(child: ListView(shrinkWrap: true, children: _rows(d))),
        ]);
      },
    );
  }

  void _pick(Scope s) {
    widget.desk.setScope(s);
    Navigator.of(context).pop();
  }

  Widget _row(Scope s, String name, String sub, String level, {Widget? trailing, double indent = 0, VoidCallback? onLong}) {
    final on = widget.desk.scope == s;
    return Padding(
      padding: EdgeInsets.only(bottom: 6, left: indent),
      child: Semantics(
        button: true,
        selected: on,
        child: GestureDetector(
          onTap: () => _pick(s),
          onLongPress: onLong,
          child: Container(
            padding: const EdgeInsets.fromLTRB(14, 10, 10, 10),
            decoration: BoxDecoration(
              color: C.card,
              borderRadius: BorderRadius.circular(16),
              border: Border.all(color: on ? C.ink : Colors.transparent, width: 2),
            ),
            child: Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  ticked(on, name, style: body(15, weight: FontWeight.w700)),
                  if (sub.isNotEmpty) Text(sub, style: body(12, color: C.muted)),
                ]),
              ),
              if (level.isNotEmpty) Padding(padding: const EdgeInsets.only(left: 8, right: 4), child: Text(level, style: display(17))),
              ?trailing,
            ]),
          ),
        ),
      ),
    );
  }

  Widget _head(String t) => Padding(padding: const EdgeInsets.only(top: 4, bottom: 6), child: Caps(t));

  String _lvl(List<String> ids) {
    if (ids.isEmpty) return '';
    final v = widget.desk.levelOf(ids);
    return v == 0 ? 'Off' : '$v%';
  }

  List<Widget> _rows(Desk d) {
    if (tab == 'rooms') {
      final rooms = d.rooms;
      final inAll = rooms.where((r) => r['in_all'] != false).toList();
      final alone = rooms.where((r) => r['in_all'] == false).toList();
      String sub(Map r, bool partOfAll) {
        final n = (r['lights'] as List).length;
        if (n == 0) return 'No lights yet';
        return '$n light${n == 1 ? '' : 's'}${partOfAll ? ' · part of All' : ''}';
      }

      return [
        _row(Scope.all, 'All', 'Everything except the rooms on their own', '${d.shownLevel}%'),
        for (final r in inAll) _row(Scope('room', r['name'] as String), r['name'] as String, sub(r, true), _lvl(List<String>.from(r['lights']))),
        if (alone.isNotEmpty) _head('On their own'),
        for (final r in alone)
          _row(Scope('room', r['name'] as String), r['name'] as String, sub(r, false),
              (r['lights'] as List).isEmpty ? '' : _lvl(List<String>.from(r['lights']))),
      ];
    }
    if (tab == 'groups') {
      return [
        for (final g in d.allGroups)
          _row(
            Scope('group', g['id'] as String),
            g['name'] as String,
            List<String>.from(g['lights']).map(d.lightName).join(', ') + (g['mine'] == true ? ' · made on this phone' : ''),
            '',
            trailing: g['mine'] == true
                ? IconButton(
                    tooltip: 'Change ${g['name']}',
                    icon: const Icon(Icons.more_horiz, color: C.muted),
                    onPressed: () => groupEditor(context, d, g),
                  )
                : null,
          ),
        const SizedBox(height: 4),
        GestureDetector(
          onTap: () => groupEditor(context, d, null),
          child: Container(
            height: 44,
            alignment: Alignment.center,
            decoration: BoxDecoration(borderRadius: BorderRadius.circular(14), border: Border.all(color: const Color(0xFF3A3E48))),
            child: Text('+ Make a group from any bulbs', style: body(13, color: C.accent)),
          ),
        ),
      ];
    }
    // Bulbs: fixtures as one light each (their bulbs inside), then every other light.
    final inFixture = {for (final f in d.fixtures) ...List<String>.from(f['bulbs'])};
    final out = <Widget>[];
    for (final f in d.fixtures) {
      final id = f['id'] as String;
      final bulbs = List<String>.from(f['bulbs']);
      final isOpen = open.contains(id) || (d.scope.kind == 'bulb' && bulbs.contains(d.scope.id));
      out.add(_row(
        Scope('fixture', id),
        f['name'] as String,
        '${bulbs.length} bulbs ${f['shape'] == 'ring' ? 'in a ring' : 'in a line'} · one light',
        _lvl(bulbs),
        trailing: TextButton(
          onPressed: () => setState(() => isOpen ? open.remove(id) : open.add(id)),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            Text('Bulbs', style: body(12, color: C.accent)),
            Icon(isOpen ? Icons.arrow_drop_up : Icons.arrow_drop_down, size: 18, color: C.accent),
          ]),
        ),
      ));
      if (isOpen) {
        for (final b in bulbs) {
          out.add(_row(Scope('bulb', b), d.lightName(b), 'in the ${f['name']}', _lvl([b]), indent: 18));
        }
      }
    }
    for (final l in d.lights.where((l) => !inFixture.contains(l['id']))) {
      out.add(_row(Scope('bulb', l['id'] as String), l['name'] as String,
          (notAnswering(l) == null ? '' : '${notAnswering(l)} · ') + (l['room'] as String? ?? ''), _lvl([l['id'] as String])));
    }
    return out;
  }
}

/// Make or change a group: a name and any bulbs. Groups made here live on this phone.
Future<void> groupEditor(BuildContext context, Desk d, Map<String, dynamic>? g) {
  final name = TextEditingController(text: g?['name'] as String? ?? '');
  final chosen = <String>{...List<String>.from(g?['lights'] ?? const [])};
  return showSheet(context, tall: true, (ctx) => StatefulBuilder(builder: (ctx, set) {
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
          Text(g == null ? 'Make a group' : 'Change group', style: display(19)),
          const SizedBox(height: 10),
          TextField(controller: name, maxLength: 24, style: body(16), decoration: const InputDecoration(hintText: 'Reading corner', counterText: '')),
          const SizedBox(height: 8),
          Why('Pick any bulbs. A bulb can be in more than one group. ${chosen.length} chosen.', size: 12),
          const SizedBox(height: 8),
          Flexible(
            child: SingleChildScrollView(
              child: Pills(children: [
                for (final l in d.lights)
                  Pill(l['name'] as String,
                      on: chosen.contains(l['id']),
                      height: 36,
                      onTap: () => set(() => chosen.contains(l['id']) ? chosen.remove(l['id']) : chosen.add(l['id'] as String))),
              ]),
            ),
          ),
          const SizedBox(height: 12),
          Row(children: [
            if (g != null) ...[
              Expanded(
                child: WideButton('Delete', onTap: () {
                  d.deleteGroup(g['id'] as String);
                  Navigator.of(ctx).pop();
                }),
              ),
              const SizedBox(width: 8),
            ],
            Expanded(child: WideButton('Cancel', onTap: () => Navigator.of(ctx).pop())),
            const SizedBox(width: 8),
            Expanded(
              child: WideButton('Save group', primary: true, onTap: chosen.isEmpty
                  ? null
                  : () {
                      final n = name.text.trim();
                      if (n.isEmpty) return;
                      d.saveGroup(g?['id'] as String?, n, d.lights.map((l) => l['id'] as String).where(chosen.contains).toList());
                      Navigator.of(ctx).pop();
                    }),
            ),
          ]),
        ]);
      }));
}
