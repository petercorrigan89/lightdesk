// The room's real brightness (Peter, 25 Oct): with Follows the sun the bar shows what the lights are actually at,
// who set it and each light's level; a drag starts from there and asks the desk for the room's level (it moves the
// master, and past the sun's level, marked on the bar, a lift: Peter, 8 Nov 2026). Any other look: the master.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:lightdesk_remote/desk.dart';
import 'package:lightdesk_remote/home.dart' show ScopeBrightness;

class FakeDesk extends Desk {
  final sent = <Map<String, dynamic>>[];
  @override
  void send(Map<String, dynamic> msg) => sent.add(msg);
}

final sun = {
  'level': 58,
  'top': 58,
  'by': 'sun',
  'label': 'Set by the sun',
  'lights': [
    {'id': 'c1', 'name': 'Living ceiling', 'level': 72},
    {'id': 'l1', 'name': 'Sofa lamp', 'level': 58},
    {'id': 'b1', 'name': 'Floor bar', 'level': 43},
    {'id': 'o1', 'name': 'Office desk', 'level': 0},
  ],
};

Future<FakeDesk> show(WidgetTester tester, Map<String, dynamic>? roomLevel, {int master = 100}) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = const Size(360, 780);
  addTearDown(tester.view.reset);
  final d = FakeDesk()..state = {'master': master, 'roomLevel': roomLevel, 'lights': [], 'groups': []};
  await tester.pumpWidget(MaterialApp(
    home: Scaffold(body: Padding(padding: const EdgeInsets.all(16), child: ScopeBrightness(desk: d))),
  ));
  await tester.pumpAndSettle();
  return d;
}

void main() {
  setUpAll(() => GoogleFonts.config.allowRuntimeFetching = false);

  testWidgets('shows the lights\' real level and who set it, not the master', (tester) async {
    final d = await show(tester, sun);
    expect(find.text('58%'), findsOneWidget);
    expect(find.text('100%'), findsNothing);
    expect(find.text('Set by the sun'), findsOneWidget);
    expect(find.byKey(const ValueKey('drag-mark')), findsOneWidget);   // the sun's level, marked on the bar
    expect(d.shownLevel, 58);
  });

  testWidgets('each light, brightest first, off ones say Off', (tester) async {
    await show(tester, sun);
    await tester.tap(find.text('Each light ›'));
    await tester.pumpAndSettle();
    expect(find.text('What each light is at'), findsOneWidget);
    for (final t in ['72%', '43%', 'Off', 'Living ceiling', 'Floor bar']) {
      expect(find.text(t), findsWidgets, reason: t);
    }
    final ys = [for (final n in ['Living ceiling', 'Sofa lamp', 'Floor bar', 'Office desk']) tester.getTopLeft(find.text(n)).dy];
    expect(ys, [...ys]..sort());
  });

  testWidgets('a drag asks for the room level and runs on past the sun\'s level', (tester) async {
    final d = await show(tester, sun);
    final bar = tester.getRect(find.text('58%'));
    final left = bar.left - 14;                          // (the value sits 14 from the bar's left edge)
    final w = 360 - 32.0;
    await tester.dragFrom(Offset(left + w * 0.58, bar.center.dy), Offset(-w * 0.2, 0));
    await tester.pumpAndSettle();
    final levels = [for (final m in d.sent) if (m['type'] == 'room_level') m['value'] as int];
    expect(levels, isNotEmpty);
    expect(d.sent.where((m) => m['type'] == 'master'), isEmpty);
    expect(levels.last, inInclusiveRange(36, 40));
    d.sent.clear();
    await tester.dragFrom(Offset(left + w * 0.5, bar.center.dy), Offset(w * 0.45, 0));
    await tester.pumpAndSettle();
    final up = [for (final m in d.sent) if (m['type'] == 'room_level') m['value'] as int];
    expect(up.reduce((a, b) => a > b ? a : b), greaterThan(90));   // on past the sun's level (Peter, 8 Nov 2026)
    expect(find.text('The look\'s own level: 58%, the mark on the bar. Past it, every light rises together.'),
        findsOneWidget);
    expect(find.byKey(const ValueKey('drag-mark')), findsOneWidget);   // the mark stays, as a mark
  });

  testWidgets('one light in the look: its bar is the level it shows, and runs to 100', (tester) async {
    // Peter's island light on Follows the sun at night: the desk sends its real level (8%), not its share (100%).
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(360, 780);
    addTearDown(tester.view.reset);
    final d = FakeDesk()
      ..state = {
        'master': 100,
        'roomLevel': sun,
        'lights': [
          {'id': 'island', 'name': 'Island', 'on': true, 'online': true, 'brightness': 8, 'share': 100},
        ],
        'groups': [],
      }
      ..scope = const Scope('bulb', 'island');
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: Padding(padding: const EdgeInsets.all(16), child: ScopeBrightness(desk: d))),
    ));
    await tester.pumpAndSettle();
    expect(find.text('8%'), findsOneWidget);
    expect(find.byKey(const ValueKey('drag-mark')), findsNothing);    // no mark, no stop
    final bar = tester.getRect(find.text('8%'));
    final left = bar.left - 14;
    final w = 360 - 32.0;
    await tester.dragFrom(Offset(left + w * 0.08, bar.center.dy), Offset(w * 0.75, 0));
    await tester.pumpAndSettle();
    final sent = [for (final m in d.sent) if (m['type'] == 'set') m['brightness'] as int];
    expect(sent.last, inInclusiveRange(80, 85));                      // up for writing, in the look
  });

  testWidgets('his own level says so', (tester) async {
    await show(tester, {...sun, 'level': 40, 'by': 'you', 'label': "Set by you, on the sun's curve"}, master: 69);
    expect(find.text('40%'), findsOneWidget);
    expect(find.text("Set by you, on the sun's curve"), findsOneWidget);
  });

  testWidgets('nothing lit to measure: the master bar, which still moves', (tester) async {
    final d = await show(tester, {...sun, 'level': 0, 'top': 0}, master: 70);
    expect(find.text('70%'), findsOneWidget);
    expect(find.text('Each light ›'), findsNothing);
    expect(find.byKey(const ValueKey('drag-mark')), findsNothing);
    await tester.tap(find.text('70%'));
    await tester.pumpAndSettle();
    expect(d.sent.single['type'], 'master');
  });

  testWidgets('any other look: the master, as before', (tester) async {
    final d = await show(tester, null, master: 80);
    expect(find.text('80%'), findsOneWidget);
    expect(find.text('Brightness'), findsOneWidget);
    expect(find.text('Each light ›'), findsNothing);
    expect(find.byKey(const ValueKey('drag-mark')), findsNothing);
    await tester.tap(find.text('80%'));
    await tester.pumpAndSettle();
    expect(d.sent.single['type'], 'master');
  });
}
