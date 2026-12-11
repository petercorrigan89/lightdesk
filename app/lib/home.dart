// Home: greeting and what you're controlling, brightness, the three modes, the Now panel, Moments.
// Fits the screen without scrolling, like prototype v5 (the Now panel scrolls inside itself on small phones).
import 'package:flutter/material.dart';

import 'colours.dart';
import 'house.dart';
import 'desk.dart';
import 'looks.dart';
import 'mode.dart';
import 'scope.dart';
import 'theme.dart';
import 'widgets.dart';

String greeting() {
  final h = DateTime.now().hour;
  if (h < 5) return 'Good night';
  if (h < 12) return 'Good morning';
  if (h < 18) return 'Good afternoon';
  return 'Good evening';
}

/// "Hype · Aurora" and so on: the mode's main choice and its palette.
String modeDetail(Desk d, String m) {
  final s = d.settings(m);
  final pal = Desk.paletteLabel(d.palette(m, s['palette'] as String?));
  if (m == 'music') {
    final vibes = Map<String, dynamic>.from(d.mode['vibes'] ?? const {});
    final v = s['vibe'] as String? ?? 'auto';
    final now = d.mode['vibeNow'] as String?;
    final flowing = d.running?['palette'] as String?;
    final p = s['flow'] == true && flowing != null && flowing != pal ? '$pal → now $flowing' : pal;
    return v == 'auto' && now != null && d.modeName == 'music' ? 'Auto, ${vibes[now] ?? now} now · $p' : '${vibes[v] ?? v} · $p';
  }
  if (m == 'theatre') {
    final scenes = Map<String, dynamic>.from(d.mode['scenes'] ?? const {});
    return '${scenes[d.mode['scene']] ?? ''} · $pal';
  }
  final living = d.mode['living'] as String? ?? '';
  final i = living.indexOf(': ');
  final when = i >= 0 ? living.substring(i + 2).replaceAll(RegExp(r'\.$'), '') : 'follows the day';
  return '$pal · $when';
}

/// Names joined for a sentence: "Groove, Blue hour and 24%".
String andList(List<String> xs) =>
    xs.length <= 1 ? xs.join() : '${xs.sublist(0, xs.length - 1).join(', ')} and ${xs.last}';

/// What you chose by hand right now, and until when: "You chose Groove and Blue hour, until the music stops."
String? yourChoices(Desk d) {
  final mine = <String>[];
  String? until;
  // The desk's summary already says who chose the mode.
  for (final what in ['vibe', 'scene', 'palette', 'brightness']) {
    final c = d.houseChoice(what);
    if (c == null || c['by'] != 'you') continue;
    if (what == 'vibe' && d.modeName != 'music') continue;
    if (what == 'scene' && d.modeName != 'theatre') continue;
    mine.add(c['name'] as String? ?? '');
    until ??= c['until'] as String?;
  }
  if (mine.isEmpty) return null;
  return 'You chose ${andList(mine)}${until != null ? ', $until' : ''}.';
}

/// Who chose what's on, and why. From the house when the desk has it.
String whoText(Desk d) {
  final h = d.house;
  if (h == null) {
    final mu = d.music;
    var t = 'You chose this.';
    if (d.modeName != null && mu != null) {
      t += mu['source'] == 'no input' ? ' $unpluggedText.' : mu['silent'] == true ? ' Listening (${mu['source']}): no music right now.' : ' Hearing ${mu['source']}, ${mu['bpm']} bpm.';
    }
    return t;
  }
  if (h['on'] != true) return 'The house is off, so everything stays as you set it.';
  if (h['off'] == true) return 'You switched the lights off. The house waits until you turn something on.';
  final mine = yourChoices(d);
  return [h['summary'] as String? ?? '', ?mine].where((t) => t.isNotEmpty).join(' ');
}

