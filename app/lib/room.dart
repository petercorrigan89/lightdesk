// The Room tab: the room plan with each light glowing as it really is, and hand control for one light.
// Bulbs that share a fixture (the Sofa light, the Island light) are one light on the plan.
import 'dart:math' as math;

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';

import 'colours.dart';
import 'desk.dart';
import 'home.dart';
import 'room_edit.dart';
import 'theme.dart';
import 'widgets.dart';

/// One thing on the plan you can tap: a light, or a fixture standing for its bulbs.
class Spot {
  final String name;
  final List<String> ids;
  final double x, y; // metres
  final bool fixture;
  final String? fixtureId;
  Spot(this.name, this.ids, this.x, this.y, {this.fixture = false, this.fixtureId});
}

List<Spot> spotsOf(Desk d) {
  final placed = Map<String, dynamic>.from(d.room['lights'] ?? const {});
  final out = <Spot>[];
  final done = <String>{};
  for (final id in List<String>.from(d.room['order'] ?? placed.keys)) {
    if (done.contains(id) || placed[id] == null) continue;
    final f = d.fixtureOf(id);
    if (f != null) {
      final bulbs = List<String>.from(f['bulbs']).where((b) => placed[b] != null).toList();
      done.addAll(bulbs);
      final x = bulbs.map((b) => (placed[b]['x'] as num).toDouble()).reduce((a, b) => a + b) / bulbs.length;
      final y = bulbs.map((b) => (placed[b]['y'] as num).toDouble()).reduce((a, b) => a + b) / bulbs.length;
      out.add(Spot(f['name'] as String, List<String>.from(f['bulbs']), x, y, fixture: true, fixtureId: f['id'] as String));
    } else {
      done.add(id);
      out.add(Spot(d.lightName(id), [id], (placed[id]['x'] as num).toDouble(), (placed[id]['y'] as num).toDouble()));
    }
  }
  return out;
}

class RoomPage extends StatefulWidget {
  final Desk desk;
  const RoomPage({super.key, required this.desk});
  @override
  State<RoomPage> createState() => _RoomPageState();
}

class _RoomPageState extends State<RoomPage> {
  String view = 'plan'; // plan | list
  Desk get desk => widget.desk;

