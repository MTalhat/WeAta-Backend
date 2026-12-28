import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:weata/api.dart';
import 'package:weata/screens/memory_panel.dart';
import 'package:weata/ui.dart';

Map<String, dynamic> _sampleMemory({bool enabled = true, List<Map<String, dynamic>>? records}) => {
      'enabled': enabled,
      'records': records ??
          [
            {
              'id': 1,
              'kind': 'tercih',
              'text': 'Akşam çalışmayı tercih ediyor',
              'source': 'Akşamları çalışırım',
              'created_at': '2026-12-28T04:00:00+00:00',
            },
            {
              'id': 2,
              'kind': 'hedef',
              'text': 'Matematikten AA hedefliyor',
              'source': 'Hedefim AA',
              'created_at': '2026-12-28T04:10:00+00:00',
            },
          ],
      'limit': 24,
      'full': false,
    };

void main() {
  late List<http.BaseRequest> seen;
  late Map<String, dynamic> state;

  setUp(() {
    SharedPreferences.setMockInitialValues({'weata-user-id': 'mem-user-99'});
    seen = [];
    state = _sampleMemory();
    language.value = 'tr';
    httpClient = MockClient((r) async {
      seen.add(r);
      http.Response ok(Object body) => http.Response.bytes(utf8.encode(jsonEncode(body)), 200);
      if (r.url.path == '/api/memory' && r.method == 'GET') {
        return ok(state);
      }
      if (r.url.path == '/api/memory' && r.method == 'PUT') {
        final body = jsonDecode(r.body) as Json;
        state = _sampleMemory(enabled: body['enabled'] == true, records: listOf(state['records']));
        return ok(state);
      }
      if (r.url.path == '/api/memory/1' && r.method == 'DELETE') {
        final left = listOf(state['records']).where((x) => x['id'] != 1).toList();
        state = _sampleMemory(enabled: state['enabled'] == true, records: left);
        return ok(state);
      }
      if (r.url.path == '/api/memory' && r.method == 'DELETE') {
        state = _sampleMemory(enabled: state['enabled'] == true, records: []);
        return ok(state);
      }
      return http.Response('{"detail":"nope"}', 404);
    });
  });

  Widget wrap() => MaterialApp(
        theme: appTheme(AppColors.dark),
        home: const Scaffold(
          body: SingleChildScrollView(
            padding: EdgeInsets.all(16),
            child: MemoryPanel(),
          ),
        ),
      );

  Future<void> pumpSettle(WidgetTester t) async {
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 50));
    }
  }

  testWidgets('expands, toggles, deletes one, and clears all with X-User-Id', (t) async {
    t.view.physicalSize = const Size(390, 1200);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);

    await t.pumpWidget(wrap());
    await pumpSettle(t);

    final getReq = seen.firstWhere((r) => r.url.path == '/api/memory' && r.method == 'GET');
    expect(getReq.headers['X-User-Id'] ?? getReq.headers['x-user-id'], 'mem-user-99');

    expect(find.text('Beni nasıl tanıyor?'), findsOneWidget);
    expect(find.text('Açık · 2 kayıt'), findsOneWidget);

    await t.tap(find.text('Beni nasıl tanıyor?'));
    await pumpSettle(t);

    expect(find.text('Akşam çalışmayı tercih ediyor'), findsOneWidget);
    expect(find.text('Matematikten AA hedefliyor'), findsOneWidget);
    expect(find.text('Hafızayı kullan'), findsOneWidget);

    // Toggle off
    await t.tap(find.byType(Switch));
    await pumpSettle(t);
    final putReq = seen.whereType<http.Request>().firstWhere((r) => r.url.path == '/api/memory' && r.method == 'PUT');
    expect(jsonDecode(putReq.body), {'enabled': false});
    expect(find.text('Kapalı · 2 kayıt'), findsOneWidget);

    // Delete record 1
    await t.tap(find.byTooltip('Kaydı sil').first);
    await pumpSettle(t);
    expect(seen.any((r) => r.url.path == '/api/memory/1' && r.method == 'DELETE'), isTrue);
    expect(find.text('Akşam çalışmayı tercih ediyor'), findsNothing);
    expect(find.text('Matematikten AA hedefliyor'), findsOneWidget);

    // Delete all
    await t.tap(find.text('Hepsini sil'));
    await pumpSettle(t);
    await t.tap(find.text('Evet, sil'));
    await pumpSettle(t);
    expect(seen.any((r) => r.url.path == '/api/memory' && r.method == 'DELETE'), isTrue);
    expect(find.text('Henüz kayıt yok.'), findsOneWidget);
  });
}
