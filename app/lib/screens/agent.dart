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
          text: reply.isEmpty ? 'Done — check the cards below.' : reply,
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
          text: msg,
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
    final Color statusColor = isPending ? amber : (isDone ? emerald : muted);

    return Panel(
      border: statusColor.withValues(alpha: .45),
      children: [
        Row(children: [
          Icon(
            isPending ? Icons.shield_outlined : (isDone ? Icons.check_circle_outline : Icons.cancel_outlined),
            color: statusColor,
            size: 18,
          ),
          const SizedBox(width: 8),
          Expanded(child: strong('${a['title'] ?? 'Action'}')),
          Pill(status, color: statusColor),
        ]),
        for (final entry in details.entries)
          small('${entry.key}: ${entry.value is List ? (entry.value as List).join(', ') : entry.value}', color: soft),
        if (res != null && '${res['message'] ?? ''}'.isNotEmpty)
          Notice('${res['message']}', color: emerald),
        if (isPending)
          Row(children: [
            Expanded(
              child: Btn(
                'Approve',
                _acting ? null : () => _decide('${a['id']}', 'approve'),
                color: emerald,
                busy: _acting,
                icon: Icons.check,
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Btn(
                'Cancel',
                _acting ? null : () => _decide('${a['id']}', 'cancel'),
                color: rose,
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
    final title = '${r['title'] ?? r['tool'] ?? ''}';
    final rows = r['rows'] is List ? (r['rows'] as List) : const [];
    final cols = r['columns'] is List ? (r['columns'] as List).map((e) => '$e').toList() : const <String>[];
    final note = '${r['note'] ?? ''}';
    if (title.isEmpty && rows.isEmpty && note.isEmpty) return const SizedBox.shrink();
    return Panel(
      border: cyan.withValues(alpha: .3),
      children: [
        if (title.isNotEmpty) strong(title, size: 13.5),
        if (rows.isNotEmpty)
          for (final row in rows.take(8))
            small(
              row is List
                  ? [
                      for (var i = 0; i < row.length; i++)
                        i < cols.length ? '${cols[i]}: ${row[i]}' : '${row[i]}',
                    ].join(' · ')
                  : '$row',
              color: soft,
            ),
        if (note.isNotEmpty) small(note),
      ],
    );
  }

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
                      const Text('Campus Agent', style: TextStyle(fontSize: 21, fontWeight: FontWeight.w700, color: Colors.white)),
                      const SizedBox(height: 2),
                      small('Timetables, clubs, errands & drafts — every write asks your approval first.'),
                    ]),
                  ),
                  if (_messages.isNotEmpty)
                    Btn('Clear', _clearChat, color: muted, tonal: true, icon: Icons.delete_outline),
                ]),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  Btn("Today's classes", () => _runQuick("Today's classes", 'my_timetable', {'day': 'today'}), color: cyan, tonal: true),
                  Btn('My grades', () => _runQuick('My grades', 'my_grades'), color: sky, tonal: true),
                  if (widget.onNavigate != null)
                    Btn('Clubs', () => widget.onNavigate!('clubs'), color: emerald, tonal: true, icon: Icons.groups_outlined),
                  if (widget.onNavigate != null)
                    Btn('Exam Prep', () => widget.onNavigate!('exam_prep'), color: violet, tonal: true, icon: Icons.quiz_outlined),
                ]),
                if (error != null) Notice(error!, color: rose),
                if (pending.isNotEmpty) ...[
                  small('Pending approvals (${pending.length})', color: amber, weight: FontWeight.w600),
                  for (final a in pending) _actionCard(a),
                ],
                if (_messages.isEmpty)
                  const Notice('Ask anything: "Bugün derslerim neler?", "Kulüp ara", or "Draft a message to my advisor".', color: soft),
                for (final m in _messages) ...[
                  Align(
                    alignment: m.role == 'user' ? Alignment.centerRight : Alignment.centerLeft,
                    child: Container(
                      constraints: const BoxConstraints(maxWidth: 310),
                      padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 9),
                      decoration: BoxDecoration(
                        color: m.role == 'user' ? emerald.withValues(alpha: .2) : cardColor,
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: m.role == 'user' ? emerald.withValues(alpha: .5) : line),
                      ),
                      child: m.role == 'user'
                          ? Text(m.text, style: const TextStyle(color: Colors.white, fontSize: 13.5, height: 1.4))
                          : _MarkdownBody(m.text),
                    ),
                  ),
                  for (final r in m.results) _resultCard(r),
                ],
                if (_sending)
                  Row(children: [
                    const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2, color: emerald)),
                    const SizedBox(width: 8),
                    small('Thinking locally…'),
                  ]),
              ], 12),
            ),
          ),
        ),
        DecoratedBox(
          decoration: const BoxDecoration(color: bg, border: Border(top: BorderSide(color: line))),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
            child: Row(children: [
              Expanded(child: Field(_input, 'Ask the campus agent…')),
              const SizedBox(width: 8),
              IconButton.filled(
                onPressed: _sending ? null : () => _send(),
                style: IconButton.styleFrom(backgroundColor: emerald, foregroundColor: bg),
                icon: const Icon(Icons.send),
              ),
            ]),
          ),
        ),
      ],
    );
  }
}

