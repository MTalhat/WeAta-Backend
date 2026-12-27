import 'dart:async';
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
  List<Json> items = [], claims = [], activeMatches = [], notifications = [];
  Json? stats;
  String view = 'matches';
  bool busy = false;
  String? message;
  List<Json>? matches;

  // One set of fields; each form uses the ones it shows.
  Uint8List? photo;
  String category = 'id_card', building = 'Engineering Hall';
  final title = TextEditingController(), text = TextEditingController(), spot = TextEditingController();
  final owner = TextEditingController(), last4 = TextEditingController(), alias = TextEditingController();

  @override
  Duration? get every => const Duration(seconds: 6);

  @override
  Future<void> load() async {
    final hdrs = await asMe();
    final d = await api(_base, headers: hdrs);
    update(() {
      items = listOf(d['items']);
      claims = listOf(d['claims']);
      activeMatches = listOf(d['matches']);
      notifications = listOf(d['notifications']);
      stats = d['stats'] is Json ? d['stats'] as Json : null;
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
        final hdrs = await asMe();
        final res = await apiForm('$_base/found', {'building': building, 'location_text': or(spot, tr('Main Lobby')), 'reporter_alias': or(alias, tr('Finder')), 'hint': text.text}, image: photo, headers: hdrs);
        update(() {
          message = '${res['privacy_action']} (${seconds(res['latency_ms'])}, matches: ${res['auto_matches_created']})';
          photo = null;
        });
      });

  void sendLost() => run(() async {
        final hdrs = await asMe();
        final secret = _private.contains(category);
        final res = await api('$_base/lost', method: 'POST', headers: hdrs, body: {
          'category': category,
          'title': or(title, tr('Lost Item')),
          'description': text.text,
          'free_text': text.text.trim().isNotEmpty ? text.text.trim() : title.text.trim(),
          'owner_name': secret && owner.text.trim().isNotEmpty ? owner.text.trim() : null,
          'id_last4': secret && last4.text.trim().isNotEmpty ? last4.text.trim() : null,
          'building': building,
          'location_text': or(spot, building),
          'reporter_alias': or(alias, tr('Student')),
        });
        update(() {
          message = res['auto_matches_created'] > 0
              ? '🎯 Eşleşme bulundu! Sohbet sekmesinden buluşma planlayabilirsin.'
              : '🔒 Kayıp ilanın gizli havuza kaydedildi — eşleşen eşya bulununca bildirim gelecek.';
          for (final c in [title, text, owner, last4]) {
            c.clear();
          }
        });
      });

  void verify() => run(() async {
        final hdrs = await asMe();
        final res = await api('$_base/check-match', method: 'POST', headers: hdrs, body: {'owner_name': owner.text, 'id_last4': last4.text, 'claimant_alias': or(alias, or(owner, tr('Owner')))});
        update(() => matches = truthy(res['matched']) ? listOf(res['matches']) : []);
      });

  Future<void> claim(Json item) async {
    final who = TextEditingController(), where = TextEditingController(text: tr('Meet at Student Union lobby'));
    final ok = await sheet<bool>(context, 'Claim ${item['public_title']}', (context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced([
          Field(who, 'Your name or alias'),
          Field(where, 'Pickup spot & time'),
          Btn('Create handoff code', () => Navigator.pop(context, true)),
        ], 10)));
    if (ok == true && mounted) {
      await run(() => api('$_base/claims', method: 'POST', body: {'found_item_id': item['id'], 'claimant_alias': or(who, tr('Owner')), 'handoff_note': where.text}));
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

  Future<void> openChat(int matchId, {String? title, String? subtitle}) async {
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (_) => _MatchChatSheet(matchId: matchId, title: title, subtitle: subtitle),
    );
    if (mounted) await refresh(quiet: true);
  }

  @override
  Widget build(BuildContext context) {
    final activeCount = activeMatches.where((m) => m['status'] == 'ACTIVE').length;
    return page(
      title: 'Kayıp Eşya',
      subtitle: 'İlanlar herkese açık yayınlanmaz; yalnızca ilanı açan ve eşleşen kişi görür.',
      action: Tabs(
        value: view,
        options: {
          'matches': 'Eşleşmeler ($activeCount)',
          'my': 'İlanlarım (${items.length})',
          'found': 'Eşya Buldum',
          'lost': 'Eşyamı Kaybettim',
          'verify': 'Kimlik Doğrula',
        },
        onChanged: open,
      ),
      children: switch (view) {
        'matches' => _matchesView(),
        'found' => [_found()],
        'lost' => [_lost()],
        'verify' => [_verify()],
        _ => [
            if (stats != null)
              Notice('🔒 Gizli Havuz: ${stats!['open_found_count'] ?? 0} bulunan · ${stats!['open_lost_count'] ?? 0} kayıp bekliyor (başkalarının ilanları gizlidir).'),
            if (items.isEmpty) const Notice('Henüz kayıtlı gizli ilanın yok. Başkalarının ilanları burada listelenmez.', tone: Tone.neutral),
            ...items.map(_item),
            if (claims.isNotEmpty) _claims(),
          ],
      },
    );
  }

  Widget _item(Json i) {
    final secret = truthy(i['is_sensitive']), found = i['entry_type'] == 'found';
    return Panel(key: ValueKey(i['id']), children: [
      Wrap(spacing: 6, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
        Pill('${i['entry_type']}', tone: found ? Tone.success : Tone.danger),
        secret ? const Pill('Details hidden', tone: Tone.warning, icon: Icons.lock_outline) : Pill('${i['category']}'),
        small(timeAgo(i['created_at'])),
      ]),
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (!secret && i['image_path'] != null) PhotoThumb(i['image_path'], size: 76),
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced([
          strong('${i['public_title']}'),
          small(secret ? 'Name, ID number and photo are hidden.' : '${i['public_description'] ?? ''}', tone: Tone.neutral),
          small('${i['location_text']} · ${i['reporter_alias']}'),
        ], 4))),
      ]),
      if (i['status'] == 'returned')
        small('Teslim Edildi', tone: Tone.success, weight: FontWeight.w600)
      else
        small('🔒 Gizli havuzda eşleşme bekliyor', tone: Tone.warning),
    ]);
  }

  Widget _claims() => Panel(children: [
        section('Active claims & handoffs'),
        for (final c in claims) ...[
          const Divider(height: 1),
          small('${c['claim_code']} · ${c['public_title']}', tone: Tone.neutral, weight: FontWeight.w600),
          small('${c['claimant_alias']} (${c['handoff_note']})'),
          if (c['match_id'] is int)
            Btn(
              'Open chat',
              () => openChat(
                c['match_id'] as int,
                title: '${c['public_title']}',
                subtitle: '${c['claimant_alias']} · ${c['location_text'] ?? ''}',
              ),
              tone: Tone.primary,
              tonal: true,
              icon: Icons.chat_bubble_outline,
            ),
          c['status'] == 'completed' ? small('Completed', tone: Tone.success) : Btn(truthy(c['is_sensitive']) ? 'Verify & return' : 'Mark returned', () => complete(c), tonal: true),
        ],
      ]);

  List<Widget> _matchesView() => [
        if (notifications.isNotEmpty)
          Panel(children: [
            Row(children: [
              Expanded(child: section('Recent match alerts')),
              Icon(Icons.notifications_active_outlined, size: 16, color: context.colors.tone(Tone.success).base),
            ]),
            for (final n in notifications.take(6)) ...[
              const Divider(height: 1),
              small('${n['user_id']}: ${n['message']}', tone: Tone.neutral),
              if (n['match_id'] is int)
                Btn(
                  'Open chat',
                  () => openChat(n['match_id'] as int, title: 'Match #${n['match_id']}'),
                  tone: Tone.primary,
                  tonal: true,
                  icon: Icons.chat_bubble_outline,
                ),
            ],
          ]),
        if (activeMatches.isEmpty)
          const Notice('No matches yet. When an owner matches or claims an item, both sides get notified here with a meetup chat.', tone: Tone.neutral)
        else
          for (final m in activeMatches) ...[
            Builder(builder: (_) {
              final f = m['found_item'] is Json ? m['found_item'] as Json : const <String, dynamic>{};
              final l = m['lost_item'] is Json ? m['lost_item'] as Json : const <String, dynamic>{};
              final resolved = m['status'] == 'RESOLVED';
              final titleText = '${f['public_title'] ?? l['public_title'] ?? 'Match #${m['id']}'}';
              final subText = '${f['reporter_alias'] ?? 'Finder'} ↔ ${l['reporter_alias'] ?? 'Owner'} · ${f['location_text'] ?? 'Campus'}';
              final scoreVal = (m['score'] is num) ? (m['score'] as num).round() : 0;
              return Panel(
                children: [
                  Wrap(spacing: 6, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
                    Pill(resolved ? 'Closed' : 'Active', tone: resolved ? Tone.neutral : Tone.success),
                    Pill('$scoreVal% match', tone: Tone.info),
                    small(timeAgo(m['created_at'])),
                  ]),
                  strong(titleText),
                  small(subText),
                  Btn(
                    resolved ? 'View closed chat' : 'Open chat',
                    () => openChat(m['id'] as int, title: titleText, subtitle: subText),
                    tone: Tone.primary,
                    tonal: true,
                    icon: Icons.chat_bubble_outline,
                  ),
                ],
              );
            }),
          ],
      ];

  Widget get _place => Pick(value: building, options: same(buildings), onChanged: (v) => setState(() => building = v));

  Widget _found() => Panel(children: [
        PhotoBox(photo: photo, label: 'Photo of the found item or ID card', onChanged: (p) => setState(() => photo = p)),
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
          small('Kept private, used only for matching:', tone: Tone.warning),
          Field(owner, 'Full name on the ID'),
          Field(last4, 'Last 4 digits', max: 4),
        ],
        _place,
        Field(spot, 'Last seen spot'),
        Field(alias, 'Your alias or contact note'),
        Btn('Submit lost report', title.text.trim().isEmpty ? null : sendLost, busy: busy),
        if (message != null) Notice(message!),
      ]);

  Widget _verify() => Panel(children: [
        section('Private ID match'),
        small('Checks hidden ID cards without showing anyone else\'s data. Demo: Alex Morgan, 4821.'),
        Field(owner, 'Name printed on the ID'),
        Field(last4, 'Last 4 digits', max: 4),
        Field(alias, 'Your pickup alias'),
        Btn('Check private records', verify, busy: busy, icon: Icons.search),
        if (matches != null && matches!.isEmpty) const Notice('No matching ID found yet.', tone: Tone.neutral),
        for (final m in matches ?? const <Json>[]) ...[
          Notice('Match confirmed (${m['confidence']}%). Claim code ${m['claim_code']}. Found at ${m['location_text']} by ${m['finder_alias']}.'),
          if (m['match_id'] is int)
            Btn(
              'Open chat',
              () => openChat(
                m['match_id'] as int,
                title: 'Verified ID Match',
                subtitle: '${m['finder_alias']} · ${m['location_text']}',
              ),
              tone: Tone.primary,
              tonal: true,
              icon: Icons.chat_bubble_outline,
            ),
        ],
      ]);
}

