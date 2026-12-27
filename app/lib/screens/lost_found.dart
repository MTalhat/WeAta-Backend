import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

const _base = '/api/lost-found';
const _private = {'id_card', 'bank_card', 'passport'};

class LostFoundScreen extends StatefulWidget {
  const LostFoundScreen({super.key});

  @override
  State<LostFoundScreen> createState() => _LostFoundScreenState();
}

class _LostFoundScreenState extends LoaderState<LostFoundScreen> {
  List<Json> items = [], claims = [];
  String view = 'feed';
  bool busy = false;
  String? message;
  List<Json>? matches;

  // One set of fields; each form uses the ones it shows.
  Uint8List? photo;
  String category = 'id_card', building = 'Engineering Hall';
  final title = TextEditingController(), text = TextEditingController(), spot = TextEditingController();
  final owner = TextEditingController(), last4 = TextEditingController(), alias = TextEditingController();

  @override
  Future<void> load() async {
    final d = await api(_base);
    update(() {
      items = listOf(d['items']);
      claims = listOf(d['claims']);
    });
  }

  @override
  void dispose() {
    for (final c in [title, text, spot, owner, last4, alias]) {
      c.dispose();
    }
    super.dispose();
  }

  void open(String next) => setState(() {
        view = next;
        message = null;
        matches = null;
        error = null;
        photo = null;
        for (final c in [title, text, spot, owner, last4]) {
          c.clear();
        }
      });

  Future<void> run(Future<void> Function() action) async {
    FocusScope.of(context).unfocus();
    setState(() {
      busy = true;
      message = null;
    });
    await act(() async {
      await action();
      await load();
    });
    update(() => busy = false);
  }

  String or(TextEditingController c, String fallback) => c.text.trim().isEmpty ? fallback : c.text.trim();

  void sendFound() => run(() async {
        final res = await apiForm('$_base/found', {'building': building, 'location_text': or(spot, 'Main Lobby'), 'reporter_alias': or(alias, 'Finder'), 'hint': text.text}, image: photo);
        update(() {
          message = '${res['privacy_action']} (${seconds(res['latency_ms'])}, matches: ${res['auto_matches_created']})';
          photo = null;
        });
      });

  void sendLost() => run(() async {
        final secret = _private.contains(category);
        final res = await api('$_base/lost', method: 'POST', body: {
          'category': category,
          'title': or(title, 'Lost Item'),
          'description': text.text,
          'owner_name': secret && owner.text.trim().isNotEmpty ? owner.text.trim() : null,
          'id_last4': secret && last4.text.trim().isNotEmpty ? last4.text.trim() : null,
          'building': building,
          'location_text': or(spot, building),
          'reporter_alias': or(alias, 'Student'),
        });
        update(() {
          message = res['auto_matches_created'] > 0 ? 'Match found! Check the claims in the public feed.' : 'Lost report saved. Private fields stay hidden.';
          for (final c in [title, text, owner, last4]) {
            c.clear();
          }
        });
      });

  void verify() => run(() async {
        final res = await api('$_base/check-match', method: 'POST', body: {'owner_name': owner.text, 'id_last4': last4.text, 'claimant_alias': or(alias, or(owner, 'Owner'))});
        update(() => matches = truthy(res['matched']) ? listOf(res['matches']) : []);
      });

  Future<void> claim(Json item) async {
    final who = TextEditingController(), where = TextEditingController(text: 'Meet at Student Union lobby');
    final ok = await sheet<bool>(context, 'Claim ${item['public_title']}', (context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced([
          Field(who, 'Your name or alias'),
          Field(where, 'Pickup spot & time'),
          Btn('Create handoff code', () => Navigator.pop(context, true)),
        ], 10)));
    if (ok == true && mounted) {
      await run(() => api('$_base/claims', method: 'POST', body: {'found_item_id': item['id'], 'claimant_alias': or(who, 'Owner'), 'handoff_note': where.text}));
    }
  }

  Future<void> complete(Json c) async {
    var body = <String, String>{};
    if (truthy(c['is_sensitive'])) {
      final code = TextEditingController();
      final entered = await sheet<String>(context, 'Verify and return', (context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced([
            small('Enter the claim code (ID-XXXX) or the last 4 digits of the ID.'),
            Field(code, 'ID-1234 or 1234'),
            Btn('Complete handoff', () => Navigator.pop(context, code.text.trim())),
          ], 10)));
      if (entered == null || entered.isEmpty || !mounted) return;
      body = entered.toUpperCase().startsWith('ID-') ? {'claim_code': entered} : {'last4': entered};
    }
    await run(() => api('$_base/claims/${c['id']}/verify', method: 'POST', body: body));
  }

