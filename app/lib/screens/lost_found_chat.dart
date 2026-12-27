import 'dart:async';

import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

const lostFoundUrl = '/api/lost-found';

/// The anonymous chat of one match. Completes when it is closed.
Future<void> openMatchChat(BuildContext context, int matchId, {String? title}) => showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => _MatchChat(matchId, title),
    );

/// Asks first, because this closes the listing for both sides. Returns true if it was sent.
Future<bool> returnItem(BuildContext context, int matchId) async {
  final sure = await confirm(context, 'Was the item handed over?', 'Both listings close and the chat becomes read-only. This cannot be undone.', 'Yes, handed over');
  if (!sure) return false;
  await api('$lostFoundUrl/matches/$matchId/resolve', method: 'POST', headers: await asLostFound(), body: const {});
  return true;
}

class _MatchChat extends StatefulWidget {
  const _MatchChat(this.matchId, this.title);
  final int matchId;
  final String? title;

  @override
  State<_MatchChat> createState() => _MatchChatState();
}

class _MatchChatState extends LoaderState<_MatchChat> {
  final input = TextEditingController(), scroll = ScrollController();
  List<Json> messages = [];
  String me = '', role = '';
  bool locked = false, loading = true, busy = false;

  String get url => '$lostFoundUrl/matches/${widget.matchId}';

  @override
  Duration get every => const Duration(milliseconds: 2500);

  @override
  void dispose() {
    input.dispose();
    scroll.dispose();
    super.dispose();
  }

  @override
  Future<void> load() async {
    final headers = await asLostFound();
    final Json d;
    try {
      d = await api('$url/messages', headers: headers);
    } finally {
      update(() => loading = false);
    }
    final next = listOf(d['messages']), grew = next.length != messages.length;
    update(() {
      me = headers['X-User-Id']!;
      messages = next;
      locked = truthy(d['is_locked']);
      role = '${d['viewer_role']}';
    });
    if (!grew) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (scroll.hasClients) scroll.jumpTo(scroll.position.maxScrollExtent);
    });
  }

  Future<void> run(Future<void> Function() action) async {
    if (busy) return;
    setState(() => busy = true);
    await act(() async {
      await action();
      await load();
    });
    update(() => busy = false);
  }

  void send() {
    final text = input.text.trim();
    if (text.isEmpty) return;
    // The server knows which side this phone is on and names the sender itself.
    run(() async {
      await api('$url/messages', method: 'POST', headers: await asLostFound(), body: {'content': text});
      input.clear();
    });
  }

  Widget bubble(Json m) {
    if (m['sender_id'] == 'system') return Notice('${m['content']}', tone: Tone.neutral);
    final c = context.colors, mine = m['sender_id'] == me;
    return Align(
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        constraints: const BoxConstraints(maxWidth: 280),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          color: mine ? c.primary : c.background,
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: mine ? c.primary : c.line),
        ),
        child: Column(crossAxisAlignment: mine ? CrossAxisAlignment.end : CrossAxisAlignment.start, children: [
          Text('${m['content']}', style: TextStyle(color: mine ? c.onPrimary : c.text, fontSize: 14, height: 1.35)),
          const SizedBox(height: 2),
          Text(tr(mine ? timeAgo(m['created_at']) : '${m['sender_alias']} · ${timeAgo(m['created_at'])}'), style: TextStyle(color: mine ? c.onPrimary : c.muted, fontSize: 11)),
        ]),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Padding(
        padding: EdgeInsets.fromLTRB(16, 14, 16, 16 + MediaQuery.viewInsetsOf(context).bottom),
        child: SizedBox(
          height: MediaQuery.sizeOf(context).height * .78,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  strong(widget.title ?? 'Match #${widget.matchId}', size: 16),
                  if (role.isNotEmpty) small(role == 'finder' ? 'You found this item' : 'You are looking for this item'),
                ]),
              ),
              Pill(locked ? 'Closed' : 'Anonymous chat', tone: locked ? Tone.neutral : Tone.success),
              IconButton(tooltip: tr('Close'), onPressed: () => Navigator.pop(context), icon: const Icon(Icons.close)),
            ]),
            const Divider(height: 18),
            Expanded(
              child: loading
                  ? const Center(child: CircularProgressIndicator())
                  : messages.isEmpty
                      ? Center(child: small('Write first and agree on a place and time.'))
                      : ListView(controller: scroll, children: spaced([for (final m in messages) bubble(m)], 8)),
            ),
            const SizedBox(height: 10),
            if (error != null) ...[Notice(error!, tone: Tone.danger), const SizedBox(height: 8)],
            if (locked)
              const Notice('Item returned — chat is closed (read-only).', tone: Tone.neutral)
            else ...[
              Row(children: [
                Expanded(child: Field(input, 'Suggest a meetup spot & time…', onSubmitted: (_) => send())),
                const SizedBox(width: 8),
                IconButton.filled(
                  tooltip: tr('Send message'),
                  style: IconButton.styleFrom(foregroundColor: context.colors.onPrimary),
                  onPressed: busy || loading ? null : send,
                  icon: const Icon(Icons.send),
                ),
              ]),
              const SizedBox(height: 8),
              Btn('Item returned', busy || loading ? null : () => run(() => returnItem(context, widget.matchId)), tone: Tone.success, tonal: true, icon: Icons.check_circle_outline),
            ],
          ]),
        ),
      );
}
