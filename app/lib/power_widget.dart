// The home-screen widget (Android: PowerWidget.kt) asks the desk itself, over plain HTTP (/api/power), when tapped;
// the desk tells it the moment the room goes on or off, through Firebase (DeskPush.kt). While the app is open it
// keeps the widget right too: where to find the desk (the same addresses as the app, home network first), and
// whether anything is lit, each time that changes.
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import 'desk.dart';

const _channel = MethodChannel('lightdesk/widget');

/// The desk's web addresses for the widget: each WebSocket address the app tries, as http(s) without the /ws.
({List<String> homes, List<String> remotes}) widgetAddresses(Desk d) {
  String web(Uri u) => '${u.scheme == 'wss' ? 'https' : 'http'}://${u.authority}';
  return (homes: d.homeUris().map(web).toList(), remotes: d.remoteUris().map(web).toList());
}

/// What the widget is told: the addresses, and whether anything is lit (null until the app is connected).
Map<String, Object?> widgetUpdate(Desk d) {
  final a = widgetAddresses(d);
  return {'homes': a.homes, 'remotes': a.remotes, 'on': d.link == Link.connected && d.state.isNotEmpty ? d.anyLit : null};
}

/// Tells the widget whenever what it shows would change (not on every state update from the desk).
class PowerWidgetSync {
  final Desk desk;
  final Future<void> Function(Map<String, Object?>) send;
  Map<String, Object?>? _last;

  PowerWidgetSync(this.desk, {Future<void> Function(Map<String, Object?>)? send}) : send = send ?? _toAndroid {
    desk.addListener(_changed);
  }

  static Future<void> _toAndroid(Map<String, Object?> m) async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) return;
    try {
      await _channel.invokeMethod('update', m);
    } catch (_) {/* no widget side (an older build): nothing to keep right */}
  }

  void _changed() {
    final m = widgetUpdate(desk);
    if (_last != null && mapEquals(_flat(_last!), _flat(m))) return;
    _last = m;
    send(m);
  }

  static Map<String, Object?> _flat(Map<String, Object?> m) =>
      {for (final e in m.entries) e.key: e.value is List ? (e.value as List).join('\n') : e.value};

  void dispose() => desk.removeListener(_changed);
}
