import 'package:flutter_test/flutter_test.dart';
import 'package:lightdesk_remote/desk.dart';

void main() {
  test('the Pi is tried on its Wi-Fi first, then its cable, on the home network; then through Tailscale', () {
    final d = Desk();
    expect(d.homeUris().map((u) => '$u'), ['ws://192.168.1.21:8000/ws', 'ws://192.168.1.15:8000/ws']);
    expect(d.remoteUris().map((u) => '$u'), ['wss://lightpi.example.ts.net/ws']);
  });

  test('an address saved on the phone comes first, and the desk\'s homes are still tried, each once', () {
    final d = Desk()
      ..home = 'http://192.168.1.18:8000/'
      ..remote = 'somewhere.example';
    expect(d.homeUris().map((u) => '$u'), ['ws://192.168.1.18:8000/ws', 'ws://192.168.1.21:8000/ws', 'ws://192.168.1.15:8000/ws']);
    expect(d.remoteUris().map((u) => '$u'), ['wss://somewhere.example/ws', 'wss://lightpi.example.ts.net/ws']);
  });
}
