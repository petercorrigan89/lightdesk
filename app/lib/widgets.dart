// The building blocks every screen shares, after prototype v5. Nothing relies on colour alone: chosen things
// get an outline plus a word ("on", a tick), and every colour strip has its name.
import 'package:flutter/material.dart';

import 'colours.dart';
import 'theme.dart';

/// A slider you drag anywhere along: a fill, the value on the left, what it means on the right.
/// While a finger is on it, it shows the finger's value and ignores updates from the desk.
class DragBar extends StatefulWidget {
  final double value; // 0..100
  final ValueChanged<double> onChanged;
  final ValueChanged<double>? onEnd;
  final String Function(double v) text;
  final String Function(double v)? end;
  final double height;
  final double radius;
  final List<Color> fill;
  final double textSize;
  final bool centreMark;
  final bool enabled;
  final String semantic;
  /// A level marked on the bar (0..100; null: none), never a stop: the room's bar marks the look's own level and runs
  /// on past it (Peter, 8 Nov 2026: "should never be restricted").
  final double? mark;
  const DragBar({
    super.key,
    required this.value,
    required this.onChanged,
    required this.text,
    this.onEnd,
    this.end,
    this.height = 46,
    this.radius = 15,
    this.fill = const [Color(0xFF1F3A40), Color(0xFF7CC0CF)],
    this.textSize = 13,
    this.centreMark = false,
    this.enabled = true,
    this.semantic = '',
    this.mark,
  });

  @override
  State<DragBar> createState() => _DragBarState();
}

class _DragBarState extends State<DragBar> {
  double? _drag;

  void _at(Offset p, double w) {
    final v = (p.dx / w).clamp(0.0, 1.0) * 100;
    setState(() => _drag = v);
    widget.onChanged(v);
  }

  @override
  Widget build(BuildContext context) {
    final v = _drag ?? widget.value.clamp(0, 100).toDouble();
    return LayoutBuilder(builder: (context, box) {
      final w = box.maxWidth;
      return Semantics(
        label: widget.semantic,
        value: widget.text(v),
        slider: true,
        child: Opacity(
          opacity: widget.enabled ? 1 : 0.45,
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onHorizontalDragStart: widget.enabled ? (d) => _at(d.localPosition, w) : null,
            onHorizontalDragUpdate: widget.enabled ? (d) => _at(d.localPosition, w) : null,
            onHorizontalDragEnd: widget.enabled
                ? (_) {
                    widget.onEnd?.call(_drag ?? v);
                    setState(() => _drag = null);
                  }
                : null,
            onTapDown: widget.enabled ? (d) => _at(d.localPosition, w) : null,
            onTapUp: widget.enabled
                ? (_) {
                    widget.onEnd?.call(_drag ?? v);
                    setState(() => _drag = null);
                  }
                : null,
            child: Container(
              height: widget.height,
              decoration: BoxDecoration(color: C.card, borderRadius: BorderRadius.circular(widget.radius)),
              clipBehavior: Clip.antiAlias,
              child: Stack(children: [
                Positioned(
                  left: 0,
                  top: 0,
                  bottom: 0,
                  width: w * v / 100,
                  child: DecoratedBox(decoration: BoxDecoration(gradient: LinearGradient(colors: widget.fill))),
                ),
                if (widget.centreMark)
                  Positioned(left: w / 2 - 1, top: 4, bottom: 4, width: 2, child: Container(color: Colors.white38)),
                if (widget.mark != null && widget.mark! < 100)
                  Positioned(
                    left: (w * widget.mark! / 100 - 1).clamp(0.0, w - 3),
                    top: 6,
                    bottom: 6,
                    width: 3,
                    child: DecoratedBox(
                      key: const ValueKey('drag-mark'),
                      decoration: BoxDecoration(color: Colors.white70, borderRadius: BorderRadius.circular(2)),
                    ),
                  ),
                Positioned(
                  left: 14,
                  top: 0,
                  bottom: 0,
                  child: Center(
                    child: Text(widget.text(v),
                        style: body(widget.textSize, weight: FontWeight.w700, color: Colors.white)
                            .copyWith(shadows: const [Shadow(blurRadius: 3, color: Colors.black54)])),
                  ),
                ),
                if (widget.end != null)
                  Positioned(
                    right: 14,
                    top: 0,
                    bottom: 0,
                    child: Center(child: Text(widget.end!(v), style: body(11, color: C.soft))),
                  ),
              ]),
            ),
          ),
        ),
      );
    });
  }
}