  void _open(BuildContext context, String name, List<String> ids, {bool fixture = false}) {
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => HandPage(desk: desk, name: name, ids: ids, fixture: fixture)));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: ListenableBuilder(
        listenable: desk,
        builder: (context, _) {
          final d = desk;
          final spots = spotsOf(d);
          final placed = Map<String, dynamic>.from(d.room['lights'] ?? const {});
          final off = d.lights.where((l) => placed[l['id']] == null).toList();
          final m = d.modeName;
          final scopeIds = d.idsIn(d.scope);
          return Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Row(children: [
                Expanded(child: Text('The room', style: display(22))),
                SizedBox(
                  width: 150,
                  child: Seg(items: const [('plan', 'Plan'), ('list', 'List')], current: view, onPick: (v) => setState(() => view = v)),
                ),
              ]),
              const SizedBox(height: 8),
              // Colour and white for whatever is chosen at the top of Home (All, a room, a group), as the web
              // page's Lights tab does; tap a light on the plan or in the list for that light alone.
              Row(children: [
                Expanded(
                  child: WideButton('Colour and white: ${d.scopeName(d.scope)} ›', height: 42, onTap: scopeIds.isEmpty
                      ? null
                      : () => _open(context, d.scopeName(d.scope), scopeIds)),
                ),
                const SizedBox(width: 6),
                SmallButton('All on', onTap: () => d.allLights(true)),
                const SizedBox(width: 6),
                SmallButton('All off', onTap: () => d.allLights(false)),
              ]),
              const SizedBox(height: 8),
              if (view == 'list')
                Expanded(child: LightList(desk: d, onOpen: (name, ids) => _open(context, name, ids)))
              else
              Expanded(
                child: Container(
                  decoration: BoxDecoration(color: const Color(0xFF0F0E0C), borderRadius: BorderRadius.circular(26)),
                  clipBehavior: Clip.antiAlias,
                  child: Column(children: [
                    Expanded(
                      child: LayoutBuilder(builder: (context, box) {
                        final plan = PlanGeometry(d.room, box.biggest);
                        return GestureDetector(
                          onTapUp: (e) {
                            Spot? best;
                            var bd = 34.0;
                            for (final s in spots) {
                              final p = plan.at(s.x, s.y);
                              final dist = (p - e.localPosition).distance;
                              if (dist < bd) {
                                bd = dist;
                                best = s;
                              }
                            }
                            if (best != null) _open(context, best.name, best.ids, fixture: best.fixture);
                          },
                          child: CustomPaint(size: box.biggest, painter: PlanPainter(d, plan, spots)),
                        );
                      }),
                    ),
                    Container(
                      width: double.infinity,
                      margin: const EdgeInsets.fromLTRB(12, 0, 12, 12),
                      padding: const EdgeInsets.fromLTRB(14, 10, 14, 10),
                      decoration: BoxDecoration(color: const Color(0xE60B0C10), borderRadius: BorderRadius.circular(16)),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Row(children: [
                          Expanded(
                            child: Text(m == null ? 'Set by hand · ${d.master}%' : '${modeNames[m]} · ${d.shownLevel}%', style: display(18)),
                          ),
                          GestureDetector(
                            onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => RoomEditPage(desk: d))),
                            child: Text('Edit room ›', style: body(13, color: C.accent)),
                          ),
                        ]),
                        Text(m == null ? 'No mode running. Tap a light to set it by hand.' : '${modeDetail(d, m)} · tap a light to set it by hand',
                            style: body(13, color: C.softer)),
                      ]),
                    ),
                  ]),
                ),
              ),
              if (off.isNotEmpty && view == 'plan') ...[
                const SizedBox(height: 10),
                const Caps('Off the plan'),
                const SizedBox(height: 6),
                Pills(scroll: true, children: [
                  for (final l in off)
                    _LightChip(desk: d, id: l['id'] as String, onTap: () => _open(context, l['name'] as String, [l['id'] as String])),
                ]),
              ],
            ]),
          );
        },
      ),
    );
  }
}

class _LightChip extends StatelessWidget {
  final Desk desk;
  final String id;
  final VoidCallback onTap;
  const _LightChip({required this.desk, required this.id, required this.onTap});
  @override
  Widget build(BuildContext context) {
    final lv = desk.liveOf(id);
    final on = lv != null && lv[0] == true;
    return GestureDetector(
      onTap: onTap,
      child: Container(
        height: 44,
        padding: const EdgeInsets.fromLTRB(8, 0, 12, 0),
        decoration: BoxDecoration(color: C.card, borderRadius: BorderRadius.circular(22), border: Border.all(color: C.line)),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Container(
            width: 22,
            height: 22,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: on ? hexColor(lv[2] as String) : Colors.transparent,
              border: Border.all(color: Colors.white70, width: 2),
            ),
          ),
          const SizedBox(width: 8),
          Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(desk.lightName(id), style: body(13, weight: FontWeight.w700)),
            Text(on ? '${hexName(lv[2] as String)} · ${lv[1]}%' : 'Off', style: body(11, color: C.muted)),
          ]),
        ]),
      ),
    );
  }
}

/// Maps metres on the plan to pixels in the box, keeping the room's shape.
class PlanGeometry {
  final double w, h, scale, ox, oy;
  factory PlanGeometry(Map<String, dynamic> room, Size box) {
    final w = ((room['width'] as num?) ?? 4).toDouble(), h = ((room['depth'] as num?) ?? 3).toDouble();
    const pad = 36.0;
    final s = math.min((box.width - pad * 2) / w, (box.height - pad * 2) / h);
    return PlanGeometry._(w, h, s, (box.width - w * s) / 2, (box.height - h * s) / 2);
  }
  PlanGeometry._(this.w, this.h, this.scale, this.ox, this.oy);
  Offset at(double x, double y) => Offset(ox + x * scale, oy + y * scale);
}

class PlanPainter extends CustomPainter {
  final Desk d;
  final PlanGeometry g;
  final List<Spot> spots;
  PlanPainter(this.d, this.g, this.spots);

