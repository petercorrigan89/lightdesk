// Colour names and the colour controls' settings, read from the desk's colour contract (lightdesk/colour.py
// contract(), sent with the colour library when the app connects), so every colour on screen has the desk's name.
import 'dart:math' as math;
import 'package:flutter/material.dart';

/// The desk's colour contract. Empty until the app first connects (nothing is shown to name before then).
class ColourContract {
  final List<List> hueNames;
  final Map<String, num> saturationNames;
  final List<List> whiteNames;
  final List<List> colourPresets;
  final List<List> whitePresets;
  final int whiteMin, whiteMax, whiteDefault;

  const ColourContract({
    this.hueNames = const [],
    this.saturationNames = const {},
    this.whiteNames = const [],
    this.colourPresets = const [],
    this.whitePresets = const [],
    this.whiteMin = 0,
    this.whiteMax = 0,
    this.whiteDefault = 0,
  });

  factory ColourContract.fromJson(Map j) {
    final w = Map<String, dynamic>.from(j['white'] as Map? ?? const {});
    List<List> rows(Object? v) => List<List>.from((v as List? ?? const []).map((e) => List.from(e as List)));
    return ColourContract(
      hueNames: rows(j['hueNames']),
      saturationNames: Map<String, num>.from(j['saturationNames'] as Map? ?? const {}),
      whiteNames: rows(j['whiteNames']),
      colourPresets: rows(j['colourPresets']),
      whitePresets: rows(j['whitePresets']),
      whiteMin: (w['min'] as num? ?? 0).toInt(),
      whiteMax: (w['max'] as num? ?? 0).toInt(),
      whiteDefault: (w['default'] as num? ?? 0).toInt(),
    );
  }
}

/// The contract in use: Desk sets it from each library message.
var colourContract = const ColourContract();

String _named(num v, List<List> table) {
  var name = table.isEmpty ? '' : table[0][1] as String;
  for (final e in table) {
    if (v >= (e[0] as num)) name = e[1] as String;
  }
  return name;
}

String hueName(double h, double s) {
  final shade = colourContract.saturationNames;
  if (s < (shade['white'] ?? 0)) return 'White';
  final name = _named(((h % 360) + 360) % 360, colourContract.hueNames);
  if (s < (shade['pale'] ?? 0)) return 'Pale ${name.toLowerCase()}';
  if (s < (shade['soft'] ?? 0)) return 'Soft ${name.toLowerCase()}';
  return name;
}

String whiteName(int k) => _named(k, colourContract.whiteNames);

Color hexColor(String hex) {
  final h = hex.replaceFirst('#', '');
  if (h.length != 6) return const Color(0xFF888888);
  return Color(0xFF000000 | int.parse(h, radix: 16));
}

/// Name for a colour the desk reports as #rrggbb (what a light is really showing).
String hexName(String hex) {
  final c = hexColor(hex);
  final r = c.r, g = c.g, b = c.b;
  final mx = math.max(r, math.max(g, b)), mn = math.min(r, math.min(g, b)), d = mx - mn;
  if (mx < 0.02) return 'Dark';
  double h = 0;
  if (d > 0) {
    if (mx == r) {
      h = ((g - b) / d) % 6;
    } else if (mx == g) {
      h = (b - r) / d + 2;
    } else {
      h = (r - g) / d + 4;
    }
  }
  return hueName((h * 60 + 360) % 360, d / mx * 100);
}

/// Only for painting the colour wheel itself; swatches come from the desk.
Color hsColor(double h, double s) {
  final ss = s / 100;
  double f(double n) {
    final k = (n + h / 60) % 6;
    return 1 - ss * math.max(0, math.min(k, math.min(4 - k, 1)));
  }
  return Color.fromARGB(255, (f(5) * 255).round(), (f(3) * 255).round(), (f(1) * 255).round());
}

/// Relative lightness 0..1, used to pick dark or light text on a coloured button.
double lightness(Color c) => 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b;