/// The big brightness bar at the top of Home and the mode pages.
class BrightnessBar extends StatelessWidget {
  final int value;
  final String label;
  final ValueChanged<int> onChanged;
  final int? mark;
  const BrightnessBar({super.key, required this.value, required this.onChanged, this.label = 'Brightness', this.mark});
  @override
  Widget build(BuildContext context) => DragBar(
        value: value.toDouble(),
        height: 64,
        radius: 20,
        textSize: 26,
        fill: const [Color(0xFF3A2A17), Color(0xFFE8A55A)],
        semantic: label,
        text: (v) => '${v.round()}%',
        end: (_) => label,
        mark: mark?.toDouble(),
        onChanged: (v) => onChanged(v.round()),
      );
}

/// A labelled dial: name and value above, what each end means below.
class Dial extends StatelessWidget {
  final String label;
  final double value;
  final String low, high;
  final ValueChanged<double> onChanged;
  final String Function(double v)? show;
  final bool enabled;
  const Dial({
    super.key,
    required this.label,
    required this.value,
    required this.low,
    required this.high,
    required this.onChanged,
    this.show,
    this.enabled = true,
  });
  @override
  Widget build(BuildContext context) {
    final s = show ?? (double v) => '${v.round()}%';
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
        Text(label, style: body(13, weight: FontWeight.w700)),
        Flexible(child: Text(s(value), textAlign: TextAlign.right, style: body(13, color: C.muted))),
      ]),
      const SizedBox(height: 4),
      DragBar(value: value, height: 40, onChanged: onChanged, text: (v) => s(v).length > 12 ? '${v.round()}%' : s(v), semantic: label, enabled: enabled),
      const SizedBox(height: 3),
      Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
        Text(low, style: body(11, color: C.label)),
        Text(high, style: body(11, color: C.label)),
      ]),
    ]);
  }
}

/// A rounded card with a title and an optional note on the right.
class Group extends StatelessWidget {
  final String title;
  final String note;
  final List<Widget> children;
  final Color colour;
  const Group({super.key, required this.title, this.note = '', required this.children, this.colour = C.card});
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
        decoration: BoxDecoration(color: colour, borderRadius: BorderRadius.circular(20)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.baseline, textBaseline: TextBaseline.alphabetic, children: [
            Expanded(child: Text(title, style: display(16))),
            if (note.isNotEmpty)
              Flexible(child: Text(note, textAlign: TextAlign.right, style: body(12, color: C.muted))),
          ]),
          for (final c in children) ...[const SizedBox(height: 10), c],
        ]),
      );
}

/// A chip. When on: light background, dark text, bold, and a tick — so it never depends on colour.
class Pill extends StatelessWidget {
  final String label;
  final bool on;
  final VoidCallback? onTap;
  final bool dashed;
  final bool tick;
  final double height;
  final String? suffix;
  const Pill(this.label,
      {super.key, this.on = false, this.onTap, this.dashed = false, this.tick = true, this.height = 40, this.suffix});
  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      selected: on,
      child: GestureDetector(
        onTap: onTap,
        child: Opacity(
          opacity: onTap == null && !on ? 0.5 : 1,
          child: Container(
            height: height,
            padding: const EdgeInsets.symmetric(horizontal: 14),
            decoration: BoxDecoration(
              color: on ? C.ink : (dashed ? Colors.transparent : C.chip),
              borderRadius: BorderRadius.circular(height / 2),
              border: Border.all(color: on ? C.ink : (dashed ? C.accent : C.line), width: 1),
            ),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              ticked(on && tick, label, style: body(13, weight: on ? FontWeight.w700 : FontWeight.w400, color: on ? C.onInk : (dashed ? C.accent : C.ink))),
              if (suffix != null) Text(' · $suffix', style: body(13, color: on ? const Color(0xFF4A4740) : C.muted)),
            ]),
          ),
        ),
      ),
    );
  }
}

