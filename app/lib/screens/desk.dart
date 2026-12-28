import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api.dart';
import '../notify.dart';
import '../ui.dart';
import 'library.dart';
import 'scan.dart';

class DeskScreen extends StatefulWidget {
  const DeskScreen({super.key, required this.tableId, this.qrCode, required this.onBack});
  final String tableId;
  final String? qrCode;
  final VoidCallback onBack;

  @override
  State<DeskScreen> createState() => _DeskScreenState();
}

class _DeskScreenState extends LoaderState<DeskScreen> with LiveRefresh, WidgetsBindingObserver {
  Json? table, curriculum;
  List<Json> pings = [];
  int duration = 25;
  String course = '';
  bool collab = false, chimed = false, busy = false;
  final collabNote = TextEditingController();
  Timer? tick;
  DateTime? leftAt;
  late String? code = widget.qrCode;

  String get url => '/api/tables/${widget.tableId}';
  Json? get session => table?['session'] as Json?;
  bool get mine => session != null && truthy(table?['is_owner']);

  int get secondsLeft {
    final end = DateTime.tryParse('${session?['ends_at']}');
    return end == null ? 0 : end.difference(DateTime.now()).inSeconds.clamp(0, 1 << 30);
  }

  @override
  Duration get every => const Duration(seconds: 15);