  Size _box = Size.zero;

  @override
  void paint(Canvas canvas, Size size) {
    _box = size;
    // The room's walls.
    final wall = Rect.fromLTWH(g.ox, g.oy, g.w * g.scale, g.h * g.scale);
    canvas.drawRRect(RRect.fromRectAndRadius(wall, const Radius.circular(6)),
        Paint()..color = const Color(0xFF2A2724)..style = PaintingStyle.stroke..strokeWidth = 1.5);
    // Light first, so furniture and markers sit on top of the glow.
    for (final s in spots) {
      final c = _colourOf(s);
      if (c == null) continue;
      final p = g.at(s.x, s.y);
      final lvl = _levelOf(s) / 100;
      final r = 70.0 + 30 * lvl;
      canvas.drawCircle(
        p,
        r,
        Paint()
          ..shader = RadialGradient(colors: [c.withValues(alpha: 0.25 + 0.5 * lvl), c.withValues(alpha: 0)])
              .createShader(Rect.fromCircle(center: p, radius: r)),
      );
    }
    final names = Map<String, dynamic>.from(d.room['landmarks'] ?? const {});
    for (final it in List<Map>.from(d.room['items'] ?? const [])) {
      final x = (it['x'] as num).toDouble(), y = (it['y'] as num).toDouble();
      final w = (it['w'] as num).toDouble(), h = (it['h'] as num).toDouble();
      final rect = Rect.fromCenter(center: g.at(x, y), width: math.max(4, w * g.scale), height: math.max(4, h * g.scale));
      final tv = it['kind'] == 'tv';
      canvas.drawRRect(RRect.fromRectAndRadius(rect, const Radius.circular(4)),
          Paint()..color = tv ? Colors.black : const Color(0x22FFFFFF));
      canvas.drawRRect(RRect.fromRectAndRadius(rect, const Radius.circular(4)),
          Paint()..color = const Color(0xFF3A3632)..style = PaintingStyle.stroke..strokeWidth = 1);
      _label(canvas, names[it['kind']] as String? ?? it['kind'] as String,
          tv ? rect.center + const Offset(0, 14) : Offset(rect.center.dx, rect.bottom - 10),
          const Color(0xFF8F8B84), 10);
    }
    for (final s in spots) {
      final p = g.at(s.x, s.y);
      final c = _colourOf(s);
      // Pixel strips (the light bar): its LEDs in a row under the marker.
      final px = s.ids.length == 1 ? d.liveOf(s.ids.first) : null;
      if (px != null && px.length > 3 && px[3] is List) {
        final pixels = List<String>.from(px[3] as List);
        const pw = 7.0;
        final start = p.dx - pixels.length * pw / 2;
        for (final (i, h) in pixels.indexed) {
          canvas.drawRect(Rect.fromLTWH(start + i * pw, p.dy - 22, pw - 1, 5), Paint()..color = hexColor(h));
        }
      }
      if (s.fixture) {
        canvas.drawCircle(p, 15, Paint()..color = Colors.white60..style = PaintingStyle.stroke..strokeWidth = 1);
      }
      canvas.drawCircle(p, 9, Paint()..color = c ?? Colors.transparent);
      canvas.drawCircle(p, 9, Paint()..color = Colors.white70..style = PaintingStyle.stroke..strokeWidth = 2);
      final sub = c == null ? 'off' : '${_levelOf(s)}%';
      _label(canvas, '${s.name} · $sub', p + const Offset(0, 24), const Color(0xFFF4ECE0), 11);
    }
  }

  Color? _colourOf(Spot s) {
    for (final id in s.ids) {
      final lv = d.liveOf(id);
      if (lv != null && lv[0] == true) return hexColor(lv[2] as String);
    }
    return null;
  }

  int _levelOf(Spot s) {
    final on = s.ids.map(d.liveOf).where((lv) => lv != null && lv[0] == true).toList();
    if (on.isEmpty) return 0;
    return (on.fold<num>(0, (a, lv) => a + (lv![1] as num)) / on.length).round();
  }