class _MatchChatSheet extends StatefulWidget {
  const _MatchChatSheet({required this.matchId, this.title, this.subtitle});
  final int matchId;
  final String? title;
  final String? subtitle;

  @override
  State<_MatchChatSheet> createState() => _MatchChatSheetState();
}

class _MatchChatSheetState extends State<_MatchChatSheet> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  Timer? _poll;
  List<Json> _messages = [];
  bool _locked = false;
  bool _loading = true;
  bool _sending = false;
  String _role = 'owner';
  String? _error;

  @override
  void initState() {
    super.initState();
    _fetch();
    _poll = Timer.periodic(const Duration(milliseconds: 2500), (_) => _fetch(quiet: true));
  }

  @override
  void dispose() {
    _poll?.cancel();
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _scrollBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) {
        _scroll.jumpTo(_scroll.position.maxScrollExtent);
      }
    });
  }

  Future<void> _fetch({bool quiet = false}) async {
    try {
      final hdrs = await asMe();
      final d = await api('$_base/matches/${widget.matchId}/messages', headers: hdrs);
      if (!mounted) return;
      final msgs = listOf(d['messages']);
      final changed = msgs.length != _messages.length;
      setState(() {
        _messages = msgs;
        _locked = truthy(d['is_locked']);
        if (d['viewer_role'] == 'finder' || d['viewer_role'] == 'owner') {
          _role = '${d['viewer_role']}';
        }
        _loading = false;
        if (!quiet) _error = null;
      });
      if (changed) _scrollBottom();
    } on ApiError catch (e) {
      if (!mounted || quiet) return;
      setState(() {
        _loading = false;
        _error = e.message;
      });
    }
  }

  Future<void> _send() async {
    final text = _input.text.trim();
    if (text.isEmpty || _sending || _locked) return;
    setState(() {
      _sending = true;
      _error = null;
    });
    try {
      final hdrs = await asMe();
      final senderLabel = _role == 'finder' ? 'Eşyayı Bulan' : 'Eşyayı Arayan';
      await api(
        '$_base/matches/${widget.matchId}/messages',
        method: 'POST',
        headers: hdrs,
        body: {
          'sender_id': hdrs['X-User-Id'] ?? _role,
          'sender_role': _role,
          'sender_alias': senderLabel,
          'content': text,
        },
      );
      _input.clear();
      await _fetch(quiet: true);
    } on ApiError catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  Future<void> _resolve() async {
    setState(() => _error = null);
    try {
      final hdrs = await asMe();
      await api(
        '$_base/matches/${widget.matchId}/resolve',
        method: 'POST',
        headers: hdrs,
        body: {'resolved_by': hdrs['X-User-Id'] ?? _role},
      );
      await _fetch(quiet: true);
    } on ApiError catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final bottomInset = MediaQuery.of(context).viewInsets.bottom;
    final height = MediaQuery.of(context).size.height * 0.78;
    return Padding(
      padding: EdgeInsets.only(bottom: bottomInset),
      child: SizedBox(
        height: height,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Icon(Icons.chat_bubble_outline, color: context.colors.primary, size: 18),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      strong(widget.title ?? 'Match #${widget.matchId}'),
                      if (widget.subtitle != null && widget.subtitle!.isNotEmpty) small(widget.subtitle!),
                    ]),
                  ),
                  Pill(_locked ? 'Closed' : 'Live', tone: _locked ? Tone.neutral : Tone.success),
                  IconButton(
                    icon: const Icon(Icons.close),
                    onPressed: () => Navigator.pop(context),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: Tabs(
                      value: _role,
                      options: const {'owner': 'As owner', 'finder': 'As finder'},
                      onChanged: (v) => setState(() => _role = v),
                    ),
                  ),
                  if (!_locked) ...[
                    const SizedBox(width: 8),
                    Btn('Item returned', _resolve, tone: Tone.success, tonal: true, icon: Icons.check_circle_outline),
                  ],
                ],
              ),
              const Divider(height: 18),
              Expanded(
                child: _loading
                    ? const Center(child: CircularProgressIndicator())
                    : ListView.separated(
                        controller: _scroll,
                        itemCount: _messages.length,
                        separatorBuilder: (_, _) => const SizedBox(height: 8),
                        itemBuilder: (_, idx) {
                          final msg = _messages[idx];
                          final isSys = msg['sender_id'] == 'system';
                          if (isSys) {
                            return Notice('${msg['content']}', tone: Tone.success);
                          }
                          final mine = msg['sender_id'] == _role;
                          return Align(
                            alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
                            child: Container(
                              constraints: const BoxConstraints(maxWidth: 280),
                              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                              decoration: BoxDecoration(
                                color: mine ? context.colors.tone(Tone.primary).tint : context.colors.background,
                                borderRadius: BorderRadius.circular(14),
                                border: Border.all(color: mine ? context.colors.tone(Tone.primary).base.withValues(alpha: .3) : context.colors.line),
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  small('${msg['sender_alias'] ?? 'User'} · ${timeAgo(msg['created_at'])}', tone: mine ? Tone.primary : null),
                                  const SizedBox(height: 2),
                                  Text('${msg['content']}', style: TextStyle(color: context.colors.text, fontSize: 13.5, height: 1.35)),
                                ],
                              ),
                            ),
                          );
                        },
                      ),
              ),
              if (_error != null) ...[
                const SizedBox(height: 8),
                Notice(_error!, tone: Tone.danger),
              ],
              const SizedBox(height: 10),
              if (_locked)
                const Notice('Item returned — chat is closed (read-only).', tone: Tone.neutral)
              else
                Row(
                  children: [
                    Expanded(
                      child: Field(_input, 'Suggest a meetup spot & time…'),
                    ),
                    const SizedBox(width: 8),
                    IconButton.filled(
                style: IconButton.styleFrom(foregroundColor: context.colors.onPrimary),
                      onPressed: _sending ? null : _send,
                      icon: const Icon(Icons.send),
                    ),
                  ],
                ),
            ],
          ),
        ),
      ),
    );
  }
}
