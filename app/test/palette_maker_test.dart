// The palette maker: every chosen colour can be seen, numbered, and moved (Your colours), colours are added from the
// library (Add colours, one tap in, a second out), and several suggested orders with every order he has had kept
// under Orders, to go back to (the desk's answer is played in).
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:lightdesk_remote/desk.dart';
import 'package:lightdesk_remote/palettes.dart' show paletteMaker;

const ten = ['Crimson', 'Teal', 'Gold', 'Grape', 'Peach', 'Azure', 'Sage', 'Wine', 'Ochre', 'Aqua'];
const more = ['Plum', 'Rose', 'Coral', 'Honey', 'Mauve', 'Moss', 'Ember', 'Ice', 'Cyan', 'Rust'];
final extra = [for (var i = 1; i <= 44; i++) 'Extra $i'];

/// Opens the maker on a phone the size of Peter's S23 (360 x 780), or a taller one.
Future<Desk> openMaker(WidgetTester tester, List<String>? colours, {double height = 780}) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = Size(360, height);
  addTearDown(tester.view.reset);
  final d = Desk();
  d.library = {
    'colours': [
      for (final n in [...ten, ...more, ...extra]) {'name': n, 'short': n, 'hex': '#884466', 'group': 'Reds', 'light': 50},
    ],
    'groups': ['Reds'],
  };
  await tester.pumpWidget(MaterialApp(
    home: Builder(
      builder: (context) => TextButton(
        onPressed: () => paletteMaker(context, d, colours == null ? null : {'id': 'mine-x', 'name': 'Long', 'colours': colours}),
        child: const Text('open'),
      ),
    ),
  ));
  await tester.tap(find.text('open'));
  await tester.pumpAndSettle();
  return d;
}

final listScroll = find.descendant(of: find.byType(ReorderableListView), matching: find.byType(Scrollable)).first;

/// The chosen colours' names, top to bottom, as far as the list shows them.
List<String> rows(WidgetTester tester) {
  final texts = tester.widgetList<Text>(find.descendant(of: find.byType(ReorderableListView), matching: find.byType(Text)));
  return [for (final t in texts) t.data ?? ''].where((s) => !RegExp(r'^\d+\.$').hasMatch(s)).toList();
}

/// Scrolls the chosen list from top to bottom, a short step at a time, collecting every row actually on screen
/// (numbered): the whole palette, in order, if nothing is hidden.
List<String> seenByScrolling(WidgetTester tester) {
  final seen = <int, String>{};
  final box = tester.getRect(find.byType(ReorderableListView));
  final scroll = tester.state<ScrollableState>(listScroll).position;
  for (var at = 0.0;; at += 60) {
    scroll.jumpTo(at.clamp(0, scroll.maxScrollExtent));
    tester.binding.scheduleFrame();
    tester.binding.handleBeginFrame(null);
    tester.binding.handleDrawFrame();
    for (final e in find.descendant(of: find.byType(ReorderableListView), matching: find.byType(Text)).evaluate()) {
      final t = (e.widget as Text).data ?? '';
      final m = RegExp(r'^(\d+)\.$').firstMatch(t);
      if (m == null) continue;
      final r = tester.getRect(find.byWidget(e.widget));
      if (r.top < box.top || r.bottom > box.bottom) continue; // only rows fully on screen count
      final row = find.ancestor(of: find.byWidget(e.widget), matching: find.byType(Row)).first;
      final name = tester.widgetList<Text>(find.descendant(of: row, matching: find.byType(Text))).map((t) => t.data).last;
      seen[int.parse(m[1]!)] = name ?? '';
    }
    if (at >= scroll.maxScrollExtent) break;
  }
  return [for (var i = 1; i <= seen.length; i++) seen[i] ?? '(missing $i)'];
}

