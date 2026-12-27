import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

const _base = '/api/complaints';
const _status = {'open': ('Received', sky), 'assigned': ('In progress', amber), 'resolved': ('Resolved', emerald)};
const _levels = {'critical': ('Critical', '9–10', rose), 'high': ('High', '6–8', Color(0xFFFB923C)), 'medium': ('Medium', '4–5', amber), 'low': ('Low', '1–3', sky)};

Widget _priority(Json r) {
  final (label, _, color) = _levels[r['priority_level']]!;
  return Pill('Priority ${r['priority']}/10 · $label', color: color);
}

class ComplaintsScreen extends StatefulWidget {
  const ComplaintsScreen({super.key});

  @override
  State<ComplaintsScreen> createState() => _ComplaintsScreenState();
}

class _ComplaintsScreenState extends State<ComplaintsScreen> {
  // Open to everyone until the staff login exists. Hide it behind that login at merge.
  bool ops = false;

  @override
  Widget build(BuildContext context) {
    final tabs = Tabs(value: ops, options: const {false: 'My Reports', true: 'Dean / Ops'}, color: rose, onChanged: (v) => setState(() => ops = v));
    return ops ? _OpsView(tabs) : _MineView(tabs);
  }
}

class _MineView extends StatefulWidget {
  const _MineView(this.tabs);
  final Widget tabs;

  @override
  State<_MineView> createState() => _MineViewState();
}

class _MineViewState extends LoaderState<_MineView> {
  List<Json>? reports;
  Json? detail;
  Uint8List? photo;
  String building = buildings.first;
  final spot = TextEditingController(), note = TextEditingController();
  bool sending = false;
  String? sent;

  @override
  Duration get every => const Duration(seconds: 10);

  @override
  Future<void> load() async {
    final me = await asMe();
    final next = listOf((await api('$_base/mine', headers: me))['reports']);
    final open = detail;
    final changed = open != null && next.any((r) => r['id'] == open['id'] && r['status'] != open['status']);
    final nextDetail = changed ? (await api('$_base/mine/${open['id']}', headers: me))['report'] as Json : null;
    update(() {
      reports = next;
      if (nextDetail != null && detail?['id'] == nextDetail['id']) detail = nextDetail;
    });
  }

  @override
  void dispose() {
    spot.dispose();
    note.dispose();
    super.dispose();
  }

  Future<void> send() async {
    FocusScope.of(context).unfocus();
    setState(() {
      sending = true;
      sent = null;
    });
    await act(() async {
      final place = spot.text.trim();
      final res = await apiForm('$_base/snap', {'building': building, 'location_text': place.isEmpty ? 'Not specified' : place, 'note': note.text}, image: photo, headers: await asMe());
      update(() {
        sent = 'Report sent: ${res['report']['title']} (priority ${res['report']['priority']}/10)';
        photo = null;
        note.clear();
      });
    });
    update(() => sending = false);
    if (sent != null) await refresh(quiet: true);
  }

  Future<void> toggle(Json r) async {
    if (detail?['id'] == r['id']) return setState(() => detail = null);
    await act(() async {
      final res = await api('$_base/mine/${r['id']}', headers: await asMe());
      update(() => detail = res['report']);
    });
  }

  Future<void> reopen(Json r) => act(() async {
        final res = await api('$_base/mine/${r['id']}/reopen', method: 'POST', headers: await asMe());
        update(() => detail = res['report']);
        await load();
      });

  @override
  Widget build(BuildContext context) {
    final list = reports;
    return page(title: 'Campus Reports', subtitle: 'Only you see your reports. AI routes them to the right team.', action: widget.tabs, children: [
      Panel(children: [
        PhotoBox(photo: photo, color: rose, label: 'Add a photo (optional)', onChanged: (p) => setState(() => photo = p)),
        Pick(value: building, options: same(buildings), onChanged: (v) => setState(() => building = v)),
        Field(spot, 'Exact spot, e.g. 2nd floor', max: 120),
        Field(note, 'What is wrong?', lines: 3, max: 1000, onChanged: (_) => setState(() {})),
        Btn(sending ? 'Sending…' : 'Send Report', photo == null && note.text.trim().isEmpty ? null : send, color: rose, busy: sending),
        small('Your text and photo are analysed by Claude (Anthropic).'),
        if (sent != null) Notice(sent!),
      ]),
      if (list != null && list.isEmpty) Padding(padding: const EdgeInsets.all(20), child: Center(child: small('You have not sent a report yet.'))),
      if (list != null) ...list.map(_report),
    ]);
  }

