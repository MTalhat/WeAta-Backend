import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:weata/theme.dart';

double contrast(Color a, Color b) {
  final x = a.computeLuminance(), y = b.computeLuminance();
  return ((x > y ? x : y) + .05) / ((x > y ? y : x) + .05);
}

void main() {
  for (final c in [AppColors.light, AppColors.dark]) {
    test('text is readable in ${c.brightness.name} mode (WCAG AA)', () {
      expect(contrast(c.onPrimary, c.primary), greaterThanOrEqualTo(4.5));
      expect(contrast(c.activeIcon, c.primary), greaterThanOrEqualTo(4.5));
      expect(contrast(Brand.ink, Brand.gold), greaterThanOrEqualTo(4.5));
      for (final under in Brand.header.colors) {
        expect(contrast(Color.alphaBlend(Brand.onHeaderMuted, under), under), greaterThanOrEqualTo(4.5));
      }
      for (final under in [c.background, c.surface]) {
        expect(contrast(c.text, under), greaterThanOrEqualTo(4.5));
        expect(contrast(c.muted, under), greaterThanOrEqualTo(4.5));
        for (final t in Tone.values) {
          final colors = c.tone(t);
          expect(contrast(colors.text, under), greaterThanOrEqualTo(4.5), reason: '$t text');
          expect(contrast(colors.text, Color.alphaBlend(colors.tint, under)), greaterThanOrEqualTo(4.5), reason: '$t badge');
        }
      }
    });
  }

  test('colour codes live only in theme.dart', () {
    final stray = RegExp(r'Color\(0x|Color\.from|(?<![A-Za-z])Colors\.');
    for (final f in Directory('lib').listSync(recursive: true).whereType<File>()) {
      if (f.path.endsWith('theme.dart')) continue;
      expect(stray.hasMatch(f.readAsStringSync()), isFalse, reason: f.path);
    }
  });
}
