// The house (behind the gear on Home): whether it decides by itself, what it hears, what it has chosen and
// why, the habits it has learned (each can be forgotten), and the connection.
import 'package:flutter/material.dart';
import 'package:geolocator/geolocator.dart';

import 'connect.dart';
import 'desk.dart';
import 'theme.dart';
import 'widgets.dart';

const _partNames = {'bulbs': 'Bulbs', 'bar': 'Bar', 'line': 'Line input'};
const _days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

/// "Record tonight": the desk records the line input and what it sends the bulbs and the bar until the morning,
/// to score the night afterwards. Each part is shown in words (recording / not recording), never colour alone.
class _RecordTonight extends StatelessWidget {
  final Desk desk;
  const _RecordTonight({required this.desk});

  @override
  Widget build(BuildContext context) {
    final st = desk.recordTonight;
    if (st == null) {
      return Group(title: 'Record tonight', children: [
        const Why("Couldn't ask the desk yet.", size: 12),
        SmallButton('Ask again', onTap: desk.refreshRecordTonight),
      ]);
    }
    final on = desk.recordingNow;
    final parts = Map<String, dynamic>.from(st['parts'] as Map? ?? const {});
    final until = (st['until'] as num?)?.toDouble();
    final stop = until == null ? null : DateTime.fromMillisecondsSinceEpoch((until * 1000).round());
    final sizes = Map<String, dynamic>.from(st['sizes_mb'] as Map? ?? const {});
    final mb = sizes.values.fold<double>(0, (a, b) => a + ((b as num?) ?? 0).toDouble());
    return Group(title: 'Record tonight', note: on && stop != null ? 'until ${_days[stop.weekday - 1]} ${_hhmm(stop)}' : '', children: [
      SideRow(
        title: on ? 'On: recording the night to score it' : 'Off: nothing is recorded',
        sub: 'the lights do exactly the same either way',
        trailing: Seg(
          items: const [('on', 'On'), ('off', 'Off')],
          current: on ? 'on' : 'off',
          onPick: (v) async {
            final r = await desk.setRecordTonight(v == 'on');
            if (!context.mounted) return;
            if (r == null) {
              toast(context, "Couldn't reach the desk", 'Record tonight is unchanged.');
            } else if (r['error'] is String) {
              toast(context, 'Not started', r['error'] as String);
            }
          },
        ).sized(120),
      ),
      for (final e in _partNames.entries)
        Text('${e.value}: ${parts[e.key] == true ? 'recording' : 'not recording'}', style: body(12, color: C.soft)),
      if (mb > 0) Why('${mb.toStringAsFixed(0)} MB recorded so far', size: 12),
    ]);
  }
}

String _hhmm(DateTime t) => '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';

const _whatNames = {'mode': 'Mode', 'vibe': 'Vibe', 'scene': 'Scene', 'palette': 'Palette', 'brightness': 'Brightness'};

