import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

const _starters = [
  'Where is the shortest lunch line right now and a free quiet library desk?',
  'Did anyone find a charger, mouse, or student ID card?',
  'Which campus tables are currently open to collaborating?',
];

class RagScreen extends StatefulWidget {
  const RagScreen({super.key});

  @override
  State<RagScreen> createState() => _RagScreenState();
}

final _savedRagMessages = <({bool mine, String text, List<String> sources, String? took})>[
  (mine: false, text: 'Ask me about live campus state: free seats, dining wait times, public Lost & Found items or campus hours.', sources: const [], took: null),
];

class _RagScreenState extends State<RagScreen> {
  final input = TextEditingController(), scroll = ScrollController();
  bool busy = false;
  List<({bool mine, String text, List<String> sources, String? took})> get messages => _savedRagMessages;

  @override
  void dispose() {
    input.dispose();
    scroll.dispose();
    super.dispose();
  }

  void add(bool mine, String text, {List<String> sources = const [], String? took}) {
    if (!mounted) return;
    setState(() => messages.add((mine: mine, text: text, sources: sources, took: took)));
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (scroll.hasClients) scroll.animateTo(scroll.position.maxScrollExtent, duration: const Duration(milliseconds: 250), curve: Curves.easeOut);
    });
  }

  Future<void> ask(String text) async {
    final q = text.trim();
    if (q.isEmpty || busy) return;
    input.clear();
    busy = true;
    add(true, q);
    try {
      final res = await api('/api/rag/ask', method: 'POST', body: {'question': q}, usesModel: true);
      busy = false;
      add(false, '${res['answer']}', sources: [...?(res['sources'] as List?)?.cast<String>()], took: seconds(res['latency_ms']));
    } on ApiError catch (e) {
      busy = false;
      add(false, 'The local model did not answer. ${e.message}');
    }
  }

  @override
  Widget build(BuildContext context) => Column(children: [
        Expanded(
          child: ListView(controller: scroll, padding: const EdgeInsets.fromLTRB(16, 20, 16, 12), children: spaced([
            strong('Ask Campus', size: 21),
            for (final s in _starters) Align(alignment: Alignment.centerLeft, child: ActionChip(label: Text(tr(s), softWrap: true, maxLines: 3), labelStyle: TextStyle(fontSize: 12.5, color: context.colors.text), onPressed: busy ? null : () => ask(tr(s)))),
            for (final m in messages)
              Align(
                alignment: m.mine ? Alignment.centerRight : Alignment.centerLeft,
                child: Container(
                  constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * .84),
                  padding: const EdgeInsets.all(13),
                  decoration: BoxDecoration(color: m.mine ? context.colors.primary : context.colors.surface, borderRadius: BorderRadius.circular(16), border: Border.all(color: m.mine ? context.colors.primary : context.colors.line)),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced([
                    m.mine
                        ? SelectableText(m.text, style: TextStyle(fontSize: 14.5, height: 1.45, color: context.colors.onPrimary))
                        : MarkdownBody(m.took == null ? tr(m.text) : m.text),
                    if (m.took != null) small('Local model · ${m.took}'),
                    if (m.sources.isNotEmpty) Wrap(spacing: 5, runSpacing: 5, children: [for (final s in m.sources) Pill(s)]),
                  ], 6)),
                ),
              ),
            if (busy) small('Looking at live campus data…', tone: Tone.primary),
          ], 10)),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 6, 16, 10),
          child: Row(children: [
            Expanded(child: Field(input, 'Ask about seats, food, lost items…', onSubmitted: ask)),
            const SizedBox(width: 8),
            Btn('Ask', () => ask(input.text), busy: busy),
          ]),
        ),
      ]);
}
