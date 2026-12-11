// Palettes in families: the Palettes tab, the "All palettes" sheet on a mode's page, and making your own.
import 'package:flutter/material.dart';

import 'colours.dart';
import 'desk.dart';
import 'main.dart' show tabShown;
import 'room.dart' show ColourWheel;
import 'theme.dart';
import 'widgets.dart';

const familyNotes = {
  'Light and colour': 'Designed from the colour research: shimmer, coloured shadows, slow fields.',
  'Barely there': 'Neighbouring tones that change almost unnoticed.',
  'Whites': 'True white light, each with its colour temperature. In Music the look stays and the music plays on top.',
  'Deep and moody': 'Dark, rich reds, wines and purples: what palette flow goes to late at night.',
};

List<String> families(Desk d, String mode) {
  final out = <String>[];
  for (final p in d.paletteOptions(mode)) {
    final c = p['category'] as String? ?? 'Other';
    if (!out.contains(c)) out.add(c);
  }
  return out;
}

class FamilyRow extends StatelessWidget {
  final List<String> fams;
  final String current;
  final ValueChanged<String> onPick;
  final Listenable? centreWhen;
  const FamilyRow({super.key, required this.fams, required this.current, required this.onPick, this.centreWhen});
  @override
  Widget build(BuildContext context) => Pills(scroll: true, centreWhen: centreWhen, children: [
        for (final f in fams) Pill(f, on: f == current, height: 36, onTap: () => onPick(f)),
      ]);
}

class PalettesPage extends StatefulWidget {
  final Desk desk;
  const PalettesPage({super.key, required this.desk});
  @override
  State<PalettesPage> createState() => _PalettesPageState();
}

class _PalettesPageState extends State<PalettesPage> {
  String? fam;
  final _opened = ValueNotifier(0); // changes when the Palettes tab opens: the row centres the chosen family then

  @override
  void initState() {
    super.initState();
    tabShown.addListener(_tab);
  }

  void _tab() {
    if (tabShown.value == 2) _opened.value++;
  }

  @override
  void dispose() {
    tabShown.removeListener(_tab);
    _opened.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: ListenableBuilder(
        listenable: widget.desk,
        builder: (context, _) {
          final d = widget.desk;
          final m = d.modeName ?? 'living'; // the desk keeps one palette for every mode
          final fams = families(d, m);
          final cur = d.settings(m)['palette'] as String?;
          final f = fams.contains(fam)
              ? fam!
              : (d.palette(m, cur)?['category'] as String? ?? (fams.isEmpty ? '' : fams.first));
          final list = d.paletteOptions(m).where((p) => (p['category'] ?? 'Other') == f).toList();
          return Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text('Palettes', style: display(22)),
              const SizedBox(height: 8),
              Text(
                'One palette for every mode: tap one to use it.',
                style: body(13, color: C.soft),
              ),
              const SizedBox(height: 10),
              FamilyRow(fams: fams, current: f, centreWhen: _opened, onPick: (v) => setState(() => fam = v)),
              const SizedBox(height: 8),
              Text(familyNotes[f] ?? '${list.length} palettes', style: body(12, color: C.muted)),
              const SizedBox(height: 8),
              Expanded(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.only(bottom: 20),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    StripGrid(children: [
                      for (final p in list)
                        PaletteStrip(
                          palette: p,
                          on: p['id'] == cur,
                          onTap: () => d.choosePalette(m, p['id'] as String),
                          onMore: p['mine'] == true ? () => paletteMaker(context, d, p) : null,
                        ),
                    ]),
                    const SizedBox(height: 14),
                    if (list.any((p) => p['mine'] == true)) const Why('Press and hold one of yours to change it.', size: 12),
                    const SizedBox(height: 8),
                    WideButton('+ Make a palette', onTap: () => paletteMaker(context, d, null)),
                  ]),
                ),
              ),
            ]),
          );
        },
      ),
    );
  }
}