class HomePage extends StatelessWidget {
  final Desk desk;
  const HomePage({super.key, required this.desk});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: ListenableBuilder(
        listenable: desk,
        builder: (context, _) {
          final d = desk;
          final m = d.modeName;
          final held = List<String>.from(d.mode['held'] ?? const []);
          return Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Row(children: [
                Expanded(child: Text(greeting(), style: display(22))),
                IconButton(
                  tooltip: 'The house and connection',
                  onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => HousePage(desk: d))),
                  icon: const Icon(Icons.settings_outlined, color: C.muted, size: 22),
                ),
                ScopeButton(desk: d),
              ]),
              const SizedBox(height: 10),
              ScopeBrightness(desk: d),
              const SizedBox(height: 10),
              ModeDoors(desk: d),
              if (d.house?['on'] == true && d.houseHeld.isNotEmpty) ...[
                const SizedBox(height: 8),
                WideButton('Let the house decide again', height: 40, onTap: () {
                  d.houseRelease();
                  toast(context, 'Back to the house', "It's choosing again, using what it's learned from you.");
                }),
              ] else if (held.isNotEmpty) ...[
                const SizedBox(height: 8),
                WideButton(
                  'Bring back ${held.length == 1 ? d.lightName(held.first) : '${held.length} lights'} set by hand',
                  height: 40,
                  onTap: () {
                    d.setMode(m!);
                    toast(context, 'Back to ${modeNames[m]}', 'Every light follows ${modeNames[m]} again.');
                  },
                ),
              ],
              const SizedBox(height: 10),
              Expanded(child: NowPanel(desk: d)),
              if (d.anyLit || d.recordingNow) ...[
                const SizedBox(height: 10),
                Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                  if (d.anyLit) SmallButton('Reset all', onTap: d.resetAll),
                  if (d.anyLit && d.recordingNow) const SizedBox(width: 10),
                  // While record tonight is on: note this moment, so the replay can jump straight to it.
                  if (d.recordingNow)
                    SmallButton('That bit was bad', onTap: () async {
                      final r = await d.badBit();
                      if (!context.mounted) return;
                      if (r == null || r['error'] is String) {
                        toast(context, "Couldn't note it", (r?['error'] as String?) ?? "The desk didn't answer.");
                      } else if (r['recording'] == true) {
                        toast(context, 'Noted', "That moment is marked in tonight's recording.");
                      } else {
                        toast(context, 'Noted', "Record tonight is off, so there's no recording to go back to.");
                      }
                    }),
                ]),
              ],
              const SizedBox(height: 10),
              PowerButton(desk: d), // where Moments was: saved looks went unused (18 Oct); looks.dart is kept
            ]),
          );
        },
      ),
    );
  }
}

/// The brightness bar for whatever is selected: All moves the desk's master, anything else sets those lights.
/// While the look sets each light's level (every look but Music's colours), All shows what the lights are
/// actually at and says who set it. It runs to 100%: the look's own level is marked on the bar, and past it every light
/// rises together (Peter, 8 Nov 2026). "Each light" lists every light's level.
class ScopeBrightness extends StatefulWidget {
  final Desk desk;
  const ScopeBrightness({super.key, required this.desk});
  @override
  State<ScopeBrightness> createState() => _ScopeBrightnessState();
}

class _ScopeBrightnessState extends State<ScopeBrightness> {
  final t = Throttle();
  @override
  Widget build(BuildContext context) {
    final d = widget.desk;
    final all = d.scope.kind == 'all';
    final ids = d.idsIn(d.scope);
    final real = all ? d.roomLevel : null;
    if (real == null) {
      return BrightnessBar(
        value: all ? d.master : d.levelOf(ids),
        label: all ? 'Brightness' : 'Brightness · ${d.scopeName(d.scope)}',
        onChanged: (v) => t(() => all ? d.setMaster(v) : d.setLights(ids, on: v > 0, brightness: v < 1 ? 1 : v)),
      );
    }
    final top = (real['top'] as num? ?? 100).round();
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      BrightnessBar(
        value: d.shownLevel,
        label: real['label'] as String? ?? 'Set by the sun',
        mark: top,
        onChanged: (v) => t(() => d.setRoomLevel(v)),
      ),
      const SizedBox(height: 4),
      Row(children: [
        Expanded(
            child: Text("The look's own level: $top%, the mark on the bar. Past it, every light rises together.",
                style: body(12, color: C.muted))),
        GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: () => showSheet(context, (_) => EachLightSheet(desk: d)),
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Text('Each light ›', style: body(13, weight: FontWeight.w700, color: C.accent)),
          ),
        ),
      ]),
    ]);
  }
}

