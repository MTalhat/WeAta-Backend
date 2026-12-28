import 'dart:async';

import 'package:flutter/foundation.dart';

import '../api.dart';
import '../l10n.dart';
import 'agent_questions.dart';

class ChatMessage {
  ChatMessage(this.role, this.text, [this.results = const []]);
  final String role, text;
  List<Json> results;

  /// What the assistant saved about the student from this turn.
  final remembered = <Json>[];
}

String? cardId(Json result) => result['action'] is Json ? '${result['action']['id']}' : null;

/// The conversation with the assistant. It lives outside the screen, so an answer still arrives
/// when the student looks at another tab meanwhile.
class AgentChat extends ChangeNotifier {
  final messages = <ChatMessage>[];

  /// Approval cards as the server last described them, by id. Messages only point to them.
  Map<String, Json> cards = {};

  /// Waiting cards that no message shows, for example from another screen. They stay after the decision.
  final loose = <String>{};

  /// Edited but not yet approved messages, and the last problem of a card, by card id.
  final drafts = <String, Json>{}, problems = <String, String>{};

  bool busy = false;
  String status = '', partial = '';
  String? error;
  int _round = 0;

  /// Goes up when a record was saved or deleted in the chat, so the memory panel can reload.
  int memoryVersion = 0;

  Set<String> get _shown => {for (final m in messages) for (final r in m.results) ?cardId(r)};
  List<Json> get looseCards => [for (final id in loose) ?cards[id]];

  Future<void> sync() async {
    final round = ++_round, asked = _shown;
    final d = await api('/api/agent/actions?ids=${asked.take(200).join(',')}');
    if (round != _round) return; // a newer check is on its way
    cards = {for (final a in listOf(d['actions'])) '${a['id']}': a};
    for (final m in messages) {
      m.results = [for (final r in m.results) if (!asked.contains(cardId(r)) || cards.containsKey(cardId(r))) r];
    }
    loose
      ..addAll([for (final a in cards.values) if (a['status'] == 'pending') '${a['id']}'])
      ..removeAll(_shown);
    notifyListeners();
  }

  /// Deletes one saved record from the line under its answer.
  Future<void> forget(Json r) async {
    r.remove('problem');
    try {
      await api('/api/memory/${r['id']}', method: 'DELETE');
    } on ApiError catch (e) {
      if (e.status != 404) { // 404: already deleted, or replaced by a newer record
        r['problem'] = 'Could not save the change. Please try again.';
        notifyListeners();
        return;
      }
    }
    for (final m in messages) {
      m.remembered.removeWhere((x) => x['id'] == r['id']);
    }
    memoryVersion++;
    notifyListeners();
  }

  /// The student changed the memory in the panel: records that are gone or off leave the chat too.
  void keepMemory(Json d) {
    final kept = {if (truthy(d['enabled'])) for (final r in listOf(d['records'])) r['id']};
    for (final m in messages) {
      m.remembered.removeWhere((r) => !kept.contains(r['id']));
    }
    notifyListeners();
  }

  /// Runs one question. Returns the page the student asked to open, if any.
  Future<String?> _turn(String question, Future<ChatMessage> Function() answer) async {
    if (busy) return null;
    busy = true;
    error = null;
    messages.add(ChatMessage('user', question));
    notifyListeners();
    ChatMessage? reply;
    try {
      reply = await answer();
      // A corrected card moves to the latest answer and a replaced one goes, so each has one approve button.
      final moved = {for (final r in reply.results) ...[?cardId(r), ...?(r['superseded'] as List?)?.map((x) => '$x')]};
      for (final m in messages) {
        m.results = [for (final r in m.results) if (!moved.contains(cardId(r))) r];
      }
      for (final r in reply.results) {
        if (cardId(r) case final id?) {
          cards[id] = r['action'] as Json;
          drafts.remove(id);
          problems.remove(id);
        }
      }
      loose.removeAll(moved);
      messages.add(reply);
    } on ApiError catch (e) {
      error = e.message;
    }
    busy = false;
    status = partial = '';
    notifyListeners();
    try {
      await sync();
    } on ApiError {
      // The next refresh tries again.
    }
    return reply?.results.where((r) => r['tool'] == 'open_page').map((r) => '${r['page']}').firstOrNull;
  }

