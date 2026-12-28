import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

/// Shared snap (/api/snap). Returns the route the photo was filed under, or null.
Future<String?> openSnap(BuildContext context) => sheet<String>(context, 'Campus Snap', (_) => const _SnapForm());

class _SnapForm extends StatefulWidget {
  const _SnapForm();

  @override
  State<_SnapForm> createState() => _SnapFormState();
}

class _SnapFormState extends State<_SnapForm> {
  Uint8List? photo;
  String building = 'Engineering Hall';
  final spot = TextEditingController(text: tr('Main Corridor')), note = TextEditingController();
  bool busy = false;
  String? error;
  Json? result;

  @override
  void dispose() {
    spot.dispose();
    note.dispose();
    super.dispose();
  }

  Future<void> send() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final res = await apiForm('/api/snap', {'building': building, 'location': spot.text, 'note': note.text}, image: photo, headers: await asMe());
      if (mounted) setState(() => result = res);
    } on ApiError catch (e) {
      if (mounted) setState(() => error = 'The AI did not respond. ${e.message}');
    }
    if (mounted) setState(() => busy = false);
  }

  @override
  Widget build(BuildContext context) {
    final r = result;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced(r != null
        ? [
            Notice('Filed under ${'${r['route']}'.replaceAll('_', ' ')} in ${seconds(r['latency_ms'])}. ${r['privacy_note'] ?? ''}'),
            Btn('Open it', () => Navigator.pop(context, '${r['route']}')),
          ]
        : [
            small('The AI decides whether the photo is about food, a lost item or a problem. To follow a problem yourself, use the Reports tab.'),
            small("Fotoğraf incelenmek için OpenRouter'a gönderilir. Kimlik kartı yüklüyorsan numarayı kapat.", tone: Tone.warning),
            PhotoBox(photo: photo, label: 'Take or choose a campus photo', onChanged: (p) => setState(() => photo = p)),
            Pick(value: building, options: same(buildings), onChanged: (v) => setState(() => building = v)),
            Field(spot, 'Spot, e.g. 2F Atrium'),
            Field(note, 'Optional short note'),
            if (error != null) Notice(error!, tone: Tone.danger),
            Btn(busy ? 'Analyzing…' : 'Analyze & Route', photo == null ? null : send, busy: busy),
          ], 10));
  }
}