void main() {
  setUpAll(() => GoogleFonts.config.allowRuntimeFetching = false);

  testWidgets('18 colours on an S23: every one can be seen, numbered, with the whole palette previewed', (tester) async {
    final eighteen = [...ten, ...more.take(8)];
    await openMaker(tester, eighteen);
    expect(find.textContaining('Your colours · 18', findRichText: true), findsOneWidget);
    expect(find.text('Preview: all 18 colours, in order'), findsOneWidget);
    expect(seenByScrolling(tester), eighteen);
  });

  testWidgets('64 colours on an S23: the last one can still be reached', (tester) async {
    final lots = [...ten, ...more, ...extra];
    await openMaker(tester, lots);
    expect(find.textContaining('Your colours · 64', findRichText: true), findsOneWidget);
    expect(find.text("That's the most one palette holds (64)."), findsOneWidget);
    expect(seenByScrolling(tester), lots);
  });

  testWidgets('a colour can be moved by dragging, and taken out', (tester) async {
    await openMaker(tester, ten, height: 1600);
    expect(rows(tester).take(3), ['Crimson', 'Teal', 'Gold']);
    final handle = find.byIcon(Icons.drag_handle).first;
    final g = await tester.startGesture(tester.getCenter(handle));
    await tester.pump(const Duration(milliseconds: 50));
    for (var i = 0; i < 6; i++) {
      await g.moveBy(const Offset(0, 20));
      await tester.pump(const Duration(milliseconds: 50));
    }
    await g.up();
    await tester.pumpAndSettle();
    expect(rows(tester).take(3), ['Teal', 'Gold', 'Crimson']);
    await tester.tap(find.byTooltip('Take out Teal'));
    await tester.pump();
    expect(rows(tester).take(2), ['Gold', 'Crimson']);
    expect(find.textContaining('Your colours · 9', findRichText: true), findsOneWidget);
  });

  testWidgets('a new palette starts on Add colours, and says where each one went', (tester) async {
    await openMaker(tester, null, height: 1400);
    await tester.tap(find.text('Plum'));
    await tester.pump();
    expect(find.text('Added Plum as number 1. Your colours shows them all.'), findsOneWidget);
    await tester.tap(find.text('Rose'));
    await tester.pump();
    expect(find.text('Added Rose as number 2. Your colours shows them all.'), findsOneWidget);
    await tester.tap(find.text('Your colours · 2'));
    await tester.pump();
    expect(rows(tester), ['Plum', 'Rose']);
    await tester.pump(const Duration(seconds: 2));
  });

  J answer(List<String> cols) => {
        'colours': cols.reversed.toList(),
        'why': 'Warmer half for the walls.',
        'same': false,
        'options': [
          {'key': 'smooth', 'name': 'Smooth blend', 'why': 'Warmer half for the walls.', 'colours': cols.reversed.toList()},
          {'key': 'rainbow', 'name': 'Rainbow', 'why': 'Round the colour wheel.', 'colours': [...cols.skip(1), cols.first]},
        ],
      };

  testWidgets('Suggest orders shows several, named; tapping one uses it, and every order had can be gone back to', (tester) async {
    final d = await openMaker(tester, ten, height: 1600);
    await tester.tap(find.text('Suggest orders'));
    await tester.pump();
    expect(find.text('Arranging…'), findsOneWidget);
    d.onPaletteSuggested!(answer(ten));
    await tester.pump();
    expect(find.text('Smooth blend'), findsOneWidget);
    expect(find.text('Rainbow'), findsOneWidget);
    expect(find.text('Round the colour wheel.'), findsOneWidget);
    expect(find.text('In use'), findsOneWidget); // "As you opened it", the order now
    await tester.tap(find.byKey(const ValueKey('option-rainbow')));
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('option-smooth')));
    await tester.pump();
    // kept: as opened, Rainbow, Smooth blend (newest first on screen)
    expect(find.byKey(const ValueKey('kept-0')), findsOneWidget);
    expect(find.byKey(const ValueKey('kept-2')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('kept-0')));
    await tester.pump();
    await tester.tap(find.text('Your colours · 10'));
    await tester.pump();
    expect(rows(tester), ten);
    expect(find.text('Order in use: As you opened it'), findsOneWidget);
    expect(find.text('Undo'), findsNothing); // tapping an order again goes back to it (Peter, 25 Oct)
    await tester.pump(const Duration(seconds: 7)); // the answer came: no "didn't answer" afterwards
    expect(find.textContaining("didn't answer"), findsNothing);
  });

  testWidgets('after a suggestion the order can be changed by hand, and the suggestion is still kept', (tester) async {
    final d = await openMaker(tester, ten, height: 1600);
    await tester.tap(find.text('Suggest orders'));
    await tester.pump();
    d.onPaletteSuggested!(answer(ten));
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('option-smooth')));
    await tester.pump();
    await tester.tap(find.text('Your colours · 10'));
    await tester.pump();
    expect(rows(tester).take(2), ['Aqua', 'Ochre']);
    final g = await tester.startGesture(tester.getCenter(find.byIcon(Icons.drag_handle).first));
    await tester.pump(const Duration(milliseconds: 50));
    for (var i = 0; i < 6; i++) {
      await g.moveBy(const Offset(0, 20));
      await tester.pump(const Duration(milliseconds: 50));
    }
    await g.up();
    await tester.pumpAndSettle();
    expect(rows(tester).take(3), ['Ochre', 'Wine', 'Aqua']);
    expect(find.text('Order in use: Moved by hand'), findsOneWidget);
    await tester.tap(find.text('Orders'));
    await tester.pump();
    expect(find.text('Moved by hand'), findsOneWidget);
    expect(find.text('Smooth blend'), findsNWidgets(2)); // the suggestion, and kept under Orders you've had
    await tester.tap(find.byKey(const ValueKey('kept-1'))); // Smooth blend again
    await tester.pump();
    await tester.tap(find.text('Your colours · 10'));
    await tester.pump();
    expect(rows(tester).take(2), ['Aqua', 'Ochre']);
    await tester.pump(const Duration(seconds: 7));
  });

  testWidgets('a second tap takes a colour out: a palette never holds one twice', (tester) async {
    await openMaker(tester, ['Crimson', 'Teal', 'Crimson'], height: 1400);
    expect(rows(tester), ['Crimson', 'Teal']); // an older palette with a repeat keeps the first
    await tester.tap(find.text('Add colours'));
    await tester.pump();
    await tester.tap(find.text('Plum'));
    await tester.pump();
    expect(find.text('Added Plum as number 3. Your colours shows them all.'), findsOneWidget);
    await tester.tap(find.text('Plum'));
    await tester.pump();
    expect(find.text('Took out Plum. Tap it again to put it back.'), findsOneWidget);
    await tester.tap(find.text('Crimson'));
    await tester.pump();
    await tester.tap(find.text('Your colours · 1'));
    await tester.pump();
    expect(rows(tester), ['Teal']);
    await tester.pump(const Duration(seconds: 2));
  });

  testWidgets('an answer for colours since changed is ignored', (tester) async {
    final d = await openMaker(tester, ten, height: 1600);
    await tester.tap(find.text('Suggest orders'));
    await tester.pump();
    await tester.tap(find.text('Your colours · 10'));
    await tester.pump();
    await tester.tap(find.byTooltip('Take out Aqua'));
    await tester.pump();
    d.onPaletteSuggested?.call({'colours': ten.reversed.toList(), 'why': 'Old answer.', 'same': false});
    await tester.pump();
    expect(rows(tester).first, 'Crimson');
    expect(find.text('Old answer.'), findsNothing);
    await tester.pump(const Duration(seconds: 7));
  });
}