/// The full grouped list for one mode, as a sheet. Choosing one closes it.
Future<void> showPaletteSheet(BuildContext context, Desk d, String m) {
  String? fam;
  return showSheet(context, (ctx) => ListenableBuilder(
        listenable: d,
        builder: (ctx, _) => StatefulBuilder(builder: (ctx, set) {
          final fams = families(d, m);
          final cur = d.settings(m)['palette'] as String?;
          final f = fams.contains(fam) ? fam! : (d.palette(m, cur)?['category'] as String? ?? fams.first);
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
            Text('Palette for ${modeNames[m]}', style: display(19)),
            const SizedBox(height: 10),
            FamilyRow(fams: fams, current: f, onPick: (v) => set(() => fam = v)),
            const SizedBox(height: 10),
            Flexible(
              child: SingleChildScrollView(
                child: StripGrid(children: [
                  for (final p in d.paletteOptions(m).where((p) => (p['category'] ?? 'Other') == f))
                    PaletteStrip(palette: p, on: p['id'] == cur, onTap: () {
                      d.choosePalette(m, p['id'] as String);
                      Navigator.of(ctx).pop();
                    }),
                ]),
              ),
            ),
          ]);
        }),
      ));
}

/// How wide a name is in bold, so a chip keeps that width whether or not it's picked.
double _boldWidth(String text, TextStyle style, TextScaler scaler) =>
    (TextPainter(text: TextSpan(text: text, style: style), textDirection: TextDirection.ltr, maxLines: 1, textScaler: scaler)..layout())
        .width
        .ceilToDouble() +
    1;

/// A colour from the library or one of yours: its swatch and its name, never the swatch alone.
/// Picking it never changes its size, so the chips around it never move under the finger: the tick's
/// place, the bold name's width, the border and the "same lightness" mark (`same`) all keep their room
/// whether they show or not.
Widget colourChip(String name, Color c,
    {required VoidCallback onTap, VoidCallback? onLongPress, bool on = false, bool same = false, String? suffix}) {
  final style = body(12, weight: FontWeight.w700);
  return Semantics(
    button: true,
    selected: on,
    label: same ? '$name, same lightness' : name,
    child: GestureDetector(
      onTap: onTap,
      onLongPress: onLongPress,
      child: Container(
        height: 36,
        padding: const EdgeInsets.fromLTRB(6, 0, 10, 0),
        decoration: BoxDecoration(
          color: on ? C.ink.withValues(alpha: 0.14) : C.chip,
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: on ? C.ink : C.line, width: 2),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Container(width: 24, height: 24, decoration: BoxDecoration(color: c, shape: BoxShape.circle, border: Border.all(color: Colors.white24))),
          SizedBox(width: 22, child: on ? Icon(Icons.check, size: 16, color: C.ink) : null),
          Builder(
            builder: (ctx) => SizedBox(
              width: _boldWidth(name, style, MediaQuery.textScalerOf(ctx)),
              child: Text(name, style: on ? style : body(12), maxLines: 1, softWrap: false),
            ),
          ),
          SizedBox(width: 20, child: same ? Icon(Icons.brightness_6, size: 14, color: C.accent) : null),
          if (suffix != null) Text('· $suffix', style: body(11, color: C.accent)),
        ]),
      ),
    ),
  );
}

String shortColour(String n) => n.replaceAll(RegExp(r' \(L\d+\)$'), '');

/// The most colours one palette holds (the desk's MAX_PALETTE_COLOURS): room for any palette, only a guard
/// against a runaway list. The room shows a few at a time, whatever the length.
const maxPaletteColours = 64;

bool _sameColours(List<String> a, List<String> b) => a.length == b.length && ([...a]..sort()).join('|') == ([...b]..sort()).join('|');

bool _sameOrder(List<String> a, List<String> b) => a.length == b.length && a.join('|') == b.join('|');

