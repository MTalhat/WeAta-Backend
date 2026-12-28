import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:weata/api.dart';
import 'package:weata/screens/today_panel.dart';
import 'package:weata/ui.dart';

Map<String, dynamic> _sampleToday({List<Map<String, dynamic>>? rules}) => {
      'cards': [
        {
          'id': 'exam:1',
          'kind': 'exam',
          'course': 'MBM203 Veri Yapıları',
          'date': '2026-12-29',
          'time': '11:00',
          'place': 'B-101',
          'days_left': 1,
          'midterm': 62,
          'raising': null,
          'needed': 45,
          'reachable': true,
        },
        {
          'id': 'sessions',
          'kind': 'sessions',
          'sessions': [
            {'id': 42, 'course': 'MBM203', 'topic': 'Trees & Graphs', 'minutes': 75},
          ],
        },
        {
          'id': 'plan',
          'kind': 'plan',
          'exams': [
            {
              'id': 25,
              'course': 'MBM203 Veri Yapıları',
              'date': '2027-01-04',
              'time': '11:00',
              'place': '',
              'days_left': 7,
              'midterm': 62,
              'raising': null,
              'needed': 45,
              'reachable': true,
            }
          ],
          'missed': 0,
          'daily_minutes': 150,
          'details': {
            'Daily': '150 minutes',
            'Total per course': ['MBM203: 150 min'],
            'First sessions': ['2026-12-28: MBM203, Trees, 75 min'],
          },
          'version': 'abc123def456',
        },
        {
          'id': 'attendance:EE201',
          'kind': 'attendance',
          'course': {'code': 'EE201', 'name': 'Digital Logic'},
          'absent': 11,
          'limit': 12,
          'hours_left': 1,
          'day': 'Wednesday',
          'starts': '13:00',
          'room': 'Room 109',
        },
      ],
      'rules': rules ?? [],
      'limits': {'attendance_hours': 3, 'exam_days': 7, 'daily_minutes': 150},
      'skipped': <String>[],
    };

void main() {
  late List<http.BaseRequest> seen;

  setUp(() {
    SharedPreferences.setMockInitialValues({'weata-user-id': 'student-123'});
    seen = [];
    httpClient = MockClient((r) async {
      seen.add(r);
      http.Response ok(Object body) => http.Response.bytes(utf8.encode(jsonEncode(body)), 200);
      if (r.url.path == '/api/today' && r.method == 'GET') {
        return ok(_sampleToday());
      }
      if (r.url.path == '/api/today/plan' && r.method == 'POST') {
        return ok({'result': {'message': 'Plan kaydedildi.'}});
      }
      if (r.url.path == '/api/today/sessions/42/done' && r.method == 'POST') {
        return ok({'result': {'message': 'Tamamlandı.'}});
      }
      if (r.url.path == '/api/today/rules' && r.method == 'PUT') {
        final body = jsonDecode(r.body) as Json;
        return ok(_sampleToday(rules: [
          {'id': 7, 'kind': body['kind'], 'card': body['card'] ?? '', 'value': body['value'], 'course': null},
        ]));
      }
      return http.Response('{"detail":"nope"}', 404);
    });
  });

  Widget wrap() => MaterialApp(
        theme: appTheme(AppColors.dark),
        home: const Scaffold(
          body: SingleChildScrollView(
            padding: EdgeInsets.all(16),
            child: TodayPanel(),
          ),
        ),
      );

  Future<void> pumpSettle(WidgetTester t) async {
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 50));
    }
  }

  testWidgets('renders all 4 card types in Turkish and English without overflow', (t) async {
    t.view.physicalSize = const Size(360, 1200);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);

    language.value = 'tr';
    await t.pumpWidget(wrap());
    await pumpSettle(t);

    expect(find.text('Bugün'), findsOneWidget);
    expect(find.textContaining('MBM203 Veri Yapıları finali yarın'), findsOneWidget);
    expect(find.text('Bugünkü çalışman'), findsOneWidget);
    expect(find.text('Sınavların için çalışma planı hazır'), findsOneWidget);
    expect(find.text('1 kart daha'), findsOneWidget);

    await t.tap(find.text('1 kart daha'));
    await pumpSettle(t);
    expect(find.textContaining('Digital Logic: 1 saat devamsızlık hakkın kaldı'), findsOneWidget);
    expect(find.textContaining('Çarşamba 13:00, Room 109'), findsOneWidget);

    language.value = 'en';
    await t.pumpWidget(const SizedBox());
    await t.pumpWidget(wrap());
    await pumpSettle(t);

    expect(find.text('Today'), findsOneWidget);
    expect(find.textContaining('MBM203 Veri Yapıları final tomorrow'), findsOneWidget);
    expect(find.text('Today\'s study'), findsOneWidget);
    expect(find.text('Study plan ready for your exams'), findsOneWidget);
    await t.tap(find.text('1 more card'));
    await pumpSettle(t);
    expect(find.textContaining('Digital Logic: 1 h of absence left'), findsOneWidget);
  });

  testWidgets('approve plan, finish session, and hide card send expected API requests with X-User-Id', (t) async {
    t.view.physicalSize = const Size(390, 1400);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);

    language.value = 'tr';
    await t.pumpWidget(wrap());
    await pumpSettle(t);

    // Approve plan
    await t.tap(find.text('Onayla'));
    await pumpSettle(t);
    final planReq = seen.whereType<http.Request>().firstWhere((r) => r.url.path == '/api/today/plan');
    expect(planReq.headers['X-User-Id'] ?? planReq.headers['x-user-id'], 'student-123');
    expect(jsonDecode(planReq.body), {'daily_minutes': 150, 'version': 'abc123def456'});
    expect(find.text('Plan kaydedildi.'), findsOneWidget);

    // Finish session
    await t.tap(find.text('Bitirdim'));
    await pumpSettle(t);
    final doneReq = seen.whereType<http.Request>().firstWhere((r) => r.url.path == '/api/today/sessions/42/done');
    expect(doneReq.headers['X-User-Id'] ?? doneReq.headers['x-user-id'], 'student-123');

    // Hide first card (exam:1)
    await t.tap(find.text('Bunu gösterme').first);
    await pumpSettle(t);
    final ruleReq = seen.whereType<http.Request>().firstWhere((r) => r.url.path == '/api/today/rules');
    expect(ruleReq.method, 'PUT');
    expect(ruleReq.headers['X-User-Id'] ?? ruleReq.headers['x-user-id'], 'student-123');
    expect(jsonDecode(ruleReq.body), {'kind': 'hide', 'card': 'exam:1'});
  });
}
