import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

class MealScreen extends StatefulWidget {
  const MealScreen({super.key});

  @override
  State<MealScreen> createState() => _MealScreenState();
}

class _MealScreenState extends LoaderState<MealScreen> {
  List<Json> places = [], history = [];
  String venue = venues.first;
  bool busy = false;
  String? message;

  @override
  Future<void> load() async {
    final d = await api('/api/meal');
    update(() {
      places = listOf(d['venues']);
      history = listOf(d['history']);
    });
  }

  Future<void> snap() async {
    final photo = await pickPhoto(context);
    if (photo == null || !mounted) return;
    setState(() {
      busy = true;
      message = null;
    });
    await act(() async {
      final res = await apiForm('/api/meal/snap', {'venue': venue}, image: photo);
      final p = res['pulse'];
      update(() => message = 'Updated $venue: ~${p['est_people']} people, ~${p['est_wait_min']}m wait (${seconds(res['latency_ms'])}). ${res['privacy_note']}');
      await load();
    });
    update(() => busy = false);
  }

  @override
  Widget build(BuildContext context) => page(title: 'Dining Line Pulse', subtitle: 'Snap a queue to estimate the wait. The photo is not kept.', children: [
        Panel(children: [
          Pick(value: venue, options: same(venues), onChanged: (v) => setState(() => venue = v)),
          Btn(busy ? 'Counting…' : 'Snap Queue', snap, busy: busy, icon: Icons.photo_camera_outlined),
          if (message != null) Notice(message!),
        ]),
        for (final v in places) _place(v),
        if (history.isNotEmpty)
          Panel(children: [
            small('Recent anonymous pulses', weight: FontWeight.w600),
            for (final h in history)
              Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [small('${h['venue']}', tone: Tone.neutral, weight: FontWeight.w600), small('${h['note'] ?? ''}')])),
                const SizedBox(width: 10),
                small('~${h['est_wait_min']}m · ${h['est_people']} ppl', tone: Tone.neutral),
              ]),
          ]),
      ]);

  Widget _place(Json v) {
    final (tone, fill) = switch (v['crowd_level']) { 'low' => (Tone.success, .3), 'medium' => (Tone.warning, .62), _ => (Tone.danger, .92) };
    return Panel(children: [
      Row(children: [
        Icon(Icons.restaurant_outlined, size: 18, color: context.colors.primary),
        const SizedBox(width: 8),
        Expanded(child: strong('${v['venue']}')),
        Pill('${v['crowd_level']}', tone: tone),
      ]),
      Wrap(spacing: 10, crossAxisAlignment: WrapCrossAlignment.end, children: [
        Text('~${v['est_wait_min']}m', style: TextStyle(fontSize: 30, height: 1.1, fontWeight: FontWeight.w700, color: context.colors.text)),
        small('~${v['est_people']} in line · ${timeAgo(v['created_at'])}'),
      ]),
      ClipRRect(borderRadius: BorderRadius.circular(6), child: LinearProgressIndicator(value: fill, minHeight: 8, color: context.colors.tone(tone).base)),
      if (v['note'] != null) small('${v['note']}'),
    ]);
  }
}
