// Moments: the desk's saved looks. Tap to bring one back; press and hold (or ⋯) to rename, re-save, move or
// delete it.
import 'package:flutter/material.dart';

import 'colours.dart';
import 'desk.dart';
import 'theme.dart';
import 'widgets.dart';

const fadeChoices = [('Snap', 0), ('1 s', 1), ('3 s', 3), ('10 s', 10), ('30 s', 30)];
const fadeOverrides = <(String, num?)>[('As saved', null), ('Snap', 0), ('3 s', 3), ('10 s', 10)];
String fadeText(num s) => s <= 0 ? 'snap' : '${s % 1 == 0 ? s.toInt() : s.toStringAsFixed(1)} s';

class LooksPage extends StatelessWidget {
  final Desk desk;
  const LooksPage({super.key, required this.desk});
  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: ListenableBuilder(
        listenable: desk,
        builder: (context, _) {
          final looks = desk.looks;
          final active = desk.state['activeLook'];
          return ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 40), children: [
            const PageHead(back: 'Home', title: 'Moments'),
            const SizedBox(height: 6),
            const Why('Tap one to bring it back. Press and hold to change it.'),
            const SizedBox(height: 10),
            // As the web page's "Fade:" button: bring every moment back with its own fade, or always with this one.
            Text('Fade when you tap one', style: body(13, weight: FontWeight.w700)),
            const SizedBox(height: 6),
            Pills(children: [
              for (final (label, v) in fadeOverrides)
                Pill(label, on: desk.fadeOverride == v, height: 36, onTap: () => desk.setFadeOverride(v)),
            ]),
            const SizedBox(height: 12),
            if (looks.isEmpty) const Why('Nothing saved yet.'),
            for (final l in looks)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: GestureDetector(
                  onTap: () => desk.recallLook(l['id'] as String),
                  onLongPress: () => editLook(context, desk, l),
                  child: Container(
                    padding: const EdgeInsets.fromLTRB(14, 10, 6, 10),
                    decoration: BoxDecoration(
                      color: C.card,
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(color: active == l['id'] ? C.ink : Colors.transparent, width: 2),
                    ),
                    child: Row(children: [
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          ticked(active == l['id'], (l['name'] as String), style: body(15, weight: FontWeight.w700)),
                          const SizedBox(height: 4),
                          Row(children: [
                            for (final c in List<String>.from(l['swatches'] as List).take(8))
                              Container(
                                width: 14,
                                height: 14,
                                margin: const EdgeInsets.only(right: 4),
                                decoration: BoxDecoration(color: hexColor(c), shape: BoxShape.circle, border: Border.all(color: Colors.white24)),
                              ),
                            const SizedBox(width: 4),
                            Flexible(
                              child: Text(
                                '${active == l['id'] ? 'On now · ' : ''}${(l['lights'] as List).length} lights · '
                                '${fadeText(l['fade'] as num)}${desk.fadeOverride != null ? ' (tapping: ${fadeText(desk.fadeOverride!)})' : ''}',
                                style: body(12, color: C.muted),
                              ),
                            ),
                          ]),
                        ]),
                      ),
                      IconButton(
                        tooltip: 'Change ${l['name']}',
                        icon: const Icon(Icons.more_horiz, color: C.muted),
                        onPressed: () => editLook(context, desk, l),
                      ),
                    ]),
                  ),
                ),
              ),
            const SizedBox(height: 6),
            WideButton('Save the lights as a moment', primary: true, height: 48, onTap: () => saveLookSheet(context, desk)),
          ]);
        },
      ),
    );
  }
}

Widget _fadePicker(num fade, void Function(num) set) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text('Fade in: ${fade <= 0 ? 'no fade (snap)' : fadeText(fade)}', style: body(13, weight: FontWeight.w700)),
      const SizedBox(height: 6),
      Pills(children: [for (final (label, v) in fadeChoices) Pill(label, on: fade == v, height: 36, onTap: () => set(v))]),
    ]);

/// Save what's selected now (the scope at the top of Home) as a new moment.
Future<void> saveLookSheet(BuildContext context, Desk d) {
  final name = TextEditingController();
  num fade = 3;
  final ids = d.idsIn(d.scope);
  return showSheet(context, (ctx) => StatefulBuilder(builder: (ctx, set) {
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
          Text('Save a moment', style: display(19)),
          const SizedBox(height: 10),
          TextField(controller: name, autofocus: true, maxLength: 30, style: body(16), decoration: const InputDecoration(hintText: 'Dinner', counterText: '')),
          const SizedBox(height: 8),
          Why('Saves ${d.scopeName(d.scope)}: ${ids.length} light${ids.length == 1 ? '' : 's'}, exactly as they are now. '
              'Change what you\'re controlling at the top of Home to save different lights.', size: 12),
          const SizedBox(height: 10),
          _fadePicker(fade, (v) => set(() => fade = v)),
          const SizedBox(height: 14),
          Row(children: [
            Expanded(child: WideButton('Cancel', onTap: () => Navigator.of(ctx).pop())),
            const SizedBox(width: 8),
            Expanded(
              child: WideButton('Save', primary: true, onTap: () {
                final n = name.text.trim();
                if (n.isEmpty) return;
                d.saveLook(n, fade, ids);
                Navigator.of(ctx).pop();
              }),
            ),
          ]),
        ]);
      }));
}

Future<void> editLook(BuildContext context, Desk d, Map<String, dynamic> look) {
  final id = look['id'] as String;
  final name = TextEditingController(text: look['name'] as String);
  num fade = look['fade'] as num;
  var confirmDelete = false;
  return showSheet(context, (ctx) => StatefulBuilder(builder: (ctx, set) {
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
          Text('Change moment', style: display(19)),
          const SizedBox(height: 10),
          TextField(controller: name, maxLength: 30, style: body(16), decoration: const InputDecoration(counterText: '')),
          const SizedBox(height: 8),
          Why('Includes: ${List<String>.from(look['lights'] as List).map(d.lightName).join(', ')}.', size: 12),
          const SizedBox(height: 10),
          _fadePicker(fade, (v) => set(() => fade = v)),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(child: WideButton('Move up', onTap: () => d.moveLook(id, -1))),
            const SizedBox(width: 8),
            Expanded(child: WideButton('Move down', onTap: () => d.moveLook(id, 1))),
          ]),
          const SizedBox(height: 8),
          WideButton('Save the lights as they are now', onTap: () {
            d.updateLook(id);
            Navigator.of(ctx).pop();
          }),
          const SizedBox(height: 8),
          WideButton(confirmDelete ? 'Tap again to delete for good' : 'Delete', onTap: () {
            if (!confirmDelete) return set(() => confirmDelete = true);
            d.deleteLook(id);
            Navigator.of(ctx).pop();
          }),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(child: WideButton('Cancel', onTap: () => Navigator.of(ctx).pop())),
            const SizedBox(width: 8),
            Expanded(
              child: WideButton('Save changes', primary: true, onTap: () {
                final n = name.text.trim();
                if (n.isEmpty) return;
                d.editLook(id, n, fade);
                Navigator.of(ctx).pop();
              }),
            ),
          ]),
        ]);
      }));
}
