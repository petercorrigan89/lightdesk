// Look and feel from prototype v5. Dark only: there is no light theme, whatever the phone is set to.
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';

class C {
  static const bg = Color(0xFF0D0E12);
  static const ink = Color(0xFFEBE7DF);
  static const muted = Color(0xFF9A978F);
  static const soft = Color(0xFFC9C5BD);
  static const softer = Color(0xFFD8D3CA);
  static const label = Color(0xFF8F8B84);
  static const card = Color(0xFF16181E);
  static const card2 = Color(0xFF1D2027);
  static const chip = Color(0xFF20232B);
  static const line = Color(0xFF262A34);
  static const sheet = Color(0xFF14161C);
  static const field = Color(0xFF0E0F13);
  static const accent = Color(0xFFF0A24A);
  static const onAccent = Color(0xFF1A1206);
  static const onInk = Color(0xFF121318);
  static const tabbar = Color(0xFF101116);
}

TextStyle display(double size, {FontWeight weight = FontWeight.w700, Color color = C.ink, double height = 1.12}) =>
    GoogleFonts.bricolageGrotesque(fontSize: size, fontWeight: weight, color: color, height: height);

TextStyle body(double size, {FontWeight weight = FontWeight.w400, Color color = C.ink, double? height}) =>
    GoogleFonts.atkinsonHyperlegible(fontSize: size, fontWeight: weight, color: color, height: height);

TextStyle caps() => body(11, color: C.label).copyWith(letterSpacing: 1.1);

ThemeData buildTheme() {
  final base = ThemeData(brightness: Brightness.dark, useMaterial3: true, fontFamily: GoogleFonts.atkinsonHyperlegible().fontFamily);
  return base.copyWith(
    scaffoldBackgroundColor: C.bg,
    colorScheme: const ColorScheme.dark(primary: C.accent, onPrimary: C.onAccent, surface: C.card, onSurface: C.ink),
    textTheme: base.textTheme.apply(bodyColor: C.ink, displayColor: C.ink),
    splashFactory: NoSplash.splashFactory,
    highlightColor: Colors.transparent,
    bottomSheetTheme: const BottomSheetThemeData(backgroundColor: C.sheet, modalBackgroundColor: C.sheet),
    snackBarTheme: SnackBarThemeData(
      backgroundColor: C.ink,
      contentTextStyle: body(14, color: C.onInk),
      behavior: SnackBarBehavior.floating,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: C.field,
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: C.line)),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: C.line)),
      focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: C.accent)),
      hintStyle: body(16, color: C.muted),
    ),
  );
}
