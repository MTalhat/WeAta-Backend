import 'package:flutter/material.dart';

/// "Gece Moru & Şampanya Altını" design tokens. This is the only file with colour codes.
/// Widgets ask for a [Tone] or read `context.colors`; both follow light and dark mode.
enum Tone { primary, neutral, success, warning, danger, info }

/// [base]: icons, bars and borders. [tint]: badge and notice background. [text]: readable on tint and surface (WCAG AA).
typedef ToneColors = ({Color base, Color tint, Color text});

/// Brand colours, the same in both modes.
abstract final class Brand {
  static const night = Color(0xFF221B42), ink = Color(0xFF1A162E);
  static const gold = Color(0xFFDFB47C), goldBright = Color(0xFFE5BA82);
  static const onHeader = Color(0xFFFFFFFF), onHeaderMuted = Color(0xBFFFFFFF);
  static const header = LinearGradient(colors: [Color(0xFF211A44), Color(0xFF332968), Color(0xFF3E327C)], stops: [0, .6, 1]);
}

const _success = Color(0xFF10B981), _warning = Color(0xFFF59E0B), _danger = Color(0xFFEF4444), _info = Color(0xFF3B82F6);

class AppColors {
  const AppColors._({
    required this.brightness,
    required this.primary,
    required this.onPrimary,
    required this.activeIcon,
    required this.background,
    required this.surface,
    required this.soft,
    required this.secondary,
    required this.text,
    required this.muted,
    required this.line,
    required this.chart,
    required this.cardShadow,
    required this.tones,
  });

  final Brightness brightness;

  /// Main buttons, selected chips and the active tab: night purple in light mode, gold in dark mode.
  final Color primary, onPrimary;

  /// Icon of the active tab, on [primary].
  final Color activeIcon;

  /// [soft]: icon boxes and badges. [secondary]: background of secondary buttons.
  final Color background, surface, soft, secondary, text, muted, line;

  /// Ordinary chart bars. Not gold in dark mode, where it would look like the warning colour.
  final Color chart;
  final List<BoxShadow> cardShadow;
  final Map<Tone, ToneColors> tones;

  ToneColors tone(Tone t) => tones[t]!;

  static const light = AppColors._(
    brightness: Brightness.light,
    primary: Brand.night,
    onPrimary: Color(0xFFFFFFFF),
    activeIcon: Brand.goldBright,
    background: Color(0xFFF3F3F7),
    surface: Color(0xFFFFFFFF),
    soft: Color(0xFFEAE9F0),
    secondary: Color(0xFFFFFFFF),
    text: Brand.ink,
    muted: Color(0xFF6E6C7A),
    line: Color(0xFFE6E5ED),
    chart: Brand.night,
    cardShadow: [BoxShadow(color: Color(0x0A1A162E), blurRadius: 8, offset: Offset(0, 2))],
    tones: {
      Tone.primary: (base: Brand.night, tint: Color(0xFFEAE9F0), text: Brand.night),
      Tone.neutral: (base: Color(0xFF6E6C7A), tint: Color(0xFFEAE9F0), text: Brand.ink),
      Tone.success: (base: _success, tint: Color(0xFFECFDF5), text: Color(0xFF047857)),
      Tone.warning: (base: _warning, tint: Color(0xFFFFFBEB), text: Color(0xFFB45309)),
      Tone.danger: (base: _danger, tint: Color(0xFFFEF2F2), text: Color(0xFFB91C1C)),
      Tone.info: (base: _info, tint: Color(0xFFEFF6FF), text: Color(0xFF1D4ED8)),
    },
  );

  // Status tints are the base colour at 15% opacity (0x26).
  static const dark = AppColors._(
    brightness: Brightness.dark,
    primary: Brand.goldBright,
    onPrimary: Brand.ink,
    activeIcon: Brand.ink,
    background: Color(0xFF131218),
    surface: Color(0xFF1D1C24),
    soft: Color(0xFF272630),
    secondary: Color(0xFF272630),
    text: Color(0xFFF4F4F6),
    muted: Color(0xFF9E9CA8),
    line: Color(0xFF2B2A35),
    chart: Color(0xFF9E9CA8),
    cardShadow: [],
    tones: {
      Tone.primary: (base: Brand.goldBright, tint: Color(0xFF272630), text: Brand.goldBright),
      Tone.neutral: (base: Color(0xFF9E9CA8), tint: Color(0xFF272630), text: Color(0xFFF4F4F6)),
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
    primary: c.primary,
    onPrimary: c.onPrimary,
    primaryContainer: Color.alphaBlend(link.tint, c.surface),
    onPrimaryContainer: link.text,
    secondary: c.primary,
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
    inverseSurface: Brand.night,
    onInverseSurface: Brand.onHeader,
    inversePrimary: Brand.goldBright,
    outline: c.muted,
    outlineVariant: c.line,
  );
  return ThemeData(
    colorScheme: scheme,
    scaffoldBackgroundColor: c.background,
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
      selectedColor: c.primary,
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