/// Text with a tick in front when it's chosen (drawn as an icon, so it never depends on the font having one).
Widget ticked(bool on, String text, {required TextStyle style}) {
  if (!on) return Text(text, style: style, maxLines: 1, overflow: TextOverflow.ellipsis);
  return Text.rich(
    TextSpan(children: [
      WidgetSpan(
        alignment: PlaceholderAlignment.middle,
        child: Padding(
          padding: const EdgeInsets.only(right: 4),
          child: Icon(Icons.check, size: (style.fontSize ?? 14) + 2, color: style.color),
        ),
      ),
      TextSpan(text: text),
    ]),
    style: style,
    maxLines: 1,
    overflow: TextOverflow.ellipsis,
  );
}

class Pills extends StatelessWidget {
  final List<Widget> children;
  final bool scroll;
  /// For a sideways row: each time this fires (and once when the row first appears), the chosen chip is
  /// brought to the middle. Nothing else ever moves the row, so it stays wherever you scroll it.
  final Listenable? centreWhen;
  const Pills({super.key, required this.children, this.scroll = false, this.centreWhen});
  @override
  Widget build(BuildContext context) {
    if (scroll) return _ScrollPills(centreWhen: centreWhen, children: children);
    return Wrap(spacing: 6, runSpacing: 6, children: children);
  }
}

/// A sideways row of chips.
class _ScrollPills extends StatefulWidget {
  final List<Widget> children;
  final Listenable? centreWhen;
  const _ScrollPills({required this.children, this.centreWhen});
  @override
  State<_ScrollPills> createState() => _ScrollPillsState();
}

class _ScrollPillsState extends State<_ScrollPills> {
  final onKey = GlobalKey();
  final rowKey = GlobalKey();
  final ctrl = ScrollController();
  bool touched = false; // a finger has moved the row since it was last centred
  List<GlobalKey> keys = [];
  int? lastChosen;
  int anchor = 0;       // the first chip fully in view, and how far from the left edge it sits,
  double anchorDx = 0;  // so a chip changing width (a tick appearing) doesn't shift the ones you're looking at

  double? _xOf(int j, RenderBox row) {
    final b = keys[j].currentContext?.findRenderObject() as RenderBox?;
    return b?.localToGlobal(Offset.zero, ancestor: row).dx;
  }

  void _remember() {
    final row = rowKey.currentContext?.findRenderObject() as RenderBox?;
    if (row == null || !ctrl.hasClients) return;
    for (var j = 0; j < keys.length; j++) {
      final b = keys[j].currentContext?.findRenderObject() as RenderBox?;
      final x = _xOf(j, row);
      if (b == null || x == null) continue;
      if (x >= ctrl.offset - 0.5) { // the first chip whose left edge is in view
        anchor = j;
        anchorDx = x - ctrl.offset;
        return;
      }
    }
  }

  void _keepAnchor() {
    final row = rowKey.currentContext?.findRenderObject() as RenderBox?;
    if (row == null || !ctrl.hasClients || anchor >= keys.length) return;
    final x = _xOf(anchor, row);
    if (x == null) return;
    ctrl.jumpTo((x - anchorDx).clamp(0.0, ctrl.position.maxScrollExtent));
  }

  @override
  void initState() {
    super.initState();
    widget.centreWhen?.addListener(_centreSoon);
    _centreSoon();
  }

  @override
  void didUpdateWidget(_ScrollPills old) {
    super.didUpdateWidget(old);
    if (old.centreWhen != widget.centreWhen) {
      old.centreWhen?.removeListener(_centreSoon);
      widget.centreWhen?.addListener(_centreSoon);
    }
  }

