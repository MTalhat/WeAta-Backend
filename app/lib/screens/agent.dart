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
    final title = '${r['title'] ?? r['tool'] ?? ''}';
    final rows = r['rows'] is List ? (r['rows'] as List) : const [];
    final cols = r['columns'] is List ? (r['columns'] as List).map((e) => '$e').toList() : const <String>[];
    final note = '${r['note'] ?? ''}';
    if (title.isEmpty && rows.isEmpty && note.isEmpty) return const SizedBox.shrink();
    return Panel(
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
              tone: Tone.neutral,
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
                      strong('Campus Agent', size: 21, weight: FontWeight.w700),
                      const SizedBox(height: 2),
                      small('Timetables, clubs, errands & drafts — every write asks your approval first.'),
                    ]),
                  ),
                  if (_messages.isNotEmpty)
                    Btn('Clear', _clearChat, tone: Tone.neutral, tonal: true, icon: Icons.delete_outline),
                ]),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  Btn("Today's classes", () => _runQuick("Today's classes", 'my_timetable', {'day': 'today'}), tonal: true),
                  Btn('My grades', () => _runQuick('My grades', 'my_grades'), tonal: true),
                  if (widget.onNavigate != null)
                    Btn('Clubs', () => widget.onNavigate!('clubs'), tonal: true, icon: Icons.groups_outlined),
                  if (widget.onNavigate != null)
                    Btn('Exam Prep', () => widget.onNavigate!('exam_prep'), tonal: true, icon: Icons.quiz_outlined),
                ]),
                if (error != null) Notice(error!, tone: Tone.danger),
                if (pending.isNotEmpty) ...[
                  small('Pending approvals (${pending.length})', tone: Tone.warning, weight: FontWeight.w600),
                  for (final a in pending) _actionCard(a),
                ],
                if (_messages.isEmpty)
                  const Notice('Ask anything: "Bugün derslerim neler?", "Kulüp ara", or "Draft a message to my advisor".', tone: Tone.neutral),
                for (final m in _messages) ...[
                  Align(
                    alignment: m.role == 'user' ? Alignment.centerRight : Alignment.centerLeft,
                    child: Container(
                      constraints: const BoxConstraints(maxWidth: 310),
                      padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 9),
                      decoration: BoxDecoration(
                        color: m.role == 'user' ? context.colors.primaryFill : context.colors.surface,
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: m.role == 'user' ? context.colors.primaryFill : context.colors.line),
                      ),
                      child: m.role == 'user'
                          ? Text(m.text, style: TextStyle(color: context.colors.onPrimary, fontSize: 13.5, height: 1.4))
                          : _MarkdownBody(m.text),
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
        DecoratedBox(
          decoration: BoxDecoration(color: context.colors.surface, border: Border(top: BorderSide(color: context.colors.line))),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
            child: Row(children: [
              Expanded(child: Field(_input, 'Ask the campus agent…')),
              const SizedBox(width: 8),
              IconButton.filled(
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

class _MarkdownBody extends StatelessWidget {
  const _MarkdownBody(this.text);
  final String text;

  static final RegExp _inlinePattern = RegExp(r'(\*\*(.+?)\*\*|`([^`]+)`|\*([^*\n]+)\*)');
  static final RegExp _headingPattern = RegExp(r'^(#{1,3})\s+(.+)$');
  static final RegExp _bulletPattern = RegExp(r'^[-*•]\s+(.+)$');
  static final RegExp _numberedPattern = RegExp(r'^(\d+\.)\s+(.+)$');
  static final RegExp _tableSepPattern = RegExp(r'^\|?[\s:-]+\|[\s|:-]*$');

  static List<String> _splitTableRow(String line) {
    var s = line.trim();
    if (s.startsWith('|')) s = s.substring(1);
    if (s.endsWith('|')) s = s.substring(0, s.length - 1);
    return s.split('|').map((cell) => cell.trim()).toList();
  }

  List<InlineSpan> _parseInline(String input, TextStyle base, AppColors c) {
    final spans = <InlineSpan>[];
    var pos = 0;
    for (final m in _inlinePattern.allMatches(input)) {
      if (m.start > pos) {
        spans.add(TextSpan(text: input.substring(pos, m.start), style: base));
      }
      if (m.group(2) != null) {
        spans.add(TextSpan(text: m.group(2), style: base.copyWith(fontWeight: FontWeight.w700, color: c.text)));
      } else if (m.group(3) != null) {
        spans.add(TextSpan(
          text: m.group(3),
          style: base.copyWith(fontFamily: 'monospace', fontSize: 12.5, color: c.tone(Tone.primary).text, backgroundColor: c.background),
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
    final c = context.colors, accent = c.tone(Tone.primary).text;
    final baseStyle = TextStyle(color: c.text, fontSize: 13.5, height: 1.45);
    final widgets = <Widget>[];
    final lines = text.replaceAll('\r\n', '\n').split('\n');
    var inCode = false;
    final codeBuf = <String>[];
    final tableBuf = <String>[];

    void flushTable() {
      if (tableBuf.isEmpty) return;
      if (tableBuf.length >= 2 && _tableSepPattern.hasMatch(tableBuf[1].trim())) {
        final headerCells = _splitTableRow(tableBuf[0]);
        final bodyRows = tableBuf.skip(2).map(_splitTableRow).toList();
        var colCount = headerCells.length;
        for (final row in bodyRows) {
          if (row.length > colCount) colCount = row.length;
        }
        List<String> pad(List<String> row) => [
              for (var i = 0; i < colCount; i++) i < row.length ? row[i] : '',
            ];
        final headerStyle = baseStyle.copyWith(fontWeight: FontWeight.w700, fontSize: 12.5, color: c.text);
        final cellStyle = baseStyle.copyWith(fontSize: 12.5);
        widgets.add(Container(
          width: double.infinity,
          margin: const EdgeInsets.symmetric(vertical: 6),
          decoration: BoxDecoration(
            color: c.background,
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: c.line),
          ),
          clipBehavior: Clip.antiAlias,
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Table(
              defaultColumnWidth: const IntrinsicColumnWidth(),
              border: TableBorder.symmetric(inside: BorderSide(color: c.line)),
              children: [
                TableRow(
                  decoration: BoxDecoration(color: c.surface),
                  children: [
                    for (final cell in pad(headerCells))
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
                        child: Text.rich(TextSpan(children: _parseInline(cell, headerStyle, c))),
                      ),
                  ],
                ),
                for (final row in bodyRows)
                  TableRow(
                    children: [
                      for (final cell in pad(row))
                        Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                          child: Text.rich(TextSpan(children: _parseInline(cell, cellStyle, c))),
                        ),
                    ],
                  ),
              ],
            ),
          ),
        ));
      } else {
        for (final line in tableBuf) {
          widgets.add(Padding(
            padding: const EdgeInsets.symmetric(vertical: 1.5),
            child: Text.rich(TextSpan(children: _parseInline(line, baseStyle, c))),
          ));
        }
      }
      tableBuf.clear();
    }

    void flushCode() {
      if (codeBuf.isEmpty) return;
      widgets.add(Container(
        width: double.infinity,
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: c.background,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: c.line),
        ),
        child: Text(
          codeBuf.join('\n'),
          style: TextStyle(fontFamily: 'monospace', fontSize: 12, color: accent, height: 1.4),
        ),
      ));
      codeBuf.clear();
    }

    for (var idx = 0; idx < lines.length; idx++) {
      final raw = lines[idx];
      if (raw.trim().startsWith('```')) {
        flushTable();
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
      final tLeft = trimmed.trimLeft();
      final isTableLine = tLeft.startsWith('|') ||
          (tLeft.contains('|') &&
              (tableBuf.isNotEmpty ||
                  (idx + 1 < lines.length && _tableSepPattern.hasMatch(lines[idx + 1].trim()))));
      if (isTableLine) {
        tableBuf.add(trimmed);
        continue;
      }
      flushTable();
      if (trimmed.isEmpty) {
        widgets.add(const SizedBox(height: 6));
        continue;
      }
      final hMatch = _headingPattern.firstMatch(trimmed);
      if (hMatch != null) {
        final level = hMatch.group(1)!.length;
        final hStyle = baseStyle.copyWith(
          color: c.text,
          fontWeight: FontWeight.w700,
          fontSize: level == 1 ? 16 : (level == 2 ? 15 : 14),
        );
        widgets.add(Padding(
          padding: const EdgeInsets.only(top: 4, bottom: 2),
          child: Text.rich(TextSpan(children: _parseInline(hMatch.group(2)!, hStyle, c))),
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
              Text('•  ', style: TextStyle(color: accent, fontWeight: FontWeight.w700, fontSize: 13.5, height: 1.45)),
              Expanded(child: Text.rich(TextSpan(children: _parseInline(bMatch.group(1)!, baseStyle, c)))),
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
              Text('${nMatch.group(1)} ', style: TextStyle(color: accent, fontWeight: FontWeight.w600, fontSize: 13.5, height: 1.45)),
              Expanded(child: Text.rich(TextSpan(children: _parseInline(nMatch.group(2)!, baseStyle, c)))),
            ],
          ),
        ));
        continue;
      }
      widgets.add(Padding(
        padding: const EdgeInsets.symmetric(vertical: 1.5),
        child: Text.rich(TextSpan(children: _parseInline(trimmed, baseStyle, c))),
      ));
    }
    if (inCode) flushCode();
    flushTable();

    return Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: widgets);
  }
}