/// An order he has had while making this palette, so he can go back to it: what it was (a suggestion's name,
/// "Moved by hand", "As you opened it") and its colours.
class KeptOrder {
  String label;
  List<String> colours;
  KeptOrder(this.label, this.colours);
}

/// An order kept for a set of colours that has since changed: the ones taken out dropped, new ones at the end.
List<String> adaptOrder(List<String> order, List<String> now) =>
    [...order.where(now.contains), ...now.where((c) => !order.contains(c))];

/// An order at a glance: a block for each colour, in order, and under each a bar as tall as the colour is light,
/// so the steps between light and deep can be seen without relying on colour. Lightness 20 to 95 (where nearly every
/// colour is) fills the bar.
class OrderStrip extends StatelessWidget {
  final List<Color> colours;
  final List<double> lights; // 0-100
  const OrderStrip({super.key, required this.colours, required this.lights});
  @override
  Widget build(BuildContext context) => ExcludeSemantics(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          ClipRRect(
            borderRadius: BorderRadius.circular(6),
            child: SizedBox(height: 16, child: Row(children: [for (final c in colours) Expanded(child: ColoredBox(color: c, child: const SizedBox.expand()))])),
          ),
          const SizedBox(height: 3),
          SizedBox(
            height: 14,
            child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
              for (final l in lights)
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 1),
                    child: Container(height: 2 + ((l - 20) / 75).clamp(0, 1) * 12, color: C.soft),
                  ),
                ),
            ]),
          ),
        ]),
      );
}

