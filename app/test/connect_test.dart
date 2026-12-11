import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:lightdesk_remote/desk.dart';

/// A desk whose addresses the test chooses (none of the real ones are tried).
class TestDesk extends Desk {
  List<Uri> homes = [], remotes = [];
  @override
  List<Uri> homeUris() => homes;
  @override
  List<Uri> remoteUris() => remotes;
}

void main() {
  test('Save and reconnect during a search: the old search ending later leaves the new link alone', () async {
    // An address that never answers (it takes the connection and says nothing), so its tries run to the end.
    final silent = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
    final held = <Socket>[];
    silent.listen(held.add);
    // A desk that answers with its state.
    final desk = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    var links = 0;
    desk.listen((req) async {
      if (!WebSocketTransformer.isUpgradeRequest(req)) {      // its other pages (/api/...): not found, as a desk
        req.response.statusCode = HttpStatus.notFound;          // from before them answers
        await req.response.close();
        return;
      }
      final ws = await WebSocketTransformer.upgrade(req);
      links++;
      ws.add(jsonEncode({'type': 'state', 'master': 50}));
      ws.listen((_) {}, onDone: () {});
    });
    addTearDown(() async {
      for (final s in held) {
        s.destroy();
      }
      await silent.close();
      await desk.close(force: true);
    });

    final d = TestDesk()
      ..homes = [Uri.parse('ws://127.0.0.1:${silent.port}/ws')]
      ..remotes = [Uri.parse('ws://127.0.0.1:${silent.port}/ws')];
    unawaited(d.connect());                       // searching: 3 s on the home network, then 7 s on Tailscale
    await Future<void>.delayed(const Duration(milliseconds: 500));
    d
      ..homes = [Uri.parse('ws://127.0.0.1:${desk.port}/ws')]
      ..remotes = [];
    d.reconnect();                                // Save and reconnect with the right address
    await Future<void>.delayed(const Duration(seconds: 1));
    expect(d.link, Link.connected);
    await Future<void>.delayed(const Duration(seconds: 12));   // the old search has run out of addresses by now
    expect(d.link, Link.connected, reason: "the old search said it couldn't reach the desk");
    expect(links, 1, reason: 'it kept searching while connected');
    d.dispose();
  }, timeout: const Timeout(Duration(seconds: 40)));

  test("Home's power button: the room is dark with the brightness at 0, whatever each light is set to", () {
    final d = Desk()
      ..state = {
        'master': 0,
        'lights': [
          {'id': 'a', 'on': true}
        ]
      };
    expect(d.anyLit, isFalse);
    d.state = {...d.state, 'master': 40};
    expect(d.anyLit, isTrue);
    d.state = {
      'master': 40,
      'lights': [
        {'id': 'a', 'on': false}
      ]
    };
    expect(d.anyLit, isFalse);
  });
}
