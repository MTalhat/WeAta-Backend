import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api.dart';
import '../notify.dart';
import '../ui.dart';
import 'library.dart';
import 'lost_found_chat.dart';
import 'lost_found_forms.dart';
import 'lost_found_staff.dart';

class LostFoundScreen extends StatefulWidget {
  const LostFoundScreen({super.key});

  @override
  State<LostFoundScreen> createState() => _LostFoundScreenState();
}

class _LostFoundScreenState extends LoaderState<LostFoundScreen> with LiveRefresh {
  List<Json> items = [], matches = [], unread = [];
  Json? stats;
  String me = '', view = 'matches';
  bool busy = false;
  String? message;
  Set<int>? known; // open matches already shown; null until the first load
  int? chatOpen;
  ({String text, int match})? banner;

  @override
  Duration get every => const Duration(seconds: 15);

  @override
  bool concerns(Json event) {
    if (event['type'] == 'lf_message') {
      final id = event['match_id'], m = event['message'];
      if (m is Json && m['sender_id'] != me && id != chatOpen && matches.any((x) => x['id'] == id)) alert('New message about your match', id as int);
      return false;
    }
    return '${event['type']}'.startsWith('lf_');
  }

  void alert(String text, int match) {
    HapticFeedback.vibrate();
    SystemSound.play(SystemSoundType.alert);
    notify.show(id: 3000 + match, title: 'Lost & Found', body: text);
    update(() => banner = (text: text, match: match));
  }

  @override
  Future<void> load() async {
    final headers = await asLostFound();
    final d = await api(lostFoundUrl, headers: headers);
    final all = listOf(d['matches']), next = [for (final over in const [false, true]) ...all.where((m) => (m['status'] == 'RESOLVED') == over)];
    final open = {for (final m in next) if (m['status'] == 'ACTIVE') m['id'] as int};
    final fresh = known == null ? const <int>{} : open.difference(known!);
    update(() {
      me = headers['X-User-Id']!;
      items = listOf(d['items']);
      matches = next;
      unread = listOf(d['notifications']).where((n) => !truthy(n['is_read'])).toList();
      stats = d['stats'] is Json ? d['stats'] as Json : null;
      known = open;
      if (banner != null && !open.contains(banner!.match)) banner = null;
    });
    if (fresh.isNotEmpty) alert('A match was found', fresh.first);
  }

  void open(String next) => setState(() {
        view = next;
        message = null;
        error = null;
      });

  Future<void> run(Future<void> Function() action) async {
    if (busy) return;
    setState(() => busy = true);
    await act(() async {
      await action();
      await load();
    });
    update(() => busy = false);
  }

  Future<Json> post(String path, {String method = 'POST'}) async => api('$lostFoundUrl/$path', method: method, headers: await asLostFound());

  Future<void> sent(String text, {required bool matched}) async {
    await refresh();
    update(() {
      view = matched ? 'matches' : 'my';
      banner = null; // the message below says it
      message = text;
    });
  }

  Future<void> chat(int id, String? title) async {
    setState(() {
      chatOpen = id;
      notify.activeLfChatMatchId = id;
      if (banner?.match == id) banner = null;
    });
    final read = [for (final n in unread) if (n['match_id'] == id) n['id']];
    await openMatchChat(context, id, title: title);
    chatOpen = null;
    notify.activeLfChatMatchId = null;
    if (!mounted) return;
    await act(() async {
      for (final n in read) {
        await post('notifications/$n/read', method: 'PATCH');
      }
      await load();
    });
  }

  bool lostByMe(Json match) => items.any((i) => i['id'] == match['lost_item_id']);

  Future<void> reject(Json m) async {
    final mine = lostByMe(m);
    if (!await confirm(context, mine ? 'Is this not your item?' : 'Is this the wrong person?', 'The match and its chat disappear for both sides. Your listing stays open. This cannot be undone.', 'Yes, remove the match')) return;
    await run(() => post('matches/${m['id']}/reject'));
  }

