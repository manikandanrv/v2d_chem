import 'package:flutter/material.dart';

/// Voice2Data brand palette + the shared [ThemeData] every screen
/// inherits. Keep brand decisions here so a palette tweak is a
/// one-file change.
///
/// Primary indigo `#1f2272` reads well in factory-floor lighting; the
/// warm gold accent is reserved for primary CTAs and the splash logo.
class V2dColors {
  static const Color brand = Color(0xFF1F2272);
  static const Color brandLight = Color(0xFF4A4EF5);
  static const Color brandDark = Color(0xFF1A1B5C);
  static const Color accent = Color(0xFFF5B94A);
  static const Color surface = Color(0xFFFFFFFF);
  static const Color surfaceMuted = Color(0xFFF5F6FA);
  static const Color textPrimary = Color(0xFF1F2937);
  static const Color textMuted = Color(0xFF64748B);
  static const Color danger = Color(0xFFE11D48);
  static const Color success = Color(0xFF059669);
}

ThemeData buildV2dTheme() {
  final base = ThemeData.light(useMaterial3: true);
  return base.copyWith(
    colorScheme: ColorScheme.fromSeed(
      seedColor: V2dColors.brand,
      primary: V2dColors.brand,
      secondary: V2dColors.accent,
      surface: V2dColors.surface,
    ),
    scaffoldBackgroundColor: V2dColors.surfaceMuted,
    appBarTheme: const AppBarTheme(
      backgroundColor: V2dColors.brand,
      foregroundColor: Colors.white,
      elevation: 0,
      centerTitle: false,
    ),
    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: V2dColors.brand,
        foregroundColor: Colors.white,
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
        textStyle: const TextStyle(fontWeight: FontWeight.w600),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Colors.white,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(8),
        borderSide: const BorderSide(color: Color(0xFFE2E8F0)),
      ),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
    ),
  );
}