  @override
  void dispose() {
    widget.centreWhen?.removeListener(_centreSoon);
    ctrl.dispose();
    super.dispose();
  }

  /// Centre the chosen chip now, and once more shortly after (the fonts may still be arriving and change the
  /// widths), unless a finger has moved the row in between.
  void _centreSoon() {
    touched = false;
    WidgetsBinding.instance.addPostFrameCallback((_) => _centre());
    Future.delayed(const Duration(milliseconds: 700), () {
      if (mounted && !touched) _centre();
    });
  }

  void _centre() {
    final box = onKey.currentContext?.findRenderObject() as RenderBox?;
    final row = rowKey.currentContext?.findRenderObject() as RenderBox?;
    if (box == null || row == null || !ctrl.hasClients) return;
    final x = box.localToGlobal(Offset.zero, ancestor: row).dx;
    final target = (x + box.size.width / 2 - ctrl.position.viewportDimension / 2).clamp(0.0, ctrl.position.maxScrollExtent);
    ctrl.jumpTo(target);
    _remember();
  }

  @override
  Widget build(BuildContext context) {
    final i = widget.children.indexWhere((c) => c is Pill && c.on);
    if (keys.length != widget.children.length) keys = [for (final _ in widget.children) GlobalKey()];
    if (lastChosen != null && i != lastChosen) WidgetsBinding.instance.addPostFrameCallback((_) => _keepAnchor());
    lastChosen = i;
    return NotificationListener<ScrollNotification>(
      onNotification: (n) {
        if (n is ScrollStartNotification && n.dragDetails != null) touched = true;
        if (n is ScrollEndNotification || n is ScrollUpdateNotification) _remember();
        return false;
      },
      child: SingleChildScrollView(
        controller: ctrl,
        scrollDirection: Axis.horizontal,
        child: Row(key: rowKey, children: [
          for (final (j, c) in widget.children.indexed)
            Padding(
              key: keys[j],
              padding: const EdgeInsets.only(right: 6),
              child: j == i ? KeyedSubtree(key: onKey, child: c) : c,
            ),
        ]),
      ),
    );
  }
}

/// A palette: a thin strip of its colours with its name underneath. The one in use is outlined and says "on".
class PaletteStrip extends StatelessWidget {
  final Map<String, dynamic> palette;
  final bool on;
  final VoidCallback onTap;
  final VoidCallback? onMore;
  const PaletteStrip({super.key, required this.palette, required this.on, required this.onTap, this.onMore});
  @override
  Widget build(BuildContext context) {
    final cols = List<String>.from(palette['swatches'] ?? const []).map(hexColor).toList();
    if (cols.length == 1) cols.add(cols.first);
    return Semantics(
      button: true,
      selected: on,
      label: '${palette['name']}${on ? ', in use' : ''}',
      child: GestureDetector(
        onTap: onTap,
        onLongPress: onMore,
        child: Container(
          padding: const EdgeInsets.fromLTRB(5, 5, 5, 4),
          decoration: BoxDecoration(
            color: on ? C.card2 : Colors.transparent,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: on ? C.ink : Colors.transparent, width: 2),
          ),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
            Container(
              height: 14,
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(7),
                gradient: cols.isEmpty ? null : LinearGradient(colors: cols),
                color: cols.isEmpty ? C.line : null,
              ),
            ),
            const SizedBox(height: 4),
            Text.rich(
              TextSpan(children: [
                TextSpan(text: palette['name'] as String? ?? ''),
                if (on) TextSpan(text: ' · on', style: body(12, weight: FontWeight.w700, color: C.accent)),
              ]),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: body(12, height: 1.25),
            ),
            // A white says its colour temperature, so it never relies on the strip's colour.
            if (palette['kelvin'] != null)
              Text('${palette['kelvin']} K', style: body(11, color: C.muted, height: 1.2))
            else if (palette['now'] != null)
              Text('${palette['now']} K now', style: body(11, color: C.muted, height: 1.2)),
          ]),
        ),
      ),
    );
  }
}