  Future<void> remove(Json i) async {
    if (!await confirm(context, 'Delete this listing?', 'Its matches and chats are deleted too. This cannot be undone.', 'Yes, delete it')) return;
    await run(() => post('${i['id']}', method: 'DELETE'));
  }

  @override
  Widget build(BuildContext context) {
    final active = matches.where((m) => m['status'] == 'ACTIVE').length, b = banner;
    return page(
      title: 'Lost & Found',
      subtitle: 'Listings are not public; only the owner and the matched person see them.',
      action: Tabs(
        value: view,
        options: {
          'matches': 'Matches ($active)',
          'lost': 'I lost something',
          'found': 'I found something',
          'my': 'My listings (${items.length})',
          'staff': 'Staff login',
        },
        onChanged: (v) => v == 'staff' ? openStaff(context) : open(v),
      ),
      children: [
        if (b != null)
          Panel(tone: Tone.success, children: [
            strong(b.text),
            Row(children: [
              Expanded(child: Btn('Open chat', () => chat(b.match, null), icon: Icons.chat_bubble_outline)),
              const SizedBox(width: 8),
              Btn('Close', () => setState(() => banner = null), tone: Tone.neutral, tonal: true),
            ]),
          ]),
        if (message != null) Notice(message!),
        // Keyed: an alert that appears above must not empty a half-filled form.
        ...switch (view) {
          'lost' => [LostForm(key: const ValueKey('lost'), onSent: sent)],
          'found' => [FoundForm(key: const ValueKey('found'), onSent: sent)],
          'my' => _mine(),
          _ => _matches(),
        },
      ],
    );
  }

  List<Widget> _matches() => [
        if (unread.isNotEmpty)
          Panel(tone: Tone.warning, children: [
            section('New alerts (${unread.length})'),
            for (final n in unread.take(5)) small('${n['message']} · ${timeAgo(n['created_at'])}', tone: Tone.neutral),
            Btn('Mark all as read', busy ? null : () => run(() => post('notifications/read-all')), tone: Tone.neutral, tonal: true, icon: Icons.done_all),
          ]),
        if (matches.isEmpty) const Notice('No matches yet. When a lost and a found item match, both sides see it here and can chat.', tone: Tone.neutral),
        ...matches.map(_match),
      ];

