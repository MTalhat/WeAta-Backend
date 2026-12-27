import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';
import 'lost_found_chat.dart';
import 'lost_found_forms.dart';

/// Demo password. The server checks the same code, because an app-only check protects nothing.
const _staffCode = '1';

Future<void> openStaff(BuildContext context) async {
  final code = TextEditingController();
  var wrong = false;
  final ok = await sheet<bool>(context, 'Staff login', (_) => StatefulBuilder(builder: (context, set) {
        void enter() => code.text.trim() == _staffCode ? Navigator.pop(context, true) : set(() => wrong = true);
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced([
          Field(code, 'Password', hidden: true, number: true, onSubmitted: (_) => enter()),
          if (wrong) const Notice('Wrong password.', tone: Tone.danger),
          Btn('Log in', enter, icon: Icons.lock_open),
        ], 10));
      }));
  if (ok != true || !context.mounted) return;
  await Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => const _StaffScreen()));
}

enum _State { waiting, matched, returned }

/// Every listing in the system, read only. The server leaves out ID details and chats.
class _StaffScreen extends StatefulWidget {
  const _StaffScreen();

  @override
  State<_StaffScreen> createState() => _StaffScreenState();
}

class _StaffScreenState extends LoaderState<_StaffScreen> {
  List<Json> items = [], matches = [];
  Json? stats;
  bool missing = false; // this server cannot list everything
  _State? only;

  @override
  Future<void> load() async {
    Json d;
    var none = false;
    try {
      d = await api('$lostFoundUrl/admin', headers: const {'X-Staff-Code': _staffCode});
    } on ApiError catch (e) {
      if (e.status != 404 && e.status != 422) rethrow;
      none = true;
      d = await api(lostFoundUrl);
    }
    update(() {
      missing = none;
      items = none ? [] : listOf(d['items']);
      matches = none ? [] : listOf(d['matches']);
      stats = d['stats'] is Json ? d['stats'] as Json : null;
    });
  }

  List<Json> matchesOf(Json i) => [for (final m in matches) if (m['status'] != 'REJECTED' && (m['lost_item_id'] == i['id'] || m['found_item_id'] == i['id'])) m];

  _State stateOf(Json i) => i['status'] == 'returned' ? _State.returned : matchesOf(i).any((m) => m['status'] == 'ACTIVE') ? _State.matched : _State.waiting;

  int daysWaiting(Json i) => DateTime.now().difference(DateTime.tryParse('${i['created_at']}') ?? DateTime.now()).inDays;

  @override
  Widget build(BuildContext context) {
    int count(_State s) => items.where((i) => stateOf(i) == s).length;
    final shown = [for (final i in items) if (only == null || stateOf(i) == only) i];
    return Scaffold(
      appBar: const HeaderBar(title: 'Staff', subtitle: 'Lost & Found'),
      body: SafeArea(
        child: page(
          title: 'All lost & found listings',
          subtitle: 'Names and numbers on ID cards, card photos and chats are not shown here.',
          children: [
            if (stats case final s?)
              Panel(children: [
                small('Waiting: ${s['open_found_count'] ?? 0} found, ${s['open_lost_count'] ?? 0} lost', tone: Tone.neutral),
                small('Active matches: ${s['active_matches_count'] ?? 0}, returned listings: ${s['resolved_count'] ?? 0}', tone: Tone.neutral),
              ]),
            if (missing)
              const Notice('This server cannot list all listings yet, so only the totals are shown.', tone: Tone.warning)
            else ...[
              Tabs<_State?>(
                value: only,
                options: {
                  null: 'All (${items.length})',
                  _State.waiting: 'Waiting (${count(_State.waiting)})',
                  _State.matched: 'Matched (${count(_State.matched)})',
                  _State.returned: 'Returned (${count(_State.returned)})',
                },
                onChanged: (v) => setState(() => only = v),
              ),
              if (shown.isEmpty) const Notice('No listings here.', tone: Tone.neutral),
              ...shown.map(_card),
            ],
          ],
        ),
      ),
    );
  }

  Widget _card(Json i) {
    final found = i['entry_type'] == 'found', secret = truthy(i['is_sensitive']), state = stateOf(i), days = daysWaiting(i);
    return Panel(key: ValueKey(i['id']), children: [
      Wrap(spacing: 6, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
        Pill(found ? 'Found item' : 'Lost item', tone: found ? Tone.success : Tone.danger),
        Pill(itemCategories[i['category']] ?? '${i['category_label']}'),
        switch (state) {
          _State.returned => const Pill('Returned', tone: Tone.success, icon: Icons.check),
          _State.matched => const Pill('Matched', tone: Tone.info),
          _State.waiting => days >= 3 ? Pill('Waiting for $days days', tone: Tone.danger) : const Pill('Waiting', tone: Tone.warning),
        },
        small(timeAgo(i['created_at'])),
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
      for (final m in matchesOf(i))
        if (items.where((x) => x['id'] != i['id'] && (x['id'] == m['lost_item_id'] || x['id'] == m['found_item_id'])).firstOrNull case final other?)
          Notice('Matched with: ${other['public_title']} · ${(m['score'] as num? ?? 0).round()}% match · ${m['message_count'] ?? 0} messages', tone: Tone.info),
    ]);
  }
}