class StripGrid extends StatelessWidget {
  final List<Widget> children;
  const StripGrid({super.key, required this.children});
  @override
  Widget build(BuildContext context) => LayoutBuilder(builder: (context, box) {
        final w = (box.maxWidth - 12) / 3;
        return Wrap(spacing: 6, runSpacing: 4, children: [for (final c in children) SizedBox(width: w, child: c)]);
      });
}

/// A row with words on the left and a small button on the right (Palette flow, Adjust, …).
class SideRow extends StatelessWidget {
  final String title;
  final String sub;
  final String button;
  final VoidCallback? onTap;
  final Widget? trailing;
  const SideRow({super.key, required this.title, this.sub = '', this.button = '', this.onTap, this.trailing});
  @override
  Widget build(BuildContext context) => Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: body(13)),
            if (sub.isNotEmpty) Text(sub, style: body(11, color: C.muted)),
          ]),
        ),
        const SizedBox(width: 8),
        trailing ?? SmallButton(button, onTap: onTap),
      ]);
}

class SmallButton extends StatelessWidget {
  final String label;
  final VoidCallback? onTap;
  final bool on;
  const SmallButton(this.label, {super.key, this.onTap, this.on = false});
  @override
  Widget build(BuildContext context) => GestureDetector(
        onTap: onTap,
        child: Opacity(
          opacity: onTap == null ? 0.45 : 1,
          child: Container(
            height: 36,
            padding: const EdgeInsets.symmetric(horizontal: 12),
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: on ? C.ink : C.chip,
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: on ? C.ink : C.line),
            ),
            child: Text(label, style: body(12, weight: on ? FontWeight.w700 : FontWeight.w400, color: on ? C.onInk : C.ink)),
          ),
        ),
      );
}

/// A full-width button. Primary is filled with the accent and bold.
class WideButton extends StatelessWidget {
  final String label;
  final VoidCallback? onTap;
  final bool primary;
  final double height;
  const WideButton(this.label, {super.key, this.onTap, this.primary = false, this.height = 44});
  @override
  Widget build(BuildContext context) => Semantics(
        button: true,
        child: GestureDetector(
          onTap: onTap,
          child: Opacity(
            opacity: onTap == null ? 0.4 : 1,
            child: Container(
              height: height,
              alignment: Alignment.center,
              padding: const EdgeInsets.symmetric(horizontal: 10),
              decoration: BoxDecoration(
                color: primary ? C.accent : C.card2,
                borderRadius: BorderRadius.circular(15),
                border: Border.all(color: primary ? C.accent : C.line),
              ),
              child: Text(label,
                  textAlign: TextAlign.center,
                  style: body(14, weight: primary ? FontWeight.w700 : FontWeight.w400, color: primary ? C.onAccent : C.ink)),
            ),
          ),
        ),
      );
}

class LinkText extends StatelessWidget {
  final String label;
  final VoidCallback onTap;
  const LinkText(this.label, {super.key, required this.onTap});
  @override
  Widget build(BuildContext context) => GestureDetector(
        onTap: onTap,
        behavior: HitTestBehavior.opaque,
        child: Padding(padding: const EdgeInsets.symmetric(vertical: 4), child: Text(label, style: body(13, color: C.accent))),
      );
}

/// A control that can't act right now, greyed as the app greys any control that can't (0.45) and not touchable. The
/// reason is always said in words beside it, never by the grey alone (Peter is colour blind).
class Greyed extends StatelessWidget {
  final bool off;
  final Widget child;
  const Greyed({super.key, required this.off, required this.child});
  @override
  Widget build(BuildContext context) => off ? IgnorePointer(child: Opacity(opacity: 0.45, child: child)) : child;
}

/// A plain note that a control is waiting on a desk update, so nothing pretends to work when it doesn't.
class NotYet extends StatelessWidget {
  final String text;
  const NotYet(this.text, {super.key});
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: const Color(0xFF4A3A22)),
        ),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('Not on the desk yet  ', style: body(12, weight: FontWeight.w700, color: C.accent)),
          Expanded(child: Text(text, style: body(12, color: C.soft))),
        ]),
      );
}

