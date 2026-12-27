import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api.dart';
import '../ui.dart';

class DeskScreen extends StatefulWidget {
  const DeskScreen({super.key, required this.tableId, required this.onBack});
  final String tableId;
  final VoidCallback onBack;

  @override
  State<DeskScreen> createState() => _DeskScreenState();
}

class _DeskScreenState extends LoaderState<DeskScreen> with WidgetsBindingObserver {
  Json? table, curriculum;
  List<Json> pings = [];
  int duration = 25;
  String course = 'Data Structures';
  bool collab = false, chimed = false, busy = false;
  final collabNote = TextEditingController();
  Timer? tick;
  DateTime? leftAt;

  String get url => '/api/tables/${widget.tableId}';
  Json? get session => table?['session'] as Json?;

  int get secondsLeft {
    final end = DateTime.tryParse('${session?['ends_at']}');
    return end == null ? 0 : end.difference(DateTime.now()).inSeconds.clamp(0, 1 << 30);
  }

  @override
  Duration get every => const Duration(seconds: 15);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    tick = Timer.periodic(const Duration(seconds: 1), (_) {
      if (session == null) return;
      if (secondsLeft == 0 && !chimed && session!['status'] == 'focus') {
        chimed = true;
        SystemSound.play(SystemSoundType.alert);
        HapticFeedback.vibrate();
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

  /// Leaving the app during focus counts as a distraction, like switching tabs on the web.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused && session?['status'] == 'focus') {
      leftAt = DateTime.now();
    } else if (state == AppLifecycleState.resumed && leftAt != null) {
      final away = DateTime.now().difference(leftAt!).inSeconds.clamp(1, 3600);
      leftAt = null;
      act(() async {
        await api('$url/distraction', method: 'POST', body: {'away_seconds': away});
        await load();
      });
    }
  }

  @override
  Future<void> load() async {
    final d = await api(url);
    Json? c;
    try {
      c = await api('/api/curriculum');
    } on ApiError {
      c = null; // the desk works without the course list
    }
    update(() {
      table = d['table'];
      pings = listOf(d['pings']).where((p) => p['to_table_id'] == widget.tableId).toList();
      curriculum = c ?? curriculum;
      final s = session;
      if (s != null) {
        collab = truthy(s['collab_enabled']);
        collabNote.text = '${s['collab_note'] ?? ''}';
        course = '${s['course_tag'] ?? course}';
      }
    });
  }

  Future<void> post(String path, Json body) async {
    if (busy) return;
    setState(() => busy = true);
    await act(() async {
      await api(path, method: 'POST', body: body);
      await load();
    });
    update(() => busy = false);
  }

  void action(String name, [Json extra = const {}]) => post('$url/action', {'action': name, ...extra});

  void start() {
    chimed = false;
    final campus = table!['zone'] == 'campus';
    post('$url/checkin', {'duration_min': duration, 'course_tag': course, 'collab_enabled': campus && collab, 'collab_note': campus ? collabNote.text : null});
  }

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
    final back = Align(alignment: Alignment.centerLeft, child: TextButton.icon(onPressed: widget.onBack, icon: const Icon(Icons.arrow_back, size: 18), label: const Text('Back to seats')));
    if (t == null) return page(title: widget.tableId, subtitle: error == null ? 'Loading desk…' : 'The desk could not be loaded.', children: [back]);
    return page(title: '${t['label']}', subtitle: '${t['id']} · ${t['building']} · Floor ${t['floor']}', action: back, children: [
      session == null ? _setup(t['zone'] == 'library') : _running(session!, t['zone'] == 'library'),
    ]);
  }

  Widget _setup(bool lib) => Panel(children: [
        Tabs(value: duration, options: const {15: '15 min', 25: '25 min', 50: '50 min'}, color: emerald, onChanged: (v) => setState(() => duration = v)),
        Pick(value: course, options: courses, label: 'Studying', onChanged: (v) => setState(() => course = v)),
        if (lib)
          const Notice('Library desk: pings are off so you can focus.', color: indigo)
        else ...[
          SwitchListTile(contentPadding: EdgeInsets.zero, title: const Text('Open to collaborate', style: TextStyle(fontSize: 14.5)), value: collab, onChanged: (v) => setState(() => collab = v)),
          if (collab) Field(collabNote, 'e.g. Solving graph problems, open to chat'),
        ],
        Btn('Start timer & take desk', start, busy: busy, icon: Icons.play_arrow),
      ]);

  Widget _running(Json s, bool lib) {
    final left = secondsLeft, total = ((s['duration_min'] as num?) ?? 25) * 60, focus = s['status'] == 'focus';
    String two(int n) => '$n'.padLeft(2, '0');
    return Panel(gap: 14, children: [
      Center(child: Text('${two(left ~/ 60)}:${two(left % 60)}', style: const TextStyle(fontSize: 58, fontWeight: FontWeight.w700, color: Colors.white, fontFeatures: [FontFeature.tabularFigures()]))),
      Center(child: small(focus ? 'Focusing · ${s['course_tag'] ?? 'Study'}' : 'Break, seat held', color: emerald, weight: FontWeight.w600)),
      ClipRRect(borderRadius: BorderRadius.circular(6), child: LinearProgressIndicator(value: ((total - left) / total).clamp(0, 1).toDouble(), minHeight: 8, color: emerald, backgroundColor: line)),
      Center(child: small('App switches: ${s['distraction_count'] ?? 0} · Away: ${s['away_seconds'] ?? 0}s')),
      Row(children: [
        Expanded(child: focus ? Btn('Break', () => action('break'), color: sky, tonal: true) : Btn('Resume', () => action('resume'), tonal: true)),
        const SizedBox(width: 8),
        Expanded(child: Btn('+25m', () => action('extend'), color: soft, tonal: true)),
        const SizedBox(width: 8),
        Expanded(child: Btn('Finish', () => action('leave'), color: rose, tonal: true)),
      ]),
      if (!lib)
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Show as open to collaborate', style: TextStyle(fontSize: 14.5)),
          value: collab,
          onChanged: (v) {
            setState(() => collab = v);
            action('toggle_collab', {'collab_enabled': v, 'collab_note': collabNote.text, 'course_tag': course});
          },
        ),
      if (!lib)
        for (final p in pings) ...[
          small('${p['from_table_id']}: ${p['message']}', color: soft),
          if (p['status'] == 'pending')
            Row(children: [
              Btn('Accept', () => post('/api/collab/pings/${p['id']}/respond', {'status': 'accepted'})),
              const SizedBox(width: 8),
              Btn('Skip', () => post('/api/collab/pings/${p['id']}/respond', {'status': 'declined'}), color: soft, tonal: true),
            ])
          else
            small('${p['status']}'),
        ],
    ]);
  }
}
