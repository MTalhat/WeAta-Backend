import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:weata/api.dart';
import 'package:weata/screens/agent.dart';
import 'package:weata/screens/agent_chat.dart';
import 'package:weata/ui.dart';

/// A small copy of the server: cards change only through approve and cancel.
void main() {
  late Map<String, Json> cards;
  late List<(String, String, dynamic)> calls; // method, path, body
  late List<String> opened;
  late List<Json> answer; // lines of the next streamed reply
  late Map<String, Json> replies;
  Completer<void>? hold; // keeps the reply back
  StreamController<List<int>>? line; // sends a reply piece by piece
  late List<Json> memory; // what the server keeps
  late bool remembers;

  Json message(String id, {String body = 'Merhaba hocam, görüşebilir miyiz?', String status = 'pending'}) {
    final payload = {'recipient': 'Danışman', 'subject': 'Görüşme', 'body': body};
    return {'id': id, 'kind': 'message', 'title': 'Send message to Danışman', 'status': status, 'details': {'To': 'Danışman', 'Subject': 'Görüşme', 'Message': body}, 'payload': payload, 'result': null};
  }

  Json document() => {'id': 'd1', 'kind': 'document', 'title': 'Issue transcript', 'status': 'pending', 'details': {'Document': 'transcript', 'Language': 'Turkish'}, 'payload': <String, dynamic>{}, 'result': null};
  List<Json> says(String text, [List<Json> actions = const []]) => [
        {'type': 'status', 'text': 'Sorunu inceliyorum…'},
        {'type': 'delta', 'text': text},
        {'type': 'answer', 'reply': text, 'actions': actions},
      ];
  Json prepared(Json card, {List<String> superseded = const []}) => {'tool': 'prepare_${card['kind']}', 'ok': true, 'needs_approval': true, 'action': card, 'superseded': superseded};

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    language.value = 'en';
    agentChat = AgentChat();
    cards = {};
    calls = [];
    opened = [];
    answer = [];
    replies = {};
    hold = null;
    line = null;
    memory = [];
    remembers = true;
    openLink = (url) async => opened.add(url);
    httpClient = MockClient.streaming((r, bytes) async {
      final text = await bytes.bytesToString(), path = r.url.path.replaceFirst('/api/agent/', '').replaceFirst('/api/', '');
      final body = text.isEmpty ? null : jsonDecode(text);
      calls.add((r.method, path, body));
      http.StreamedResponse send(Object o, [int code = 200]) => http.StreamedResponse(Stream.value(utf8.encode(o is String ? o : jsonEncode(o))), code);
      if (path == 'actions') return send({'provider': null, 'actions': cards.values.toList()});
      if (path == 'memory' || path.startsWith('memory/')) {
        expect(r.headers['X-User-Id'], isNotEmpty); // without it everyone would share one memory
        if (r.method == 'PUT') remembers = body['enabled'] as bool;
        if (r.method == 'DELETE') {
          final before = memory.length;
          memory = [for (final m in memory) if (path != 'memory' && path != 'memory/${m['id']}') m];
          if (path != 'memory' && memory.length == before) return send({'detail': 'gone'}, 404);
        }
        return send({'enabled': remembers, 'records': memory, 'limit': 24, 'full': false});
      }
      if (path == 'chat/stream' && line != null) return http.StreamedResponse(line!.stream, 200);
      if (path == 'chat/stream') {
        await hold?.future;
        for (final e in answer.where((e) => e['type'] == 'answer')) {
          for (final a in listOf(e['actions'])) {
            if (a['action'] is Json) cards['${a['action']['id']}'] = a['action'] as Json;
          }
        }
        return send(answer.map((e) => '${jsonEncode(e)}\n').join());
      }
      if (replies[path] case final reply?) return send(reply);
      final id = path.split('/')[1];
      if (path.endsWith('/message')) {
        cards[id] = {...message(id, body: '${body['body']}'), 'payload': body};
        return send(cards[id]!);
      }
      if (cards[id]!['status'] != 'pending') return send({'detail': 'This action is already ${cards[id]!['status']}.'}, 409);
      cards[id] = {
        ...cards[id]!,
        'status': path.endsWith('/approve') ? 'done' : 'cancelled',
        'result': path.endsWith('/approve') ? {'message': 'Ready.', if (id == 'd1') 'url': '/api/agent/documents/tok'} : null,
      };
      return send(cards[id]!);
    });
  });

  final pages = <String>[];
  Future<void> settle(WidgetTester t) async {
    for (var i = 0; i < 6; i++) {
      await t.runAsync(() => Future<void>.delayed(Duration.zero)); // the end of a stream is not seen by the test clock
      await t.pump(const Duration(milliseconds: 100));
    }
  }

  Future<void> start(WidgetTester t) async {
    pages.clear();
    t.view.physicalSize = const Size(380, 2200);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    await t.pumpWidget(MaterialApp(theme: appTheme(AppColors.light), home: Scaffold(body: AgentScreen(onOpen: pages.add))));
    await settle(t);
  }

  Future<void> ask(WidgetTester t, String text) async {
    await t.enterText(find.byType(TextField).last, text);
    await t.tap(find.byTooltip('Send message'));
    await settle(t);
  }

  testWidgets('a message can be corrected, and what is on the screen is what gets approved', (t) async {
    await start(t);
    answer = says('Taslak hazır.', [prepared(message('m1'))]);
    await ask(t, 'Danışmanıma yaz');
    await t.enterText(find.widgetWithText(TextField, 'Merhaba hocam, görüşebilir miyiz?'), 'kısa');
    await settle(t);
    await t.tap(find.text('Approve'), warnIfMissed: false);
    await settle(t);
    expect(cards['m1']!['status'], 'pending'); // too short
    await t.enterText(find.widgetWithText(TextField, 'kısa'), 'Yarın 10:00 uygun mu hocam?');
    await settle(t);
    await t.tap(find.text('Approve'));
    await settle(t);
    expect(calls.where((c) => c.$1 != 'GET').skip(1).map((c) => c.$2), ['actions/m1/message', 'actions/m1/approve']);
    expect(cards['m1']!['payload'], {'recipient': 'Danışman', 'subject': 'Görüşme', 'body': 'Yarın 10:00 uygun mu hocam?'});
    expect(find.text('done'), findsOneWidget); // the card in the chat shows the new state
    expect(find.text('Approve'), findsNothing);
  });

  testWidgets('a corrected card moves to the last answer and shows the new text', (t) async {
    await start(t);
    answer = says('Taslak hazır.', [prepared(message('m1'))]);
    await ask(t, 'Danışmanıma yaz');
    answer = says('Düzelttim.', [prepared(message('m2', body: 'Yarın 14:00 uygun mu hocam?'), superseded: ['m1'])]);
    cards['m1'] = message('m1', status: 'cancelled');
    await ask(t, 'Saati 14 yap');
    expect(find.text('Approve'), findsOneWidget);
    expect(find.text('Yarın 14:00 uygun mu hocam?'), findsOneWidget);
    expect(find.text('Merhaba hocam, görüşebilir miyiz?'), findsNothing);
    final sent = calls.lastWhere((c) => c.$2 == 'chat/stream').$3 as Json;
    expect((sent['message'], sent['history'].length, sent['language']), ('Saati 14 yap', 2, 'en'));
  });

  testWidgets('a waiting card from elsewhere is approved and its document opens', (t) async {
    cards['d1'] = document();
    await start(t);
    expect(find.text('Pending approvals (1)'), findsOneWidget);
    await t.tap(find.text('Approve'));
    await settle(t);
    expect(find.text('Pending approvals (1)'), findsNothing);
    await t.tap(find.text('Open the document')); // still there after the decision
    expect(opened, ['$apiUrl/api/agent/documents/tok']);
  });

  testWidgets('a card that was decided elsewhere says so', (t) async {
    cards['d1'] = document();
    await start(t);
    cards['d1'] = {...document(), 'status': 'cancelled'};
    await t.tap(find.text('Approve'));
    await settle(t);
    expect(find.text('This action is already cancelled.'), findsOneWidget);
    expect(find.text('Approve'), findsNothing);
  });

  testWidgets('a slide question is asked and checked inside the chat', (t) async {
    await start(t);
    answer = says('CS201 · 3. haftadan bir soru hazırlayabilirim.', [{'tool': 'exam_question', 'ok': true, 'data': {'week': 3, 'course': 'CS201'}}]);
    replies.addAll({
      'exam-prep/courses/CS201/questions': {'question': {'id': 5, 'question': 'Yığın nasıl çalışır?', 'options': ['FIFO', 'LIFO']}},
      'exam-prep/questions/5/answer': {'correct': false, 'answer': 1, 'explanation': 'Son giren ilk çıkar.', 'source': {'file': 'w3.pdf', 'page': 2, 'quote': 'LIFO'}},
    });
    await ask(t, '3. haftadan soru sor');
    await t.tap(find.text('Generate practice question'));
    await settle(t);
    await t.tap(find.text('A. FIFO'));
    await settle(t);
    expect(find.text('Not quite. Son giren ilk çıkar.'), findsOneWidget);
    expect(find.textContaining('w3.pdf'), findsOneWidget);
    expect(calls.last.$3, {'choice': 0});
  });

  testWidgets('a requested page opens by itself and stays reachable', (t) async {
    await start(t);
    answer = says('Kütüphane ekranını açıyorum.', [{'tool': 'open_page', 'ok': true, 'page': 'library'}]);
    await ask(t, 'Kütüphaneyi aç');
    expect(pages, ['library']);
    await t.tap(find.text('Go to Library'));
    expect(pages, ['library', 'library']);
  });

  testWidgets('an answer that arrives while another tab is open is not lost', (t) async {
    await start(t);
    hold = Completer<void>();
    answer = says('Bugün ders yok.');
    await ask(t, 'Bugün ders var mı?');
    await t.pumpWidget(const SizedBox()); // another tab
    hold!.complete();
    await settle(t);
    await start(t);
    expect(find.textContaining('Bugün ders yok.', findRichText: true), findsOneWidget);
    expect(pages, isEmpty);
  });

  testWidgets('errors appear after the question, long tables open on request', (t) async {
    await start(t);
    answer = [{'type': 'error', 'text': 'Model bağlantısı kurulamadı. Hızlı işlemleri kullanabilirsin.'}];
    await ask(t, 'Selam');
    final problem = find.text('The AI is not answering now. Try again later.');
    expect(t.getTopLeft(problem).dy, greaterThan(t.getTopLeft(find.text('Selam')).dy));
    replies['run'] = {'tool': 'my_transcript', 'ok': true, 'title': 'Transcript', 'columns': ['Semester', 'Code'], 'rows': [for (var i = 0; i < 20; i++) [1, 'CS$i']], 'note': ''};
    // A ready question still brings its record while the AI is down.
    const question = 'What is my GPA?';
    await t.tap(find.text('Courses'));
    await settle(t);
    await t.ensureVisible(find.text(question));
    await settle(t);
    await t.tap(find.text(question));
    await settle(t);
    expect(problem, findsNothing);
    expect(calls.lastWhere((c) => c.$2 == 'run').$3, {'tool': 'my_transcript', 'args': <String, dynamic>{}});
    expect(find.textContaining('here is the record itself', findRichText: true), findsOneWidget);
    expect(find.text('Semester: 1 · Code: CS19'), findsNothing);
    await t.tap(find.text('Show all (20)'));
    await settle(t);
    expect(find.text('Semester: 1 · Code: CS19'), findsOneWidget);
  });

  testWidgets('an area shows only its own questions, and a tap asks one', (t) async {
    await start(t);
    expect(find.text('What exams are coming up?'), findsOneWidget); // exams come first
    await t.tap(find.text('Campus'));
    await settle(t);
    expect(find.text('What exams are coming up?'), findsNothing);
    answer = says('3 masa boş.');
    await t.tap(find.text('Is there a free desk in the library?'));
    await settle(t);
    expect((calls.lastWhere((c) => c.$2 == 'chat/stream').$3 as Json)['message'], 'Is there a free desk in the library?');
    expect(calls.where((c) => c.$2 == 'run'), isEmpty); // the AI answered
    expect(find.text('How long is the cafeteria queue?'), findsNothing);
    await t.ensureVisible(find.text('Campus')); // the areas are still there during the chat, in a row that scrolls
    await settle(t);
    await t.tap(find.text('Campus'));
    await settle(t);
    expect(find.text('How long is the cafeteria queue?'), findsOneWidget);
  });

  void push(Json e) => line!.add(utf8.encode('${jsonEncode(e)}\n'));

  testWidgets('the answer does not wait for the memory, which can be deleted under it', (t) async {
    await start(t);
    line = StreamController<List<int>>();
    await ask(t, 'Akşamları daha iyi çalışıyorum');
    says('Güzel, not ettim.').forEach(push);
    await settle(t);
    expect(agentChat.busy, isFalse); // the line is still open
    expect(find.textContaining('Güzel, not ettim.', findRichText: true), findsOneWidget);
    expect(find.textContaining('Remembered'), findsNothing);

    memory = [{'id': 4, 'kind': 'tercih', 'text': 'Akşamları daha iyi çalışıyorum.', 'source': 'x', 'created_at': '2026-12-28T10:00:00+00:00'}];
    push({'type': 'memory', 'records': [{'id': 4, 'kind': 'tercih', 'text': 'Akşamları daha iyi çalışıyorum.'}]});
    await t.runAsync(() => line!.close());
    await settle(t);
    expect(find.text('Remembered: Akşamları daha iyi çalışıyorum.'), findsOneWidget);
    await t.tap(find.text('Delete'));
    await settle(t);
    expect(calls.map((c) => '${c.$1} ${c.$2}'), contains('DELETE memory/4'));
    expect(memory, isEmpty);
    expect(find.textContaining('Remembered'), findsNothing);
  });

  testWidgets('a connection lost after the answer does not take the answer away', (t) async {
    await start(t);
    line = StreamController<List<int>>();
    await ask(t, 'Akşamları daha iyi çalışıyorum');
    says('Güzel, not ettim.').forEach(push);
    await settle(t);
    line!.addError(http.ClientException('lost'));
    await t.runAsync(() => line!.close());
    await settle(t);
    expect(find.textContaining('Güzel, not ettim.', findRichText: true), findsOneWidget);
    expect(agentChat.error, isNull);

    line = StreamController<List<int>>(); // lost before the answer: the student is told
    await ask(t, 'Bir daha');
    line!.addError(http.ClientException('lost'));
    await t.runAsync(() => line!.close());
    await settle(t);
    expect(agentChat.busy, isFalse);
    expect(agentChat.error, isNotNull);
  });

  testWidgets('the memory panel and the lines in the chat stay the same', (t) async {
    await start(t);
    answer = [
      ...says('Tamam.'),
      {'type': 'memory', 'records': [for (final i in [1, 2]) {'id': i, 'kind': 'hedef', 'text': 'Hedef $i'}]},
    ];
    memory = [for (final i in [2, 1]) {'id': i, 'kind': 'hedef', 'text': 'Hedef $i', 'source': 'x', 'created_at': '2026-12-28T10:00:00+00:00'}];
    await ask(t, 'iki hedefim var');
    expect(find.textContaining('Remembered'), findsNWidgets(2));
    expect(find.text('On · 2 items'), findsOneWidget); // the panel saw the new records

    await t.tap(find.text('How does it know me?'));
    await settle(t);
    await t.tap(find.byTooltip('Delete record').first);
    await settle(t);
    expect(find.text('Remembered: Hedef 2'), findsNothing);
    expect(find.text('Remembered: Hedef 1'), findsOneWidget);

    memory = []; // deleted on another device: the line just goes
    await t.tap(find.text('Delete'));
    await settle(t);
    expect(find.textContaining('Remembered'), findsNothing);
    expect(find.text('On · 0 items'), findsOneWidget);
  });
}