class HousePage extends StatelessWidget {
  final Desk desk;
  HousePage({super.key, required this.desk});
  final hallT = Throttle();

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: ListenableBuilder(
        listenable: desk,
        builder: (context, _) {
          final d = desk;
          final h = d.house;
          final children = <Widget>[const PageHead(back: 'Home', title: 'The house')];
          if (h == null) {
            children.add(const Why("This desk doesn't decide by itself yet."));
          } else {
            final on = h['on'] == true;
            final score = ((h['musicScore'] as num?) ?? 0) * 100.0;
            children.addAll([
              Why(on ? (h['summary'] as String? ?? '') : 'The house is off, so everything stays as you set it.'),
              Group(title: 'Let the house decide', children: [
                SideRow(
                  title: on ? 'On: it chooses the mode, palette and brightness' : 'Off: only you change things',
                  sub: 'anything you change holds until the situation changes',
                  trailing: Seg(items: const [('on', 'On'), ('off', 'Off')], current: on ? 'on' : 'off', onPick: (v) => d.houseAuto(v == 'on'))
                      .sized(120),
                ),
              ]),
              Group(title: 'What it hears', note: h['situationName'] as String? ?? '', children: [
                Why(h['heard'] as String? ?? '', size: 13),
                if (h['tv'] case final Map tv) SideRow(title: _tvText(tv), sub: 'it only reads the TV, never changes it', trailing: const SizedBox.shrink()),
                DragBar(
                  value: score,
                  height: 30,
                  radius: 10,
                  enabled: false,
                  semantic: 'How sure it is that music is playing',
                  text: (v) => 'Music ${v.round()}% sure',
                  onChanged: (_) {},
                ),
              ]),
              Group(title: 'What it chose', children: [
                for (final e in _whatNames.entries)
                  if (d.houseChoice(e.key) case final c? when _applies(d, e.key))
                    SideRow(
                      title: '${e.value}: ${c['name']}${c['by'] == 'you' ? ' · you' : ' · the house'}',
                      sub: [c['why'], c['until']].whereType<String>().join(', '),
                      trailing: c['by'] == 'you'
                          ? SmallButton('Let the house choose', onTap: () => d.houseRelease(e.key))
                          : const SizedBox.shrink(),
                    ),
                if (d.houseHeld.isNotEmpty)
                  WideButton('Let the house decide again', onTap: () {
                    d.houseRelease();
                    toast(context, 'Back to the house', "It's choosing again, using what it's learned from you.");
                  }),
              ]),
              Group(title: 'What it has learned', note: 'from what you choose', children: [
                if ((h['habits'] as List? ?? const []).isEmpty)
                  const Why('Nothing yet. It learns from the choices you make at different times of day.', size: 12),
                for (final hb in List<Map>.from(h['habits'] ?? const []))
                  SideRow(
                    title: hb['text'] as String? ?? '',
                    sub: hb['now'] == true ? 'applies right now' : '',
                    button: 'Forget',
                    onTap: () => d.habitForget(hb['id'] as String),
                  ),
              ]),
            ]);
          }
          final hall = d.hallDimmer;
          if (hall != null && (hall['lights'] as List? ?? const []).isNotEmpty) {
            final on = hall['on'] == true;
            final max = ((hall['max'] as num?) ?? 50).toDouble();
            children.add(Group(title: 'Hall lights', note: List<String>.from(hall['lights']).map(d.lightName).join(', '), children: [
              SideRow(
                title: 'Keep the hall dimmer than the room',
                sub: on ? 'on' : 'off: the hall follows the room exactly',
                trailing: SizedBox(
                  width: 120,
                  child: Seg(items: const [('on', 'On'), ('off', 'Off')], current: on ? 'on' : 'off', onPick: (v) => d.hallSet({'on': v == 'on'})),
                ),
              ),
              for (final (k, label) in const [('full', 'Dimmer by, at full brightness'), ('low', 'Dimmer by, at low brightness')])
                Dial(
                  label: label,
                  value: ((hall[k] as num?) ?? 0) / max * 100,
                  low: 'Same as the room',
                  high: '${max.round()}% dimmer',
                  enabled: on,
                  show: (x) => '${(x / 100 * max).round()}%',
                  onChanged: (x) => hallT(() => d.hallSet({k: (x / 100 * max).round()})),
                ),
              const Why('The hall slides smoothly between the two. Keep the low one small: the bulbs take coarser steps when very dim.', size: 12),
            ]));
          }
          final sun = d.sun;
          if (sun != null) children.add(_SunPlace(desk: d, sun: sun));
          children.add(_RecordTonight(desk: d));
          children.add(Group(title: 'Connection', note: d.link == Link.connected ? 'through the ${d.via}' : 'not connected', children: [
            WideButton('Change addresses', onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => ConnectionPage(desk: d)))),
          ]));
          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 40),
            children: [for (final c in children) Padding(padding: const EdgeInsets.only(bottom: 10), child: c)],
          );
        },
      ),
    );
  }

  /// "Basement TV: Spotify playing", "Basement TV: off", or that it hasn't found one.
  static String _tvText(Map tv) {
    if (tv['found'] != true) return 'TV: not found, so it goes by sound alone';
    final name = tv['name'] as String? ?? 'TV';
    if (tv['on'] != true || tv['kind'] == 'off') return '$name: off';
    final app = tv['app'] as String?;
    if (app == null || tv['kind'] == 'idle') return '$name: on, nothing open';
    final playing = tv['playing'] == true ? 'playing' : tv['playing'] == false ? 'paused' : 'open';
    return '$name: $app $playing';
  }

  static bool _applies(Desk d, String what) =>
      (what != 'vibe' || d.modeName == 'music') && (what != 'scene' || d.modeName == 'theatre');
}

/// Where the house is, for "Follows the sun": today's sunrise and sunset, and the white it's on now.
class _SunPlace extends StatefulWidget {
  final Desk desk;
  final Map<String, dynamic> sun;
  const _SunPlace({required this.desk, required this.sun});
  @override
  State<_SunPlace> createState() => _SunPlaceState();
}

class _SunPlaceState extends State<_SunPlace> {
  String? problem;
  bool finding = false;

  Future<void> _locate() async {
    setState(() {
      finding = true;
      problem = null;
    });
    try {
      if (!await Geolocator.isLocationServiceEnabled()) throw 'Location is switched off on the phone.';
      var perm = await Geolocator.checkPermission();
      if (perm == LocationPermission.denied) perm = await Geolocator.requestPermission();
      if (perm == LocationPermission.denied || perm == LocationPermission.deniedForever) {
        throw 'The app wasn\'t allowed to see the location.';
      }
      final p = await Geolocator.getCurrentPosition(locationSettings: const LocationSettings(accuracy: LocationAccuracy.low))
          .timeout(const Duration(seconds: 20));
      widget.desk.setPlace(p.latitude, p.longitude, name: 'This phone\'s location');
    } catch (e) {
      problem = e is String ? e : 'Couldn\'t find the location. Try again outside or by a window.';
    }
    if (mounted) setState(() => finding = false);
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.sun;
    final set = s['set'] == true;
    return Group(title: 'Where you are', note: 'for Follows the sun', children: [
      Why(
        set
            ? '${s['place'] ?? 'Set'}: sunrise ${s['sunrise'] ?? '-'}, sunset ${s['sunset'] ?? '-'} today.'
            : 'A guess from the desk\'s time zone: sunrise about ${s['sunrise'] ?? '-'}, sunset about ${s['sunset'] ?? '-'}. '
                'Use this phone\'s location for the real times.',
        size: 13,
      ),
      Why('Follows the sun is at ${s['kelvin']} K now${s['filter'] == true ? ', with the blue filter on' : ''}.', size: 12),
      WideButton(finding ? 'Finding where you are…' : 'Use this phone\'s location', onTap: finding ? null : _locate),
      if (problem != null) Why(problem!, size: 12),
      if (set) LinkText('Forget it (go back to the guess)', onTap: () => widget.desk.setPlace(null, null)),
      const Why('Only roughly where the house is (to about a kilometre) is kept, on the desk.', size: 12),
    ]);
  }
}

extension on Widget {
  Widget sized(double w) => SizedBox(width: w, child: this);
}