  void _label(Canvas canvas, String text, Offset centre, Color colour, double size) {
    final tp = TextPainter(
      text: TextSpan(text: text, style: body(size, color: colour).copyWith(shadows: const [Shadow(blurRadius: 3, color: Colors.black)])),
      textDirection: TextDirection.ltr,
      maxLines: 1,
    )..layout(maxWidth: 160);
    final x = (centre.dx - tp.width / 2).clamp(4.0, math.max(4.0, _box.width - tp.width - 4)).toDouble();
    tp.paint(canvas, Offset(x, centre.dy - tp.height / 2));
  }

  @override
  bool shouldRepaint(PlanPainter old) => true;
}

/// Hand control for one light, or a fixture's bulbs together.
class HandPage extends StatefulWidget {
  final Desk desk;
  final String name;
  final List<String> ids;
  final bool fixture;
  const HandPage({super.key, required this.desk, required this.name, required this.ids, this.fixture = false});
  @override
  State<HandPage> createState() => _HandPageState();
}

class _HandPageState extends State<HandPage> {
  final t = Throttle();
  String? kind; // colour | white, once chosen here
  double? hue, sat;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: ListenableBuilder(
        listenable: widget.desk,
        builder: (context, _) {
          final d = widget.desk;
          final ids = widget.ids;
          final l = d.light(ids.first) ?? const <String, dynamic>{};
          final k = kind ?? (l['mode'] == 'white' ? 'white' : 'colour');
          final h = hue ?? (l['hue'] as num? ?? 30).toDouble();
          final s = sat ?? (l['sat'] as num? ?? 100).toDouble();
          final cc = colourContract;
          final kelvin = (l['kelvin'] as num? ?? cc.whiteDefault).toInt();
          final perStep = math.max(1, cc.whiteMax - cc.whiteMin) / 100;   // the dial runs 0-100 across the desk's range
          final on = ids.any((i) => d.light(i)?['on'] == true);
          final held = List<String>.from(d.mode['held'] ?? const []);
          final isHeld = ids.any(held.contains);
          final m = d.modeName;
          final inShow = (d.running?['lights'] as List?)?.any(ids.contains) ?? false;
          return ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 40), children: [
            PageHead(back: 'The room', title: widget.name, note: inShow ? 'following ${modeNames[m]}' : 'set by hand'),
            const SizedBox(height: 6),
            Why(inShow
                ? 'Change anything here and ${ids.length > 1 ? 'these bulbs stay' : 'it stays'} as you set ${ids.length > 1 ? 'them' : 'it'} until you choose a mode again.'
                : 'This light stays as you set it until you choose a mode again.'),
            for (final i in ids)
              if (d.light(i)?['health'] is Map) ...[
                const SizedBox(height: 10),
                HealthNote(d.light(i)!, named: ids.length > 1),
              ],
            const SizedBox(height: 12),
            Group(
                title: 'Light',
                note: notAnswering(l) ?? '${inShow ? 'set underneath: ' : ''}${l['label'] ?? ''}',
                children: [
              Row(children: [
                Expanded(child: Seg(items: const [('on', 'On'), ('off', 'Off')], current: on ? 'on' : 'off', onPick: (v) => d.setLights(ids, on: v == 'on'))),
              ]),
              Seg(items: const [('colour', 'Colour'), ('white', 'White')], current: k, onPick: (v) => setState(() => kind = v)),
              if (k == 'colour') ...[
                LayoutBuilder(builder: (context, box) {
                  final w = (box.maxWidth - 12) / 3;
                  return Wrap(spacing: 6, runSpacing: 6, children: [
                    for (final p in cc.colourPresets)
                      () {
                        final ph = (p[1] as num).toDouble(), ps = (p[2] as num).toDouble();
                        return _ColourButton(
                          width: w,
                          name: p[0] as String,
                          colour: hexColor(p[3] as String),   // (the desk's swatch: what the light is sent)
                          on: l['mode'] == 'colour' && ((l['hue'] as num) - ph).abs() < 1 && ((l['sat'] as num) - ps).abs() < 2,
                          onTap: () {
                            setState(() {
                              hue = ph;
                              sat = ps;
                            });
                            d.setLights(ids, hue: ph, sat: ps);
                          },
                        );
                      }(),
                  ]);
                }),
                Why('Or any colour from the wheel, with its name shown as you drag.', size: 12),
                Row(children: [
                  Container(width: 22, height: 22, decoration: BoxDecoration(color: hexColor(l['colourSwatch'] as String? ?? '#000000'), shape: BoxShape.circle, border: Border.all(color: Colors.white54))),
                  const SizedBox(width: 8),
                  Text('${hueName(h, s)} · ${h.round()}°${s < 95 ? ' · ${s.round()}%' : ''}', style: body(14, weight: FontWeight.w700)),
                ]),
                Center(
                  child: ColourWheel(
                    hue: h,
                    sat: s,
                    onChanged: (nh, ns) {
                      setState(() {
                        hue = nh;
                        sat = ns;
                      });
                      t(() => d.setLights(ids, hue: (nh * 10).round() / 10, sat: ns.roundToDouble()));
                    },
                  ),
                ),
              ] else ...[
                if (cc.whiteMax > cc.whiteMin)   // (no dial until the desk has sent its range: an older desk sends none)
                Dial(
                  label: 'White',
                  value: (kelvin - cc.whiteMin) / perStep,
                  low: whiteName(cc.whiteMin),
                  high: whiteName(cc.whiteMax),
                  show: (v) {
                    final kk = (cc.whiteMin + v * perStep).round();
                    return '$kk K · ${whiteName(kk).toLowerCase()}';
                  },
                  onChanged: (v) => t(() => d.setLights(ids, kelvin: (cc.whiteMin + v * perStep).round())),
                ),
                Pills(children: [
                  for (final w in cc.whitePresets)
                    Pill('${w[0]} · ${w[1]} K',
                        on: l['mode'] == 'white' && kelvin == w[1], height: 36, onTap: () => d.setLights(ids, kelvin: (w[1] as num).toInt())),
                ]),
              ],
              Dial(
                label: 'Brightness',
                value: (l['brightness'] as num? ?? 50).toDouble(),
                low: 'Dim',
                high: 'Bright',
                onChanged: (v) => t(() => d.setLights(ids, brightness: math.max(1, v.round()))),
              ),
            ]),
            if (widget.fixture) ...[
              const SizedBox(height: 10),
              Group(title: 'Its bulbs', note: 'one light, ${ids.length} bulbs', children: [
                for (final b in ids)
                  SideRow(
                    title: d.lightName(b),
                    sub: _bulbText(d, b),
                    button: 'Set ›',
                    onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => HandPage(desk: d, name: d.lightName(b), ids: [b]))),
                  ),
              ]),
            ],
            if (m != null && isHeld) ...[
              const SizedBox(height: 12),
              WideButton('Give the lights set by hand back to ${modeNames[m]}', onTap: () {
                d.setMode(m);
                toast(context, 'Back to the show', 'Every light follows ${modeNames[m]} again.');
                Navigator.of(context).maybePop();
              }),
            ],
          ]);
        },
      ),
    );
  }

  String _bulbText(Desk d, String id) {
    final lv = d.liveOf(id);
    final gone = notAnswering(d.light(id));
    if (gone != null) return gone;
    if (lv == null || lv[0] != true) return 'Off';
    return '${hexName(lv[2] as String)} · ${lv[1]}%';
  }
}

