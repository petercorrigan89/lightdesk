// A mode's page (Settings ›, or tapping the mode that's on): everything about Living, Theatre or Music.
import 'package:flutter/material.dart';

import 'desk.dart';
import 'home.dart';
import 'palettes.dart';
import 'theme.dart';
import 'vibe.dart';
import 'widgets.dart';

class ModePage extends StatefulWidget {
  final Desk desk;
  final String mode;
  const ModePage({super.key, required this.desk, required this.mode});
  @override
  State<ModePage> createState() => _ModePageState();
}

class _ModePageState extends State<ModePage> {
  final t = Throttle(150);
  final bt = Throttle();

  static const why = {
    'music': 'Follows the song as it happens. Leave it be, or play.',
    'theatre': 'Built round the TV. The bias light behind it stays steady.',
    'living': 'Follows the time of day. Reacts gently when music plays, never to talking.',
  };

  // The most used palettes are worked out afresh as this page opens, never while it's open (Desk.usedPalettes). The
  // home screen under it shares that order, so going back shows the same places he just saw here.
  @override
  void initState() {
    super.initState();
    widget.desk.refreshUsedPalettes(rebuild: false);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: ListenableBuilder(
        listenable: widget.desk,
        builder: (context, _) {
          final d = widget.desk, m = widget.mode;
          final s = d.settings(m);
          final running = d.modeName == m;
          void tune(Map<String, dynamic> c) => t(() => d.tune(m, c));
          return ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 40), children: [
            PageHead(
              back: 'Home',
              title: modeNames[m]!,
              note: !running ? 'not running' : d.houseChoice('mode')?['by'] == 'house' ? 'the house chose this' : 'you chose this',
            ),
            const SizedBox(height: 6),
            ScopeBrightness(desk: d),
            const SizedBox(height: 8),
            Why(why[m]!),
            if (!running) ...[
              const SizedBox(height: 10),
              WideButton('Start ${modeNames[m]}', primary: true, onTap: () => d.setMode(m)),
            ],
            const SizedBox(height: 10),
            ..._sections(d, m, s, tune).expand((w) => [w, const SizedBox(height: 10)]),
            if (running)
              WideButton('Stop ${modeNames[m]}', onTap: () {
                d.stopShow();
                toast(context, 'Stopped', 'The lights fade back to how they were set by hand.');
              }),
          ]);
        },
      ),
    );
  }

  List<Widget> _sections(Desk d, String m, Map<String, dynamic> s, void Function(Map<String, dynamic>) tune) {
    final out = <Widget>[];
    final vibes = Map<String, dynamic>.from(d.mode['vibes'] ?? const {});
    final vibe = s['vibe'] as String? ?? 'auto';
    if (m == 'music') {
      final now = d.mode['vibeNow'] as String?;
      out.add(Group(title: 'Vibe', note: vibe == 'auto' && now != null && d.modeName == 'music' ? '${vibes[now]} now' : '', children: [
        ?_who(d, 'vibe', running: d.modeName == m),
        Pills(children: [
          for (final e in vibes.entries)
            Pill(e.value as String, on: vibe == e.key, suffix: d.isMine(e.key) ? 'yours' : null, onTap: () => d.tune(m, {'vibe': e.key})),
          Pill('+ New vibe', dashed: true, onTap: () => _openVibe(vibe == 'auto' ? (now ?? 'groove') : vibe, asNew: true)),
        ]),
        Container(
          padding: const EdgeInsets.fromLTRB(14, 12, 12, 12),
          decoration: BoxDecoration(color: C.card2, borderRadius: BorderRadius.circular(20)),
          child: Row(children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(vibes[vibe] as String? ?? vibe, style: display(17)),
                Text((d.mode['vibeHints'] ?? const {})[vibe] as String? ?? '', style: body(12, color: C.muted)),
              ]),
            ),
            const SizedBox(width: 10),
            GestureDetector(
              onTap: () => _openVibe(vibe),
              child: Container(
                height: 40,
                padding: const EdgeInsets.symmetric(horizontal: 14),
                alignment: Alignment.center,
                decoration: BoxDecoration(borderRadius: BorderRadius.circular(14), border: Border.all(color: C.accent)),
                child: Text('Shape this vibe ›', style: body(13, color: C.accent)),
              ),
            ),
          ]),
        ),
      ]));
    }
    if (m == 'theatre') {
      out.add(Group(title: 'Scene', note: "what you're watching", children: [
        SceneCards(desk: d),
        Why((d.mode['sceneAbout'] ?? const {})[d.mode['scene']] as String? ?? '', size: 12),
        Why(d.mode['bias'] != null
            ? 'The ${d.lightName(d.mode['bias'] as String)} is the bias light.'
            : 'Put the TV on the room plan to choose the bias light.', size: 12),
      ]));
    }
    final pal = d.palette(m, s['palette'] as String?);
    // Music over a white look runs the look as it is, with the music on top (the desk's Engine._over_look): no palette
    // flow, no late-night colours and no bar or room patterns. Those controls stay in view, greyed, with the reason in
    // words (never the grey alone).
    final white = m == 'music' && pal?['category'] == 'Whites';
    out.add(Group(title: 'Palette', note: Desk.paletteLabel(pal), children: [
      StripGrid(children: [
        for (final p in d.usedPalettes(m))
          PaletteStrip(palette: p, on: p['id'] == s['palette'], onTap: () => d.choosePalette(m, p['id'] as String)),
      ]),
      ?_who(d, 'palette', running: d.modeName == m),
      LinkText('All palettes ›', onTap: () => showPaletteSheet(context, d, m)),
      if (white) Why(whiteLookNote(pal), size: 12),
      // Firelight's burn-down switch, shown with Firelight (the only look it changes). The state reads in the word
      // (On / Off) and in the line under it, never the button's fill alone.
      if (pal?['id'] == 'white-fire' && d.firelightBurn != null)
        SideRow(
          title: 'Burns down through the evening',
          sub: d.firelightBurn!
              ? 'on: fresh after sunset, dimmer and redder to embers late at night, rekindled in the morning'
              : 'off: a steady low fire, as in the middle of the night, at any hour',
          trailing: SmallButton(d.firelightBurn! ? 'On' : 'Off', on: d.firelightBurn!,
              onTap: () => d.setFirelightBurn(!d.firelightBurn!)),
        ),
      if (m == 'music')
        Greyed(
          off: white,
          child: SideRow(
            title: 'Palette flow',
            sub: 'new colours when the song turns',
            trailing: SmallButton(s['flow'] == true ? 'On' : 'Off',
                on: s['flow'] == true, onTap: () => d.tune(m, {'flow': s['flow'] != true})),
          ),
        ),
      if (m == 'music' && s['flow'] == true && s.containsKey('night_deep'))
        Greyed(
          off: white,
          child: SideRow(
            title: 'Late at night, keep to deep colours',
            sub: s['night_deep'] != false
                ? 'from about 9 pm: deep reds and purples; blues and greens only very dark'
                : 'off: any palette can come, blues and greens too',
            trailing: SmallButton(s['night_deep'] != false ? 'On' : 'Off', on: s['night_deep'] != false,
                onTap: () => d.tune(m, {'night_deep': s['night_deep'] == false})),
          ),
        ),
    ]));
    out.add(Group(title: 'Feel', children: [
      Dial(
        label: 'Excitement',
        value: ((s['excitement'] as num?) ?? 0) * 100.0,
        low: 'Calm and smooth',
        high: 'Lively',
        onChanged: (v) => tune({'excitement': v / 100}),
      ),
      Dial(
        label: 'Background',
        value: ((s['background'] as num?) ?? 0) * 100.0,
        low: 'Can dip low',
        high: 'Stays lit',
        onChanged: (v) => tune({'background': v / 100}),
      ),
    ]));
    if (m == 'music' && vibe == 'auto') {
      final lean = s['lean'] as String?;
      final range = ((s['freedom'] as num?) ?? 0) * 100.0;
      out.add(Group(title: 'Auto', note: 'how it moves with each song', children: [
        Text('Lean towards', style: body(13, weight: FontWeight.w700)),
        Pills(children: [
          Pill('Nothing', on: lean == null, onTap: () => d.tune(m, {'lean': null})),
          for (final e in vibes.entries.where((e) => e.key != 'auto'))
            Pill(e.value as String, on: lean == e.key, onTap: () => d.tune(m, {'lean': e.key})),
        ]),
        Dial(
          label: 'Range',
          value: range,
          low: 'Stays close',
          high: 'Music decides',
          show: (v) => v >= 95 ? 'music decides' : v <= 5 ? 'fixed' : '±${v.round()}%',
          onChanged: (v) => tune({'freedom': v / 100}),
        ),
      ]));
    }
    if (m == 'living') {
      final day = d.mode['day'] as Map?;
      double v(String k, double old) => day == null ? old : ((day[k] as num?) ?? 0) * 100.0;
      final now = day?['now'] as Map?;
      out.add(Group(title: 'Through the day', note: 'the one thing on a clock, like daylight', children: [
        Why(d.mode['living'] as String? ?? '', size: 13),
        if (day == null)
          const NotYet('The day curve is built into this desk. Once the desk takes these settings, they work here.'),
        if (now != null) Why('Right now: ${now['level']}% and ${now['kelvin']} K.', size: 12),
        for (final (k, label, old, lo, hi) in const [
          ('day', 'Daytime brightness', 90.0, 'Dim', 'Bright'),
          ('evening', 'Evening brightness', 60.0, 'Dim', 'Bright'),
          ('night', 'Late night', 12.0, 'Barely there', 'Still lit'),
          ('warmth', 'Evening warmth', 70.0, 'Neutral', 'Candle-warm'),
        ])
          Dial(
            label: label,
            value: v(k, old),
            low: lo,
            high: hi,
            enabled: day != null,
            onChanged: (x) => t(() => d.daySet({k: (x * 10).round() / 1000})),
          ),
        SideRow(
          title: 'Ceilings drop back at night',
          sub: 'the lamps carry the room, as designers light a home',
          trailing: SmallButton(
            day == null || day['overhead'] != false ? 'On' : 'Off',
            on: day != null && day['overhead'] != false,
            onTap: day == null ? null : () => d.daySet({'overhead': day['overhead'] == false}),
          ),
        ),
        if (day != null)
          LinkText('Back to how it started', onTap: () => d.daySet(Map<String, dynamic>.from(day['defaults'] as Map? ?? const {}))),
      ]));
    }
    if (m == 'theatre') {
      final lv = d.mode['theatreLevels'] as Map?;
      double v(String k, double old) => lv == null ? old : ((lv[k] as num?) ?? 0) * 100.0;
      final ms = ((d.mode['musicScene'] as num?) ?? 0) * 100;
      out.add(Group(title: 'Levels', note: 'per scene', children: [
        if (lv == null)
          const NotYet("Each scene's levels are built into this desk. Once the desk takes these settings, they work here."),
        for (final (k, label, old, lo, hi) in const [
          ('bias', 'Bias light', 10.0, 'Barely', 'Bright'),
          ('casual', 'Casual: lamps', 22.0, 'Off', 'Bright'),
          ('bright', 'Bright: the room', 45.0, 'Low', 'Bright'),
        ])
          Dial(
            label: label,
            value: v(k, old),
            low: lo,
            high: hi,
            enabled: lv != null,
            show: k == 'bias' ? (x) => '${x.round()}% · 10% is the standard' : null,
            onChanged: (x) => t(() => d.theatreLevels({k: (x * 10).round() / 1000})),
          ),
        if (lv != null)
          Dial(
            label: 'Music scenes',
            value: v('music', 100),
            low: 'Stay still',
            high: 'Move with the music',
            show: (x) => '${x.round()}% of Music',
            onChanged: (x) => t(() => d.theatreLevels({'music': (x * 10).round() / 1000})),
          ),
        Why('Music scenes: the room is moving ${ms.round()}% with the music right now.', size: 12),
        if (lv != null)
          LinkText('Back to how it started', onTap: () => d.theatreLevels(Map<String, dynamic>.from(lv['defaults'] as Map? ?? const {}))),
      ]));
    }
    final p = Map<String, dynamic>.from(d.running?['patterns'] ?? const {});
    if (d.modeName == m && (m == 'music' || p.isNotEmpty || d.music != null)) {
      final mu = d.music;
      out.add(Group(title: 'Playing now', note: p.isEmpty ? '' : 'More or Less teaches it', children: [
        if (mu != null) ...[
          Why(listeningText(mu), size: 13),
          DragBar(
            value: (((mu['intensity'] as num?) ?? 0) * 100).toDouble(),
            height: 22,
            radius: 8,
            enabled: false,
            semantic: 'How loud the music is',
            text: (v) => 'Loudness ${v.round()}%',
            onChanged: (_) {},
          ),
        ],
        if (white)
          Greyed(off: true, child: Why('Bar and room patterns: off for a white look.', size: 12))
        else if (p.isEmpty && m == 'music')
          Why('Nothing yet: patterns start with the music.', size: 12),
        for (final kind in ['bar', 'room'])
          if (p[kind] != null) _PatternRow(desk: d, kind: kind, it: Map<String, dynamic>.from(p[kind])),
      ]));
    }
    return out;
  }

  /// Who chose this one and why, with a way to hand it back to the house.
  Widget? _who(Desk d, String what, {required bool running}) {
    final c = d.houseChoice(what);
    if (!running || c == null || d.house?['on'] != true) return null;
    final mine = c['by'] == 'you';
    return SideRow(
      title: mine ? 'You chose ${c['name']}' : 'The house chose ${c['name']}',
      sub: [if (!mine) c['why'], c['until']].whereType<String>().join(', '),
      trailing: mine ? SmallButton('Let the house choose', onTap: () => d.houseRelease(what)) : const SizedBox.shrink(),
    );
  }

  void _openVibe(String vibe, {bool asNew = false}) {
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => VibePage(desk: widget.desk, vibe: vibe, asNew: asNew)));
  }
}

