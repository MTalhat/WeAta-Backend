import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:weata/api.dart';
import 'package:weata/flow_bar.dart';
import 'package:weata/main.dart';
import 'package:weata/screens/campus_map.dart';
import 'package:weata/screens/scan.dart';
import 'package:weata/ui.dart';

final _pixel = base64Decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==');

class _NoTiles extends TileProvider {
  @override
  ImageProvider getImage(TileCoordinates coordinates, TileLayer options) => MemoryImage(_pixel);
}

/// Answers with recorded server replies, plus a tiny in-memory "my reports".
void main() {
  late List<Map<String, dynamic>> mine;
  late List<http.BaseRequest> seen;
  late StreamController<Json> live;
  late Map<String, dynamic>? seat; // session at LIB-02
  late String? seatOwner; // its token
  late List<Json> alerts;

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    language.value = 'en';
    mine = [];
    seen = [];
    live = StreamController<Json>.broadcast();
    liveEvents = (_) => live.stream;
    seat = null;
    seatOwner = null;
    alerts = [];
    mapTiles = _NoTiles.new;
    pickPhoto = (_) async => _pixel;
    httpClient = MockClient((r) async {
      seen.add(r);
      http.Response ok(Object body) => http.Response.bytes(utf8.encode(jsonEncode(body)), 200);
      final path = r.url.path.replaceFirst('/api/', '');
      if (path == 'complaints/snap') {
        mine = [
          {'id': 7, 'title': 'Işık yanmıyor', 'summary': 's', 'category': 'facility', 'severity': 3, 'priority': 7, 'priority_level': 'high', 'note': 'karanlık', 'image_path': null, 'building': 'CS Building', 'location_text': '39.9, 41.2', 'lat': 39.9005, 'lng': 41.2455, 'status': 'resolved', 'created_at': '2026-12-27T10:00:00+00:00'}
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
      if (path == 'tables/watch-alerts') {
        final now = alerts;
        alerts = [];
        return ok({'alerts': now});
      }
      if (path.startsWith('tables/LIB-02')) {
        final body = r.method == 'POST' ? jsonDecode(r.body) as Json : const <String, dynamic>{};
        http.Response no(int code, String text) => http.Response(jsonEncode({'detail': text}), code);
        if (path.endsWith('/checkin') || path.endsWith('/reclaim')) {
          if (body['qr_code'] != 'good') return no(403, 'Invalid QR code');
          if (path.endsWith('/checkin') && seat != null) return no(409, 'Table is already occupied.');
          if (path.endsWith('/reclaim') && body['confirm'] != true) return no(400, 'confirm');
          seatOwner = 'tok${seen.length}';
          seat = {'status': 'focus', 'duration_min': body['duration_min'], 'ends_at': DateTime.now().toUtc().add(const Duration(minutes: 25)).toIso8601String(), 'course_tag': body['course_tag'], 'collab_enabled': false};
          return ok({'session_token': seatOwner});
        }
        if (path.endsWith('/action')) {
          if (body['session_token'] != seatOwner) return no(403, 'Invalid session token');
          if (body['action'] == 'leave') seat = seatOwner = null;
          return ok({});
        }
        return ok({
          'table': {'id': 'LIB-02', 'label': 'Desk 2', 'building': 'Central Library', 'floor': 2, 'zone': 'library', 'occupied': seat != null, 'session': seat, 'is_watching': false, 'is_owner': seat != null && r.headers['X-Session-Token'] == seatOwner},
          'pings': <Json>[],
        });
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
    final place = find.descendant(of: find.byType(FlowBar), matching: find.byIcon(icon));
    for (var i = 0; i < 3; i++) {
      await t.pump(const Duration(milliseconds: 500)); // the opening nudge
    }
    for (var i = 0; i < 9 && place.evaluate().isEmpty; i++) {
      await t.tap(find.byTooltip(tr('More features')));
      await t.pump();
      await t.pump(const Duration(milliseconds: 400));
    }
    await t.tap(place);
    for (var i = 0; i < 4; i++) {
      await t.pump(const Duration(milliseconds: 60));
    }
  }

  Future<void> settle(WidgetTester t) async {
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 100));
    }
  }

  Future<void> scrollThrough(WidgetTester t) async {
    for (var i = 0; i < 12; i++) {
      await t.drag(find.byType(ListView).first, const Offset(0, -500), warnIfMissed: false);
      await t.pump(const Duration(milliseconds: 300));
    }
  }

  for (final (scale, mode) in [(1.0, Brightness.light), (1.4, Brightness.dark)]) {
    testWidgets('every tab renders without overflow at text scale $scale in ${mode.name} mode', (t) async {
      t.platformDispatcher.platformBrightnessTestValue = mode;
      await start(t, textScale: scale);
      expect(find.text('Campus Agent'), findsOneWidget);
      expect(Theme.of(t.element(find.byType(Scaffold))).brightness, mode);
      final active = t.widget<Icon>(find.byIcon(Icons.home_outlined)).color;
      expect(active, mode == Brightness.light ? Brand.goldBright : Brand.ink);
      await scrollThrough(t);
      for (final (icon, text) in [
        (Icons.menu_book_outlined, 'Library & Campus Seats'),
        (Icons.groups_outlined, 'Measure with a photo'),
        (Icons.search, 'Lost & Found'),
        (Icons.report_problem_outlined, 'Campus Reports'),
        (Icons.school_outlined, 'Study Assistant'),
      ]) {
        await tab(t, icon);
        expect(find.text(text), findsWidgets);
        expect(find.textContaining('could not'), findsNothing);
        await scrollThrough(t);
      }
      await t.pumpWidget(const SizedBox());
    });
  }

  /// Everything written on the screen, including hints and tooltips.
  Set<String> written(WidgetTester t) => {
        for (final w in t.allWidgets) ...[
          if (w is Text && w.data != null) w.data!,
          if (w is TextField && w.decoration?.hintText != null) w.decoration!.hintText!,
          if (w is Tooltip && w.message != null) w.message!,
        ]
      };

  testWidgets('Turkish is the default and no screen leaves a known text in English', (t) async {
    language.value = 'tr';
    await start(t, textScale: 1.3, height: 900);
    final all = <String>{};
    Future<void> read() async {
      for (var i = 0; i < 12; i++) {
        all.addAll(written(t));
        await t.drag(find.byType(ListView).first, const Offset(0, -500), warnIfMissed: false);
        await t.pump(const Duration(milliseconds: 300));
      }
    }

    expect(find.text('Ana Sayfa'), findsOneWidget);
    await read();
    for (final icon in [Icons.smart_toy_outlined, Icons.menu_book_outlined, Icons.report_problem_outlined, Icons.groups_outlined, Icons.school_outlined, Icons.search, Icons.quiz_outlined, Icons.diversity_3_outlined, Icons.settings_outlined]) {
      await tab(t, icon);
      await settle(t);
      await read();
      if (icon == Icons.report_problem_outlined) {
        await t.drag(find.byType(ListView).first, const Offset(0, 6000), warnIfMissed: false);
        await settle(t);
        await t.tap(find.text('Yönetim'));
        await settle(t);
        await read();
      }
    }
    final left = all.where((x) => tr(x) != x && x != 'English').toList();
    if (Platform.environment['AUDIT'] != null) debugPrint(all.join('\n@@'), wrapWidth: 100000);
    expect(left, isEmpty);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('settings switch the language and keep it', (t) async {
    language.value = 'tr';
    await start(t);
    await tab(t, Icons.settings_outlined);
    expect(find.text('Dil'), findsOneWidget);
    await t.tap(find.text('English'));
    await settle(t);
    expect(find.text('Language'), findsOneWidget);
    expect(find.text('Board'), findsOneWidget);
    language.value = 'tr';
    await loadLanguage();
    expect(language.value, 'en');
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('home stays in the middle while the other two places flow', (t) async {
    await start(t);
    await t.pump(const Duration(seconds: 1));
    await t.pump(const Duration(seconds: 1));
    final bar = find.byType(FlowBar);
    List<IconData> places() => [
          for (final w in t.widgetList<Icon>(find.descendant(of: bar, matching: find.byType(Icon))))
            if (w.icon != Icons.chevron_left && w.icon != Icons.chevron_right) w.icon!
        ];
    final home = find.descendant(of: bar, matching: find.byIcon(Icons.home_outlined));
    expect(t.getCenter(home).dx, moreOrLessEquals(t.getCenter(bar).dx, epsilon: 1));
    expect(places().toSet(), {Icons.home_outlined, Icons.smart_toy_outlined, Icons.menu_book_outlined});
    final before = t.getCenter(home);
    await t.fling(bar, const Offset(-90, 0), 900);
    await t.pump();
    await t.pump(const Duration(milliseconds: 500));
    expect(places().length, 3);
    expect(places(), isNot(contains(Icons.smart_toy_outlined)));
    expect(t.getCenter(home), before);
    await t.pumpWidget(const SizedBox());
  });

  for (final mode in Brightness.values) {
    testWidgets('agent, clubs and exam prep render in ${mode.name} mode', (t) async {
      t.platformDispatcher.platformBrightnessTestValue = mode;
      for (final (tile, inside) in [('Campus Agent', "Today's classes"), ('Clubs & Events', 'Request to join'), ('Exam Prep', 'Generate practice question')]) {
        await start(t, textScale: 1.2, height: 1100);
        await t.tap(find.text(tile));
        for (var i = 0; i < 5; i++) {
          await t.pump(const Duration(milliseconds: 80));
        }
        expect(find.text(inside), findsWidgets);
        await scrollThrough(t);
        await t.pumpWidget(const SizedBox());
      }
    });
  }

  testWidgets('send a report, see its history and reopen it', (t) async {
    await start(t, height: 1600);
    await tab(t, Icons.report_problem_outlined);
    expect(find.text('You have not sent a report yet.'), findsOneWidget);
    Future<void> settle() async {
      for (var i = 0; i < 8; i++) {
        await t.pump(const Duration(milliseconds: 100));
      }
    }

    Future<void> trySend() async {
      await t.tap(find.text('Send Report'), warnIfMissed: false);
      await settle();
    }

    bool sent() => seen.any((r) => r.url.path.endsWith('/snap'));

    // Nothing is sent without both a photo and a point.
    await t.enterText(find.byType(TextField).last, 'karanlık');
    await trySend();
    expect(sent(), isFalse);
    await t.tap(find.text('Add a photo (required)'));
    await settle();
    await trySend();
    expect(sent(), isFalse);

    await t.tap(find.text('Choose location on map'));
    await settle();
    await t.tap(find.text('Use this location'), warnIfMissed: false); // disabled until a point is chosen
    await settle();
    expect(find.text('Where is the problem?'), findsOneWidget);
    await t.tapAt(t.getCenter(find.byType(FlutterMap)));
    await settle();
    expect(find.byIcon(Icons.location_on), findsOneWidget);
    await t.tap(find.text('Use this location'));
    await settle();
    expect(find.text('Where is the problem?'), findsNothing);
    expect(find.textContaining('Near '), findsOneWidget);
    await trySend();
    final fields = latin1.decode((seen.singleWhere((r) => r.url.path.endsWith('/snap')) as http.Request).bodyBytes);
    expect(fields, contains('name="lat"\r\n\r\n39.9'));
    expect(fields, contains('name="lng"\r\n\r\n41.24'));
    expect(fields, contains('filename="photo.jpg"'));
    expect(find.text('Report sent. Priority 7/10'), findsOneWidget);
    expect(find.text('Işık yanmıyor'), findsNothing); // the title is not shown
    expect(find.text('Choose location on map'), findsOneWidget); // the form is empty again
    final ids = seen.where((r) => r.url.path.contains('/complaints') && !r.url.path.endsWith('/places')).map((r) => r.headers['X-User-Id'] ?? r.headers['x-user-id']).toSet();
    expect(find.text('Priority 7/10 · High'), findsOneWidget);
    expect(ids.length, 1);
    expect(ids.single, hasLength(32));

    await t.tap(find.text('karanlık'));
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
    await t.tap(find.text('Show on map')); // only the issue that has a point
    for (var i = 0; i < 8; i++) {
      await t.pump(const Duration(milliseconds: 100));
    }
    expect(find.byIcon(Icons.location_on), findsOneWidget);
    expect(find.text('Use this location'), findsNothing);
    await t.pumpWidget(const SizedBox());
  });

  test('desk stickers are read, anything else is ignored', () {
    expect(parseSeatQr('http://172.16.0.2:8000/t/lib-01?zone=library&code=aB_3-x'), (table: 'LIB-01', code: 'aB_3-x'));
    for (final bad in ['', 'LIB-01', 'https://example.com', 'http://x/t/LIB-01', 'http://x/t/LIB-01?code=', 'http://x/t/../admin?code=1', 'http://x/t/%20?code=1']) {
      expect(parseSeatQr(bad), isNull, reason: bad);
    }
  });

  testWidgets('scan a desk, take it, finish it', (t) async {
    scanSeat = (_, {expected}) async => (table: 'LIB-02', code: 'good');
    await start(t, height: 1400);
    await tab(t, Icons.menu_book_outlined);
    await t.tap(find.text('Scan desk QR'));
    await settle(t);
    await t.tap(find.text('Start timer & take desk'));
    await settle(t);
    expect(find.text('Finish'), findsOneWidget);
    expect(await seatToken('LIB-02'), seatOwner);
    await t.tap(find.text('Finish'));
    await settle(t);
    expect(find.text('Start timer & take desk'), findsOneWidget);
    expect(await seatToken('LIB-02'), isNull);
    await t.tap(find.text('Back to seats'));
    await settle(t);
    expect(find.text('Library & Campus Seats'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('a taken desk has no controls and is reclaimed only after confirming', (t) async {
    var code = 'old';
    scanSeat = (_, {expected}) async => (table: 'LIB-02', code: code);
    seatOwner = 'other';
    seat = {'status': 'focus', 'duration_min': 25, 'ends_at': DateTime.now().toUtc().add(const Duration(minutes: 9)).toIso8601String(), 'course_tag': 'X', 'collab_enabled': false};
    await start(t, height: 1400);
    await tab(t, Icons.menu_book_outlined);
    await t.tap(find.text('Scan desk QR'));
    await settle(t);
    expect(find.text('Finish'), findsNothing);
    await t.tap(find.text('Reclaim desk'));
    await settle(t);
    await t.tap(find.text('Cancel'));
    await settle(t);
    expect(seatOwner, 'other');
    await t.tap(find.text('Reclaim desk'));
    await settle(t);
    await t.tap(find.text('Yes, take it'));
    await settle(t);
    expect(find.text('Invalid QR code'), findsOneWidget); // wrong sticker: the next try scans again
    code = 'good';
    await t.tap(find.text('Scan QR & reclaim'));
    await settle(t);
    await t.tap(find.text('Yes, take it'));
    await settle(t);
    expect(find.text('Finish'), findsOneWidget);
    // Someone else reclaims it: the live event takes the controls away.
    seatOwner = 'third';
    live.add({'type': 'table_updated', 'table_id': 'LIB-02'});
    await settle(t);
    expect(find.text('Finish'), findsNothing);
    expect(await seatToken('LIB-02'), isNull);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('a connection error disappears once the server answers again', (t) async {
    final working = httpClient;
    httpClient = MockClient((_) async => throw http.ClientException('closed'));
    await start(t);
    await tab(t, Icons.menu_book_outlined);
    expect(find.textContaining('Could not reach'), findsOneWidget);
    httpClient = working;
    live.add({'type': 'table_updated'});
    await settle(t);
    expect(find.textContaining('Could not reach'), findsNothing);
    expect(find.text('LIB-01'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('a freed desk shows an alert', (t) async {
    await start(t);
    await tab(t, Icons.menu_book_outlined);
    expect(find.text('All floors'), findsOneWidget); // the sample data has a ground floor (0)
    alerts = [{'id': 1, 'table_id': 'LIB-02', 'label': 'Desk 2', 'building': 'Central Library'}];
    live.add({'type': 'seat_opened', 'table_id': 'LIB-02'});
    await settle(t);
    expect(find.text('LIB-02 is free now'), findsOneWidget);
    await t.tap(find.text('Close'));
    await t.pump();
    expect(find.text('LIB-02 is free now'), findsNothing);
    await t.pumpWidget(const SizedBox());
  });
}