class _MarkdownBody extends StatelessWidget {
  const _MarkdownBody(this.text);
  final String text;

  static final RegExp _inlinePattern = RegExp(r'(\*\*(.+?)\*\*|`([^`]+)`|\*([^*\n]+)\*)');
  static final RegExp _headingPattern = RegExp(r'^(#{1,3})\s+(.+)$');
  static final RegExp _bulletPattern = RegExp(r'^[-*•]\s+(.+)$');
  static final RegExp _numberedPattern = RegExp(r'^(\d+\.)\s+(.+)$');

  List<InlineSpan> _parseInline(String input, TextStyle base) {
    final spans = <InlineSpan>[];
    var pos = 0;
    for (final m in _inlinePattern.allMatches(input)) {
      if (m.start > pos) {
        spans.add(TextSpan(text: input.substring(pos, m.start), style: base));
      }
      if (m.group(2) != null) {
        spans.add(TextSpan(text: m.group(2), style: base.copyWith(fontWeight: FontWeight.w700, color: Colors.white)));
      } else if (m.group(3) != null) {
        spans.add(TextSpan(
          text: m.group(3),
          style: base.copyWith(fontFamily: 'monospace', fontSize: 12.5, color: cyan, backgroundColor: fieldColor),
        ));
      } else if (m.group(4) != null) {
        spans.add(TextSpan(text: m.group(4), style: base.copyWith(fontStyle: FontStyle.italic)));
      }
      pos = m.end;
    }
    if (pos < input.length) {
      spans.add(TextSpan(text: input.substring(pos), style: base));
    }
    return spans;
  }

  @override
  Widget build(BuildContext context) {
    const baseStyle = TextStyle(color: soft, fontSize: 13.5, height: 1.45);
    final widgets = <Widget>[];
    final lines = text.replaceAll('\r\n', '\n').split('\n');
    var inCode = false;
    final codeBuf = <String>[];

    void flushCode() {
      if (codeBuf.isEmpty) return;
      widgets.add(Container(
        width: double.infinity,
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: fieldColor,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: line),
        ),
        child: Text(
          codeBuf.join('\n'),
          style: const TextStyle(fontFamily: 'monospace', fontSize: 12, color: cyan, height: 1.4),
        ),
      ));
      codeBuf.clear();
    }

    for (final raw in lines) {
      if (raw.trim().startsWith('```')) {
        if (inCode) {
          flushCode();
          inCode = false;
        } else {
          inCode = true;
        }
        continue;
      }
      if (inCode) {
        codeBuf.add(raw);
        continue;
      }
      final trimmed = raw.trimRight();
      if (trimmed.isEmpty) {
        widgets.add(const SizedBox(height: 6));
        continue;
      }
      final hMatch = _headingPattern.firstMatch(trimmed);
      if (hMatch != null) {
        final level = hMatch.group(1)!.length;
        final hStyle = baseStyle.copyWith(
          color: Colors.white,
          fontWeight: FontWeight.w700,
          fontSize: level == 1 ? 16 : (level == 2 ? 15 : 14),
        );
        widgets.add(Padding(
          padding: const EdgeInsets.only(top: 4, bottom: 2),
          child: Text.rich(TextSpan(children: _parseInline(hMatch.group(2)!, hStyle))),
        ));
        continue;
      }
      final bMatch = _bulletPattern.firstMatch(trimmed.trimLeft());
      if (bMatch != null) {
        widgets.add(Padding(
          padding: const EdgeInsets.symmetric(vertical: 1.5),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('•  ', style: TextStyle(color: emerald, fontWeight: FontWeight.w700, fontSize: 13.5, height: 1.45)),
              Expanded(child: Text.rich(TextSpan(children: _parseInline(bMatch.group(1)!, baseStyle)))),
            ],
          ),
        ));
        continue;
      }
      final nMatch = _numberedPattern.firstMatch(trimmed.trimLeft());
      if (nMatch != null) {
        widgets.add(Padding(
          padding: const EdgeInsets.symmetric(vertical: 1.5),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('${nMatch.group(1)} ', style: const TextStyle(color: cyan, fontWeight: FontWeight.w600, fontSize: 13.5, height: 1.45)),
              Expanded(child: Text.rich(TextSpan(children: _parseInline(nMatch.group(2)!, baseStyle)))),
            ],
          ),
        ));
        continue;
      }
      widgets.add(Padding(
        padding: const EdgeInsets.symmetric(vertical: 1.5),
        child: Text.rich(TextSpan(children: _parseInline(trimmed, baseStyle))),
      ));
    }
    if (inCode) flushCode();

    return Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: widgets);
  }
}
