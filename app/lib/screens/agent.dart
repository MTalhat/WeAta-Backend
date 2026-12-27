import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

class AgentScreen extends StatefulWidget {
  const AgentScreen({super.key, this.onNavigate});
  final ValueChanged<String>? onNavigate;

  @override
  State<AgentScreen> createState() => _AgentScreenState();
}

final List<({String role, String text, List<Json> results})> _savedAgentMessages = [];

const _lookUpShortcuts = <(String, String, Json)>[
  ('Finals', 'exam_calendar', {}),
  ("Today's classes", 'my_timetable', {'day': 'today'}),
  ('Weekly schedule', 'my_timetable', {}),
  ('My courses', 'my_courses', {}),
  ('My grades', 'my_grades', {}),
  ('Transcript', 'my_transcript', {}),
  ('Attendance', 'my_attendance', {}),
  ("Today's study", 'study_progress', {}),
];

const _errandShortcuts = <(String, String, Json)>[
  ('Build study schedule', 'prepare_study_schedule', {}),
  ('Plan next semester', 'prepare_registration', {}),
  ('Student certificate', 'prepare_document', {'kind': 'student_certificate'}),
  ('Transcript doc', 'prepare_document', {'kind': 'transcript'}),
];

const _quickPrompts = <String>[
  'Bugün hangi derslerim var?',
  'Yaklaşan sınavlarım neler?',
  "AGNO'm kaç?",
  'Bu hafta ne var?',
];

