// Finding the desk: the screen while it looks (and if it can't), the banner when a link drops, and the
// Connection page where both addresses can be changed.
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import 'desk.dart';
import 'theme.dart';
import 'widgets.dart';

const _apps = MethodChannel('lightdesk/apps');

Future<void> openTailscale() async {
  if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
    try {
      if (await _apps.invokeMethod<bool>('openTailscale') == true) return;
    } catch (_) {}
  }
  await launchUrl(Uri.parse('https://tailscale.com/download'), mode: LaunchMode.externalApplication);
}

class ConnectScreen extends StatelessWidget {
  final Desk desk;
  const ConnectScreen({super.key, required this.desk});
  @override
  Widget build(BuildContext context) {
    final lost = desk.link == Link.unreachable;
    return Scaffold(
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 40, 20, 24),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text('Lighting Desk', style: display(30, weight: FontWeight.w800)),
            const SizedBox(height: 18),
            if (!lost) ...[
              Text('Looking for the desk…', style: display(21)),
              const SizedBox(height: 8),
              Why('Trying the home network (${desk.home}), then Tailscale.'),
              const SizedBox(height: 24),
              const LinearProgressIndicator(color: C.accent, backgroundColor: C.card),
            ] else ...[
              Text("Can't reach the desk", style: display(24)),
              const SizedBox(height: 10),
              Why("It didn't answer on the home network (${desk.home}) or through Tailscale (${desk.remote}).\n\n"
                  "Away from home? Tailscale needs to be on. At home? Check the Raspberry Pi is plugged in."),
              const SizedBox(height: 22),
              WideButton('Open Tailscale', primary: true, height: 50, onTap: openTailscale),
              const SizedBox(height: 10),
              WideButton('Try again', height: 50, onTap: desk.reconnect),
              const SizedBox(height: 10),
              WideButton('Change addresses',
                  height: 50, onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => ConnectionPage(desk: desk)))),
              const Spacer(),
              Text('Keeps trying by itself every few seconds.', style: body(12, color: C.muted)),
            ],
          ]),
        ),
      ),
    );
  }
}

/// A thin line at the top while the link is down, so the controls stay usable when it comes back.
class LinkBanner extends StatelessWidget {
  final Desk desk;
  const LinkBanner({super.key, required this.desk});
  @override
  Widget build(BuildContext context) {
    if (desk.link == Link.connected) return const SizedBox.shrink();
    final lost = desk.link == Link.unreachable;
    return GestureDetector(
      onTap: lost ? openTailscale : null,
      child: Container(
        width: double.infinity,
        color: const Color(0xFF3A2A17),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
        child: Text(
          lost ? "Can't reach the desk. Tap to open Tailscale." : 'Lost the desk. Reconnecting…',
          style: body(13, weight: FontWeight.w700, color: C.ink),
        ),
      ),
    );
  }
}

class ConnectionPage extends StatefulWidget {
  final Desk desk;
  const ConnectionPage({super.key, required this.desk});
  @override
  State<ConnectionPage> createState() => _ConnectionPageState();
}

class _ConnectionPageState extends State<ConnectionPage> {
  late final home = TextEditingController(text: widget.desk.home);
  late final remote = TextEditingController(text: widget.desk.remote);

  @override
  Widget build(BuildContext context) {
    final d = widget.desk;
    return Scaffold(
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 30), children: [
          const PageHead(back: 'Back', title: 'Connection'),
          const SizedBox(height: 8),
          ListenableBuilder(
            listenable: d,
            builder: (_, _) => Why(d.link == Link.connected
                ? 'Connected through the ${d.via}.'
                : d.link == Link.searching
                    ? 'Looking for the desk…'
                    : "Can't reach the desk right now."),
          ),
          const SizedBox(height: 14),
          Group(title: 'Home network', note: 'tried first', children: [
            TextField(controller: home, style: body(16), keyboardType: TextInputType.url, autocorrect: false),
            Why('The desk\'s address and port, like ${Desk.defaultHome} (the Raspberry Pi). Its cable address is tried too.', size: 12),
          ]),
          const SizedBox(height: 10),
          Group(title: 'Tailscale', note: 'when away', children: [
            TextField(controller: remote, style: body(16), keyboardType: TextInputType.url, autocorrect: false),
            Why('The desk\'s Tailscale name, like ${Desk.defaultRemote} (the Raspberry Pi).', size: 12),
          ]),
          const SizedBox(height: 14),
          WideButton('Save and reconnect', primary: true, height: 48, onTap: () {
            d.setAddresses(home.text, remote.text);
            Navigator.of(context).maybePop();
          }),
          const SizedBox(height: 10),
          WideButton('Open Tailscale', height: 48, onTap: openTailscale),
          const SizedBox(height: 10),
          WideButton('Back to the usual addresses', height: 48, onTap: () {
            home.text = Desk.defaultHome;
            remote.text = Desk.defaultRemote;
          }),
        ]),
      ),
    );
  }
}