  @override
  Widget build(BuildContext context) => page(
        title: 'Lost & Found',
        subtitle: 'Everyday items are shown openly. Names and numbers on IDs and cards stay hidden.',
        action: Tabs(value: view, options: const {'feed': 'Public feed', 'found': 'I found something', 'lost': 'Report lost', 'verify': 'Verify ID match'}, onChanged: open),
        children: switch (view) { 'found' => [_found()], 'lost' => [_lost()], 'verify' => [_verify()], _ => [...items.map(_item), if (claims.isNotEmpty) _claims()] },
      );

  Widget _item(Json i) {
    final secret = truthy(i['is_sensitive']), found = i['entry_type'] == 'found';
    return Panel(key: ValueKey(i['id']), border: secret ? amber.withValues(alpha: .4) : line, children: [
      Wrap(spacing: 6, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
        Pill('${i['entry_type']}', color: found ? emerald : rose),
        secret ? const Pill('Details hidden', color: amber, icon: Icons.lock_outline) : Pill('${i['category']}'),
        small(timeAgo(i['created_at'])),
      ]),
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (!secret && i['image_path'] != null) PhotoThumb(i['image_path'], size: 76),
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced([
          strong('${i['public_title']}'),
          small(secret ? 'Name, ID number and photo are hidden.' : '${i['public_description'] ?? ''}', color: soft),
          small('${i['location_text']} · ${i['reporter_alias']}'),
        ], 4))),
      ]),
      if (i['status'] == 'returned')
        small('Returned', color: emerald, weight: FontWeight.w600)
      else if (secret)
        Btn('Verify match', () => open('verify'), color: amber, tonal: true)
      else if (found)
        Btn('Claim', () => claim(i), tonal: true, icon: Icons.handshake_outlined)
      else
        small('${i['status']}', color: rose),
    ]);
  }

  Widget _claims() => Panel(children: [
        strong('Active claims & handoffs'),
        for (final c in claims) ...[
          const Divider(height: 1, color: line),
          small('${c['claim_code']} · ${c['public_title']}', color: Colors.white, weight: FontWeight.w600),
          small('${c['claimant_alias']} (${c['handoff_note']})'),
          c['status'] == 'completed' ? small('Completed', color: emerald) : Btn(truthy(c['is_sensitive']) ? 'Verify & return' : 'Mark returned', () => complete(c), tonal: true),
        ],
      ]);

  Widget get _place => Pick(value: building, options: same(buildings), onChanged: (v) => setState(() => building = v));

  Widget _found() => Panel(children: [
        PhotoBox(photo: photo, color: amber, label: 'Photo of the found item or ID card', onChanged: (p) => setState(() => photo = p)),
        _place,
        Field(spot, 'Exact spot'),
        Field(alias, 'Your name or alias'),
        Field(text, 'Optional hint'),
        Btn(busy ? 'Checking for private details…' : 'Analyze & publish safely', photo == null ? null : sendFound, busy: busy),
        if (message != null) Notice(message!),
      ]);

  Widget _lost() => Panel(children: [
        Pick(
          value: category,
          options: const {
            'id_card': 'Student ID card (private)',
            'bank_card': 'Bank / debit card (private)',
            'passport': 'Passport / license (private)',
            'charger': 'Charger / cable',
            'mouse': 'Mouse / electronics',
            'bottle': 'Water bottle',
            'other': 'Other item',
          },
          onChanged: (v) => setState(() => category = v),
        ),
        Field(title, 'Item title, e.g. Black mouse', onChanged: (_) => setState(() {})),
        Field(text, 'Identifying details (optional)', lines: 2),
        if (_private.contains(category)) ...[
          small('Kept private, used only for matching:', color: amber),
          Field(owner, 'Full name on the ID'),
          Field(last4, 'Last 4 digits', max: 4),
        ],
        _place,
        Field(spot, 'Last seen spot'),
        Field(alias, 'Your alias or contact note'),
        Btn('Submit lost report', title.text.trim().isEmpty ? null : sendLost, color: rose, busy: busy),
        if (message != null) Notice(message!),
      ]);

  Widget _verify() => Panel(children: [
        strong('Private ID match'),
        small('Checks hidden ID cards without showing anyone else\'s data. Demo: Alex Morgan, 4821.'),
        Field(owner, 'Name printed on the ID'),
        Field(last4, 'Last 4 digits', max: 4),
        Field(alias, 'Your pickup alias'),
        Btn('Check private records', verify, color: amber, busy: busy, icon: Icons.search),
        if (matches != null && matches!.isEmpty) const Notice('No matching ID found yet.', color: soft),
        for (final m in matches ?? const <Json>[]) Notice('Match confirmed (${m['confidence']}%). Claim code ${m['claim_code']}. Found at ${m['location_text']} by ${m['finder_alias']}.'),
      ]);
}