/// Make or change your own palette: as many colours as you like from the library (by family, or found by name) or
/// colours you made, each one once (a second tap takes it out again). Every colour shows its name. Suggest orders
/// asks the desk for several ways to arrange them, each from a different colour idea; every order he has had
/// while making it is kept under Orders, to go back to (tap it again). Any order can be changed by hand.
Future<void> paletteMaker(BuildContext context, Desk d, Map<String, dynamic>? pal) {
  final name = TextEditingController(text: pal?['name'] as String? ?? '');
  final find = TextEditingController();
  // A palette never holds the same colour twice (Peter, 24 Oct): an older one that does keeps the first.
  final chosen = <String>[...{...List<String>.from(pal?['colours'] ?? const [])}];
  String? fam;
  var confirmDelete = false;
  var waiting = false; // a new colour is being saved: add it to the palette when the desk has it
  final kept = <KeptOrder>[if (chosen.length >= 2) KeptOrder('As you opened it', [...chosen])]; // oldest first
  var options = <J>[]; // the desk's suggested orders for these colours
  var note = ''; // a line from the desk, when it couldn't help
  var asking = false; // waiting for the desk's suggestions
  var view = pal == null ? 'add' : 'mine'; // 'mine': the chosen colours, to order by hand; 'orders'; 'add': the library
  String? said; // what the last tap in the library did, said under it so it's clear where the colour went
  final listScroll = ScrollController();
  return showSheet(context, tall: true, (ctx) => ListenableBuilder(
        listenable: d,
        builder: (ctx, _) => StatefulBuilder(builder: (ctx, set) {
          final lib = d.allColours;
          J? entry(String n) => lib.where((c) => c['name'] == n).firstOrNull;
          String hexOf(String n) => entry(n)?['hex'] as String? ?? '#888888';
          double lightOf(String n) => (entry(n)?['light'] as num?)?.toDouble() ?? 50;
          Widget strip(List<String> order) =>
              OrderStrip(colours: [for (final n in order) hexColor(hexOf(n))], lights: [for (final n in order) lightOf(n)]);
          String firstFew(List<String> order) =>
              order.take(3).map(shortColour).join(', ') + (order.length > 3 ? ', …' : '');
          // Colours as light as the last one chosen, in other families: side by side they shimmer (Livingstone).
          final ref = chosen.isEmpty ? null : entry(chosen.last);
          final refL = ref?['light'] as num?;
          bool sameLight(J c) =>
              refL != null && c['light'] is num && c['group'] != ref!['group'] && ((c['light'] as num) - refL).abs() <= 3;
          final groups = d.colourGroups;
          final f = groups.contains(fam) ? fam! : groups.firstWhere((g) => g != 'Yours', orElse: () => groups.first);
          final q = find.text.trim().toLowerCase();
          final shown = q.isNotEmpty
              ? lib.where((c) => (c['name'] as String).toLowerCase().contains(q)).toList()
              : lib.where((c) => f == 'All colours' || c['group'] == f).toList();
          final inUse = kept.where((k) => _sameOrder(k.colours, chosen)).firstOrNull;
          // Keeps an order he has had (once: one kept already keeps its first name).
          void keep(String label, List<String> order) {
            if (order.length < 2 || kept.any((k) => _sameOrder(k.colours, order))) return;
            kept.add(KeptOrder(label, [...order]));
            if (kept.length > 12) kept.removeAt(0);
          }
          void reorder(List<String> order, String label) {
            if (_sameOrder(order, chosen)) return;
            keep('Your order', chosen);
            chosen
              ..clear()
              ..addAll(order);
            keep(label, chosen);
          }
          // A different set of colours: suggestions for the old set no longer apply; kept orders follow along.
          void changed() {
            for (final k in kept) {
              k.colours = adaptOrder(k.colours, chosen);
            }
            final seen = <String>{};
            kept.removeWhere((k) => k.colours.length < 2 || !seen.add(k.colours.join('|')));
            options = [];
            note = '';
            asking = false;
          }
          d.onColourSaved = (n) {
            if (waiting && ctx.mounted && n.isNotEmpty) {
              set(() {
                waiting = false;
                if (chosen.length < maxPaletteColours && !chosen.contains(n)) {
                  chosen.add(n);
                  said = 'Added ${shortColour(n)} as number ${chosen.length}. Your colours shows them all.';
                }
                changed();
                fam = 'Yours';
              });
            }
          };
          d.onPaletteSuggested = (m) {
            final got = List<String>.from(m['colours'] ?? const []);
            if (!ctx.mounted || !asking || !_sameColours(got, chosen)) return;
            set(() {
              asking = false;
              final list = m['options'] is List
                  ? [for (final o in m['options'] as List) if (o is Map) J.from(o)]
                  : [{'key': 'smooth', 'name': 'Suggested', 'why': m['why'] ?? '', 'colours': got}]; // an older desk
              options = [for (final o in list) if (_sameColours(List<String>.from(o['colours'] ?? const []), chosen)) o];
              note = options.isEmpty ? (m['why'] as String? ?? '') : '';
            });
          };
          void suggest() {
            set(() {
              asking = true;
              note = '';
              view = 'orders';
            });
            d.suggestPaletteOrder(chosen);
            Future.delayed(const Duration(seconds: 6), () {
              if (ctx.mounted && asking) {
                set(() {
                  asking = false;
                  note = "The desk didn't answer. It may need restarting with the latest version.";
                });
              }
            });
          }
          // One tap adds a colour, a second takes it out: a palette holds each colour once.
          void tapColour(String n) => set(() {
                final at = chosen.indexOf(n);
                if (at >= 0) {
                  chosen.removeAt(at);
                  said = 'Took out ${shortColour(n)}. Tap it again to put it back.';
                } else {
                  if (chosen.length >= maxPaletteColours) return;
                  chosen.add(n);
                  said = 'Added ${shortColour(n)} as number ${chosen.length}. Your colours shows them all.';
                }
                changed();
              });
          void takeOut(int i) => set(() {
                chosen.removeAt(i);
                changed();
              });
          void moveByHand(int from, int to) => set(() {
                final before = [...chosen];
                chosen.insert(to, chosen.removeAt(from));
                if (_sameOrder(before, chosen)) return;
                keep('Your order', before);
                // moves one after another are one order of his, kept once
                final last = kept.lastOrNull;
                if (last != null && last.label == 'Moved by hand' && _sameOrder(last.colours, before)) {
                  kept.removeWhere((k) => k != last && _sameOrder(k.colours, chosen));
                  last.colours = [...chosen];
                } else {
                  keep('Moved by hand', chosen);
                }
              });
          // One of the chosen colours: its place, swatch and name, a button to take it out, and a handle to drag it.
          Widget chosenRow(int i, String n) => ReorderableDelayedDragStartListener(
                key: ValueKey('chosen-$n'),
                index: i,
                child: Container(
                  height: 48,
                  margin: const EdgeInsets.only(bottom: 4),
                  padding: const EdgeInsets.only(left: 10),
                  decoration: BoxDecoration(color: C.chip, borderRadius: BorderRadius.circular(12), border: Border.all(color: C.line)),
                  child: Row(children: [
                    SizedBox(width: 30, child: Text('${i + 1}.', style: body(13, weight: FontWeight.w700, color: C.soft))),
                    Container(
                      width: 24,
                      height: 24,
                      decoration: BoxDecoration(color: hexColor(hexOf(n)), shape: BoxShape.circle, border: Border.all(color: Colors.white24)),
                    ),
                    const SizedBox(width: 10),
                    Expanded(child: Text(shortColour(n), maxLines: 1, overflow: TextOverflow.ellipsis, style: body(14))),
                    IconButton(
                      tooltip: 'Take out ${shortColour(n)}',
                      icon: const Icon(Icons.close, color: C.muted, size: 20),
                      onPressed: () => takeOut(i),
                    ),
                    ReorderableDragStartListener(
                      index: i,
                      child: Semantics(
                        label: 'Drag to move ${shortColour(n)}',
                        child: const Padding(
                          padding: EdgeInsets.symmetric(horizontal: 12, vertical: 12),
                          child: Icon(Icons.drag_handle, color: C.soft),
                        ),
                      ),
                    ),
                  ]),
                ),
              );
          // A suggested or kept order: its name, "In use" (a tick and the words, never colour alone) when it's the
          // order now, the strip, and a line under it. Tapping it uses it.
          Widget orderCard(Key key, String label, List<String> order, String line) {
            final on = _sameOrder(order, chosen);
            return Semantics(
              key: key,
              button: true,
              selected: on,
              label: on ? '$label, in use' : 'Use $label',
              onTap: () => set(() => reorder(order, label)),
              child: GestureDetector(
                onTap: () => set(() => reorder(order, label)),
                child: Container(
                  margin: const EdgeInsets.only(bottom: 8),
                  padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
                  decoration: BoxDecoration(
                    color: on ? C.ink.withValues(alpha: 0.14) : C.chip,
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(color: on ? C.ink : C.line, width: 2),
                  ),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    ExcludeSemantics(
                      child: Row(children: [
                        Expanded(child: Text(label, style: body(14, weight: FontWeight.w700))),
                        if (on) ...[
                          Icon(Icons.check, size: 16, color: C.ink),
                          const SizedBox(width: 4),
                          Text('In use', style: body(12, weight: FontWeight.w700)),
                        ],
                      ]),
                    ),
                    const SizedBox(height: 8),
                    strip(order),
                    const SizedBox(height: 6),
                    Text(line, style: body(12, color: C.soft)),
                  ]),
                ),
              ),
            );
          }
          final preview = [for (final n in chosen) hexColor(hexOf(n))];
          if (preview.length == 1) preview.add(preview.first);
          final orders = view == 'orders' && chosen.length >= 2;
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
            Text(pal == null ? 'Make a palette' : 'Change palette', style: display(19)),
            const SizedBox(height: 10),
            TextField(controller: name, maxLength: 24, style: body(16), decoration: const InputDecoration(hintText: 'Sunday records', counterText: '')),
            const SizedBox(height: 10),
            // The whole palette, every colour in order: the room blends round it and back to the start.
            if (preview.isNotEmpty) ...[
              Container(
                height: 16,
                decoration: BoxDecoration(borderRadius: BorderRadius.circular(8), gradient: LinearGradient(colors: preview)),
              ),
              const SizedBox(height: 4),
              Text(chosen.length == 1 ? 'Preview: 1 colour' : 'Preview: all ${chosen.length} colours, in order',
                  style: body(12, color: C.muted)),
              const SizedBox(height: 8),
            ],
            Pills(children: [
              Pill('Your colours · ${chosen.length}', on: view == 'mine' || (view == 'orders' && !orders), height: 36,
                  onTap: () => set(() => view = 'mine')),
              if (chosen.length >= 2) Pill('Orders', on: orders, height: 36, onTap: () => set(() => view = 'orders')),
              Pill('Add colours', on: view == 'add', height: 36, onTap: () => set(() => view = 'add')),
            ]),
            const SizedBox(height: 8),
            if (chosen.length >= maxPaletteColours) const Why("That's the most one palette holds ($maxPaletteColours).", size: 12),
            if (orders) ...[
              SmallButton(asking ? 'Arranging…' : options.isEmpty ? 'Suggest orders' : 'Suggest again',
                  onTap: asking ? null : suggest),
              const SizedBox(height: 6),
              const Why('Tap an order to use it. To change it by hand, go to Your colours and drag.', size: 12),
              if (note.isNotEmpty) ...[const SizedBox(height: 6), Why(note, size: 12)],
              const SizedBox(height: 8),
              Flexible(
                child: SingleChildScrollView(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    if (options.isNotEmpty) ...[
                      Text('Suggested', style: body(13, weight: FontWeight.w700)),
                      const SizedBox(height: 6),
                      for (final o in options)
                        orderCard(ValueKey('option-${o['key']}'), o['name'] as String? ?? 'Suggested',
                            List<String>.from(o['colours'] as List), o['why'] as String? ?? ''),
                    ],
                    if (kept.isNotEmpty) ...[
                      const SizedBox(height: 4),
                      Text("Orders you've had", style: body(13, weight: FontWeight.w700)),
                      const SizedBox(height: 2),
                      const Why('Newest first. Tap one to go back to it.', size: 12),
                      const SizedBox(height: 6),
                      for (final (i, k) in kept.indexed.toList().reversed)
                        orderCard(ValueKey('kept-$i'), k.label, k.colours, firstFew(k.colours)),
                    ],
                  ]),
                ),
              ),
            ] else if (view != 'add') ...[
              if (chosen.isEmpty)
                const Why('None yet. Tap Add colours to choose some.', size: 12)
              else
                const Why('Drag ≡ to move a colour; × takes it out. The palette blends from one to the next, in this order.', size: 12),
              if (chosen.length >= 2) ...[
                const SizedBox(height: 8),
                SmallButton(asking ? 'Arranging…' : 'Suggest orders', onTap: asking ? null : suggest),
                if (inUse != null) ...[const SizedBox(height: 6), Why('Order in use: ${inUse.label}', size: 12)],
              ],
              const SizedBox(height: 8),
              Flexible(
                child: Scrollbar(
                  controller: listScroll,
                  thumbVisibility: true, // a long palette shows it scrolls
                  child: ReorderableListView(
                    scrollController: listScroll,
                    buildDefaultDragHandles: false,
                    padding: const EdgeInsets.only(right: 10),
                    onReorderItem: moveByHand,
                    children: [for (final (i, n) in chosen.indexed) chosenRow(i, n)],
                  ),
                ),
              ),
            ] else ...[
              Row(children: [
                Expanded(child: Text('Colours · ${lib.length}', style: body(13, weight: FontWeight.w700))),
                SmallButton('+ Make a colour', onTap: () {
                  waiting = true;
                  colourMaker(ctx, d, null);
                }),
              ]),
              const SizedBox(height: 8),
              TextField(
                controller: find,
                style: body(15),
                onChanged: (_) => set(() {}),
                decoration: InputDecoration(
                  hintText: 'Find a colour by name',
                  isDense: true,
                  prefixIcon: const Icon(Icons.search, color: C.muted, size: 20),
                  suffixIcon: q.isEmpty
                      ? null
                      : IconButton(
                          tooltip: 'Clear',
                          icon: const Icon(Icons.close, color: C.muted, size: 18),
                          onPressed: () => set(find.clear),
                        ),
                ),
              ),
              const SizedBox(height: 8),
              if (q.isEmpty) FamilyRow(fams: groups, current: f, onPick: (v) => set(() => fam = v)),
              const SizedBox(height: 6),
              // Both lines keep the same height whatever they say, so the colours below never shift when one is tapped.
              SizedBox(
                height: 34,
                child: Text(
                  said ??
                      (q.isNotEmpty
                          ? '${shown.length} found'
                          : f == 'Yours'
                              ? 'Colours you made. Press and hold one to change it.'
                              : '$f · ${shown.length}, lightest first. Tap one to add it, again to take it out.'),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: body(12, color: said != null ? C.ink : C.muted, weight: said != null ? FontWeight.w700 : FontWeight.w400),
                ),
              ),
              SizedBox(
                height: 34,
                child: ref != null && refL != null
                    ? Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Padding(padding: const EdgeInsets.only(top: 1, right: 4), child: Icon(Icons.brightness_6, size: 14, color: C.accent)),
                        Expanded(
                          child: Text('as light as ${shortColour(ref['name'] as String)}: side by side, colours of equal lightness shimmer.',
                              maxLines: 2, overflow: TextOverflow.ellipsis, style: body(12, color: C.muted)),
                        ),
                      ])
                    : null,
              ),
              const SizedBox(height: 6),
              Flexible(
                child: SingleChildScrollView(
                  child: Pills(children: [
                    for (final c in shown)
                      colourChip(
                        c['short'] as String? ?? shortColour(c['name'] as String),
                        hexColor(c['hex'] as String),
                        on: chosen.contains(c['name']),
                        same: sameLight(c),
                        suffix: q.isNotEmpty && c['group'] == 'Yours' ? 'yours' : null,
                        onTap: () => tapColour(c['name'] as String),
                        onLongPress: c['group'] == 'Yours' ? () => colourMaker(ctx, d, c) : null,
                      ),
                  ]),
                ),
              ),
            ],
            const SizedBox(height: 12),
            Row(children: [
              if (pal != null) ...[
                Expanded(
                  child: WideButton(confirmDelete ? 'Tap again' : 'Delete', onTap: () {
                    if (!confirmDelete) return set(() => confirmDelete = true);
                    d.deletePalette(pal['id'] as String);
                    Navigator.of(ctx).pop();
                  }),
                ),
                const SizedBox(width: 8),
              ],
              Expanded(child: WideButton('Cancel', onTap: () => Navigator.of(ctx).pop())),
              const SizedBox(width: 8),
              Expanded(
                child: WideButton('Save', primary: true, onTap: chosen.isEmpty
                    ? null
                    : () {
                        final n = name.text.trim();
                        if (n.isEmpty) return;
                        d.savePalette(pal?['id'] as String?, n, chosen);
                        Navigator.of(ctx).pop();
                      }),
              ),
            ]),
          ]);
        }),
      )).whenComplete(() {
        d.onColourSaved = null;
        d.onPaletteSuggested = null;
        listScroll.dispose();
      });
}

