// Edit the room plan, as the web page's room editor: drag each light and piece of furniture to where it really
// is, say how each light is mounted, size the room, add or remove furniture. Nothing changes on the desk until
// Save; then every phone and the shows use the new plan straight away.
import 'dart:math' as math;

import 'package:flutter/material.dart';

import 'desk.dart';
import 'room.dart' show PlanGeometry;
import 'theme.dart';
import 'widgets.dart';

const _ft = 3.28084;
String _feet(num m) => '${(m * _ft).toStringAsFixed(1)} ft';
double _clamp(double v, double lo, double hi) => (v.clamp(lo, hi) * 100).round() / 100;

/// Furniture's starting size (metres), as on the web page.
const _sizes = {
  'tv': [1.4, 0.12], 'sofa': [2.0, 0.85], 'island': [1.0, 0.6], 'table': [1.2, 0.8], 'bed': [1.6, 2.0],
  'chair': [0.7, 0.7], 'shelf': [1.0, 0.35], 'window': [0.1, 1.2], 'door': [0.9, 0.1],
};

class RoomEditPage extends StatefulWidget {
  final Desk desk;
  const RoomEditPage({super.key, required this.desk});
  @override
  State<RoomEditPage> createState() => _RoomEditPageState();
}

class _RoomEditPageState extends State<RoomEditPage> {
  late Map<String, dynamic> draft = _copy(widget.desk.room);
  String? selLight; // a light's id
  int? selItem; // a piece of furniture's place in the list
  bool dirty = false;
  PlanGeometry? _geo;

  static Map<String, dynamic> _copy(Map<String, dynamic> r) => {
        'width': ((r['width'] as num?) ?? 4).toDouble(),
        'depth': ((r['depth'] as num?) ?? 3).toDouble(),
        'items': [for (final it in List<Map>.from(r['items'] ?? const [])) Map<String, dynamic>.from(it)],
        'lights': {
          for (final e in Map<String, dynamic>.from(r['lights'] ?? const {}).entries) e.key: Map<String, dynamic>.from(e.value as Map),
        },
      };

  double get w => draft['width'] as double;
  double get h => draft['depth'] as double;
  List<Map<String, dynamic>> get items => List<Map<String, dynamic>>.from(draft['items'] as List);
  Map<String, dynamic> get lights => draft['lights'] as Map<String, dynamic>;

  void _changed() => setState(() => dirty = true);

  String _nearestWall(double x, double y) {
    final d = [('top', y), ('bottom', h - y), ('left', x), ('right', w - x)]..sort((a, b) => a.$2.compareTo(b.$2));
    return d.first.$1;
  }

  (double, double) _snap(double x, double y) => switch (_nearestWall(x, y)) {
        'top' => (x, 0.0),
        'bottom' => (x, h),
        'left' => (0.0, y),
        _ => (w, y),
      };

  void _moveTo(Offset p) {
    final g = _geo;
    if (g == null) return;
    var x = (p.dx - g.ox) / g.scale, y = (p.dy - g.oy) / g.scale;
    if (selLight != null) {
      final l = lights[selLight]!;
      x = _clamp(x, 0, w);
      y = _clamp(y, 0, h);
      if (l['mount'] == 'wall') (x, y) = _snap(x, y);
      l['x'] = x;
      l['y'] = y;
    } else if (selItem != null) {
      final it = (draft['items'] as List)[selItem!] as Map<String, dynamic>;
      it['x'] = _clamp(x, 0, w);
      it['y'] = _clamp(y, 0, h);
    } else {
      return;
    }
    _changed();
  }

  /// What's under the finger: a light first (they're small), then furniture.
  void _pick(Offset p) {
    final g = _geo;
    if (g == null) return;
    String? best;
    var bd = 28.0;
    for (final e in lights.entries) {
      final d = (g.at((e.value['x'] as num).toDouble(), (e.value['y'] as num).toDouble()) - p).distance;
      if (d < bd) {
        bd = d;
        best = e.key;
      }
    }
    int? item;
    if (best == null) {
      for (final (i, it) in items.indexed.toList().reversed) {
        final rect = Rect.fromCenter(
          center: g.at((it['x'] as num).toDouble(), (it['y'] as num).toDouble()),
          width: math.max(28, (it['w'] as num) * g.scale),
          height: math.max(28, (it['h'] as num) * g.scale),
        );
        if (rect.contains(p)) {
          item = i;
          break;
        }
      }
    }
    setState(() {
      selLight = best;
      selItem = item;
    });
  }

  void _resizeRoom(String key, double step) {
    final old = draft[key] as double;
    final v = _clamp(old + step / _ft, 1.5, 20);
    if (v == old) return;
    draft[key] = v;
    // Everything stretches with the room, so the plan keeps its shape.
    final r = v / old, axis = key == 'width' ? 'x' : 'y', size = key == 'width' ? 'w' : 'h';
    for (final l in lights.values) {
      l[axis] = _clamp((l[axis] as num) * r, 0, v);
    }
    for (final it in items) {
      it[axis] = _clamp((it[axis] as num) * r, 0, v);
      it[size] = _clamp((it[size] as num) * r, 0.05, v);
    }
    _changed();
  }