/// Every light's real level while a look sets the brightness, brightest first, live.
class EachLightSheet extends StatelessWidget {
  final Desk desk;
  const EachLightSheet({super.key, required this.desk});
  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: desk,
        builder: (context, _) {
          final real = desk.roomLevel;
          final lights = [
            for (final l in (real?['lights'] as List? ?? const [])) Map<String, dynamic>.from(l as Map),
          ]..sort((a, b) {
              final c = (b['level'] as num).compareTo(a['level'] as num);
              return c != 0 ? c : (a['name'] as String).compareTo(b['name'] as String);
            });
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
            Text('What each light is at', style: display(19)),
            const SizedBox(height: 4),
            Why(real == null
                ? 'The brightness bar is the brightness now: every light at its own setting, times the bar.'
                : '${real['label']}. The room averages ${real['level']}% across the lights that are on.'),
            const SizedBox(height: 10),
            Flexible(
              child: ListView(shrinkWrap: true, children: [
                for (final l in lights) _row(l['name'] as String, (l['level'] as num).round()),
              ]),
            ),
          ]);
        },
      );

  Widget _row(String name, int level) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 5),
        child: Row(children: [
          Expanded(child: Text(name, overflow: TextOverflow.ellipsis, style: body(14))),
          SizedBox(
            width: 90,
            height: 8,
            child: ClipRRect(
              borderRadius: BorderRadius.circular(4),
              child: Stack(children: [
                Container(color: C.line),
                FractionallySizedBox(widthFactor: (level / 100).clamp(0.0, 1.0), child: Container(color: C.soft)),
              ]),
            ),
          ),
          SizedBox(
            width: 48,
            child: Text(level > 0 ? '$level%' : 'Off', textAlign: TextAlign.right, style: body(14, weight: FontWeight.w700)),
          ),
        ]),
      );
}

/// Living, Theatre and Music: three equal doors. The one that's on is outlined and says "on".
/// Tap another to switch; tap the one that's on to open its page.
class ModeDoors extends StatelessWidget {
  final Desk desk;
  const ModeDoors({super.key, required this.desk});
  @override
  Widget build(BuildContext context) {
    final cur = desk.modeName;
    return Row(children: [
      for (final (i, m) in modeNames.keys.indexed) ...[
        if (i > 0) const SizedBox(width: 8),
        Expanded(
          child: Semantics(
            button: true,
            selected: cur == m,
            label: '${modeNames[m]}${cur == m ? ', on' : ''}',
            child: GestureDetector(
              // Press and hold any mode to see its settings without switching to it.
              onLongPress: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => ModePage(desk: desk, mode: m))),
              onTap: () {
                if (cur == m) {
                  Navigator.of(context).push(MaterialPageRoute(builder: (_) => ModePage(desk: desk, mode: m)));
                } else {
                  desk.setMode(m);
                }
              },
              child: Container(
                height: 54,
                decoration: BoxDecoration(
                  color: cur == m ? C.card2 : C.card,
                  borderRadius: BorderRadius.circular(18),
                  border: Border.all(color: cur == m ? C.ink : Colors.transparent, width: 2),
                ),
                child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                  Text(modeNames[m]!, style: display(16)),
                  if (cur == m) ...[
                    const SizedBox(width: 6),
                    Text('ON', style: body(10, weight: FontWeight.w700, color: C.accent).copyWith(letterSpacing: 0.6)),
                  ],
                ]),
              ),
            ),
          ),
        ),
      ],
    ]);
  }
}

