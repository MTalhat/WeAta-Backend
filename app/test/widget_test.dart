import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:weata/api.dart';
import 'package:weata/main.dart';

/// Answers with recorded server replies, plus a tiny in-memory "my reports".
void main() {
  late List<Map<String, dynamic>> mine;
  late List<http.BaseRequest> seen;

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    mine = [];
    seen = [];
    httpClient = MockClient((r) async {
      seen.add(r);
      http.Response ok(Object body) => http.Response.bytes(utf8.encode(jsonEncode(body)), 200);
      final path = r.url.path.replaceFirst('/api/', '');
      if (path == 'complaints/snap') {
        mine = [
          {'id': 7, 'title': 'Işık yanmıyor', 'summary': 's', 'category': 'facility', 'severity': 3, 'priority': 7, 'priority_level': 'high', 'note': 'karanlık', 'image_path': null, 'building': 'CS Building', 'location_text': '3. kat', 'status': 'resolved', 'created_at': '2026-12-27T10:00:00+00:00'}
        ];
        return ok({'latency_ms': 5, 'report': mine.first});
      }
      Map<String, dynamic> detail() => {...mine.first, 'history': [for (final s in ['open', 'resolved', if (mine.first['status'] == 'open') 'open']) {'status': s, 'note': s == 'resolved' ? 'Tamir edildi' : null, 'created_at': '2026-12-27T10:00:00+00:00'}]};
      if (path == 'complaints/mine') return ok({'reports': mine});
      if (path == 'complaints/mine/7') return ok({'report': detail()});
      if (path == 'complaints/mine/7/reopen') {
        mine.first['status'] = 'open';
        return ok({'report': detail()});
      }
      final file = File('test/fixtures/${path.replaceAll('/', '_')}.json');
      return file.existsSync() ? http.Response.bytes(file.readAsBytesSync(), 200) : http.Response('{"detail":"nope"}', 503);
    });
  });

  Future<void> start(WidgetTester t, {double textScale = 1, double height = 780}) async {
    t.view.physicalSize = Size(360, height);
    t.view.devicePixelRatio = 1;
    t.platformDispatcher.textScaleFactorTestValue = textScale;
    addTearDown(t.view.reset);
    addTearDown(t.platformDispatcher.clearAllTestValues);
    await t.pumpWidget(const WeAtaApp());
    await t.pump(const Duration(milliseconds: 50));
  }

  Future<void> tab(WidgetTester t, IconData icon) async {
    await t.tap(find.descendant(of: find.byType(SafeArea), matching: find.byIcon(icon)).last);
    for (var i = 0; i < 4; i++) {
      await t.pump(const Duration(milliseconds: 60));
    }
  }

  Future<void> scrollThrough(WidgetTester t) async {
    for (var i = 0; i < 12; i++) {
      await t.drag(find.byType(ListView).first, const Offset(0, -500), warnIfMissed: false);
      await t.pump(const Duration(milliseconds: 300));
    }
  }

  for (final scale in [1.0, 1.4]) {
    testWidgets('every tab renders without overflow at text scale $scale', (t) async {
      await start(t, textScale: scale);
      expect(find.text('Library & Seats'), findsOneWidget);
      await scrollThrough(t);
      for (final (icon, text) in [
        (Icons.menu_book_outlined, 'Library & Campus Seats'),
        (Icons.restaurant_outlined, 'Dining Line Pulse'),
        (Icons.auto_awesome_outlined, 'Ask Campus'),
        (Icons.search, 'Lost & Found'),
        (Icons.report_problem_outlined, 'Campus Reports'),
        (Icons.school_outlined, 'Study Assistant'),
      ]) {
        await tab(t, icon);
        expect(find.text(text), findsOneWidget);
        expect(find.textContaining('could not'), findsNothing);
        await scrollThrough(t);
      }
      await t.pumpWidget(const SizedBox());
    });
  }

  testWidgets('send a report, see its history and reopen it', (t) async {
    await start(t, height: 1600);
    await tab(t, Icons.report_problem_outlined);
    expect(find.text('You have not sent a report yet.'), findsOneWidget);
    await t.enterText(find.byType(TextField).last, 'Işık yanmıyor');
    await t.pump();
    await t.ensureVisible(find.text('Send Report'));
    await t.tap(find.text('Send Report'));
    for (var i = 0; i < 4; i++) {
      await t.pump(const Duration(milliseconds: 60));
    }
    expect(find.text('Report sent: Işık yanmıyor (priority 7/10)'), findsOneWidget);
    final ids = seen.where((r) => r.url.path.contains('/complaints')).map((r) => r.headers['X-User-Id'] ?? r.headers['x-user-id']).toSet();
    expect(find.text('Priority 7/10 · High'), findsOneWidget);
    expect(ids.length, 1);
    expect(ids.single, hasLength(32));

    await t.tap(find.text('Işık yanmıyor'));
    await t.pump(const Duration(milliseconds: 100));
    expect(find.text('Tamir edildi'), findsOneWidget);
    await t.tap(find.text('Still a problem'));
    for (var i = 0; i < 4; i++) {
      await t.pump(const Duration(milliseconds: 60));
    }
    expect(find.textContaining('Reopened'), findsOneWidget);
    expect(find.text('Received'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('staff queue is split into priority sections', (t) async {
    await start(t, height: 2600);
    await tab(t, Icons.report_problem_outlined);
    await t.tap(find.text('Dean / Ops'));
    for (var i = 0; i < 4; i++) {
      await t.pump(const Duration(milliseconds: 60));
    }
    final critical = t.getTopLeft(find.text('Critical (9–10) · 1')).dy, medium = t.getTopLeft(find.text('Medium (4–5) · 2')).dy;
    expect(critical, lessThan(medium));
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('desk opens and back returns to seats', (t) async {
    await start(t);
    await tab(t, Icons.menu_book_outlined);
    await t.tap(find.textContaining(RegExp('Check in|Open desk timer')).first);
    for (var i = 0; i < 4; i++) {
      await t.pump(const Duration(milliseconds: 60));
    }
    expect(find.text('Back to seats'), findsOneWidget);
    await t.tap(find.text('Back to seats'));
    await t.pump(const Duration(milliseconds: 100));
    expect(find.text('Library & Campus Seats'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });
}
