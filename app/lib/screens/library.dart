import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api.dart';
import '../ui.dart';
import 'scan.dart';

/// Refreshes a screen when the server reports a change it cares about.
mixin LiveRefresh<T extends StatefulWidget> on LoaderState<T> {
  StreamSubscription<Json>? _live;
  bool concerns(Json event) => true;

  @override
  void initState() {
    super.initState();
    watcherId().then((id) {
      if (mounted) _live = liveEvents(id).listen((e) => concerns(e) ? refresh(quiet: true) : null);
    });
  }

  @override
  void dispose() {
    _live?.cancel();
    super.dispose();
  }
}

Future<void> setWatch(Json table) async {
  final me = await watcherId(), url = '/api/tables/${table['id']}/watch';
  await (truthy(table['is_watching']) ? api('$url?watcher_id=$me', method: 'DELETE') : api(url, method: 'POST', body: {'watcher_id': me}));
}

const _everyFloor = -99; // the ground floor is 0

class LibraryScreen extends StatefulWidget {
  const LibraryScreen({super.key, required this.onOpenDesk});
  final void Function(String id, String? code) onOpenDesk;

  @override
  State<LibraryScreen> createState() => _LibraryScreenState();
}

class _LibraryScreenState extends LoaderState<LibraryScreen> with LiveRefresh {
  List<Json> tables = [], opened = [];
  Set<String> mine = {};
  String filter = 'all';
  int? floor; // null = every floor
  bool outletOnly = false;

  @override
  Duration get every => const Duration(seconds: 25);

  @override
  Future<void> load() async {
    final me = await watcherId();
    final next = listOf((await api('/api/tables?watcher_id=$me'))['tables']);
    final held = {for (final t in next) if (truthy(t['occupied']) && await seatToken('${t['id']}') != null) '${t['id']}'};
    update(() {
      tables = next;
      mine = held;
    });
    // The server hands out each alert once, so keep it on screen until it is used or closed.
    final fresh = listOf((await api('/api/tables/watch-alerts?watcher_id=$me'))['alerts']);
    if (fresh.isEmpty) return;
    HapticFeedback.vibrate();
    SystemSound.play(SystemSoundType.alert);
    final ids = {for (final a in fresh) a['table_id']};
    update(() => opened = [...fresh, ...opened.where((a) => !ids.contains(a['table_id']))]);
  }

  Future<void> scan([String? expected]) async {
    final seat = await scanSeat(context, expected: expected);
    if (seat != null && mounted) widget.onOpenDesk(seat.table, seat.code);
  }

  void watch(Json t) => act(() async {
        await setWatch(t);
        await load();
      });

  int free(String zone) => tables.where((t) => t['zone'] == zone && !truthy(t['occupied'])).length;

  bool shown(Json t) => (filter == 'all' || t['zone'] == filter) && (floor == null || t['floor'] == floor) && (!outletOnly || truthy(t['has_outlet']));

  @override
  Widget build(BuildContext context) {
    final floors = {for (final t in tables) t['floor'] as int}.toList()..sort();
    final list = tables.where(shown).toList();
    return page(
      title: 'Library & Campus Seats',
      subtitle: 'Scan the QR on a desk to take it. Library desks are focus only.',
      action: Btn('Scan desk QR', scan, icon: Icons.qr_code_scanner),
      children: [
        for (final a in opened)
          Panel(border: emerald.withValues(alpha: .5), children: [
            strong('${a['table_id']} is free now'),
            small('${a['label']} · ${a['building']}'),
            Row(children: [
              Expanded(child: Btn('Scan to take it', () => scan('${a['table_id']}'))),
              const SizedBox(width: 8),
              Btn('Close', () => setState(() => opened.remove(a)), color: soft, tonal: true),
            ]),
          ]),
        Tabs(value: filter, options: {'all': 'All (${tables.length})', 'library': 'Library (${free('library')} free)', 'campus': 'Campus (${free('campus')} free)'}, onChanged: (v) => setState(() => filter = v)),
        Row(children: [
          Expanded(child: Pick(value: floor ?? _everyFloor, options: {_everyFloor: 'All floors', for (final f in floors) f: 'Floor $f'}, onChanged: (v) => setState(() => floor = v == _everyFloor ? null : v))),
          const SizedBox(width: 10),
          Expanded(child: FilterChip(label: const Text('Power outlet', overflow: TextOverflow.ellipsis), selected: outletOnly, onSelected: (v) => setState(() => outletOnly = v), backgroundColor: fieldColor, selectedColor: amber.withValues(alpha: .25), side: const BorderSide(color: line))),
        ]),
        if (tables.isNotEmpty && list.isEmpty) Center(child: small('No desk matches these filters.')),
        ...list.map(_desk),
      ],
    );
  }