  Widget _report(Json r) {
    final open = detail?['id'] == r['id'];
    final (label, color) = _status[r['status']]!;
    return Panel(key: ValueKey(r['id']), onTap: () => toggle(r), children: [
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (r['image_path'] != null) PhotoThumb(r['image_path']),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced([
            Wrap(spacing: 8, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [Pill(label, color: color), _priority(r), small(timeAgo(r['created_at']))]),
            strong(r['title']),
            small('${r['building']} · ${r['location_text']}'),
          ], 5)),
        ),
        Icon(open ? Icons.expand_less : Icons.expand_more, color: muted),
      ]),
      if (open) ...[
        const Divider(height: 1, color: line),
        if ('${r['note']}'.isNotEmpty) Text(r['note'], style: const TextStyle(fontSize: 14, height: 1.45, color: soft)),
        for (final (i, h) in listOf(detail!['history']).indexed)
          Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            small('${h['status'] == 'open' && i > 0 ? 'Reopened' : _status[h['status']]!.$1} · ${timeAgo(h['created_at'])}', color: soft),
            if (h['note'] != null) small(h['note']),
          ]),
        if (r['status'] == 'resolved') Btn('Still a problem', () => reopen(r), color: soft, tonal: true, icon: Icons.replay),
      ],
    ]);
  }
}

class _OpsView extends StatefulWidget {
  const _OpsView(this.tabs);
  final Widget tabs;

  @override
  State<_OpsView> createState() => _OpsViewState();
}

class _OpsViewState extends LoaderState<_OpsView> {
  List<Json> items = [];
  String? briefing;
  bool drafting = false;

  @override
  Duration get every => const Duration(seconds: 10);

  @override
  Future<void> load() async {
    final next = listOf((await api(_base))['complaints']);
    update(() => items = next);
  }

  Future<void> brief() async {
    setState(() => drafting = true);
    await act(() async {
      final res = await api('$_base/briefing', method: 'POST', usesModel: true);
      update(() => briefing = res['briefing']);
    });
    update(() => drafting = false);
  }

  Future<void> setStatus(Json c, String status) => act(() async {
        await api('$_base/${c['id']}', method: 'PATCH', body: {'status': status});
        await load();
      });

  @override
  Widget build(BuildContext context) => page(title: 'Campus Reports', subtitle: 'All issues, grouped and sorted by urgency.', action: widget.tabs, children: [
        Panel(border: rose.withValues(alpha: .35), children: [
          strong('Dean & Facilities Dispatch Briefing'),
          Btn(drafting ? 'Drafting…' : 'Generate AI Briefing', brief, color: rose, busy: drafting, icon: Icons.auto_awesome_outlined),
          if (briefing != null) SelectableText(briefing!, style: const TextStyle(fontSize: 13.5, height: 1.5, color: soft)),
        ]),
        for (final e in _levels.entries) ..._section('${e.value.$1} (${e.value.$2})', items.where((c) => c['status'] != 'resolved' && c['priority_level'] == e.key)),
        ..._section('Resolved', items.where((c) => c['status'] == 'resolved')),
      ]);

  List<Widget> _section(String title, Iterable<Json> list) => [
        if (list.isNotEmpty) strong('$title · ${list.length}', size: 16),
        for (final c in list)
          Panel(key: ValueKey(c['id']), children: [
            Wrap(spacing: 6, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
              _priority(c),
              Pill('${c['category']}'),
              Pill('${c['report_count']} ${c['report_count'] == 1 ? 'report' : 'reports'}', color: amber),
              if (truthy(c['needs_review'])) const Pill('Needs review', color: violet, icon: Icons.visibility_outlined),
              small(timeAgo(c['created_at'])),
            ]),
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (c['image_path'] != null) PhotoThumb(c['image_path']),
              Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced([strong(c['title']), small(c['summary'], color: soft), small('${c['building']} · ${c['location_text']} → ${c['suggested_team']}')], 4))),
            ]),
            Pick(value: c['status'] as String, options: const {'open': 'Open', 'assigned': 'Assigned', 'resolved': 'Resolved'}, label: 'Status', onChanged: (s) => setStatus(c, s)),
          ]),
      ];
}