class _ColourButton extends StatelessWidget {
  final double width;
  final String name;
  final Color colour;
  final bool on;
  final VoidCallback onTap;
  const _ColourButton({required this.width, required this.name, required this.colour, required this.on, required this.onTap});
  @override
  Widget build(BuildContext context) {
    final dark = lightness(colour) > 0.6;
    return Semantics(
      button: true,
      selected: on,
      label: name,
      child: GestureDetector(
        onTap: onTap,
        child: Container(
          width: width,
          height: 52,
          padding: const EdgeInsets.fromLTRB(8, 6, 8, 6),
          alignment: Alignment.bottomLeft,
          decoration: BoxDecoration(
            color: colour,
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: on ? C.ink : Colors.transparent, width: 3),
          ),
          child: ticked(on, name, style: body(11, weight: FontWeight.w700, color: dark ? C.onInk : Colors.white)),
        ),
      ),
    );
  }
}

/// Hue round the edge (red at the top), paler towards the middle.
class ColourWheel extends StatelessWidget {
  final double hue, sat;
  final void Function(double hue, double sat) onChanged;
  const ColourWheel({super.key, required this.hue, required this.sat, required this.onChanged});
  static const size = 260.0;

  void _at(Offset p) {
    const r = size / 2;
    final dx = p.dx - r, dy = p.dy - r;
    final h = (math.atan2(dy, dx) * 180 / math.pi + 360 + 90) % 360;
    final s = math.min(1.0, math.sqrt(dx * dx + dy * dy) / r) * 100;
    onChanged(h, s);
  }

