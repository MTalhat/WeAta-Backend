import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

String _t(String en, String trText) => language.value == 'tr' ? trText : en;

const _monthsTr = ['', 'Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran', 'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık'];
const _monthsEn = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

String _formatDate(String iso) {
  final dt = DateTime.tryParse(iso)?.toLocal();
  if (dt == null) return iso;
  if (language.value == 'tr') return '${dt.day} ${_monthsTr[dt.month]} ${dt.year}';
  return '${_monthsEn[dt.month]} ${dt.day}, ${dt.year}';
}

String _kindLabel(String kind) => switch (kind) {
      'tercih' => _t('Preference', 'Tercih'),
      'hedef' => _t('Goal', 'Hedef'),
      'durum' => _t('Status', 'Durum'),
      _ => kind,
    };

/// Scoped, reversible study memories for the current student (`X-User-Id`).
class MemoryPanel extends StatefulWidget {
  const MemoryPanel({super.key, this.refreshTick = 0, this.onChanged});
  final int refreshTick;

  /// Called with the new state after the student deletes records or switches memory.
  final ValueChanged<Json>? onChanged;

  @override
  State<MemoryPanel> createState() => _MemoryPanelState();
}

class _MemoryPanelState extends State<MemoryPanel> {
  Json? _data;
  bool _expanded = false;
  bool _confirmClear = false;
  bool _busy = false;
  String? _error;
  int _latest = 0;

  @override
  void initState() {
    super.initState();
    _reload();
  }

