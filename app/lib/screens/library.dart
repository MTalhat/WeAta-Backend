import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

class LibraryScreen extends StatefulWidget {
  const LibraryScreen({super.key, required this.onOpenDesk});
  final ValueChanged<String> onOpenDesk;

  @override
  State<LibraryScreen> createState() => _LibraryScreenState();
}

class _LibraryScreenState extends LoaderState<LibraryScreen> {
  List<Json> tables = [];
  String filter = 'all';

  @override
  Duration get every => const Duration(seconds: 10);

  @override
  Future<void> load() async {
    final next = listOf((await api('/api/tables'))['tables']);
    update(() => tables = next);
  }

  int free(String zone) => tables.where((t) => t['zone'] == zone && !truthy(t['occupied'])).length;

  void showQr(Json t) => sheet<void>(context, '${t['id']} · ${t['label']}', (context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced([
        Center(
          child: Container(
            padding: const EdgeInsets.all(8),
            decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
            child: Image.network(mediaUrl('/api/qr/${t['id']}'), width: 210, height: 210, semanticLabel: 'QR code', errorBuilder: (_, _, _) => const SizedBox.square(dimension: 210)),
          ),
        ),
        Center(child: small(t['zone'] == 'library' ? 'Library: focus timer only' : 'Campus: collaboration optional')),
        Btn('Check in', () {
          Navigator.pop(context);
          widget.onOpenDesk(t['id']);
        }),
      ], 14)));

  @override
  Widget build(BuildContext context) => page(
        title: 'Library & Campus Seats',
        subtitle: 'Library desks are focus only. Campus desks can be open to collaboration.',
        action: Tabs(value: filter, options: {'all': 'All (${tables.length})', 'library': 'Library (${free('library')} free)', 'campus': 'Campus (${free('campus')} free)'}, onChanged: (v) => setState(() => filter = v)),
        children: [for (final t in tables) if (filter == 'all' || t['zone'] == filter) _desk(t)],
      );

  Widget _desk(Json t) {
    final lib = t['zone'] == 'library', s = t['session'] as Json?;
    final collab = s != null && truthy(s['collab_enabled']);
    final onBreak = s?['status'] == 'break';
    return Panel(key: ValueKey(t['id']), border: (s == null ? emerald : collab ? cyan : amber).withValues(alpha: .35), children: [
      Row(children: [
        Expanded(child: Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [small('${t['id']}', color: soft, weight: FontWeight.w700), Pill(lib ? 'Focus only' : 'Collab allowed', color: lib ? indigo : cyan)])),
        if (truthy(t['has_outlet'])) const Tooltip(message: 'Power outlet', child: Icon(Icons.power_outlined, size: 20, color: amber)),
        IconButton(tooltip: 'Show QR', onPressed: () => showQr(t), icon: const Icon(Icons.qr_code_2, color: soft)),
      ]),
      strong('${t['label']}'),
      small('${t['building']} · Floor ${t['floor']} · ${t['capacity']} seats'),
      Align(
        alignment: Alignment.centerLeft,
        child: s == null
            ? const Pill('Available now', color: emerald)
            : Pill(onBreak ? 'On break · ${s['break_minutes_left']}m' : 'Occupied · free in ${s['minutes_left']}m', color: onBreak ? sky : amber, icon: Icons.schedule),
      ),
      if (s?['course_tag'] != null) small('${s!['course_tag']}', color: soft),
      if (collab) Notice('${s['collab_note'] ?? 'Open to collaborate!'}', color: cyan),
      Row(children: [
        Expanded(child: Btn(s == null ? 'Check in' : 'Open desk timer', () => widget.onOpenDesk(t['id']), color: soft, tonal: true)),
        if (collab) ...[const SizedBox(width: 8), Btn('Ping', () => sheet<void>(context, 'Ping ${t['id']}', (_) => _PingForm(target: t, tables: tables)), color: cyan, tonal: true, icon: Icons.send_outlined)],
      ]),
    ]);
  }
}

class _PingForm extends StatefulWidget {
  const _PingForm({required this.target, required this.tables});
  final Json target;
  final List<Json> tables;

  @override
  State<_PingForm> createState() => _PingFormState();
}

class _PingFormState extends State<_PingForm> {
  late final from = {for (final t in widget.tables) if (t['zone'] == 'campus' && t['id'] != widget.target['id']) '${t['id']}': 'From ${t['id']} (${t['label']})'};
  late String selected = from.keys.first;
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
      await api('/api/collab/ping', method: 'POST', body: {'from_table_id': selected, 'to_table_id': widget.target['id'], 'message': message.text});
      if (!mounted) return;
      toast(context, 'Ping sent to ${widget.target['id']}');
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
        Pick(value: selected, options: from, onChanged: (v) => setState(() => selected = v)),
        Field(message, 'Message', lines: 2),
        if (error != null) Notice(error!, color: rose),
        Btn('Send ping', send, color: cyan, busy: busy, icon: Icons.send_outlined),
      ], 10));
}
