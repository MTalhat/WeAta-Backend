import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';
import 'agent_chat.dart';

/// Something the assistant prepared. Nothing happens until the student approves it here.
class ActionCard extends StatefulWidget {
  const ActionCard(this.chat, this.action, {super.key});
  final AgentChat chat;
  final Json action;

  @override
  State<ActionCard> createState() => _ActionCardState();
}

class _ActionCardState extends State<ActionCard> {
  static const _written = {'To', 'Subject', 'Message', 'Konum', 'Açıklama'}; // a person's or the AI's own words
  static const _parts = [('recipient', 'To', 120, 2), ('subject', 'Subject', 150, 2), ('body', 'Message', 3000, 10)];

  bool busy = false;
  late Map<String, TextEditingController> fields = _fill();

  String get id => '${widget.action['id']}';
  bool get waiting => widget.action['status'] == 'pending';
  bool get editing => waiting && widget.action['kind'] == 'message';
  bool get complete => !editing || _parts.every((p) => fields[p.$1]!.text.trim().length >= p.$4);

  Map<String, TextEditingController> _fill() {
    final from = widget.chat.drafts[id] ?? (widget.action['payload'] is Json ? widget.action['payload'] as Json : const <String, dynamic>{});
    return {for (final p in _parts) p.$1: TextEditingController(text: '${from[p.$1] ?? ''}')};
  }

  void _drop(Map<String, TextEditingController> old) {
    for (final c in old.values) {
      c.dispose();
    }
  }

  @override
  void didUpdateWidget(ActionCard old) {
    super.didUpdateWidget(old);
    // The assistant rewrote this message: show the new text.
    if ('${old.action['payload']}' != '${widget.action['payload']}') {
      final before = fields;
      fields = _fill();
      WidgetsBinding.instance.addPostFrameCallback((_) => _drop(before));
    }
  }

  @override
  void dispose() {
    _drop(fields);
    super.dispose();
  }

  void _edited(String _) => setState(() => widget.chat.drafts[id] = {for (final p in _parts) p.$1: fields[p.$1]!.text.trim()});

  Future<void> _decide(bool approve) async {
    FocusScope.of(context).unfocus();
    setState(() => busy = true);
    await widget.chat.decide(id, approve: approve);
    if (mounted) setState(() => busy = false);
  }

  Future<void> _open(String path) async {
    try {
      await openLink(mediaUrl(path));
    } on Exception {
      if (mounted) toast(context, 'The document could not be opened.');
    }
  }

  List<Widget> _detail(String name, dynamic value) {
    final raw = _written.contains(name);
    return [
      if (value is List) ...[
        small(name),
        for (final x in value) small('$x', tone: Tone.neutral, raw: raw),
      ] else
        small(raw ? '${tr(name)}: $value' : '$name: $value', tone: Tone.neutral, raw: raw),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final a = widget.action, status = '${a['status']}', done = status == 'done';
    final tone = waiting ? Tone.warning : (done ? Tone.success : Tone.neutral);
    final details = a['details'] is Json ? a['details'] as Json : const <String, dynamic>{};
    final result = a['result'] is Json ? a['result'] as Json : const <String, dynamic>{};
    final url = '${result['url'] ?? ''}', problem = widget.chat.problems[id];
    return Panel(tone: waiting ? tone : null, children: [
      Row(children: [
        Icon(waiting ? Icons.shield_outlined : (done ? Icons.check_circle_outline : Icons.cancel_outlined), color: context.colors.tone(tone).base, size: 18),
        const SizedBox(width: 8),
        Expanded(child: strong('${a['title'] ?? 'Action'}')),
        const SizedBox(width: 8),
        Pill(status, tone: tone),
      ]),
      if (editing)
        for (final (key, name, max, _) in _parts)
          Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            small(name),
            const SizedBox(height: 4),
            Field(fields[key]!, name, lines: key == 'body' ? 4 : 1, max: max, onChanged: _edited),
          ])
      else
        for (final e in details.entries)
          if (e.key != 'operation') ..._detail(e.key, e.value),
      if ('${result['message'] ?? ''}'.isNotEmpty) Notice('${result['message']}'),
      if (url.startsWith('/')) Btn('Open the document', () => _open(url), tonal: true, icon: Icons.description_outlined),
      if (problem != null) Notice(problem, tone: Tone.danger),
      if (waiting) ...[
        Row(children: [
          Expanded(child: Btn('Approve', busy || !complete ? null : () => _decide(true), busy: busy, icon: Icons.check)),
          const SizedBox(width: 8),
          Expanded(child: Btn('Cancel', busy ? null : () => _decide(false), tone: Tone.danger, tonal: true, icon: Icons.close)),
        ]),
        if (!complete) small('Fill in all three parts. The message needs at least 10 characters.'),
      ],
    ]);
  }
}