class _AgentScreenState extends LoaderState<AgentScreen> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  List<({String role, String text, List<Json> results})> get _messages => _savedAgentMessages;
  List<Json> _actions = [];
  bool _sending = false;
  bool _acting = false;

  void _clearChat() {
    setState(() {
      _messages.clear();
      error = null;
    });
  }

  @override
  Future<void> load() async {
    final d = await api('/api/agent/actions');
    update(() => _actions = listOf(d['actions']));
  }

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _scrollBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) {
        _scroll.animateTo(
          _scroll.position.maxScrollExtent,
          duration: const Duration(milliseconds: 220),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _send([String? preset]) async {
    final text = (preset ?? _input.text).trim();
    if (text.isEmpty || _sending) return;
    FocusScope.of(context).unfocus();
    final history = _messages
        .map((m) => {'role': m.role, 'content': m.text})
        .toList();
    setState(() {
      _messages.add((role: 'user', text: text, results: const []));
      _input.clear();
      _sending = true;
      error = null;
    });
    _scrollBottom();
    try {
      final res = await api(
        '/api/agent/chat',
        method: 'POST',
        body: {'message': text, 'history': history},
        usesModel: true,
      );
      final reply = '${res['reply'] ?? ''}'.trim();
      final results = listOf(res['actions']);
      update(() {
        _messages.add((
          role: 'assistant',
          text: reply.isEmpty ? tr('Done — check the cards below.') : reply,
          results: results,
        ));
      });
      await refresh(quiet: true);
    } on ApiError catch (e) {
      update(() => error = e.message);
    } finally {
      update(() => _sending = false);
      _scrollBottom();
    }
  }

  Future<void> _runQuick(String label, String tool, [Json args = const {}]) async {
    if (_sending) return;
    setState(() {
      _messages.add((role: 'user', text: label, results: const []));
      _sending = true;
      error = null;
    });
    _scrollBottom();
    try {
      final res = await api(
        '/api/agent/run',
        method: 'POST',
        body: {'tool': tool, 'args': args},
      );
      final ok = truthy(res['ok']);
      final msg = !ok
          ? '${res['error'] ?? 'Could not run that.'}'
          : truthy(res['needs_approval'])
              ? 'Review the card below and approve if it looks good.'
              : '${res['title'] ?? res['note'] ?? 'Done.'}';
      update(() {
        _messages.add((
          role: 'assistant',
          text: tr(msg),
          results: ok ? [res] : const [],
        ));
      });
      await refresh(quiet: true);
    } on ApiError catch (e) {
      update(() => error = e.message);
    } finally {
      update(() => _sending = false);
      _scrollBottom();
    }
  }

  Future<void> _decide(String actionId, String decision) async {
    setState(() => _acting = true);
    await act(() async {
      await api('/api/agent/actions/$actionId/$decision', method: 'POST');
      await load();
    });
    update(() => _acting = false);
  }

  Widget _actionCard(Json a) {
    final status = '${a['status'] ?? 'pending'}';
    final isPending = status == 'pending';
    final isDone = status == 'done';
    final details = a['details'] is Map ? (a['details'] as Map) : const {};
    final res = a['result'] is Json ? a['result'] as Json : null;
    final tone = isPending ? Tone.warning : (isDone ? Tone.success : Tone.neutral);

    return Panel(
      tone: isPending ? tone : null,
      children: [
        Row(children: [
          Icon(
            isPending ? Icons.shield_outlined : (isDone ? Icons.check_circle_outline : Icons.cancel_outlined),
            color: context.colors.tone(tone).base,
            size: 18,
          ),
          const SizedBox(width: 8),
          Expanded(child: strong('${a['title'] ?? 'Action'}')),
          Pill(status, tone: tone),
        ]),
        for (final entry in details.entries)
          small('${entry.key}: ${entry.value is List ? (entry.value as List).join(', ') : entry.value}', tone: Tone.neutral),
        if (res != null && '${res['message'] ?? ''}'.isNotEmpty)
          Notice('${res['message']}', tone: Tone.success),
        if (isPending)
          Row(children: [
            Expanded(
              child: Btn(
                'Approve',
                _acting ? null : () => _decide('${a['id']}', 'approve'),
                busy: _acting,
                icon: Icons.check,
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Btn(
                'Cancel',
                _acting ? null : () => _decide('${a['id']}', 'cancel'),
                tone: Tone.danger,
                tonal: true,
                icon: Icons.close,
              ),
            ),
          ]),
      ],
    );
  }

  Widget _resultCard(Json r) {
    if (truthy(r['needs_approval']) && r['action'] is Json) {
      return _actionCard(r['action'] as Json);
    }
    final tool = '${r['tool'] ?? ''}';
    final title = '${r['title'] ?? tool}';
    final rows = r['rows'] is List ? (r['rows'] as List) : const [];
    final cols = r['columns'] is List ? (r['columns'] as List).map((e) => '$e').toList() : const <String>[];
    final note = '${r['note'] ?? ''}';
    if (title.isEmpty && rows.isEmpty && note.isEmpty) return const SizedBox.shrink();
    return Panel(
      children: [
        if (title.isNotEmpty) strong(title, size: 13.5),
        if (rows.isNotEmpty)
          for (final row in rows.take(12)) ...[
            if (row is List)
              Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
                Expanded(
                  child: small(
                    [
                      for (var i = 0; i < row.length; i++)
                        i < cols.length ? '${cols[i]}: ${row[i]}' : '${row[i]}',
                    ].join(' · '),
                    tone: Tone.neutral,
                  ),
                ),
                if (tool == 'my_grades' && row.isNotEmpty)
                  TextButton(
                    onPressed: _sending
                        ? null
                        : () => _runQuick(
                              tr('Final needed: ${row[0]}'),
                              'final_needed',
                              {'course': '${row[0]}'},
                            ),
                    child: Text(tr('Final needed?'), style: const TextStyle(fontSize: 11.5)),
                  ),
                if (tool == 'my_transcript' && row.length > 1)
                  TextButton(
                    onPressed: _sending
                        ? null
                        : () => _runQuick(
                              tr('Course result: ${row[1]}'),
                              'prepare_document',
                              {'kind': 'course_result', 'course': '${row[1]}'},
                            ),
                    child: Text(tr('Issue doc'), style: const TextStyle(fontSize: 11.5)),
                  ),
              ])
            else
              small('$row', tone: Tone.neutral),
          ],
        if (note.isNotEmpty) small(note),
      ],
    );
  }

  Widget _shortcutChip(String label, String tool, Json args, {Tone tone = Tone.neutral}) => ActionChip(
        label: Text(tr(label), style: const TextStyle(fontSize: 12.5)),
        onPressed: _sending ? null : () => _runQuick(tr(label), tool, args),
        side: BorderSide(color: tone == Tone.primary ? context.colors.primary : context.colors.line),
      );

  @override
  Widget build(BuildContext context) {
    final pending = _actions.where((a) => a['status'] == 'pending').toList();
    return Column(
      children: [
        Expanded(
          child: RefreshIndicator(
            onRefresh: refresh,
            child: ListView(
              controller: _scroll,
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 12),
              children: spaced([
                Row(children: [
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      strong('Campus Agent', size: 21, weight: FontWeight.w700),
                      const SizedBox(height: 2),
                      small('Timetables, exams, clubs & errands — every write asks your approval first.'),
                    ]),
                  ),
                  if (_messages.isNotEmpty)
                    Btn('Clear', _clearChat, tone: Tone.neutral, tonal: true, icon: Icons.delete_outline),
                ]),
                if (widget.onNavigate != null)
                  Wrap(spacing: 8, runSpacing: 8, children: [
                    Btn('Exam Prep', () => widget.onNavigate!('exam_prep'), tonal: true, icon: Icons.quiz_outlined),
                    Btn('Clubs', () => widget.onNavigate!('clubs'), tonal: true, icon: Icons.groups_outlined),
                  ]),
                if (error != null) Notice(error!, tone: Tone.danger),
                if (pending.isNotEmpty) ...[
                  small('Pending approvals (${pending.length})', tone: Tone.warning, weight: FontWeight.w600),
                  for (final a in pending) _actionCard(a),
                ],
                if (_messages.isEmpty) ...[
                  Panel(children: [
                    strong('Ask a quick question', size: 14),
                    Wrap(spacing: 6, runSpacing: 6, children: [
                      for (final q in _quickPrompts)
                        ActionChip(
                          label: Text(tr(q), style: const TextStyle(fontSize: 12.5)),
                          onPressed: _sending ? null : () => _send(tr(q)),
                          side: BorderSide(color: context.colors.primary),
                        ),
                    ]),
                  ]),
                  Panel(children: [
                    strong('Look up', size: 14),
                    Wrap(spacing: 6, runSpacing: 6, children: [
                      for (final s in _lookUpShortcuts) _shortcutChip(s.$1, s.$2, s.$3),
                    ]),
                  ]),
                  Panel(children: [
                    strong('Actions', size: 14),
                    Wrap(spacing: 6, runSpacing: 6, children: [
                      for (final s in _errandShortcuts) _shortcutChip(s.$1, s.$2, s.$3, tone: Tone.primary),
                    ]),
                  ]),
                ],
                for (final m in _messages) ...[
                  Align(
                    alignment: m.role == 'user' ? Alignment.centerRight : Alignment.centerLeft,
                    child: Container(
                      constraints: const BoxConstraints(maxWidth: 310),
                      padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 9),
                      decoration: BoxDecoration(
                        color: m.role == 'user' ? context.colors.primary : context.colors.surface,
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: m.role == 'user' ? context.colors.primary : context.colors.line),
                      ),
                      child: m.role == 'user'
                          ? Text(m.text, style: TextStyle(color: context.colors.onPrimary, fontSize: 13.5, height: 1.4))
                          : MarkdownBody(m.text),
                    ),
                  ),
                  for (final r in m.results) _resultCard(r),
                ],
                if (_sending)
                  Row(children: [
                    const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                    const SizedBox(width: 8),
                    small('Thinking locally…'),
                  ]),
              ], 12),
            ),
          ),
        ),
        if (_messages.isNotEmpty)
          DecoratedBox(
            decoration: BoxDecoration(
              color: context.colors.surface,
              border: Border(top: BorderSide(color: context.colors.line)),
            ),
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
              child: Row(children: [
                for (final s in [..._errandShortcuts, ..._lookUpShortcuts]) ...[
                  _shortcutChip(
                    s.$1,
                    s.$2,
                    s.$3,
                    tone: s.$2.startsWith('prepare_') ? Tone.primary : Tone.neutral,
                  ),
                  const SizedBox(width: 6),
                ],
              ]),
            ),
          ),
        DecoratedBox(
          decoration: BoxDecoration(color: context.colors.surface, border: Border(top: BorderSide(color: context.colors.line))),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
            child: Row(children: [
              Expanded(child: Field(_input, 'Ask the campus agent…')),
              const SizedBox(width: 8),
              IconButton.filled(
                style: IconButton.styleFrom(foregroundColor: context.colors.onPrimary),
                onPressed: _sending ? null : () => _send(),
                icon: const Icon(Icons.send),
              ),
            ]),
          ),
        ),
      ],
    );
  }
}
