import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';
import 'agent_cards.dart';
import 'agent_chat.dart';
import 'agent_questions.dart';
import 'memory_panel.dart';

class AgentScreen extends StatefulWidget {
  const AgentScreen({super.key, required this.onOpen});

  /// Takes a page name as the server writes it.
  final ValueChanged<String> onOpen;

  @override
  State<AgentScreen> createState() => _AgentScreenState();
}

/// Pages the assistant can open, as the server names them.
const _pages = {
  'home': 'Board',
  'library': 'Library',
  'meal': 'Yoğunluk',
  'exam_prep': 'Exam Prep',
  'lost-found': 'Lost & Found',
  'complaints': 'Reports',
  'study': 'Study',
  'clubs': 'Clubs',
};

class _AgentScreenState extends LoaderState<AgentScreen> {
  final _input = TextEditingController(), _scroll = ScrollController();
  final chat = agentChat;
  int _seen = 0, _hints = 0;
  int _memoryTick = 0;
  bool _wasBusy = false;
  String? _area; // opened by the student; the start page shows the first one until then

  @override
  void initState() {
    super.initState();
    chat.addListener(_changed);
    _seen = chat.messages.length;
    if (_seen > 0) _toEnd();
  }

  @override
  void dispose() {
    chat.removeListener(_changed);
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  @override
  Future<void> load() async {
    await chat.sync();
    update(() => _memoryTick++);
  }

  void _changed() {
    if (_wasBusy && !chat.busy) _memoryTick++;
    update(() {});
    // Follow the conversation, but stay put when only a card changes.
    if (chat.messages.length > _seen || chat.busy || _wasBusy) _toEnd();
    // The memory line comes after its answer. Show it if the student is still at the end.
    final hints = chat.messages.fold(0, (n, m) => n + m.remembered.length);
    if (hints > _hints && _scroll.hasClients && _scroll.position.extentAfter < 80) _toEnd();
    _hints = hints;
    _seen = chat.messages.length;
    _wasBusy = chat.busy;
  }

  void _toEnd() => WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_scroll.hasClients) _scroll.animateTo(_scroll.position.maxScrollExtent, duration: const Duration(milliseconds: 220), curve: Curves.easeOut);
      });

  Future<void> _then(Future<String?> turn) async {
    final page = await turn;
    if (mounted && _pages.containsKey(page)) widget.onOpen(page!);
  }

  void _send() {
    final text = _input.text.trim();
    if (text.isEmpty || chat.busy) return;
    FocusScope.of(context).unfocus();
    _input.clear();
    _then(chat.ask(text));
  }

  void _ask(Question q) {
    if (chat.busy) return;
    FocusScope.of(context).unfocus();
    setState(() => _area = null);
    _then(chat.ask(tr(q.text), q));
  }

  void _run(String label, String tool, [Json args = const {}]) => _then(chat.run(label, tool, args));

  Widget? _result(Json r) {
    if (cardId(r) case final id?) return ActionCard(chat, chat.cards[id] ?? r['action'] as Json, key: ValueKey(id));
    if (r['tool'] == 'exam_question') return PracticeCard(chat, r, onUpload: () => widget.onOpen('exam_prep'));
    if (r['tool'] == 'open_page') {
      final name = _pages[r['page']];
      return name == null ? null : Btn('Go to $name', () => widget.onOpen('${r['page']}'), tonal: true, icon: Icons.arrow_forward);
    }
    if (r['columns'] == null) return null;
    return TableCard(r, next: chat.busy
        ? null
        : switch (r['tool']) {
            'my_grades' => (label: 'Final needed?', run: (row) => _run(tr('Final needed: ${row[0]}'), 'final_needed', {'course': '${row[0]}'})),
            'my_transcript' => (label: 'Issue doc', run: (row) => _run(tr('Course result: ${row[1]}'), 'prepare_document', {'kind': 'course_result', 'course': '${row[1]}'})),
            _ => null,
          });
  }

  Widget _bubble(String text, {bool mine = false}) => Align(
        alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
        child: Container(
          constraints: const BoxConstraints(maxWidth: 310),
          padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 9),
          decoration: BoxDecoration(
            color: mine ? context.colors.primary : context.colors.surface,
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: mine ? context.colors.primary : context.colors.line),
          ),
          child: mine ? Text(text, style: TextStyle(color: context.colors.onPrimary, fontSize: 13.5, height: 1.4)) : MarkdownBody(text),
        ),
      );

  Widget _remembered(Json r) => Row(key: ValueKey('memory${r['id']}'), children: [
        Icon(Icons.bookmark_added_outlined, size: 17, color: context.colors.muted),
        const SizedBox(width: 6),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            small('${tr('Remembered')}: ${r['text']}', raw: true),
            if (r['problem'] case final String problem) small(problem, tone: Tone.danger),
          ]),
        ),
        TextButton(onPressed: () => chat.forget(r), child: Text(tr('Delete'))),
      ]);

  Widget _question(Question q) => InkWell(
        onTap: chat.busy ? null : () => _ask(q),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 11),
          child: Row(children: [
            Expanded(child: Text(tr(q.text), style: TextStyle(fontSize: 14, height: 1.35, color: context.colors.text))),
            const SizedBox(width: 8),
            Icon(Icons.chevron_right, size: 20, color: context.colors.muted),
          ]),
        ),
      );

  /// The areas stay within reach during a chat. An open one shows its questions in a second row.
  Widget _chatBar() {
    Widget row(List<Widget> chips) => SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          padding: const EdgeInsets.symmetric(horizontal: 12),
          child: Row(children: [for (final c in chips) Padding(padding: const EdgeInsets.only(right: 6), child: c)]),
        );
    return DecoratedBox(
      decoration: BoxDecoration(color: context.colors.surface, border: Border(top: BorderSide(color: context.colors.line))),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          row([
            for (final name in areas.keys)
              ChoiceChip(
                label: Text(tr(name)),
                selected: name == _area,
                showCheckmark: false,
                labelStyle: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: name == _area ? context.colors.onPrimary : context.colors.muted),
                onSelected: (on) => setState(() => _area = on ? name : null),
              ),
          ]),
          if (_area != null)
            row([
              for (final q in areas[_area]!)
                ActionChip(label: Text(tr(q.text), style: const TextStyle(fontSize: 12.5)), onPressed: chat.busy ? null : () => _ask(q), side: BorderSide(color: context.colors.line)),
            ]),
        ]),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final messages = chat.messages, loose = chat.looseCards;
    final waiting = loose.where((a) => a['status'] == 'pending').length;
    return Column(
      children: [
        Expanded(
          child: RefreshIndicator(
            onRefresh: refresh,
            child: ListView(
              controller: _scroll,
              physics: const AlwaysScrollableScrollPhysics(),
              keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 12),
              children: spaced([
                Center(
                  child: Text(
                    tr('Campus Agent'),
                    textAlign: TextAlign.center,
                    style: TextStyle(fontSize: 21, fontWeight: FontWeight.w700, color: context.colors.text),
                  ),
                ),
                MemoryPanel(refreshTick: _memoryTick + chat.memoryVersion, onChanged: chat.keepMemory),
                if (messages.isNotEmpty)
                  Align(
                    alignment: Alignment.centerRight,
                    child: Btn('Clear', chat.busy ? null : chat.clear, tone: Tone.neutral, tonal: true, icon: Icons.delete_outline),
                  ),
                if (error != null) errorBanner(error!, onRetry: refresh),
                if (loose.isNotEmpty) ...[
                  waiting > 0 ? small('Pending approvals ($waiting)', tone: Tone.warning, weight: FontWeight.w600) : small('Actions', weight: FontWeight.w600),
                  for (final a in loose) ActionCard(chat, a, key: ValueKey('${a['id']}')),
                ],
                if (messages.isEmpty) ...[
                  Tabs(value: _area ?? areas.keys.first, options: {for (final name in areas.keys) name: name}, onChanged: (v) => setState(() => _area = v)),
                  Panel(gap: 0, children: [
                    for (final (i, q) in areas[_area ?? areas.keys.first]!.indexed) ...[if (i > 0) const Divider(height: 1), _question(q)],
                  ]),
                ],
                for (final m in messages) ...[
                  if (m.text.isNotEmpty) _bubble(m.text, mine: m.role == 'user'),
                  for (final r in m.results) ?_result(r),
                  for (final r in m.remembered) _remembered(r),
                ],
                if (chat.busy && chat.partial.isNotEmpty)
                  _bubble(chat.partial)
                else if (chat.busy)
                  Row(children: [
                    const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                    const SizedBox(width: 8),
                    Expanded(child: small(chat.status.isEmpty ? 'Looking into your question…' : chat.status)),
                  ]),
                if (chat.error != null) Notice(chat.error!, tone: Tone.danger), // at the end, where the student is reading
              ], 12),
            ),
          ),
        ),
        if (messages.isNotEmpty) _chatBar(),
        DecoratedBox(
          decoration: BoxDecoration(color: context.colors.surface, border: Border(top: BorderSide(color: context.colors.line))),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
            child: Row(children: [
              Expanded(child: Field(_input, 'Ask the campus agent…', max: 2000, onSubmitted: (_) => _send())),
              const SizedBox(width: 8),
              IconButton.filled(
                tooltip: tr('Send message'),
                style: IconButton.styleFrom(foregroundColor: context.colors.onPrimary),
                onPressed: chat.busy ? null : _send,
                icon: const Icon(Icons.send),
              ),
            ]),
          ),
        ),
      ],
    );
  }
}