  @override
  Widget build(BuildContext context) => RawGestureDetector(
        gestures: {
          _EagerPan: GestureRecognizerFactoryWithHandlers<_EagerPan>(
            _EagerPan.new,
            (r) => r
              ..onDown = ((e) => _at(e.localPosition))
              ..onUpdate = ((e) => _at(e.localPosition)),
          ),
        },
        child: CustomPaint(size: const Size(size, size), painter: _WheelPainter(hue, sat)),
      );
}

/// A drag that takes the finger as soon as it touches the wheel, so the page doesn't scroll instead.
class _EagerPan extends PanGestureRecognizer {
  @override
  void addAllowedPointer(PointerDownEvent event) {
    super.addAllowedPointer(event);
    resolve(GestureDisposition.accepted);
  }
}

class _WheelPainter extends CustomPainter {
  final double hue, sat;
  _WheelPainter(this.hue, this.sat);
  @override
  void paint(Canvas canvas, Size size) {
    final r = size.width / 2;
    final c = Offset(r, r);
    final rect = Rect.fromCircle(center: c, radius: r);
    canvas.drawCircle(
      c,
      r,
      Paint()
        ..shader = SweepGradient(
          colors: [for (var i = 0; i <= 12; i++) hsColor(i * 30.0, 100)],
          transform: const GradientRotation(-math.pi / 2),
        ).createShader(rect),
    );
    canvas.drawCircle(c, r, Paint()..shader = const RadialGradient(colors: [Colors.white, Color(0x00FFFFFF)]).createShader(rect));
    final a = (hue - 90) * math.pi / 180, dd = sat / 100 * r;
    final p = c + Offset(math.cos(a) * dd, math.sin(a) * dd);
    canvas.drawCircle(p, 14, Paint()..color = Colors.black..style = PaintingStyle.stroke..strokeWidth = 4);
    canvas.drawCircle(p, 14, Paint()..color = Colors.white..style = PaintingStyle.stroke..strokeWidth = 2);
  }

  @override
  bool shouldRepaint(_WheelPainter old) => old.hue != hue || old.sat != sat;
}

/// Every light as a list, as the web page's Lights tab: its name, what it shows, on or off, and its brightness.
/// Bulbs that share a fixture come together under it. Tap a name for its colour and white.
class LightList extends StatefulWidget {
  final Desk desk;
  final void Function(String name, List<String> ids) onOpen;
  const LightList({super.key, required this.desk, required this.onOpen});
  @override
  State<LightList> createState() => _LightListState();
}

class _LightListState extends State<LightList> {
  final throttles = <String, Throttle>{};

  @override
  Widget build(BuildContext context) {
    final d = widget.desk;
    final rows = <(String, List<String>, bool)>[]; // name, ids, a fixture
    final done = <String>{};
    for (final s in spotsOf(d)) {
      rows.add((s.name, s.ids, s.fixture));
      done.addAll(s.ids);
    }
    for (final l in d.lights.where((l) => !done.contains(l['id']))) {
      if (done.contains(l['id'])) continue;
      final f = d.fixtureOf(l['id'] as String);
      if (f != null) {
        final bulbs = List<String>.from(f['bulbs']);
        done.addAll(bulbs);
        rows.add((f['name'] as String, bulbs, true));
      } else {
        done.add(l['id'] as String);
        rows.add((l['name'] as String, [l['id'] as String], false));
      }
    }
    return ListView(padding: const EdgeInsets.only(bottom: 10), children: [
      for (final (name, ids, fixture) in rows) _row(d, name, ids, fixture),
    ]);
  }