/// What's happening, why, and the things you change most in this mode.
class NowPanel extends StatefulWidget {
  final Desk desk;
  const NowPanel({super.key, required this.desk});
  @override
  State<NowPanel> createState() => _NowPanelState();
}

class _NowPanelState extends State<NowPanel> {
  final t = Throttle(150);

  @override
  Widget build(BuildContext context) {
    final d = widget.desk;
    final m = d.modeName;
    final s = m == null ? <String, dynamic>{} : d.settings(m);
    final pal = m == null ? null : d.palette(m, s['palette'] as String?);
    final glow = List<String>.from(pal?['swatches'] ?? const []).map(hexColor).toList();
    return Container(
      decoration: BoxDecoration(color: C.card, borderRadius: BorderRadius.circular(26)),
      clipBehavior: Clip.antiAlias,
      child: Stack(children: [
        if (glow.isNotEmpty)
          Positioned(left: 0, right: 0, top: 0, height: 150, child: _Glow(colours: glow)),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 12),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Row(children: [
              Expanded(child: Text(m == null ? 'Set by hand' : modeNames[m]!, style: display(28, weight: FontWeight.w800, height: 1.1))),
              if (m != null)
                GestureDetector(
                  onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => ModePage(desk: d, mode: m))),
                  child: Container(
                    height: 36,
                    padding: const EdgeInsets.symmetric(horizontal: 12),
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      color: const Color(0xD9101116),
                      borderRadius: BorderRadius.circular(18),
                      border: Border.all(color: C.line),
                    ),
                    child: Text('Settings ›', style: body(13, color: C.accent)),
                  ),
                ),
            ]),
            const SizedBox(height: 4),
            if (m != null) ...[
              Text(modeDetail(d, m), style: body(15, weight: FontWeight.w700)),
              Text(whoText(d), style: body(13, color: C.softer)),
            ] else
              Text(
                  d.state['activeLook'] != null
                      ? 'Showing the moment "${d.looks.where((l) => l['id'] == d.state['activeLook']).firstOrNull?['name'] ?? ''}".'
                      : 'No mode is running: each light stays as it was set.',
                  style: body(13, color: C.softer)),
            const SizedBox(height: 10),
            Expanded(
              child: SingleChildScrollView(
                child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: m == null ? _idle(d) : _quick(d, m, s)),
              ),
            ),
          ]),
        ),
      ]),
    );
  }

  List<Widget> _idle(Desk d) => [
        Why('Tap Living, Theatre or Music above to let the lights run themselves, or a moment below.'),
      ];

  List<Widget> _quick(Desk d, String m, Map<String, dynamic> s) {
    final out = <Widget>[];
    void row(String label, Widget w) {
      if (out.isNotEmpty) out.add(const SizedBox(height: 10));
      out.add(Caps(label));
      out.add(const SizedBox(height: 6));
      out.add(w);
    }

    if (m == 'music') {
      final vibes = Map<String, dynamic>.from(d.mode['vibes'] ?? const {});
      final now = d.mode['vibeNow'] as String?;
      row(s['vibe'] == 'auto' && now != null ? 'Vibe · ${vibes[now]} now' : 'Vibe', Pills(scroll: true, children: [
        for (final e in vibes.entries)
          Pill(e.value as String, on: s['vibe'] == e.key, height: 38, onTap: () => d.tune(m, {'vibe': e.key})),
      ]));
    } else if (m == 'theatre') {
      row('Scene', SceneCards(desk: d, mini: true));
    } else {
      row('Through the day', Text(d.mode['living'] as String? ?? '', style: body(14, color: C.softer)));
    }
    row('Palette · most used', StripGrid(children: [
      for (final p in d.usedPalettes(m))
        PaletteStrip(palette: p, on: p['id'] == s['palette'], onTap: () => d.choosePalette(m, p['id'] as String)),
    ]));
    final e = ((s['excitement'] as num?) ?? 0) * 100;
    row('Excitement · how much it reacts', DragBar(
      value: e.toDouble(),
      semantic: 'Excitement',
      text: (v) => '${v.round()}%',
      end: (v) => v < 35 ? 'calm and smooth' : v > 65 ? 'lively' : 'as the vibe',
      onChanged: (v) => t(() => d.tune(m, {'excitement': v / 100})),
    ));
    return out;
  }
}

