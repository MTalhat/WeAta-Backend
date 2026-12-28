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
  late Map<String, Object> replies; // to Lost & Found actions
  late bool staffList; // the server has the staff endpoint

  setUp(() {
    SharedPreferences.setMockInitialValues({'weata-lost-found-id': 'test-phone'}); // the owner of the recorded listings
    replies = {};
    staffList = true;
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
      if (path == 'lost-found/admin' && !staffList) return http.Response('{"detail":"no"}', 422);
      if (path.startsWith('lost-found') && r.method != 'GET') return ok(replies[path] ?? const <String, dynamic>{});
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
      if (icon == Icons.smart_toy_outlined) {
        for (final area in ['Dersler', 'Kulüpler', 'İşlemler', 'Kampüs']) {
          await t.drag(find.byType(ListView).first, const Offset(0, 9000), warnIfMissed: false);
          await settle(t);
          await t.tap(find.widgetWithText(ChoiceChip, area));
          await settle(t);
          await read();
        }
      }
      if (icon == Icons.search) {
        for (final view in ['Eşyamı Kaybettim', 'Eşya Buldum', 'İlanlarım (5)']) {
          await t.drag(find.byType(ListView).first, const Offset(0, 9000), warnIfMissed: false);
          await settle(t);
          await t.tap(find.text(view));
          await settle(t);
          await read();
        }
        await t.drag(find.byType(ListView).first, const Offset(0, 9000), warnIfMissed: false);
        await settle(t);
        await t.tap(find.text('Yetkili Girişi'));
        await settle(t);
        all.addAll(written(t));
        await t.enterText(find.byType(TextField).last, '1');
        await t.tap(find.text('Giriş yap'));
        await settle(t);
        expect(find.text('Tüm kayıp eşya ilanları'), findsOneWidget);
        expect(find.textContaining('Etkin eşleşme: 1'), findsOneWidget);
        expect(find.textContaining('%100 eşleşme · 0 mesaj'), findsWidgets);
        await read();
        Navigator.of(t.element(find.byType(ListView).first)).pop();
        await settle(t);
      }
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
      for (final (tile, inside) in [('Campus Agent', 'What exams are coming up?'), ('Clubs & Events', 'Request to join'), ('Exam Prep', 'Generate practice question')]) {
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

  String bodyOf(String path) => latin1.decode((seen.lastWhere((r) => r.url.path.endsWith(path)) as http.Request).bodyBytes);
  bool called(String path) => seen.any((r) => r.url.path.endsWith(path));

  testWidgets('matches show the drop-off place and can be rejected after confirming', (t) async {
    await start(t, height: 3000);
    await tab(t, Icons.search);
    expect(find.text('Matches (3)'), findsOneWidget);
    expect(find.text('Left at: Mühendislik B kapısı, güvenlik'), findsOneWidget);
    expect(find.text('Colour ✓'), findsWidgets);
    expect(find.text('verified_id_match'), findsNothing);
    await t.tap(find.text('Not my item').first);
    await settle(t);
    await t.tap(find.text('Cancel'));
    await settle(t);
    expect(called('/reject'), isFalse);
    await t.tap(find.text('Not my item').first);
    await settle(t);
    await t.tap(find.text('Yes, remove the match'));
    await settle(t);
    expect(called('/reject'), isTrue);
    await t.tap(find.text('Mark all as read'));
    await settle(t);
    expect(called('/notifications/read-all'), isTrue);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('the chat knows which messages are mine', (t) async {
    await start(t, height: 3000);
    await tab(t, Icons.search);
    await t.tap(find.descendant(of: find.byKey(const ValueKey('m1')), matching: find.text('Open chat')));
    await settle(t);
    final other = t.getTopLeft(find.text('Merhaba, kulaklık bende.')).dx, mine = t.getTopLeft(find.text('Yarın 12:00 uygun mu?')).dx;
    expect(mine, greaterThan(other + 40));
    expect(find.text('You are looking for this item'), findsOneWidget);
    await t.enterText(find.byType(TextField).last, 'Olur');
    await t.tap(find.byTooltip('Send message'));
    await settle(t);
    expect(jsonDecode(utf8.decode((seen.lastWhere((r) => r.method == 'POST') as http.Request).bodyBytes)), {'content': 'Olur'});
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('a lost listing needs a time and sends what the AI filled in', (t) async {
    replies['lost-found/extract-text'] = {
      'category': 'clothing', 'title': 'Bordo atkı', 'location_zone': 'kantin', 'building': 'mühendislik', // as the real model answers
      'attributes': {'primary_color': 'bordo', 'secondary_color': null, 'brand': null, 'material': 'örgü', 'size': null, 'distinctive_tags': ['püskül']},
    };
    await start(t, height: 1800);
    await tab(t, Icons.search);
    await t.tap(find.text('I lost something'));
    await settle(t);
    await t.enterText(find.byType(TextField).first, 'atkımı unuttum');
    await settle(t);
    await t.tap(find.text('Save and look for a match'), warnIfMissed: false);
    await settle(t);
    expect(called('/lost'), isFalse);
    await t.tap(find.text('Fill the form with AI'));
    await settle(t);
    expect(find.text('bordo'), findsOneWidget);
    await t.tap(find.text('Yesterday'));
    await settle(t);
    await t.tap(find.text('Save and look for a match'));
    await settle(t);
    final sent = jsonDecode(utf8.decode((seen.lastWhere((r) => r.url.path.endsWith('/lost')) as http.Request).bodyBytes)) as Json, now = DateTime.now();
    expect((sent['category'], sent['title'], sent['building'], sent['location_text'], sent['use_ai']), ('clothing', 'Bordo atkı', 'Mühendislik', 'kantin', false));
    expect(sent['attributes']['distinctive_tags'], ['püskül']);
    expect(DateTime.parse('${sent['event_time']}').toLocal(), DateTime(now.year, now.month, now.day - 1));
    expect(find.textContaining('saved privately'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('a private card never gives its text to the AI', (t) async {
    await start(t, height: 1800);
    await tab(t, Icons.search);
    await t.tap(find.text('I lost something'));
    await settle(t);
    await t.tap(find.text('Let the AI decide'));
    await settle(t);
    await t.tap(find.text('Student ID card (private)').last);
    await settle(t);
    expect(find.text('Fill the form with AI'), findsNothing);
    await t.enterText(find.byType(TextField).at(2), '4821');
    await t.tap(find.text('Today'));
    await settle(t);
    await t.tap(find.text('Save and look for a match'));
    await settle(t);
    final sent = jsonDecode(bodyOf('/lost')) as Json;
    expect((sent['use_ai'], sent['id_last4'], sent.containsKey('free_text')), (false, '4821', false));
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('a found item left somewhere needs the place, and its photo is always checked', (t) async {
    await start(t, height: 1800);
    await tab(t, Icons.search);
    await t.tap(find.text('I found something'));
    await settle(t);
    await t.tap(find.text('Photo of the found item or ID card'));
    await settle(t);
    await t.tap(find.text('I left it somewhere'));
    await settle(t);
    await t.tap(find.text('Save and look for a match'), warnIfMissed: false);
    await settle(t);
    expect(called('/found'), isFalse);
    await t.enterText(find.widgetWithText(TextField, 'e.g. Engineering gate B, security'), 'B gate');
    await settle(t);
    await t.tap(find.text('Save and look for a match'));
    await settle(t);
    final sent = bodyOf('/found');
    for (final (name, value) in [('custody_type', 'DROPPED_OFF'), ('dropoff_location', 'B gate'), ('use_ai', 'true')]) {
      expect(sent, contains('name="$name"\r\n\r\n$value'));
    }
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('an alert does not empty a half-filled form', (t) async {
    await start(t, height: 1800);
    await tab(t, Icons.search);
    await t.tap(find.text('I lost something'));
    await settle(t);
    await t.enterText(find.byType(TextField).first, 'atkımı unuttum');
    live.add({'type': 'lf_message', 'match_id': 1, 'message': {'sender_id': 'other-phone'}});
    await settle(t);
    expect(find.text('New message about your match'), findsOneWidget);
    expect(find.text('atkımı unuttum'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('delete asks first; a new message shows an alert', (t) async {
    await start(t, height: 3000);
    await tab(t, Icons.search);
    live.add({'type': 'lf_message', 'match_id': 99, 'message': {'sender_id': 'someone'}}); // not my match
    live.add({'type': 'lf_message', 'match_id': 1, 'message': {'sender_id': 'test-phone'}}); // my own
    await settle(t);
    expect(find.text('New message about your match'), findsNothing);
    live.add({'type': 'lf_message', 'match_id': 1, 'message': {'sender_id': 'other-phone'}});
    await settle(t);
    expect(find.text('New message about your match'), findsOneWidget);
    await t.tap(find.text('My listings (5)'));
    await settle(t);
    expect(find.text('Waiting for a match'), findsOneWidget); // only the keys have no match
    await t.tap(find.byTooltip('Delete listing').first);
    await settle(t);
    expect(seen.any((r) => r.method == 'DELETE'), isFalse);
    await t.tap(find.text('Yes, delete it'));
    await settle(t);
    expect(seen.any((r) => r.method == 'DELETE'), isTrue);
    await t.pumpWidget(const SizedBox());
  });

  Future<void> staff(WidgetTester t, String password) async {
    await start(t, height: 3200);
    await tab(t, Icons.search);
    await t.tap(find.text('Staff login'));
    await settle(t);
    await t.enterText(find.byType(TextField).last, password);
    await t.tap(find.text('Log in'));
    await settle(t);
  }

  testWidgets('staff see every listing, but only with the password', (t) async {
    await staff(t, '2');
    expect(find.text('Wrong password.'), findsOneWidget);
    expect(called('/admin'), isFalse);
    await t.enterText(find.byType(TextField).last, '1');
    await t.tap(find.text('Log in'));
    await settle(t);
    expect(find.text('All lost & found listings'), findsOneWidget);
    expect(find.text('All (12)'), findsOneWidget);
    expect(find.textContaining('Matched with:'), findsWidgets);
    await t.tap(find.textContaining('Returned (').last);
    await settle(t);
    expect(find.text('Name, ID number and photo are hidden.'), findsWidgets);
    await t.pumpWidget(const SizedBox());
  });

  testWidgets('a server without the staff list shows only the totals', (t) async {
    staffList = false;
    await staff(t, '1');
    expect(find.textContaining('only the totals are shown'), findsOneWidget);
    expect(find.textContaining('All ('), findsNothing);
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