  @override
  bool concerns(Json event) => event['table_id'] == widget.tableId || event['type'] == 'collab_ping' || event['type'] == 'ping_updated';

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    tick = Timer.periodic(const Duration(seconds: 1), (_) {
      if (session == null) return;
      if (secondsLeft == 0 && !chimed && mine && session!['status'] == 'focus') {
        chimed = true;
        SystemSound.play(SystemSoundType.alert);
        HapticFeedback.vibrate();
        notify.show(
          id: 2001,
          title: 'Focus session complete!',
          body: 'Your timer at ${table?['label'] ?? widget.tableId} finished. Take a break or wrap up.',
          alarm: true,
        );
      }
      update(() {});
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    tick?.cancel();
    collabNote.dispose();
    super.dispose();
  }

  /// Leaving the app during your own focus time counts as a distraction, like switching tabs on the web.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused && mine && session!['status'] == 'focus') {
      leftAt = DateTime.now();
    } else if (state == AppLifecycleState.resumed && leftAt != null) {
      final away = DateTime.now().difference(leftAt!).inSeconds.clamp(1, 3600);
      leftAt = null;
      act(() async {
        await api('$url/distraction', method: 'POST', body: {'away_seconds': away, 'session_token': await seatToken(widget.tableId) ?? ''});
        await load();
      });
    }
  }

  @override
  Future<void> load() async {
    final me = await watcherId(), token = await seatToken(widget.tableId);
    final d = await api('$url?watcher_id=$me', headers: {'X-Session-Token': ?token});
    final next = d['table'] as Json;
    // The session ended or someone reclaimed the desk. Compare first: a check-in may have saved a newer token meanwhile.
    if (token != null && !truthy(next['is_owner']) && await seatToken(widget.tableId) == token) await dropSeatToken(widget.tableId);
    var c = curriculum;
    try {
      c ??= await api('/api/curriculum');
    } on ApiError {
      c = null; // the desk works without the course list
    }
    update(() {
      table = next;
      pings = listOf(d['pings']).where((p) => p['to_table_id'] == widget.tableId).toList();
      curriculum = c;
      if (course.isEmpty) course = '${listOf(c?['current_courses']).firstOrNull?['name'] ?? tr('General Study')}';
      if (mine) {
        collab = truthy(session!['collab_enabled']);
        collabNote.text = '${session!['collab_note'] ?? ''}';
      }
    });
    if (mine && session?['status'] == 'focus' && secondsLeft > 0) {
      notify.schedulePomodoro(Duration(seconds: secondsLeft), '${next['label'] ?? widget.tableId}');
    } else if (!mine || session?['status'] != 'focus') {
      notify.cancelPomodoro();
    }
  }

  Future<void> post(String path, Json body) async {
    if (busy) return;
    setState(() => busy = true);
    await act(() async {
      await api(path, method: 'POST', body: {...body, 'session_token': await seatToken(widget.tableId) ?? ''});
      await load();
    });
    update(() => busy = false);
  }

  void action(String name, [Json extra = const {}]) {
    if (name == 'break' || name == 'leave' || name == 'finish' || name == 'end') {
      notify.cancelPomodoro();
    }
    post('$url/action', {'action': name, ...extra});
  }

  /// Takes a free desk, or an abandoned one with [reclaim]. Both need the code from the sticker.
  Future<void> take({bool reclaim = false}) async {
    if (busy) return;
    code ??= (await scanSeat(context, expected: widget.tableId))?.code;
    if (code == null || !mounted) return;
    if (reclaim && await _confirm() != true) return;
    if (!mounted) return;
    setState(() => busy = true);
    await act(() async {
      final campus = table!['zone'] == 'campus';
      try {
        final res = await api('$url/${reclaim ? 'reclaim' : 'checkin'}', method: 'POST', body: {
          'qr_code': code,
          'duration_min': duration,
          'course_tag': course,
          'collab_enabled': campus && collab,
          'collab_note': campus ? collabNote.text : null,
          if (reclaim) 'confirm': true,
        });
        await saveSeatToken(widget.tableId, '${res['session_token']}');
        chimed = false;
      } on ApiError catch (e) {
        if (e.status == 403) code = null; // old or wrong sticker: scan again next time
        if (e.status == 409) await load(); // someone was faster
        rethrow;
      }
      await load();
    });
    update(() => busy = false);
  }

  Future<bool?> _confirm() => showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text(tr('Is ${widget.tableId} really empty?')),
          content: Text(tr('Taking it ends the current session of the other student.')),
          actions: [
            TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel'))),
            TextButton(onPressed: () => Navigator.pop(context, true), child: Text(tr('Yes, take it'))),
          ],
        ),
      );

  Map<String, String> get courses {
    final now = curriculum?['profile']?['current_semester'];
    final all = listOf(curriculum?['courses']);
    final sorted = [...all.where((c) => c['semester'] == now), ...all.where((c) => c['semester'] != now)];
    final options = {for (final c in sorted) '${c['name']}': '${c['code']} · ${c['name']}'};
    return {if (!options.containsKey(course)) course: course, ...options};
  }

  @override
  Widget build(BuildContext context) {
    final t = table;
    final back = Align(alignment: Alignment.centerLeft, child: TextButton.icon(onPressed: widget.onBack, icon: const Icon(Icons.arrow_back, size: 18), label: Text(tr('Back to seats'))));
    if (t == null) return page(title: widget.tableId, subtitle: error == null ? 'Loading desk…' : 'The desk could not be loaded.', children: [back]);
    final lib = t['zone'] == 'library';
    return page(title: '${t['label']}', subtitle: '${t['id']} · ${t['building']} · Floor ${t['floor']}', action: back, children: [
      if (session == null)
        Panel(children: [..._setup(lib), Btn(code == null ? 'Scan QR & start' : 'Start timer & take desk', take, busy: busy, icon: code == null ? Icons.qr_code_scanner : Icons.play_arrow)])
      else if (mine)
        _running(session!, lib)
      else
        ..._taken(session!, lib),
    ]);
  }

  List<Widget> _setup(bool lib) => [
        Tabs(value: duration, options: const {15: '15 min', 25: '25 min', 50: '50 min'}, onChanged: (v) => setState(() => duration = v)),
        Pick(value: course, options: courses, label: 'Studying', onChanged: (v) => setState(() => course = v)),
        if (lib)
          const Notice('Library desk: pings are off so you can focus.', tone: Tone.primary)
        else ...[
          SwitchListTile(contentPadding: EdgeInsets.zero, title: Text(tr('Open to collaborate'), style: const TextStyle(fontSize: 14.5)), value: collab, onChanged: (v) => setState(() => collab = v)),
          if (collab) Field(collabNote, 'e.g. Solving graph problems, open to chat'),
        ],
      ];

  Widget _clock() {
    String two(int n) => '$n'.padLeft(2, '0');
    final left = secondsLeft;
    return Center(child: Text('${two(left ~/ 60)}:${two(left % 60)}', style: TextStyle(fontSize: 58, fontWeight: FontWeight.w700, color: context.colors.text, fontFeatures: const [FontFeature.tabularFigures()])));
  }

  /// Someone else sits here.
  List<Widget> _taken(Json s, bool lib) {
    final waiting = truthy(table!['is_watching']);
    return [
      Panel(children: [
        _clock(),
        Center(child: small(s['status'] == 'break' ? 'On break, seat held' : 'Occupied · ${s['course_tag'] ?? 'Study'}', tone: Tone.warning, weight: FontWeight.w600)),
        Btn(waiting ? 'Stop waiting' : 'Tell me when it is free', () => act(() async {
              await setWatch(table!);
              await load();
            }), tone: Tone.warning, tonal: true, icon: waiting ? Icons.notifications_off_outlined : Icons.notifications_none),
      ]),
      Panel(children: [
        section('Nobody at this desk?'),
        small('If the student left without checking out, scan the sticker and take the desk.'),
        ..._setup(lib),
        Btn(code == null ? 'Scan QR & reclaim' : 'Reclaim desk', () => take(reclaim: true), tone: Tone.danger, tonal: true, busy: busy, icon: Icons.qr_code_scanner),
      ]),
    ];
  }

  Widget _running(Json s, bool lib) {
    final left = secondsLeft, total = ((s['duration_min'] as num?) ?? 25) * 60, focus = s['status'] == 'focus';
    return Panel(gap: 14, children: [
      _clock(),
      Center(child: small(focus ? 'Focusing · ${s['course_tag'] ?? 'Study'}' : 'Break, seat held', tone: Tone.success, weight: FontWeight.w600)),
      ClipRRect(borderRadius: BorderRadius.circular(6), child: LinearProgressIndicator(value: ((total - left) / total).clamp(0, 1).toDouble(), minHeight: 8)),
      Center(child: small('App switches: ${s['distraction_count'] ?? 0} · Away: ${s['away_seconds'] ?? 0}s')),
      Row(children: [
        Expanded(child: focus ? Btn('Break', () => action('break'), tone: Tone.info, tonal: true) : Btn('Resume', () => action('resume'), tonal: true)),
        const SizedBox(width: 8),
        Expanded(child: Btn('+25m', () => action('extend'), tone: Tone.neutral, tonal: true)),
        const SizedBox(width: 8),
        Expanded(child: Btn('Finish', () => action('leave'), tone: Tone.danger, tonal: true)),
      ]),
      if (!lib)
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: Text(tr('Show as open to collaborate'), style: const TextStyle(fontSize: 14.5)),
          value: collab,
          onChanged: (v) {
            setState(() => collab = v);
            action('toggle_collab', {'collab_enabled': v, 'collab_note': collabNote.text});
          },
        ),
      if (!lib)
        for (final p in pings) ...[
          small('${p['from_table_id']}: ${p['message']}', tone: Tone.neutral),
          if (p['status'] == 'pending')
            Row(children: [
              Btn('Accept', () => post('/api/collab/pings/${p['id']}/respond', {'status': 'accepted'})),
              const SizedBox(width: 8),
              Btn('Skip', () => post('/api/collab/pings/${p['id']}/respond', {'status': 'declined'}), tone: Tone.neutral, tonal: true),
            ])
          else
            small('${p['status']}'),
        ],
    ]);
  }
}
