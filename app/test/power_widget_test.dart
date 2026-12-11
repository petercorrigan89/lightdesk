import 'package:flutter_test/flutter_test.dart';
import 'package:lightdesk_remote/desk.dart';
import 'package:lightdesk_remote/power_widget.dart';

J _light(bool on) => {'id': 'a', 'on': on};

void main() {
  test('the widget asks the same desks as the app, over http on the home network and https through Tailscale', () {
    final a = widgetAddresses(Desk());
    expect(a.homes, ['http://192.168.1.21:8000', 'http://192.168.1.15:8000']);
    expect(a.remotes, ['https://lightpi.example.ts.net']);
    final mine = widgetAddresses(Desk()
      ..home = '192.168.1.50'
      ..remote = 'wss://elsewhere.example/');
    expect(mine.homes.first, 'http://192.168.1.50:8000');
    expect(mine.remotes.first, 'https://elsewhere.example');
  });

  test('lit or not only once the app is connected, as the power button sees it', () {
    final d = Desk();
    expect(widgetUpdate(d)['on'], isNull);                    // still looking for the desk: the widget keeps its own
    d
      ..link = Link.connected
      ..state = {'master': 80, 'lights': [_light(true)]};
    expect(widgetUpdate(d)['on'], isTrue);
    d.state = {'master': 0, 'lights': [_light(true)]};
    expect(widgetUpdate(d)['on'], isFalse);                   // brightness at 0: dark, as All on shows
    d.state = {'master': 80, 'lights': [_light(false)]};
    expect(widgetUpdate(d)['on'], isFalse);
  });

  test('the widget is told when what it shows changes, not on every update from the desk', () {
    final d = Desk();
    final sent = <Map<String, Object?>>[];
    PowerWidgetSync(d, send: (m) async => sent.add(m));
    d
      ..link = Link.connected
      ..state = {'master': 80, 'lights': [_light(true)]}
      ..notifyListeners()
      ..notifyListeners();                                    // (the meter moving: nothing new for the widget)
    expect(sent.map((m) => m['on']), [true]);
    d
      ..state = {'master': 80, 'lights': [_light(false)]}
      ..notifyListeners();
    expect(sent.map((m) => m['on']), [true, false]);
    d
      ..home = '192.168.1.50:8000'
      ..notifyListeners();
    expect(sent.length, 3);
    expect((sent.last['homes'] as List).first, 'http://192.168.1.50:8000');
  });
}