  void _save() {
    widget.desk.setRoom({'width': w, 'depth': h, 'items': items, 'lights': lights});
    setState(() => dirty = false);
    toast(context, 'Room saved', 'Every phone and the shows use the new plan now.');
  }

  Future<void> _leave() async {
    final save = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: C.sheet,
        title: Text('Save your changes to the room?', style: display(18)),
        actions: [
          TextButton(onPressed: () => Navigator.of(ctx).pop(false), child: Text('Throw them away', style: body(14, color: C.ink))),
          TextButton(onPressed: () => Navigator.of(ctx).pop(true), child: Text('Save', style: body(14, weight: FontWeight.w700, color: C.accent))),
        ],
      ),
    );
    if (save == null || !mounted) return;
    if (save) _save();
    setState(() => dirty = false);
    if (mounted) Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    final d = widget.desk;
    final landmarks = Map<String, dynamic>.from(d.room['landmarks'] ?? const {});
    final mounts = Map<String, dynamic>.from(d.room['mounts'] ?? const {});
    return PopScope(
      canPop: !dirty,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _leave();
      },
      child: Scaffold(
        body: Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 0),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            PageHead(back: 'The room', title: 'Edit room', note: dirty ? 'not saved yet' : 'as saved'),
            const SizedBox(height: 4),
            const Why('The TV wall (the one you face from the sofa) is at the top. Drag each light and piece of furniture to '
                'where it really is; tap one to change it.', size: 12),
            const SizedBox(height: 8),
            SizedBox(
              height: MediaQuery.of(context).size.height * 0.38,
              child: Container(
                decoration: BoxDecoration(color: const Color(0xFF0F0E0C), borderRadius: BorderRadius.circular(22)),
                clipBehavior: Clip.antiAlias,
                child: LayoutBuilder(builder: (context, box) {
                  final g = _geo = PlanGeometry(draft, box.biggest);
                  return GestureDetector(
                    onTapDown: (e) => _pick(e.localPosition),
                    onPanStart: (e) => _pick(e.localPosition),
                    onPanUpdate: (e) => _moveTo(e.localPosition),
                    child: CustomPaint(
                      size: box.biggest,
                      painter: _EditPainter(draft, g, d, landmarks, selLight, selItem),
                    ),
                  );
                }),
              ),
            ),
            const SizedBox(height: 10),
            Expanded(
              child: ListView(padding: const EdgeInsets.only(bottom: 30), children: [
                _selected(d, landmarks, mounts),
                const SizedBox(height: 10),
                Group(title: 'Room size', note: '${(w * h * _ft * _ft).round()} sq ft', children: [
                  _stepper('Across', _feet(w), () => _resizeRoom('width', -0.5), () => _resizeRoom('width', 0.5)),
                  _stepper('Front to back', _feet(h), () => _resizeRoom('depth', -0.5), () => _resizeRoom('depth', 0.5)),
                  const Why('Steps of half a foot. Everything on the plan stretches with the room.', size: 12),
                ]),
                const SizedBox(height: 10),
                Group(title: 'Add to the plan', children: [
                  Pills(children: [
                    for (final e in landmarks.entries)
                      Pill('+ ${e.value}', height: 36, onTap: () {
                        final size = _sizes[e.key] ?? const [1.0, 1.0];
                        (draft['items'] as List).add({'kind': e.key, 'x': _clamp(w / 2, 0, w), 'y': _clamp(h / 2, 0, h), 'w': size[0], 'h': size[1]});
                        selLight = null;
                        selItem = items.length - 1;
                        _changed();
                      }),
                  ]),
                ]),
                const SizedBox(height: 12),
                Row(children: [
                  Expanded(
                    child: WideButton('Discard changes', onTap: !dirty
                        ? null
                        : () => setState(() {
                              draft = _copy(d.room);
                              selLight = null;
                              selItem = null;
                              dirty = false;
                            })),
                  ),
                  const SizedBox(width: 8),
                  Expanded(child: WideButton('Save room', primary: true, onTap: dirty ? _save : null)),
                ]),
                const SizedBox(height: 8),
                const Why('Saving updates the plan on every phone, and the shows use the new positions straight away: sweeps '
                    'travel across the real room, and the bias light is the one nearest the TV.', size: 12),
              ]),
            ),
          ]),
        ),
      ),
    );
  }

  Widget _stepper(String label, String value, VoidCallback less, VoidCallback more) => Row(children: [
        Expanded(child: Text(label, style: body(13))),
        SmallButton('−', onTap: less),
        SizedBox(width: 72, child: Text(value, textAlign: TextAlign.center, style: body(14, weight: FontWeight.w700))),
        SmallButton('+', onTap: more),
      ]);

  Widget _selected(Desk d, Map<String, dynamic> landmarks, Map<String, dynamic> mounts) {
    if (selLight != null && lights[selLight] != null) {
      final l = lights[selLight]!;
      return Group(title: d.lightName(selLight!), note: '${_feet(l['x'] as num)} across · ${_feet(l['y'] as num)} back', children: [
        Text('How it\'s mounted', style: body(13, weight: FontWeight.w700)),
        Pills(children: [
          for (final e in mounts.entries)
            Pill(e.value as String, on: l['mount'] == e.key, height: 36, onTap: () {
              l['mount'] = e.key;
              if (e.key == 'wall') {
                final (x, y) = _snap((l['x'] as num).toDouble(), (l['y'] as num).toDouble());
                l['x'] = x;
                l['y'] = y;
              }
              _changed();
            }),
        ]),
        const Why('Wall lights stay on the nearest wall as you drag them.', size: 12),
      ]);
    }
    if (selItem != null && selItem! < items.length) {
      final it = items[selItem!];
      void size(String k, double step) {
        it[k] = _clamp((it[k] as num) + step / _ft, 0.1, 12);
        _changed();
      }

      return Group(
          title: landmarks[it['kind']] as String? ?? it['kind'] as String,
          note: '${_feet(it['w'] as num)} × ${_feet(it['h'] as num)}',
          children: [
            _stepper('Width', _feet(it['w'] as num), () => size('w', -0.5), () => size('w', 0.5)),
            _stepper('Depth', _feet(it['h'] as num), () => size('h', -0.5), () => size('h', 0.5)),
            Row(children: [
              Expanded(
                child: WideButton('Turn 90°', onTap: () {
                  final t = it['w'];
                  it['w'] = it['h'];
                  it['h'] = t;
                  _changed();
                }),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: WideButton('Remove', onTap: () {
                  (draft['items'] as List).removeAt(selItem!);
                  selItem = null;
                  _changed();
                }),
              ),
            ]),
          ]);
    }
    return const Group(title: 'Nothing selected', children: [Why('Tap a light or a piece of furniture on the plan.', size: 12)]);
  }
}