class _Glow extends StatelessWidget {
  final List<Color> colours;
  const _Glow({required this.colours});
  @override
  Widget build(BuildContext context) => Opacity(
        opacity: 0.55,
        child: Stack(fit: StackFit.expand, children: [
          for (final (i, c) in colours.indexed)
            DecoratedBox(
              decoration: BoxDecoration(
                gradient: RadialGradient(
                  center: Alignment(-0.8 + 1.6 * (colours.length == 1 ? 0.5 : i / (colours.length - 1)), -1),
                  radius: 0.9,
                  colors: [c.withValues(alpha: 0.8), c.withValues(alpha: 0)],
                ),
              ),
            ),
          const DecoratedBox(
            decoration: BoxDecoration(
              gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [Color(0x0016181E), C.card]),
            ),
          ),
        ]),
      );
}

/// Theatre's scenes as cards: name and what it does.
class SceneCards extends StatelessWidget {
  final Desk desk;
  final bool mini;
  const SceneCards({super.key, required this.desk, this.mini = false});
  static const subs = {'movie': 'bias light only', 'casual': 'low lamps', 'bright': 'room lit softly'};
  @override
  Widget build(BuildContext context) {
    final scenes = Map<String, dynamic>.from(desk.mode['scenes'] ?? const {});
    final cur = desk.mode['scene'];
    return Row(children: [
      for (final (i, e) in scenes.entries.indexed) ...[
        if (i > 0) const SizedBox(width: 8),
        Expanded(
          child: Semantics(
            button: true,
            selected: cur == e.key,
            child: GestureDetector(
              onTap: () => desk.tune('theatre', {'scene': e.key}),
              child: Container(
                height: mini ? 52 : 72,
                padding: EdgeInsets.symmetric(horizontal: mini ? 10 : 12, vertical: 8),
                decoration: BoxDecoration(
                  color: mini ? C.card2 : C.card,
                  borderRadius: BorderRadius.circular(18),
                  border: Border.all(color: cur == e.key ? C.ink : Colors.transparent, width: 2),
                ),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
                  ticked(cur == e.key, (e.value as String), style: body(14, weight: FontWeight.w700)),
                  Text(subs[e.key] ?? '', maxLines: 1, overflow: TextOverflow.ellipsis, style: body(11, color: C.muted)),
                ]),
              ),
            ),
          ),
        ),
      ],
    ]);
  }
}