/// A name the app suggests for a colour you're making: its hue name, "deep" when it's dark.
String suggestName(HSVColor c) {
  final n = hueName(c.hue, c.saturation * 100);
  if (c.value >= 0.55) return n;
  return c.saturation > 0.08 ? 'Deep ${n.toLowerCase()}' : 'Dim white';
}

/// Make a colour of your own, or change one (its name, or the colour itself: palettes using it change too).
Future<void> colourMaker(BuildContext context, Desk d, Map<String, dynamic>? mine) {
  var c = mine == null ? const HSVColor.fromAHSV(1, 30, 0.8, 1) : HSVColor.fromColor(hexColor(mine['hex'] as String));
  final name = TextEditingController(text: mine?['name'] as String? ?? '');
  final used = List<String>.from(mine?['usedIn'] ?? const []);
  var confirmDelete = false;
  return showSheet(context, tall: true, (ctx) => StatefulBuilder(builder: (ctx, set) {
        final colour = c.toColor();
        final rgb = [(colour.r * 255).round(), (colour.g * 255).round(), (colour.b * 255).round()];
        final suggestion = suggestName(c);
        return SingleChildScrollView(
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
            Text(mine == null ? 'Make a colour' : 'Change ${mine['name']}', style: display(19)),
            const SizedBox(height: 10),
            Container(
              height: 64,
              padding: const EdgeInsets.symmetric(horizontal: 14),
              alignment: Alignment.centerLeft,
              decoration: BoxDecoration(color: colour, borderRadius: BorderRadius.circular(18), border: Border.all(color: Colors.white24)),
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                decoration: BoxDecoration(color: const Color(0xD90D0E12), borderRadius: BorderRadius.circular(10)),
                child: Text('${hueName(c.hue, c.saturation * 100)} · ${c.hue.round()}° · ${(c.value * 100).round()}% bright',
                    style: body(13, weight: FontWeight.w700)),
              ),
            ),
            const SizedBox(height: 10),
            Center(
              child: ColourWheel(
                hue: c.hue,
                sat: c.saturation * 100,
                onChanged: (h, s) => set(() => c = c.withHue(h).withSaturation(s / 100)),
              ),
            ),
            const SizedBox(height: 10),
            Dial(
              label: 'How deep',
              value: c.value * 100,
              low: 'Deep and dark',
              high: 'Full',
              show: (v) => '${v.round()}% bright',
              onChanged: (v) => set(() => c = c.withValue((v / 100).clamp(0.08, 1.0))),
            ),
            const Why('Deep colours keep their colour on the lights; the room\'s brightness is set as usual.', size: 12),
            const SizedBox(height: 10),
            TextField(
              controller: name,
              maxLength: 30,
              style: body(16),
              decoration: InputDecoration(hintText: suggestion, counterText: ''),
            ),
            const SizedBox(height: 4),
            Why('Give it a name you\'ll know it by: the name is what the app shows. Left empty, it\'s called "$suggestion".', size: 12),
            if (used.isNotEmpty) ...[
              const SizedBox(height: 6),
              Why('In your palettes: ${used.join(', ')}. Changing it changes them too. To delete it, take it out of those first.', size: 12),
            ],
            const SizedBox(height: 12),
            Row(children: [
              if (mine != null) ...[
                Expanded(
                  child: WideButton(
                    used.isNotEmpty ? 'In use' : confirmDelete ? 'Tap again' : 'Delete',
                    onTap: used.isNotEmpty
                        ? null
                        : () {
                            if (!confirmDelete) return set(() => confirmDelete = true);
                            d.deleteColour(mine['name'] as String);
                            Navigator.of(ctx).pop();
                          },
                  ),
                ),
                const SizedBox(width: 8),
              ],
              Expanded(child: WideButton('Cancel', onTap: () => Navigator.of(ctx).pop())),
              const SizedBox(width: 8),
              Expanded(
                child: WideButton('Save colour', primary: true, onTap: () {
                  final n = name.text.trim().isEmpty ? suggestion : name.text.trim();
                  d.saveColour(n, rgb, old: mine?['name'] as String?);
                  Navigator.of(ctx).pop();
                }),
              ),
            ]),
          ]),
        );
      }));
}
