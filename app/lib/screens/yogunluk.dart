import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

const _densityVenues = [...venues, 'Merkez Kütüphane Girişi', 'Ring Durağı'];

class YogunlukScreen extends StatefulWidget {
  const YogunlukScreen({super.key});

  @override
  State<YogunlukScreen> createState() => _YogunlukScreenState();
}

class _YogunlukScreenState extends LoaderState<YogunlukScreen> {
  List<Json> places = [], history = [];
  String venue = _densityVenues.first;
  bool busy = false;
  String? message;

  @override
  Future<void> load() async {
    final d = await api('/api/yogunluk');
    update(() {
      places = listOf(d['venues']);
      history = listOf(d['history']);
    });
  }

  Future<void> uploadVideo() async {
    final picked = await pickVideo(context);
    if (picked == null || !mounted) return;
    setState(() {
      busy = true;
      message = null;
    });
    await act(() async {
      final res = await apiForm(
        '/api/yogunluk/video',
        {'venue': venue},
        fileBytes: picked.bytes,
        fileField: 'video',
        filename: picked.filename,
      );
      final p = res['pulse'];
      update(() => message = '$venue: %${p['density_percent']} (${p['crowd_label']}) · ~${p['est_people']} kişi · ~${p['est_wait_min']} dk · ${res['frames_analyzed']} kare (${seconds(res['latency_ms'])}).');
      await load();
    });
    update(() => busy = false);
  }

  Future<void> snapPhoto() async {
    final photo = await pickPhoto(context);
    if (photo == null || !mounted) return;
    setState(() {
      busy = true;
      message = null;
    });
    await act(() async {
      final res = await apiForm('/api/yogunluk/snap', {'venue': venue}, image: photo);
      final p = res['pulse'];
      update(() => message = '$venue: %${p['density_percent']} (${p['crowd_label']}) · ~${p['est_people']} kişi · ~${p['est_wait_min']} dk (${seconds(res['latency_ms'])}).');
      await load();
    });
    update(() => busy = false);
  }

  @override
  Widget build(BuildContext context) => page(
        title: 'Yoğunluk',
        subtitle: 'Yoğunluk seçilen video karelerinden hesaplanır. Video analizden sonra silinir.',
        children: [
          Panel(children: [
            Pick(value: venue, options: same(_densityVenues), onChanged: (v) => setState(() => venue = v)),
            small("Videodan seçilen kareler incelenmek için OpenRouter'a gönderilir. Kimlik kartlarını ve kişisel bilgileri görüntüye alma.", tone: Tone.warning),
            Btn(busy ? 'Video analiz ediliyor…' : 'Video Yükle & Hesapla', uploadVideo, busy: busy, icon: Icons.videocam_outlined, tone: Tone.warning),
            small("Fotoğraf incelenmek için OpenRouter'a gönderilir. Kimlik kartı yüklüyorsan numarayı kapat.", tone: Tone.warning),
            Btn(busy ? 'Sayılıyor…' : 'Fotoğraf ile Ölç', snapPhoto, busy: busy, tonal: true, icon: Icons.photo_camera_outlined),
            if (message != null) Notice(message!),
          ]),
          for (final v in places) _place(v),
          if (history.isNotEmpty)
            Panel(children: [
              section('Son yoğunluk ölçümleri'),
              for (final h in history)
                Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      small('${h['venue']}', tone: Tone.neutral, weight: FontWeight.w600),
                      small('${h['note'] ?? ''}'),
                    ]),
                  ),
                  const SizedBox(width: 10),
                  small('%${h['density_percent'] ?? 0} · ~${h['est_wait_min']} dk', tone: Tone.neutral),
                ]),
            ]),
        ],
      );

  Widget _place(Json v) {
    final c = context.colors;
    final lvl = '${v['crowd_level'] ?? 'low'}';
    final pct = (v['density_percent'] is num) ? (v['density_percent'] as num).toInt() : (lvl == 'low' ? 30 : lvl == 'medium' ? 62 : 90);
    final label = '${v['crowd_label'] ?? (lvl == 'low' ? 'Az Yoğun' : lvl == 'medium' ? 'Orta Yoğun' : 'Çok Yoğun')}';
    final tone = switch (lvl) { 'low' => Tone.success, 'medium' => Tone.warning, _ => Tone.danger };
    final barColor = c.tone(tone).text;
    return Panel(children: [
      Row(children: [
        Icon(Icons.groups_outlined, size: 18, color: c.tone(Tone.warning).text),
        const SizedBox(width: 8),
        Expanded(child: strong('${v['venue']}')),
        Pill(label, tone: tone),
      ]),
      Wrap(spacing: 10, crossAxisAlignment: WrapCrossAlignment.end, children: [
        Text('%$pct', style: TextStyle(fontSize: 30, height: 1.1, fontWeight: FontWeight.w700, color: c.text)),
        small('~${v['est_people']} kişi · ~${v['est_wait_min']} dk · ${timeAgo(v['created_at'])}'),
      ]),
      ClipRRect(borderRadius: BorderRadius.circular(6), child: LinearProgressIndicator(value: (pct / 100).clamp(0.05, 1.0), minHeight: 8, color: barColor, backgroundColor: c.line)),
      if (v['note'] != null) small('${v['note']}'),
    ]);
  }
}