/// One-tap moments at the bottom: the desk's saved looks.
class Moments extends StatelessWidget {
  final Desk desk;
  const Moments({super.key, required this.desk});
  @override
  Widget build(BuildContext context) {
    final looks = desk.looks;
    final active = desk.state['activeLook'];
    void openAll() => Navigator.of(context).push(MaterialPageRoute(builder: (_) => LooksPage(desk: desk)));
    final tiles = <Widget>[
      for (final l in looks.take(looks.length > 3 ? 2 : 3))
        _MomentTile(
          name: l['name'] as String,
          sub: active == l['id'] ? 'On now' : '${(l['lights'] as List).length} lights',
          on: active == l['id'],
          colours: List<String>.from(l['swatches'] as List).map(hexColor).toList(),
          onTap: () => desk.recallLook(l['id'] as String),
          onLongPress: () => editLook(context, desk, l),
        ),
      if (looks.length > 3 || looks.length < 3)
        _MomentTile(
          name: looks.length > 3 ? 'All moments' : 'Save a moment',
          sub: looks.length > 3 ? '${looks.length} saved ›' : 'the lights as they are',
          on: false,
          colours: const [],
          onTap: looks.length > 3 ? openAll : () => saveLookSheet(context, desk),
        ),
    ];
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [
        const Expanded(child: Caps('Moments')),
        GestureDetector(onTap: openAll, child: Text('All ›', style: body(12, color: C.accent))),
      ]),
      const SizedBox(height: 6),
      Row(children: [
        for (final (i, t) in tiles.take(3).indexed) ...[if (i > 0) const SizedBox(width: 8), Expanded(child: t)],
      ]),
    ]);
  }
}

class _MomentTile extends StatelessWidget {
  final String name, sub;
  final bool on;
  final List<Color> colours;
  final VoidCallback onTap;
  final VoidCallback? onLongPress;
  const _MomentTile({required this.name, required this.sub, required this.on, required this.colours, required this.onTap, this.onLongPress});
  @override
  Widget build(BuildContext context) => Semantics(
        button: true,
        selected: on,
        child: GestureDetector(
          onTap: onTap,
          onLongPress: onLongPress,
          child: Container(
            height: 70,
            padding: const EdgeInsets.fromLTRB(12, 10, 12, 8),
            decoration: BoxDecoration(
              color: C.card,
              borderRadius: BorderRadius.circular(18),
              border: Border.all(color: on ? C.ink : Colors.transparent, width: 2),
            ),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Container(
                height: 5,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(3),
                  gradient: colours.length > 1 ? LinearGradient(colors: colours) : null,
                  color: colours.length == 1 ? colours.first : (colours.isEmpty ? C.line : null),
                ),
              ),
              const SizedBox(height: 5),
              Text(name, maxLines: 1, overflow: TextOverflow.ellipsis, style: body(13, weight: FontWeight.w700)),
              Text(sub, maxLines: 1, overflow: TextOverflow.ellipsis, style: body(11, color: on ? C.accent : C.muted)),
            ]),
          ),
        ),
      );
}

/// Every light off, or back on, across the bottom of Home. It says what it will do (and shows the power sign),
/// so it never depends on colour: "All off" while anything is lit, "All on" once everything is off (or the
/// brightness is at 0).
class PowerButton extends StatelessWidget {
  final Desk desk;
  const PowerButton({super.key, required this.desk});
  @override
  Widget build(BuildContext context) {
    final anyOn = desk.anyLit;     // (with the brightness at 0 the room is dark: All on brings it back)
    // It shows what the room is now, as the home-screen widget does: bright "Lights on", dark "Lights off"; a tap
    // flips it (Peter, 29 Oct: the button named the action while the widget named the state, which confused).
    final label = anyOn ? 'Lights on' : 'Lights off';
    return Semantics(
      button: true,
      label: anyOn ? 'Lights on. Tap to switch every light off' : 'Lights off. Tap to switch every light on',
      child: GestureDetector(
        // On asks the desk: with the house on, the house decides (a morning look on waking up); with it off, the
        // mode again on every light (switching them on by hand would light them plain white and hold them there).
        onTap: () => anyOn ? desk.allLights(false) : desk.allOn(),
        child: Container(
          height: 56,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: anyOn ? C.ink : C.chip,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: anyOn ? C.ink : C.line, width: 2),
          ),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            Icon(Icons.power_settings_new, size: 22, color: anyOn ? C.onInk : C.muted),
            const SizedBox(width: 8),
            Text(label, style: body(16, weight: FontWeight.w700, color: anyOn ? C.onInk : C.muted)),
          ]),
        ),
      ),
    );
  }
}