/// A practice question from the student's own slides.
class PracticeCard extends StatefulWidget {
  const PracticeCard(this.chat, this.result, {super.key, required this.onUpload});
  final AgentChat chat;
  final Json result;
  final VoidCallback? onUpload;

  @override
  State<PracticeCard> createState() => _PracticeCardState();
}

class _PracticeCardState extends State<PracticeCard> {
  bool busy = false;

  Future<void> _go([int? choice]) async {
    setState(() => busy = true);
    await widget.chat.practise(widget.result, choice);
    if (mounted) setState(() => busy = false);
  }

  @override
  Widget build(BuildContext context) {
    final r = widget.result, d = r['data'] is Json ? r['data'] as Json : const <String, dynamic>{};
    if (truthy(d['upload'])) return Btn('Open Exam Prep', widget.onUpload, tonal: true, icon: Icons.upload_file_outlined);
    if (d['course'] == null) return const SizedBox.shrink(); // the assistant asks which course
    final q = r['question'] is Json ? r['question'] as Json : null, review = r['review'] is Json ? r['review'] as Json : null;
    final right = truthy(review?['correct']), source = review?['source'] is Json ? review!['source'] as Json : null;
    return Panel(children: [
      Wrap(spacing: 6, runSpacing: 6, children: [Pill('${d['course']}', tone: Tone.primary), Pill('Week ${d['week']}', tone: Tone.info)]),
      if (q == null)
        Btn(busy ? 'Writing & checking question…' : 'Generate practice question', _go, busy: busy, icon: Icons.quiz_outlined)
      else ...[
        strong('${q['question']}', size: 15, raw: true),
        for (final (i, option) in ((q['options'] as List?) ?? const []).indexed)
          Btn(
            '${String.fromCharCode(65 + i)}. $option',
            busy || review != null ? null : () => _go(i),
            tone: review == null ? Tone.neutral : review['answer'] == i ? Tone.success : r['choice'] == i ? Tone.danger : Tone.neutral,
            tonal: true,
            icon: review == null ? null : review['answer'] == i ? Icons.check : r['choice'] == i ? Icons.close : null,
          ),
        if (review != null) Notice('${right ? 'Correct!' : 'Not quite.'} ${review['explanation'] ?? ''}', tone: right ? Tone.success : Tone.danger),
        if (source != null) small('Source: ${source['file']} · p.${source['page']}\n"${source['quote']}"', tone: Tone.neutral),
      ],
      if (r['problem'] != null) Notice('${r['problem']}', tone: Tone.danger),
    ]);
  }
}

/// Records the assistant looked up.
class TableCard extends StatefulWidget {
  const TableCard(this.result, {super.key, this.next});
  final Json result;

  /// The obvious next errand for a row, if this table has one.
  final ({String label, void Function(List<dynamic> row) run})? next;

  @override
  State<TableCard> createState() => _TableCardState();
}

class _TableCardState extends State<TableCard> {
  static const _first = 8;

  @override
  Widget build(BuildContext context) {
    final r = widget.result, rows = ((r['rows'] as List?) ?? const []).whereType<List<dynamic>>().toList();
    final columns = [for (final c in (r['columns'] as List?) ?? const []) '$c'], note = '${r['note'] ?? ''}', next = widget.next;
    final all = truthy(r['open']) || rows.length <= _first + 2;
    return Panel(children: [
      if (r['title'] != null) strong('${r['title']}', size: 13.5),
      for (final row in all ? rows : rows.take(_first))
        Row(children: [
          Expanded(child: small([for (final (i, v) in row.indexed) if (i >= columns.length || columns[i] != 'Kod') i < columns.length ? '${columns[i]}: $v' : '$v'].join(' · '), tone: Tone.neutral)),
          if (next != null) TextButton(onPressed: () => next.run(row), child: Text(tr(next.label), style: const TextStyle(fontSize: 11.5))),
        ]),
      if (!all) Btn('Show all (${rows.length})', () => setState(() => r['open'] = true), tone: Tone.neutral, tonal: true, icon: Icons.expand_more),
      if (note.isNotEmpty) small(note),
    ]);
  }
}