/// Why Music's flow and patterns are off with a white look ("Firelight with the music on top: ...").
String whiteLookNote(Map<String, dynamic>? pal) =>
    '${pal?['name'] ?? 'This white'} with the music on top: flow and patterns are off for a white look';

/// What the web page and the phone say when the Pi's line input is unplugged (the desk names that source "no input").
const unpluggedText = 'Listening: line input unplugged';

/// What the desk hears and whether the line-in level is right, as the web page's music meter says it.
String listeningText(Map<String, dynamic> mu) {
  final src = mu['source'] ?? 'the line in';
  if (src == 'no input') return '$unpluggedText.';
  var t = mu['silent'] == true ? 'Listening ($src): no music right now' : 'Hearing $src';
  if (mu['silent'] != true && mu['peak'] != null) {
    if (mu['clipping'] == true) {
      t += ' · level too high (distorting): turn the source down';
    } else if (mu['source'] == 'line in' && (mu['peak'] as num) < -30) {
      t += ' · level low: turn the source up';
    } else if (mu['source'] == 'line in') {
      t += ' · level good';
    }
  }
  return '$t.';
}

class _PatternRow extends StatelessWidget {
  final Desk desk;
  final String kind;
  final Map<String, dynamic> it;
  const _PatternRow({required this.desk, required this.kind, required this.it});
  @override
  Widget build(BuildContext context) {
    final vote = (it['vote'] as num?) ?? 0;
    return Container(
      padding: const EdgeInsets.fromLTRB(12, 9, 10, 9),
      decoration: BoxDecoration(color: C.card2, borderRadius: BorderRadius.circular(16)),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${kind == 'bar' ? 'Bar' : 'Room'}: ${it['name']}${vote > 0 ? ' (liked)' : vote < 0 ? ' (voted down)' : ''}',
                style: body(13, weight: FontWeight.w700)),
            Text(it['about'] as String? ?? '', style: body(11, color: C.muted)),
          ]),
        ),
        const SizedBox(width: 6),
        SmallButton('More', onTap: () {
          desk.votePattern(kind, it['key'] as String, 1);
          toast(context, 'More ${it['name']}', 'It comes round more often.');
        }),
        const SizedBox(width: 6),
        SmallButton('Less', onTap: () {
          desk.votePattern(kind, it['key'] as String, -1);
          toast(context, 'Less ${it['name']}', 'It comes round less, or not at all.');
        }),
      ]),
    );
  }
}