  Widget _desk(Json t) {
    final id = '${t['id']}', lib = t['zone'] == 'library', s = t['session'] as Json?, own = mine.contains(id);
    final collab = s != null && truthy(s['collab_enabled']), onBreak = s?['status'] == 'break';
    return Panel(key: ValueKey(id), border: (s == null || own ? emerald : collab ? cyan : amber).withValues(alpha: .35), children: [
      Row(children: [
        Expanded(child: Wrap(spacing: 8, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [small(id, color: soft, weight: FontWeight.w700), Pill(lib ? 'Focus only' : 'Collab allowed', color: lib ? indigo : cyan), if (own) const Pill('Your desk', color: emerald)])),
        if (truthy(t['has_outlet'])) const Tooltip(message: 'Power outlet', child: Icon(Icons.power_outlined, size: 20, color: amber)),
      ]),
      strong('${t['label']}'),
      small('${t['building']} · Floor ${t['floor']} · ${t['capacity']} ${t['capacity'] == 1 ? 'seat' : 'seats'}'),
      Wrap(spacing: 8, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
        s == null
            ? const Pill('Available now', color: emerald)
            : Pill(onBreak ? 'On break · ${s['break_minutes_left']}m' : 'Occupied · free in ${s['minutes_left']}m', color: onBreak ? sky : amber, icon: Icons.schedule),
        if ((t['watcher_count'] ?? 0) > 0) small('${t['watcher_count']} waiting'),
      ]),
      if (s?['course_tag'] != null) small([s!['course_tag'], ?s['owner_alias']].join(' · '), color: soft),
      if (collab) Notice('${s['collab_note'] ?? ''}'.isEmpty ? 'Open to collaborate!' : '${s['collab_note']}', color: cyan),
      if (s == null)
        Btn('Scan QR to take it', () => scan(id), tonal: true, icon: Icons.qr_code_scanner)
      else
        Row(children: [
          Expanded(child: Btn(own ? 'My timer' : 'Open desk', () => widget.onOpenDesk(id, null), color: own ? emerald : soft, tonal: true)),
          if (!own) ...[const SizedBox(width: 8), _watchButton(t)],
          if (collab && !own) ...[const SizedBox(width: 8), IconButton.filledTonal(tooltip: 'Ping $id', onPressed: () => ping(t), icon: const Icon(Icons.send_outlined, size: 19))],
        ]),
    ]);
  }

  Widget _watchButton(Json t) {
    final on = truthy(t['is_watching']);
    return IconButton.filledTonal(
      tooltip: on ? 'Stop waiting for ${t['id']}' : 'Tell me when ${t['id']} is free',
      isSelected: on,
      onPressed: () => watch(t),
      icon: Icon(on ? Icons.notifications_active : Icons.notifications_none, size: 19, color: on ? amber : null),
    );
  }

  void ping(Json target) {
    final from = [for (final t in tables) if (t['zone'] == 'campus' && mine.contains(t['id'])) '${t['id']}'];
    if (from.isEmpty) return toast(context, 'Take a campus desk first, then you can ping others.');
    sheet<void>(context, 'Ping ${target['id']}', (_) => _PingForm(target: '${target['id']}', from: from));
  }
}

class _PingForm extends StatefulWidget {
  const _PingForm({required this.target, required this.from});
  final String target;
  final List<String> from;

  @override
  State<_PingForm> createState() => _PingFormState();
}

class _PingFormState extends State<_PingForm> {
  late String selected = widget.from.first;
  final message = TextEditingController(text: 'Grabbing coffee in 10m, want to review?');
  bool busy = false;
  String? error;

  @override
  void dispose() {
    message.dispose();
    super.dispose();
  }

  Future<void> send() async {
    setState(() => busy = true);
    try {
      await api('/api/collab/ping', method: 'POST', body: {'from_table_id': selected, 'from_session_token': await seatToken(selected) ?? '', 'to_table_id': widget.target, 'message': message.text});
      if (!mounted) return;
      toast(context, 'Ping sent to ${widget.target}');
      Navigator.pop(context);
    } on ApiError catch (e) {
      if (mounted) {
        setState(() {
          error = e.message;
          busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced([
        if (widget.from.length > 1) Pick(value: selected, options: {for (final id in widget.from) id: 'From $id'}, onChanged: (v) => setState(() => selected = v)),
        Field(message, 'Message', lines: 2, max: 160),
        if (error != null) Notice(error!, color: rose),
        Btn('Send ping', send, color: cyan, busy: busy, icon: Icons.send_outlined),
      ], 10));
}