class Why extends StatelessWidget {
  final String text;
  final double size;
  const Why(this.text, {super.key, this.size = 13});
  @override
  Widget build(BuildContext context) => Text(text, style: body(size, color: C.soft));
}

/// The page header on deep pages: back link, title, and a note on the right.
class PageHead extends StatelessWidget {
  final String back;
  final String title;
  final String note;
  const PageHead({super.key, required this.back, required this.title, this.note = ''});
  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        GestureDetector(
          onTap: () => Navigator.of(context).maybePop(),
          behavior: HitTestBehavior.opaque,
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Text('‹ $back', style: body(14, color: C.accent)),
          ),
        ),
        Row(crossAxisAlignment: CrossAxisAlignment.baseline, textBaseline: TextBaseline.alphabetic, children: [
          Expanded(child: Text(title, style: display(30, weight: FontWeight.w800))),
          if (note.isNotEmpty) Text(note, style: body(12, color: C.muted)),
        ]),
      ]);
}

/// A sheet that slides up from the bottom, like the prototype's.
Future<T?> showSheet<T>(BuildContext context, Widget Function(BuildContext) builder, {bool tall = false}) {
  return showModalBottomSheet<T>(
    context: context,
    isScrollControlled: true,
    useRootNavigator: true,
    backgroundColor: C.sheet,
    barrierColor: Colors.black54,
    shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(26))),
    builder: (ctx) => ConstrainedBox(
      constraints: BoxConstraints(maxHeight: MediaQuery.of(ctx).size.height * (tall ? 0.9 : 0.86)),
      child: Padding(
        padding: EdgeInsets.only(bottom: MediaQuery.of(ctx).viewInsets.bottom),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const SizedBox(height: 10),
          Center(
            child: Container(width: 40, height: 4, decoration: BoxDecoration(color: const Color(0xFF3A3E48), borderRadius: BorderRadius.circular(2))),
          ),
          const SizedBox(height: 8),
          Flexible(child: Padding(padding: const EdgeInsets.fromLTRB(16, 0, 16, 18), child: builder(ctx))),
        ]),
      ),
    ),
  );
}

void toast(BuildContext context, String title, String sub) {
  final m = ScaffoldMessenger.maybeOf(context);
  if (m == null) return;
  m.hideCurrentSnackBar();
  m.showSnackBar(SnackBar(
    duration: const Duration(milliseconds: 3600),
    content: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
      Text(title, style: body(14, weight: FontWeight.w700, color: C.onInk)),
      Text(sub, style: body(13, color: C.onInk)),
    ]),
  ));
}

/// A three-way switch (Rooms / Groups / Bulbs, Colour / White). The chosen one is outlined and bold.
class Seg extends StatelessWidget {
  final List<(String, String)> items;
  final String current;
  final ValueChanged<String> onPick;
  const Seg({super.key, required this.items, required this.current, required this.onPick});
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(4),
        decoration: BoxDecoration(color: C.field, borderRadius: BorderRadius.circular(12)),
        child: Row(children: [
          for (final (k, label) in items)
            Expanded(
              child: GestureDetector(
                onTap: () => onPick(k),
                child: Container(
                  height: 36,
                  margin: const EdgeInsets.symmetric(horizontal: 2),
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: k == current ? C.line : Colors.transparent,
                    borderRadius: BorderRadius.circular(9),
                    border: k == current ? Border.all(color: C.accent, width: 2) : null,
                  ),
                  child: Text(label,
                      style: body(13, weight: k == current ? FontWeight.w700 : FontWeight.w400, color: k == current ? C.ink : C.muted)),
                ),
              ),
            ),
        ]),
      );
}

class Caps extends StatelessWidget {
  final String text;
  const Caps(this.text, {super.key});
  @override
  Widget build(BuildContext context) => Text(text.toUpperCase(), style: caps());
}