  Widget _row(Desk d, String name, List<String> ids, bool fixture) {
    final lights = ids.map(d.light).whereType<Map<String, dynamic>>().toList();
    final on = lights.any((l) => l['on'] == true);
    final online = lights.any((l) => l['online'] == true);
    final lv = d.liveOf(ids.first);
    final inShow = (d.running?['lights'] as List?)?.any(ids.contains) ?? false;
    final showing = lv != null && lv[0] == true;
    final status = !online
        ? (notAnsweringOf(lights) ?? 'Not responding')
        : inShow
            ? (showing ? '${hexName(lv[2] as String)} · ${lv[1]}% · following ${modeNames[d.modeName] ?? 'the show'}' : 'Dark · following the show')
            : on
                ? '${lights.first['label'] ?? ''} · ${d.levelOf(ids)}%'
                : 'Off';
    final t = throttles.putIfAbsent(ids.join(','), Throttle.new);
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.fromLTRB(12, 10, 10, 10),
      decoration: BoxDecoration(color: C.card, borderRadius: BorderRadius.circular(16)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(children: [
          Container(
            width: 18,
            height: 18,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: showing ? hexColor(lv[2] as String) : Colors.transparent,
              border: Border.all(color: Colors.white70, width: 2),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => widget.onOpen(name, ids),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('$name${fixture ? ' · ${ids.length} bulbs' : ''} ›', style: body(14, weight: FontWeight.w700)),
                Text(status, maxLines: 1, overflow: TextOverflow.ellipsis, style: body(12, color: C.muted)),
                for (final l in lights)
                  if (l['health'] is Map) Padding(padding: const EdgeInsets.only(top: 4), child: HealthNote(l, named: fixture, small: true)),
              ]),
            ),
          ),
          const SizedBox(width: 8),
          SizedBox(
            width: 110,
            child: Seg(items: const [('on', 'On'), ('off', 'Off')], current: on ? 'on' : 'off', onPick: (v) => d.setLights(ids, on: v == 'on')),
          ),
        ]),
        const SizedBox(height: 8),
        DragBar(
          value: d.levelOf(ids).toDouble(),
          height: 34,
          radius: 11,
          semantic: '$name brightness',
          text: (v) => '${v.round()}%',
          end: (_) => 'brightness',
          onChanged: (v) => t(() => d.setLights(ids, brightness: math.max(1, v.round()))),
        ),
      ]),
    );
  }
}

/// A light the desk has flagged (lightdesk/health.py): it keeps dropping off the network, or it has been gone 10
/// minutes or more. Shown as an icon plus words ("Keeps dropping off", "Missing") and the desk's one line why, so
/// it never rests on colour (Peter is colour blind).
class HealthNote extends StatelessWidget {
  final Map<String, dynamic> light;
  final bool named;
  final bool small;
  const HealthNote(this.light, {super.key, this.named = false, this.small = false});

  static String headline(Map<String, dynamic> h) => h['state'] == 'missing' ? 'Missing' : 'Keeps dropping off';

  @override
  Widget build(BuildContext context) {
    final h = Map<String, dynamic>.from(light['health'] as Map);
    final missing = h['state'] == 'missing';
    final who = named ? '${light['name']}: ' : '';
    final text = '$who${headline(h)} · ${h['why'] ?? ''}';
    return Semantics(
      label: '${light['name']} ${headline(h)}. ${h['why'] ?? ''}',
      excludeSemantics: true,
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(missing ? Icons.wifi_off_rounded : Icons.warning_amber_rounded, size: small ? 15 : 18, color: C.ink),
        SizedBox(width: small ? 6 : 8),
        Expanded(
          child: Text(text,
              maxLines: small ? 2 : 3,
              overflow: TextOverflow.ellipsis,
              style: body(small ? 12 : 13, weight: FontWeight.w700, color: C.ink)),
        ),
      ]),
    );
  }
}
