// Firelight's burn-down switch (Peter, 9 Nov 2026): with Firelight as the look, a mode's page shows "Burns down through
// the evening" with On / Off in words and a line saying what each does (never the button's fill alone). It reflects the
// desk's firelightBurn and sends {"type": "firelight_burn", "on": bool}. Another look, or a desk from before the
// switch, shows nothing.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:lightdesk_remote/desk.dart';
import 'package:lightdesk_remote/mode.dart';

class FakeDesk extends Desk {
  final sent = <Map<String, dynamic>>[];
  @override
  void send(Map<String, dynamic> msg) => sent.add(msg);
}

const title = 'Burns down through the evening';

Future<FakeDesk> page(WidgetTester tester, String m, String palette, bool? burn) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = const Size(400, 2400);
  addTearDown(tester.view.reset);
  final whites = [
    {'id': 'white-sun', 'name': 'Follows the sun', 'kelvin': null, 'about': 'Sun', 'swatches': ['#fff']},
    {'id': 'white-fire', 'name': 'Firelight', 'kelvin': null, 'about': 'Fire', 'swatches': ['#f60']},
  ];
  final d = FakeDesk()
    ..state = {
      'master': 100,
      'lights': [],
      'groups': [],
      'palettes': [],
      'running': {'lights': [], 'patterns': {}},
      'mode': {
        'name': m,
        'vibes': {'auto': 'Auto'},
        'vibeHints': {},
        'whites': {'living': whites, 'theatre': whites, 'music': whites},
        'firelightBurn': ?burn,
        'settings': {
          m: {'palette': palette, 'vibe': 'auto', 'flow': true, 'excitement': 0.5, 'background': 0.2},
        },
      },
    };
  await tester.pumpWidget(MaterialApp(home: ModePage(desk: d, mode: m)));
  await tester.pumpAndSettle();
  return d;
}

Finder inRow(String text) =>
    find.descendant(of: find.ancestor(of: find.text(title), matching: find.byType(Row)).first, matching: find.text(text));

void main() {
  setUpAll(() => GoogleFonts.config.allowRuntimeFetching = false);

  testWidgets('off: says Off and what that means, and turns it on', (tester) async {
    final d = await page(tester, 'living', 'white-fire', false);
    expect(find.text(title), findsOneWidget);
    expect(inRow('Off'), findsOneWidget);
    expect(find.textContaining('off: a steady low fire'), findsOneWidget);
    await tester.tap(inRow('Off'));
    expect(d.sent, [
      {'type': 'firelight_burn', 'on': true},
    ]);
  });

  testWidgets('on: says On and what that means, and turns it off', (tester) async {
    final d = await page(tester, 'music', 'white-fire', true);
    expect(inRow('On'), findsOneWidget);
    expect(find.textContaining('on: fresh after sunset'), findsOneWidget);
    await tester.tap(inRow('On'));
    expect(d.sent, [
      {'type': 'firelight_burn', 'on': false},
    ]);
  });

  testWidgets('only with Firelight', (tester) async {
    await page(tester, 'living', 'white-sun', false);
    expect(find.text(title), findsNothing);
  });

  testWidgets('not on a desk from before the switch', (tester) async {
    await page(tester, 'theatre', 'white-fire', null);
    expect(find.text(title), findsNothing);
  });
}
