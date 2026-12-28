import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:weata/l10n.dart';

void main() {
  test('numbers, parts and labels inside a text are translated', () {
    language.value = 'tr';
    expect(tr('Central Library · Floor 2 · 1 seat'), 'Merkez Kütüphane · Kat 2 · 1 kişilik');
    expect(tr('Priority 7/10 · High'), 'Öncelik 7/10 · Yüksek');
    expect(tr('Desk 2 just opened up! Tap to scan & claim.'), 'Desk 2 boşaldı! QR okutup masayı alabilirsin.');
    expect(tr('LIB-01 just opened up!'), 'LIB-01 boşaldı!');
    expect(tr('Your timer at LIB-01 finished. Take a break or wrap up.'), 'LIB-01 için süren doldu. Mola verebilir veya oturumu bitirebilirsin.');
    expect(tr('New message'), 'Yeni mesaj');
    expect(tr('Course: CS201 · Final: not announced'), 'Ders: CS201 · Final: açıklanmadı');
    expect(tr('2027-01-12 at 09:30 · Hall A'), '12.01.2027 09:30 · Hall A');
    expect(tr('Something new'), 'Something new');
    language.value = 'en';
    expect(tr('Kayıp Eşya'), isNot('Kayıp Eşya'));
    expect(tr('En sakin: ~4 dk (Engineering Cafe)'), 'Quietest: ~4 min (Engineering Cafe)');
    expect(tr('Priority 7/10 · High'), 'Priority 7/10 · High');
  });

  test('each English text has one translation with the same slots', () {
    final source = File('lib/l10n.dart').readAsStringSync();
    final pairs = RegExp(r"^  \('((?:[^'\\]|\\.)*)', '((?:[^'\\]|\\.)*)'\),$", multiLine: true).allMatches(source).toList();
    expect(pairs.length, greaterThan(400));
    final slot = RegExp(r'\{n?\d\}'), seen = <String>{};
    for (final p in pairs) {
      expect(seen.add(p[1]!), isTrue, reason: 'twice: ${p[1]}');
      Set<String> slots(String x) => {for (final m in slot.allMatches(x)) m[0]!};
      expect(slots(p[1]!).containsAll(slots(p[2]!)), isTrue, reason: p[1]);
    }
  });
}
