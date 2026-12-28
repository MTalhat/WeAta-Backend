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
    Future.wait([watcherId(), asLostFound()]).then((res) {
      final w = res[0] as String;
      final lf = (res[1] as Map<String, String>)['X-User-Id'] ?? '';
      final ids = lf.isNotEmpty && lf != w ? '$w,$lf' : w;
      if (mounted) _live = liveEvents(ids).listen((e) => concerns(e) ? refresh(quiet: true) : null);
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
    final c = context.colors;
    final floors = {for (final t in tables) t['floor'] as int}.toList()..sort();
    final list = tables.where(shown).toList();
    return page(
      title: 'Library & Campus Seats',
      subtitle: 'Scan the QR on a desk to take it. Library desks are focus only.',
      action: Btn('Scan desk QR', scan, icon: Icons.qr_code_scanner),
      children: [
        for (final a in opened)
          Panel(tone: Tone.success, children: [
            strong('${a['table_id']} is free now'),
            small('${a['label']} · ${a['building']}'),
            Row(children: [
              Expanded(child: Btn('Scan to take it', () => scan('${a['table_id']}'))),
              const SizedBox(width: 8),
              Btn('Close', () => setState(() => opened.remove(a)), tone: Tone.neutral, tonal: true),
            ]),
          ]),
        Tabs(
          value: filter,
          options: {'all': 'All (${tables.length})', 'library': 'Library (${free('library')} free)', 'campus': 'Campus (${free('campus')} free)'},
          onChanged: (v) => setState(() => filter = v),
        ),
        IntrinsicHeight(
          child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Expanded(
              flex: 3,
              child: Pick(
                value: floor ?? _everyFloor,
                options: {_everyFloor: 'All floors', for (final f in floors) f: 'Floor $f'},
                onChanged: (v) => setState(() => floor = v == _everyFloor ? null : v),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              flex: 2,
              child: Material(
                color: outletOnly ? c.primary : c.surface,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                  side: BorderSide(color: outletOnly ? c.primary : c.line),
                ),
                clipBehavior: Clip.antiAlias,
                child: InkWell(
                  onTap: () => setState(() => outletOnly = !outletOnly),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
                    child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                      Icon(Icons.power_outlined, size: 17, color: outletOnly ? c.onPrimary : c.muted),
                      const SizedBox(width: 5),
                      Flexible(
                        child: Text(
                          tr('Power outlet'),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: outletOnly ? c.onPrimary : c.muted),
                        ),
                      ),
                    ]),
                  ),
                ),
              ),
            ),
          ]),
        ),
        if (tables.isNotEmpty && list.isEmpty) Center(child: small('No desk matches these filters.')),
        ...list.map(_desk),
      ],
    );
  }

  Widget _desk(Json t) {
    final c = context.colors;
    final id = '${t['id']}', lib = t['zone'] == 'library', s = t['session'] as Json?, own = mine.contains(id);
    final collab = s != null && truthy(s['collab_enabled']), onBreak = s?['status'] == 'break';
    return Panel(key: ValueKey(id), tone: own ? Tone.success : null, children: [
      Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
          decoration: BoxDecoration(color: c.soft, borderRadius: BorderRadius.circular(8)),
          child: Text(id, style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: c.primary)),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Align(
            alignment: Alignment.centerRight,
            child: s == null
                ? const Pill('Available now', tone: Tone.success)
                : Pill(
                    onBreak ? 'On break · ${s['break_minutes_left']}m' : 'Occupied · free in ${s['minutes_left']}m',
                    tone: onBreak ? Tone.info : Tone.warning,
                    icon: Icons.schedule,
                  ),
          ),
        ),
      ]),
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        strong('${t['label']}', size: 15.5),
        const SizedBox(height: 2),
        small('${t['building']} · Floor ${t['floor']} · ${t['capacity']} ${t['capacity'] == 1 ? 'seat' : 'seats'}'),
      ]),
      Wrap(spacing: 6, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
        Pill(lib ? 'Focus only' : 'Collab allowed', tone: lib ? Tone.primary : Tone.info),
        if (own) const Pill('Your desk', tone: Tone.success),
        if (truthy(t['has_outlet'])) const Pill('Power outlet', icon: Icons.power_outlined),
        if ((t['watcher_count'] ?? 0) > 0) small('${t['watcher_count']} waiting'),
      ]),
      if (s?['course_tag'] != null) small([s!['course_tag'], ?s['owner_alias']].join(' · '), tone: Tone.neutral),
      if (collab) Notice('${s['collab_note'] ?? ''}'.isEmpty ? 'Open to collaborate!' : '${s['collab_note']}', tone: Tone.info),
      if (s == null)
        Btn('Scan QR to take it', () => scan(id), tonal: true, icon: Icons.qr_code_scanner)
      else
        Row(children: [
          Expanded(child: Btn(own ? 'My timer' : 'Open desk', () => widget.onOpenDesk(id, null), tone: own ? Tone.primary : Tone.neutral, tonal: true)),
          if (!own) ...[const SizedBox(width: 8), _watchButton(t)],
          if (collab && !own) ...[const SizedBox(width: 8), IconButton.filledTonal(tooltip: tr('Ping $id'), onPressed: () => ping(t), icon: const Icon(Icons.send_outlined, size: 19))],
        ]),
    ]);
  }

  Widget _watchButton(Json t) {
    final on = truthy(t['is_watching']);
    return IconButton.filledTonal(
      tooltip: tr(on ? 'Stop waiting for ${t['id']}' : 'Tell me when ${t['id']} is free'),
      isSelected: on,
      onPressed: () => watch(t),
      icon: Icon(on ? Icons.notifications_active : Icons.notifications_none, size: 19, color: on ? context.colors.tone(Tone.warning).base : null),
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
  final message = TextEditingController(text: tr('Grabbing coffee in 10m, want to review?'));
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
        if (error != null) Notice(error!, tone: Tone.danger),
        Btn('Send ping', send, busy: busy, icon: Icons.send_outlined),
      ], 10));
}