  Widget _match(Json m) {
    Json side(String key) => m[key] is Json ? m[key] as Json : const {};
    final f = side('found_item'), l = side('lost_item'), mine = lostByMe(m);
    final id = m['id'] as int, over = m['status'] == 'RESOLVED', left = m['custody_type'] == 'DROPPED_OFF';
    final score = (m['score'] as num? ?? 0).round(), title = '${f['public_title'] ?? 'Match #$id'}';
    return Panel(key: ValueKey('m$id'), tone: over ? null : Tone.success, children: [
      Row(children: [
        Expanded(
          child: Wrap(spacing: 6, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
            Pill('$score% match', tone: score >= 80 ? Tone.success : Tone.warning),
            Pill(itemCategories[f['category']] ?? '${f['category_label']}'),
            if (over) const Pill('Returned', tone: Tone.success, icon: Icons.check),
          ]),
        ),
        const SizedBox(width: 8),
        small(timeAgo(m['created_at'])),
      ]),
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (f['image_path'] != null) ...[
          PhotoThumb('${f['image_path']}', size: 72),
          const SizedBox(width: 10),
        ],
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced([
          strong(title, size: 15.5),
          small('Found: ${f['location_text']} · ${f['reporter_alias']}'),
          small('Lost: ${l['public_title']} · ${l['location_text']}'),
        ], 3))),
      ]),
      if (m['matched_fields'] case final List fields when fields.isNotEmpty)
        Wrap(spacing: 6, runSpacing: 6, children: [for (final x in fields) if ('$x'.contains(' ')) Pill('$x', tone: Tone.info)]),
      if (!over && left)
        Notice('Left at: ${m['dropoff_location']}', tone: Tone.warning)
      else if (!over)
        small('The finder has the item. Names and phone numbers are not shared.'),
      Btn(over ? 'View closed chat' : left ? 'Ask a question' : 'Open chat', () => chat(id, title), tonal: over || left, icon: Icons.chat_bubble_outline),
      if (!over)
        Row(children: [
          Expanded(child: Btn(mine ? 'I got it back' : 'Handed over', busy ? null : () => run(() => returnItem(context, id)), tone: Tone.success, tonal: true, icon: Icons.check_circle_outline)),
          const SizedBox(width: 8),
          Expanded(child: Btn(mine ? 'Not my item' : 'Wrong match', busy ? null : () => reject(m), tone: Tone.danger, tonal: true, icon: Icons.close)),
        ]),
    ]);
  }

  List<Widget> _mine() => [
        if (stats != null)
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
            decoration: BoxDecoration(
              color: context.colors.surface,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: context.colors.line),
            ),
            child: Row(children: [
              Container(
                width: 30,
                height: 30,
                decoration: BoxDecoration(color: context.colors.soft, borderRadius: BorderRadius.circular(8)),
                child: Icon(Icons.lock_outline, size: 16, color: context.colors.primary),
              ),
              const SizedBox(width: 10),
              Expanded(child: small('Waiting in the private pool: ${stats!['open_found_count'] ?? 0} found, ${stats!['open_lost_count'] ?? 0} lost', tone: Tone.neutral)),
            ]),
          ),
        if (items.isEmpty) const Notice('You have no private listings yet. Other people\'s listings are not shown here.', tone: Tone.neutral),
        ...items.map(_item),
      ];

  Widget _item(Json i) {
    final secret = truthy(i['is_sensitive']), found = i['entry_type'] == 'found', over = i['status'] == 'returned';
    // The server keeps a matched listing 'open', so this comes from the matches.
    final matched = matches.any((m) => m['status'] == 'ACTIVE' && (m['lost_item_id'] == i['id'] || m['found_item_id'] == i['id']));
    final a = i['attributes'] is Json ? i['attributes'] as Json : const <String, dynamic>{};
    final traits = {
      for (final key in const ['primary_color', 'secondary_color', 'brand', 'material']) if ('${a[key] ?? ''}'.isNotEmpty) '${a[key]}'.toLowerCase(),
      ?sizes[a['size']],
      ...?(a['distinctive_tags'] as List?)?.map((x) => '#$x'),
    };
    return Panel(key: ValueKey(i['id']), children: [
      Row(children: [
        Expanded(child: Wrap(spacing: 6, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Pill(found ? 'I found it' : 'I lost it', tone: found ? Tone.success : Tone.danger),
          Pill(itemCategories[i['category']] ?? '${i['category_label']}'),
          if (secret) const Pill('Details hidden', tone: Tone.warning, icon: Icons.lock_outline),
          small(timeAgo(i['created_at'])),
        ])),
        if (!over) IconButton(tooltip: tr('Delete listing'), onPressed: busy ? null : () => remove(i), icon: const Icon(Icons.delete_outline, size: 20)),
      ]),
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (i['image_path'] != null) PhotoThumb('${i['image_path']}', size: 76),
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced([
          strong('${i['public_title']}'),
          small(secret ? 'Name, ID number and photo are hidden.' : '${i['public_description'] ?? ''}', tone: Tone.neutral),
          small('${i['location_text']} · ${i['reporter_alias']}'),
          if (i['custody_type'] == 'DROPPED_OFF') small('Left at: ${i['dropoff_location']}'),
        ], 4))),
      ]),
      if (traits.isNotEmpty) Wrap(spacing: 6, runSpacing: 6, children: [for (final x in traits) Pill(x)]),
      if (over)
        small('Returned', tone: Tone.success, weight: FontWeight.w600)
      else if (matched)
        small('Matched. See the Matches tab.', tone: Tone.success, weight: FontWeight.w600)
      else
        small('Waiting for a match', tone: Tone.warning),
    ]);
  }
}
