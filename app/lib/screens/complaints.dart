import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:latlong2/latlong.dart';

import '../api.dart';
import '../ui.dart';
import 'campus_map.dart';

const _base = '/api/complaints';
const _status = {'open': ('Received', Tone.info), 'assigned': ('In progress', Tone.warning), 'resolved': ('Resolved', Tone.success)};
const _levels = {'critical': ('Critical', '9–10', Tone.danger), 'high': ('High', '6–8', Tone.warning), 'medium': ('Medium', '4–5', Tone.info), 'low': ('Low', '1–3', Tone.neutral)};

Widget _priority(Json r) {
  final (label, _, tone) = _levels[r['priority_level']]!;
  return Pill('Priority ${r['priority']}/10 · $label', tone: tone);
}

/// Reports made before the map have a typed spot instead of a point.
String _where(Json r) => r['lat'] == null ? '${r['building']} · ${r['location_text']}' : '${r['building']}';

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
    final tabs = Tabs(value: ops, options: const {false: 'My Reports', true: 'Dean / Ops'}, onChanged: (v) => setState(() => ops = v));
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
  Spot? spot;
  final note = TextEditingController();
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
    note.dispose();
    super.dispose();
  }

  Future<void> choose() => act(() async {
        final picked = await pickSpot(context, start: spot?.point);
        if (picked != null) update(() => spot = picked);
      });

  Future<void> send() async {
    final at = spot!.point;
    FocusScope.of(context).unfocus();
    setState(() {
      sending = true;
      sent = null;
    });
    await act(() async {
      final res = await apiForm('$_base/snap', {'lat': '${at.latitude}', 'lng': '${at.longitude}', 'note': note.text}, image: photo, headers: await asMe());
      update(() {
        sent = 'Report sent. Priority ${res['report']['priority']}/10';
        photo = null;
        spot = null;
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
        PhotoBox(photo: photo, label: 'Add a photo (required)', onChanged: (p) => setState(() => photo = p)),
        Btn(spot == null ? 'Choose location on map' : 'Near ${spot!.place}', choose, tone: spot == null ? Tone.neutral : Tone.success, tonal: true, icon: Icons.location_on_outlined),
        Field(note, 'Describe the problem, e.g. floor or room (optional)', lines: 3, max: 1000),
        Btn(sending ? 'Sending…' : 'Send Report', photo == null || spot == null ? null : send, busy: sending),
        small('Your text and photo are analysed by Claude (Anthropic).'),
        if (sent != null) Notice(sent!),
      ]),
      if (list != null && list.isEmpty) Padding(padding: const EdgeInsets.all(20), child: Center(child: small('You have not sent a report yet.'))),
      if (list != null) ...list.map(_report),
    ]);
  }

  Widget _report(Json r) {
    final open = detail?['id'] == r['id'];
    final (label, tone) = _status[r['status']]!;
    return Panel(key: ValueKey(r['id']), onTap: () => toggle(r), children: [
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (r['image_path'] != null) PhotoThumb(r['image_path']),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced([
            Wrap(spacing: 8, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [Pill(label, tone: tone), _priority(r), small(timeAgo(r['created_at']))]),
            strong('${r['note']}'.trim().isEmpty ? r['summary'] : r['note'], raw: true),
            small(_where(r)),
          ], 5)),
        ),
        Icon(open ? Icons.expand_less : Icons.expand_more),
      ]),
      if (open) ...[
        const Divider(height: 1),
        for (final (i, h) in listOf(detail!['history']).indexed)
          Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            small('${h['status'] == 'open' && i > 0 ? 'Reopened' : _status[h['status']]!.$1} · ${timeAgo(h['created_at'])}', tone: Tone.neutral),
            if (h['note'] != null) small(h['note'], raw: true),
          ]),
        if (r['status'] == 'resolved') Btn('Still a problem', () => reopen(r), tone: Tone.neutral, tonal: true, icon: Icons.replay),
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
      final res = await api('$_base/briefing', method: 'POST', headers: {'Accept-Language': language.value}, usesModel: true);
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
        Panel(children: [
          section('Dean & Facilities Dispatch Briefing'),
          Btn(drafting ? 'Drafting…' : 'Generate AI Briefing', brief, busy: drafting, icon: Icons.auto_awesome_outlined),
          if (briefing != null) SelectableText(briefing!, style: const TextStyle(fontSize: 13.5, height: 1.5)),
        ]),
        for (final e in _levels.entries) ..._section('${e.value.$1} (${e.value.$2})', items.where((c) => c['status'] != 'resolved' && c['priority_level'] == e.key)),
        ..._section('Resolved', items.where((c) => c['status'] == 'resolved')),
      ]);

  List<Widget> _section(String title, Iterable<Json> list) => [
        if (list.isNotEmpty) section('$title · ${list.length}', size: 16),
        for (final c in list)
          Panel(key: ValueKey(c['id']), children: [
            Wrap(spacing: 6, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
              _priority(c),
              Pill('${c['category']}'),
              Pill('${c['report_count']} ${c['report_count'] == 1 ? 'report' : 'reports'}'),
              if (truthy(c['needs_review'])) const Pill('Needs review', tone: Tone.primary, icon: Icons.visibility_outlined),
              small(timeAgo(c['created_at'])),
            ]),
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (c['image_path'] != null) PhotoThumb(c['image_path']),
              Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced([strong(c['summary'], raw: true), small('${_where(c)} → ${c['suggested_team']}')], 4))),
            ]),
            if (c['lat'] != null)
              Btn('Show on map', () => showSpot(context, LatLng((c['lat'] as num).toDouble(), (c['lng'] as num).toDouble()), '${c['building']}'), tone: Tone.neutral, tonal: true, icon: Icons.map_outlined),
            Pick(value: c['status'] as String, options: const {'open': 'Open', 'assigned': 'Assigned', 'resolved': 'Resolved'}, label: 'Status', onChanged: (s) => setStatus(c, s)),
          ]),
      ];
}