  @override
  void didUpdateWidget(covariant MemoryPanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.refreshTick != widget.refreshTick) {
      _reload();
    }
  }

  Future<void> _reload() async {
    final mine = ++_latest;
    try {
      final current = await api('/api/memory');
      if (mounted && mine == _latest) {
        setState(() {
          _data = current;
          _error = null;
          _confirmClear = false;
        });
      }
    } on ApiError {
      // Gracefully hide when /api/memory is unavailable or unmocked.
      if (mounted && mine == _latest && _data != null) {
        setState(() => _error = _t('Could not load memory.', 'Hafıza yüklenemedi.'));
      }
    }
  }

  Future<void> _update(String path, {required String method, Object? body}) async {
    final mine = ++_latest;
    setState(() {
      _busy = true;
      _error = null;
      _confirmClear = false;
    });
    try {
      final next = await api('/api/memory$path', method: method, body: body);
      if (mounted && mine == _latest) {
        setState(() => _data = next);
        widget.onChanged?.call(next);
      }
    } on ApiError {
      await _reload();
      if (mounted) {
        setState(() => _error = _t('Could not save change. Try again.', 'Değişiklik kaydedilemedi. Tekrar dene.'));
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final data = _data;
    if (data == null) return const SizedBox.shrink();

    final c = context.colors;
    final enabled = data['enabled'] == true;
    final full = data['full'] == true;
    final limit = (data['limit'] as num?)?.toInt() ?? 24;
    final records = listOf(data['records']);
    final statusText = '${enabled ? _t('On', 'Açık') : _t('Off', 'Kapalı')} · ${full ? _t('Full', 'Dolu') : '${records.length} ${_t('items', 'kayıt')}'}';

    return Panel(
      gap: 0,
      children: [
        InkWell(
          borderRadius: BorderRadius.circular(10),
          onTap: () => setState(() {
            _expanded = !_expanded;
            _confirmClear = false;
          }),
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 2),
            child: Row(
              children: [
                Icon(Icons.psychology_outlined, size: 19, color: c.primary),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    _t('How does it know me?', 'Beni nasıl tanıyor?'),
                    style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: c.text),
                  ),
                ),
                Text(
                  statusText,
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: full ? c.tone(Tone.warning).text : c.muted,
                  ),
                ),
                const SizedBox(width: 4),
                Icon(
                  _expanded ? Icons.expand_less : Icons.expand_more,
                  size: 20,
                  color: c.muted,
                ),
              ],
            ),
          ),
        ),
        if (_expanded) ...[
          const SizedBox(height: 10),
          small(
            _t(
              'Your messages are sent to the model via OpenRouter to generate replies. When memory is on, relevant phrases are also checked to save your preferences and goals.',
              'Mesajların yanıt almak için OpenRouter üzerinden modele gönderilir. Hafıza açıksa uygun ifadeler, tercihlerini ve hedeflerini belirlemek için ayrıca incelenir.',
            ),
            raw: true,
          ),
          if (_error != null) ...[
            const SizedBox(height: 8),
            Notice(_error!, tone: Tone.danger),
          ],
          const Divider(height: 20),
          Row(
            children: [
              Expanded(
                child: Text(
                  _t('Use memory', 'Hafızayı kullan'),
                  style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: c.text),
                ),
              ),
              Switch(
                value: enabled,
                onChanged: _busy ? null : (v) => _update('', method: 'PUT', body: {'enabled': v}),
              ),
            ],
          ),
          small(
            enabled
                ? _t(
                    'Remembers study preferences and goals shared in chat. Clearing chat does not delete these records.',
                    'Sohbette paylaştığın çalışma tercihlerini ve hedeflerini hatırlar. Sohbeti temizlemek bu kayıtları silmez.',
                  )
                : _t(
                    'No new info is saved. Existing records are not used until you turn memory back on.',
                    'Yeni bilgi kaydedilmez. Buradaki kayıtlar, hafızayı açana kadar sohbette ve önerilerde kullanılmaz.',
                  ),
            raw: true,
          ),
          if (full) ...[
            const SizedBox(height: 10),
            Notice(
              _t('Memory is full. Delete one of the $limit records to add new info.', 'Hafıza dolu. Yeni bilgi eklemek için $limit kayıttan birini sil.'),
              tone: Tone.warning,
            ),
          ],
          const SizedBox(height: 10),
          if (records.isEmpty)
            small(_t('No records yet.', 'Henüz kayıt yok.'), raw: true)
          else ...[
            for (final (i, r) in records.indexed) ...[
              if (i > 0) const Divider(height: 16),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${_kindLabel('${r['kind'] ?? ''}')} · ${_formatDate('${r['created_at'] ?? ''}')}',
                          style: TextStyle(fontSize: 11.5, color: c.muted),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          '${r['text'] ?? ''}',
                          style: TextStyle(fontSize: 13.5, color: c.text, height: 1.3),
                        ),
                        if ('${r['source'] ?? ''}'.isNotEmpty) ...[
                          const SizedBox(height: 2),
                          Text(
                            _t('From your message “${r['source']}”', 'Mesajından “${r['source']}”'),
                            style: TextStyle(fontSize: 11.5, color: c.muted),
                          ),
                        ],
                      ],
                    ),
                  ),
                  IconButton(
                    tooltip: _t('Delete record', 'Kaydı sil'),
                    onPressed: _busy ? null : () => _update('/${r['id']}', method: 'DELETE'),
                    icon: Icon(Icons.delete_outline, size: 19, color: c.tone(Tone.danger).base),
                  ),
                ],
              ),
            ],
            const SizedBox(height: 10),
            if (_confirmClear)
              Wrap(
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 8,
                runSpacing: 6,
                children: [
                  small(_t('Delete all records permanently?', 'Tüm kayıtlar kalıcı olarak silinsin mi?'), raw: true),
                  Btn(
                    _t('Yes, delete', 'Evet, sil'),
                    _busy ? null : () => _update('', method: 'DELETE'),
                    tone: Tone.danger,
                    tonal: true,
                  ),
                  TextButton(
                    onPressed: () => setState(() => _confirmClear = false),
                    child: Text(_t('Cancel', 'Vazgeç')),
                  ),
                ],
              )
            else
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton(
                  style: TextButton.styleFrom(
                    padding: const EdgeInsets.symmetric(horizontal: 2, vertical: 2),
                    minimumSize: Size.zero,
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    foregroundColor: c.tone(Tone.danger).text,
                  ),
                  onPressed: _busy ? null : () => setState(() => _confirmClear = true),
                  child: Text(
                    _t('Delete all', 'Hepsini sil'),
                    style: const TextStyle(fontSize: 12.5, decoration: TextDecoration.underline),
                  ),
                ),
              ),
          ],
        ],
      ],
    );
  }
}