class _EditPainter extends CustomPainter {
  final Map<String, dynamic> room;
  final PlanGeometry g;
  final Desk d;
  final Map<String, dynamic> landmarks;
  final String? selLight;
  final int? selItem;
  _EditPainter(this.room, this.g, this.d, this.landmarks, this.selLight, this.selItem);

  Size _box = Size.zero;

  @override
  void paint(Canvas canvas, Size size) {
    _box = size;
    final wall = Rect.fromLTWH(g.ox, g.oy, g.w * g.scale, g.h * g.scale);
    canvas.drawRect(wall, Paint()..color = const Color(0xFF8F8B84)..style = PaintingStyle.stroke..strokeWidth = 2);
    _label(canvas, 'TV wall', Offset(wall.center.dx, g.oy - 12), const Color(0xFF8F8B84), 10);
    for (final (i, it) in List<Map>.from(room['items'] as List).indexed) {
      final rect = Rect.fromCenter(
        center: g.at((it['x'] as num).toDouble(), (it['y'] as num).toDouble()),
        width: math.max(4, (it['w'] as num) * g.scale),
        height: math.max(4, (it['h'] as num) * g.scale),
      );
      final sel = i == selItem;
      canvas.drawRRect(RRect.fromRectAndRadius(rect, const Radius.circular(4)),
          Paint()..color = it['kind'] == 'tv' ? Colors.black : const Color(0x22FFFFFF));
      canvas.drawRRect(RRect.fromRectAndRadius(rect, const Radius.circular(4)),
          Paint()
            ..color = sel ? C.ink : const Color(0xFF3A3632)
            ..style = PaintingStyle.stroke
            ..strokeWidth = sel ? 3 : 1);
      _label(canvas, '${landmarks[it['kind']] ?? it['kind']}${sel ? ' · selected' : ''}', rect.center, const Color(0xFFC9C5BD), 10);
    }
    for (final e in Map<String, dynamic>.from(room['lights'] as Map).entries) {
      final p = g.at((e.value['x'] as num).toDouble(), (e.value['y'] as num).toDouble());
      final sel = e.key == selLight;
      canvas.drawCircle(p, 8, Paint()..color = const Color(0xFFE8A55A));
      canvas.drawCircle(p, 8, Paint()..color = Colors.white..style = PaintingStyle.stroke..strokeWidth = 2);
      if (sel) canvas.drawCircle(p, 15, Paint()..color = C.ink..style = PaintingStyle.stroke..strokeWidth = 3);
      _label(canvas, '${d.lightName(e.key)}${sel ? ' · selected' : ''}', p + const Offset(0, 20), const Color(0xFFF4ECE0), 10);
    }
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
  bool shouldRepaint(_EditPainter old) => true;
}
