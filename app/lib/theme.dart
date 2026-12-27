import 'package:flutter/material.dart';

/// "Modern Akademi" design tokens. This is the only file with colour codes.
/// Widgets ask for a [Tone] or read `context.colors`; both follow light and dark mode.
enum Tone { primary, neutral, success, warning, danger, info }

/// [base]: icons, bars and borders. [tint]: badge and notice background. [text]: readable on tint and surface (WCAG AA).
typedef ToneColors = ({Color base, Color tint, Color text});

const _primaryLight = Color(0xFF4F46E5), _primaryDark = Color(0xFF6366F1);
const _success = Color(0xFF10B981), _warning = Color(0xFFF59E0B), _danger = Color(0xFFEF4444), _info = Color(0xFF3B82F6);

class AppColors {
  const AppColors._({
    required this.brightness,
    required this.primary,
    required this.primaryFill,
    required this.background,
    required this.surface,
    required this.text,
    required this.muted,
    required this.line,
    required this.cardShadow,
    required this.tones,
  });

  final Brightness brightness;
  final Color primary, background, surface, text, muted, line;

  /// Button background under white text. In dark mode slightly deeper than [primary]: white on #6366F1 is 4.47:1, AA needs 4.5:1.
  final Color primaryFill;
  final List<BoxShadow> cardShadow;
  final Map<Tone, ToneColors> tones;

  Color get onPrimary => const Color(0xFFFFFFFF);
  ToneColors tone(Tone t) => tones[t]!;

  static const light = AppColors._(
    brightness: Brightness.light,
    primary: _primaryLight,
    primaryFill: _primaryLight,
    background: Color(0xFFF8FAFC),
    surface: Color(0xFFFFFFFF),
    text: Color(0xFF0F172A),
    muted: Color(0xFF64748B),
    line: Color(0xFFE2E8F0),
    cardShadow: [BoxShadow(color: Color(0x0F0F172A), blurRadius: 12, offset: Offset(0, 3))],
    tones: {
      Tone.primary: (base: _primaryLight, tint: Color(0xFFEEF2FF), text: _primaryLight),
      Tone.neutral: (base: Color(0xFF64748B), tint: Color(0xFFF8FAFC), text: Color(0xFF0F172A)),
      Tone.success: (base: _success, tint: Color(0xFFECFDF5), text: Color(0xFF047857)),
      Tone.warning: (base: _warning, tint: Color(0xFFFFFBEB), text: Color(0xFFB45309)),
      Tone.danger: (base: _danger, tint: Color(0xFFFEF2F2), text: Color(0xFFB91C1C)),
      Tone.info: (base: _info, tint: Color(0xFFEFF6FF), text: Color(0xFF1D4ED8)),
    },
  );

  // Tints are the base colour at 15% opacity (0x26).
  static const dark = AppColors._(
    brightness: Brightness.dark,
    primary: _primaryDark,
    primaryFill: Color(0xFF6063F1),
    background: Color(0xFF0F172A),
    surface: Color(0xFF1E293B),
    text: Color(0xFFF8FAFC),
    muted: Color(0xFF94A3B8),
    line: Color(0xFF334155),
    cardShadow: [],
    tones: {
      Tone.primary: (base: _primaryDark, tint: Color(0x266366F1), text: Color(0xFFA5B4FC)),
      Tone.neutral: (base: Color(0xFF94A3B8), tint: Color(0xFF0F172A), text: Color(0xFFF8FAFC)),
      Tone.success: (base: _success, tint: Color(0x2610B981), text: Color(0xFF34D399)),
      Tone.warning: (base: _warning, tint: Color(0x26F59E0B), text: Color(0xFFFBBF24)),
      Tone.danger: (base: _danger, tint: Color(0x26EF4444), text: Color(0xFFF87171)),
      Tone.info: (base: _info, tint: Color(0x263B82F6), text: Color(0xFF60A5FA)),
    },
  );
}

extension ThemeColors on BuildContext {
  AppColors get colors => Theme.of(this).brightness == Brightness.dark ? AppColors.dark : AppColors.light;
}

ThemeData appTheme(AppColors c) {
  OutlineInputBorder border(Color color, [double width = 1]) =>
      OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide(color: color, width: width));
  final link = c.tone(Tone.primary), danger = c.tone(Tone.danger);
  final scheme = ColorScheme.fromSeed(seedColor: c.primary, brightness: c.brightness).copyWith(
    primary: c.primaryFill,
    onPrimary: c.onPrimary,
    primaryContainer: Color.alphaBlend(link.tint, c.surface),
    onPrimaryContainer: link.text,
    secondary: c.primaryFill,
    onSecondary: c.onPrimary,
    secondaryContainer: Color.alphaBlend(link.tint, c.surface),
    onSecondaryContainer: link.text,
    tertiaryContainer: Color.alphaBlend(link.tint, c.surface),
    onTertiaryContainer: link.text,
    error: danger.text,
    surface: c.surface,
    onSurface: c.text,
    onSurfaceVariant: c.muted,
    surfaceContainerLowest: c.surface,
    surfaceContainerLow: c.surface,
    surfaceContainer: c.surface,
    surfaceContainerHigh: c.surface,
    surfaceContainerHighest: c.background,
    surfaceTint: Colors.transparent,
    outline: c.muted,
    outlineVariant: c.line,
  );
  return ThemeData(
    colorScheme: scheme,
    scaffoldBackgroundColor: c.background,
    appBarTheme: AppBarTheme(backgroundColor: c.surface, foregroundColor: c.text, surfaceTintColor: Colors.transparent, shape: Border(bottom: BorderSide(color: c.line))),
    dividerTheme: DividerThemeData(color: c.line, thickness: 1, space: 1),
    iconTheme: IconThemeData(color: c.muted),
    listTileTheme: ListTileThemeData(iconColor: c.primary, textColor: c.text),
    bottomSheetTheme: BottomSheetThemeData(backgroundColor: c.surface, modalBackgroundColor: c.surface),
    dialogTheme: DialogThemeData(backgroundColor: c.surface, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20), side: BorderSide(color: c.line))),
    textButtonTheme: TextButtonThemeData(style: TextButton.styleFrom(foregroundColor: link.text)),
    progressIndicatorTheme: ProgressIndicatorThemeData(color: c.primary, linearTrackColor: c.line),
    sliderTheme: SliderThemeData(activeTrackColor: c.primary, thumbColor: c.primary, inactiveTrackColor: c.line),
    chipTheme: ChipThemeData(
      backgroundColor: c.surface,
      selectedColor: c.primaryFill,
      checkmarkColor: c.onPrimary,
      side: BorderSide(color: c.line),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: c.surface,
      isDense: true,
      contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 13),
      hintStyle: TextStyle(color: c.muted, fontSize: 14),
      labelStyle: TextStyle(color: c.muted),
      border: border(c.line),
      enabledBorder: border(c.line),
      focusedBorder: border(c.primary, 1.5),
    ),
  );
}