  /// [ready] is set for a ready question, which can be answered without the AI if it is down.
  Future<String?> ask(String text, [Question? ready]) {
    final said = [for (final m in messages) if (m.text.isNotEmpty) {'role': m.role, 'content': m.text}];
    return _turn(text, () async {
      final body = {'message': text, 'history': said.skip(said.length > 10 ? said.length - 10 : 0).toList(), 'language': language.value};
      final answered = Completer<ChatMessage?>();
      var failed = false;
      Future<void> read() async {
        ChatMessage? answer;
        try {
          await for (final e in apiLines('/api/agent/chat/stream', body)) {
            switch (e['type']) {
              case 'error':
                failed = true;
              case 'status':
                status = '${e['text'] ?? (truthy(e['ok']) ? 'Checking your records…' : 'Verifying the result…')}';
              case 'delta':
                partial += '${e['text']}';
              case 'answer':
                final reply = '${e['reply'] ?? ''}'.trim();
                answer = ChatMessage('assistant', reply.isEmpty ? tr('Done — check the cards below.') : reply, [for (final r in listOf(e['actions'])) if (truthy(r['ok'])) r]);
                answered.complete(answer);
              case 'memory':
                answer?.remembered.addAll(listOf(e['records']));
                memoryVersion++;
            }
            notifyListeners();
          }
          if (!answered.isCompleted) answered.complete(null);
        } catch (e) {
          // Once the answer is here, a lost connection only means that no memory line appears.
          if (!answered.isCompleted) answered.completeError(e is ApiError ? e : ApiError('The answer was cut off. Check the waiting cards and ask again.'));
        }
      }

      // The server keeps the line open after the answer, while it decides what to remember.
      // The student does not wait for that.
      unawaited(read());
      final answer = await answered.future;
      if (answer != null) return answer;
      if (!failed) throw ApiError('The answer was cut off. Check the waiting cards and ask again.');
      // The server reports this only when it has done nothing, so running the tool cannot repeat an action.
      if (ready?.tool case final tool?) return _runTool(tool, ready!.args, tr('The AI is not answering now, so here is the record itself.'));
      throw ApiError('The AI is not answering now. Try again later.');
    });
  }

  Future<ChatMessage> _runTool(String tool, Json args, String text) async {
    final r = await api('/api/agent/run', method: 'POST', body: {'tool': tool, 'args': args});
    if (!truthy(r['ok'])) throw ApiError('${r['error'] ?? 'Could not run that.'}');
    return ChatMessage('assistant', truthy(r['needs_approval']) ? tr('Review the card below and approve if it looks good.') : text, [r]);
  }

  /// A button inside an answer: runs one tool without the AI.
  Future<String?> run(String label, String tool, [Json args = const {}]) => _turn(label, () => _runTool(tool, args, ''));

  Future<void> decide(String id, {required bool approve}) async {
    problems.remove(id);
    try {
      // What is approved is always the text on the screen.
      if (approve && drafts[id] != null) await api('/api/agent/actions/$id/message', method: 'PUT', body: drafts[id]);
      cards[id] = await api('/api/agent/actions/$id/${approve ? 'approve' : 'cancel'}', method: 'POST');
      drafts.remove(id);
    } on ApiError catch (e) {
      problems[id] = e.message;
    }
    notifyListeners();
    try {
      await sync(); // one approval can cancel or change another card
    } on ApiError {
      // The next refresh tries again.
    }
  }

  /// Slide question inside the chat. The answer is kept on [r], so it survives scrolling and other tabs.
  Future<void> practise(Json r, [int? choice]) async {
    r.remove('problem');
    try {
      if (choice == null) {
        final d = r['data'] as Json;
        final res = await api('/api/exam-prep/courses/${Uri.encodeComponent('${d['course']}')}/questions', method: 'POST', body: {'weeks': [d['week']]}, usesModel: true);
        if (res['question'] is! Json) throw ApiError('No question passed the source check this time. Try again or select more weeks.');
        r['question'] = res['question'];
      } else {
        r['choice'] = choice;
        r['review'] = await api('/api/exam-prep/questions/${r['question']['id']}/answer', method: 'POST', body: {'choice': choice});
      }
    } on ApiError catch (e) {
      r['problem'] = e.message;
    }
    notifyListeners();
  }

  Future<void> clear() async {
    messages.clear();
    loose.clear();
    error = null;
    notifyListeners();
    try {
      await sync();
    } on ApiError {
      // The next refresh tries again.
    }
  }
}

/// The student's conversation on this phone. Replaced in tests.
var agentChat = AgentChat();
