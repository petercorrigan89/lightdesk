// Music over a white look (audit of 8 Nov 2026, F6): with a white chosen, the desk runs the look as it is with the
// music on top, so palette flow, the late-night colours and the bar and room patterns do nothing. The Music page keeps
// them in view, greyed and untouchable, with the reason in words (never the grey alone). With a colour palette they
// work as before.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:lightdesk_remote/desk.dart';
import 'package:lightdesk_remote/mode.dart';
import 'package:lightdesk_remote/widgets.dart' show Greyed;

class FakeDesk extends Desk {
  final sent = <Map<String, dynamic>>[];
  @override
  void send(Map<String, dynamic> msg) => sent.add(msg);
}

const note = 'Firelight with the music on top: flow and patterns are off for a white look';

Future<FakeDesk> musicPage(WidgetTester tester, String palette) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = const Size(400, 2400);
  addTearDown(tester.view.reset);
  final d = FakeDesk()
    ..state = {
      'master': 100,
      'lights': [],
      'groups': [],
      'palettes': [
        {'id': 'turrell', 'name': 'Turrell', 'category': 'Light and colour', 'swatches': ['#d72f92']},
      ],
      'running': {'lights': [], 'patterns': {}},
      'music': {'source': 'line in', 'intensity': 0.4, 'silent': false, 'peak': -12.0, 'clipping': false},
      'mode': {
        'name': 'music',
        'vibes': {'auto': 'Auto'},
        'vibeHints': {},
        'whites': {
          'music': [
            {'id': 'white-sun', 'name': 'Follows the sun', 'kelvin': null, 'about': 'Sun', 'swatches': ['#fff']},
            {'id': 'white-fire', 'name': 'Firelight', 'kelvin': null, 'about': 'Fire', 'swatches': ['#f60']},
          ],
        },
        'settings': {
          'music': {'palette': palette, 'vibe': 'auto', 'flow': true, 'night_deep': true, 'excitement': 0.5, 'background': 0.2},
        },
      },
    };
  await tester.pumpWidget(MaterialApp(home: ModePage(desk: d, mode: 'music')));
  await tester.pumpAndSettle();
  return d;
}

bool greyed(WidgetTester tester, String text) =>
    find.ancestor(of: find.text(text), matching: find.byWidgetPredicate((w) => w is Greyed && w.off)).evaluate().isNotEmpty;

void main() {
  setUpAll(() => GoogleFonts.config.allowRuntimeFetching = false);

  testWidgets('a white: flow, late-night colours and patterns greyed, with the reason in words', (tester) async {
    final d = await musicPage(tester, 'white-fire');
    expect(find.text(note), findsOneWidget);
    expect(greyed(tester, note), isFalse);                          // the reason itself is never greyed
    for (final t in ['Palette flow', 'Late at night, keep to deep colours', 'Bar and room patterns: off for a white look.']) {
      expect(find.text(t), findsOneWidget, reason: t);
      expect(greyed(tester, t), isTrue, reason: t);
    }
    expect(find.text('Nothing yet: patterns start with the music.'), findsNothing);
    expect(find.textContaining('Hearing line in'), findsOneWidget); // the music it hears is still live
    await tester.tap(find.text('On').first, warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(d.sent.where((m) => m['type'] == 'mode_tune'), isEmpty);  // greyed controls do nothing
  });

  testWidgets('the reason names the white chosen', (tester) async {
    await musicPage(tester, 'white-sun');
    expect(find.text('Follows the sun with the music on top: flow and patterns are off for a white look'), findsOneWidget);
  });

  testWidgets('a colour palette: everything works as before', (tester) async {
    final d = await musicPage(tester, 'turrell');
    expect(find.textContaining('with the music on top'), findsNothing);
    expect(find.byWidgetPredicate((w) => w is Greyed && w.off), findsNothing);
    expect(find.text('Nothing yet: patterns start with the music.'), findsOneWidget);
    final flow = find.descendant(
        of: find.ancestor(of: find.text('Palette flow'), matching: find.byType(Row)).first, matching: find.text('On'));
    await tester.tap(flow);
    await tester.pumpAndSettle();
    expect(d.sent.where((m) => m['type'] == 'mode_tune' && m['flow'] == false), hasLength(1));
  });
}
