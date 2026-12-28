import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

String _t(String en, String trText) => language.value == 'tr' ? trText : en;

const _shown = 3;
const _attendanceOptions = [0, 1, 2, 3, 4, 6];
const _examDayOptions = [3, 5, 7, 14, 30];
const _dailyMinuteOptions = [60, 90, 120, 150, 180, 240];

const _monthsTr = ['', 'Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran', 'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık'];
const _monthsEn = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const _weekdaysTr = ['', 'Pzt', 'Sal', 'Çar', 'Per', 'Cum', 'Cmt', 'Paz'];
const _weekdaysEn = ['', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const _dayMapTr = {
  'Monday': 'Pazartesi',
  'Tuesday': 'Salı',
  'Wednesday': 'Çarşamba',
  'Thursday': 'Perşembe',
  'Friday': 'Cuma',
  'Saturday': 'Cumartesi',
  'Sunday': 'Pazar',
};

String _formatIsoDay(String iso) {
  final parsed = DateTime.tryParse(iso.length >= 10 ? iso.substring(0, 10) : iso);
  if (parsed == null) return iso;
  if (language.value == 'tr') {
    return '${parsed.day} ${_monthsTr[parsed.month]} ${_weekdaysTr[parsed.weekday]}';
  }
  return '${_monthsEn[parsed.month]} ${parsed.day}, ${_weekdaysEn[parsed.weekday]}';
}

String _when(int days) {
  if (days <= 0) return _t('today', 'bugün');
  if (days == 1) return _t('tomorrow', 'yarın');
  return _t('in $days days', '$days gün sonra');
}

String _dayName(String? raw) {
  if (raw == null || raw.isEmpty) return '';
  return language.value == 'tr' ? (_dayMapTr[raw] ?? raw) : raw;
}

List<int> _withCurrent(List<int> options, int current) {
  final set = {...options, current}.toList()..sort();
  return set;
}

String _goal(Json e) {
  final raising = e['raising'];
  if (raising != null && '$raising'.isNotEmpty) {
    return _t('Grade raise, currently $raising', 'Not yükseltme, şu an $raising');
  }
  final midterm = e['midterm'];
  if (midterm == null) return '';
  final reachable = e['reachable'] == true;
  final needed = e['needed'];
  if (reachable && needed != null) {
    return _t('Midterm $midterm · need $needed on final to pass', 'Vize $midterm · geçmek için finalden $needed');
  }
  return _t('Midterm $midterm · final alone cannot pass', 'Vize $midterm · final tek başına geçirmiyor');
}

String _detailLabel(String name) {
  if (language.value == 'tr') {
    if (name == 'Total per course') return 'Ders başına toplam';
    if (name == 'Missed') return 'Kaçırılan';
    if (name == 'Skipped') return 'Atlanan';
    if (name == 'Note') return 'Not';
  }
  return name;
}

String _detailValue(dynamic value) {
  String fmt(dynamic item) {
    final s = '$item';
    return language.value == 'tr' ? s.replaceAll(' min', ' dk') : s;
  }

  if (value is List) return value.map(fmt).join(' · ');
  return fmt(value);
}

String _ruleText(Json r) {
  final kind = '${r['kind']}';
  final card = '${r['card'] ?? ''}';
  final value = r['value'];
  if (kind == 'attendance_hours') return _t('Warn when $value h of absence left', 'Devamsızlığı $value saat kala söyle');
  if (kind == 'exam_days') return _t('Show exams $value days ahead', 'Sınavları $value gün kala söyle');
  if (kind == 'daily_minutes') return _t('Plan $value min of study daily', 'Günde $value dk çalışma planla');
  if (card == 'plan') return _t('Do not suggest a study plan', 'Çalışma planı önerme');
  if (card == 'sessions') return _t('Hide today\'s study sessions', 'Günün çalışmalarını gösterme');
  final course = r['course'];
  final courseName = course is Map ? '${course['name'] ?? ''}' : _t('Deleted exam', 'Silinen sınav');
  if (card.startsWith('exam')) return _t('Hide $courseName exam', '$courseName sınavını gösterme');
  return _t('Hide $courseName attendance', '$courseName devamsızlığını gösterme');
}

/// What needs the student now, prepared with fixed rules on the server.
class TodayPanel extends StatefulWidget {
  const TodayPanel({super.key, this.onStudy, this.refreshTick = 0});
  final VoidCallback? onStudy;
  final int refreshTick;

  @override
  State<TodayPanel> createState() => _TodayPanelState();
}

class _TodayPanelState extends State<TodayPanel> {
  final ValueNotifier<Json?> _data = ValueNotifier<Json?>(null);
  String? _error;
  String? _notice;
  String? _busy;
  bool _showAll = false;
  int _latest = 0;

  @override
  void initState() {
    super.initState();
    _loadQuiet();
  }

  @override
  void didUpdateWidget(covariant TodayPanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.refreshTick != widget.refreshTick) {
      _loadQuiet();
    }
  }

  @override
  void dispose() {
    _data.dispose();
    super.dispose();
  }

  Future<void> _show(Future<Json> request) async {
    final mine = ++_latest;
    final next = await request;
    if (mounted && mine == _latest) {
      _data.value = next;
    }
  }

  Future<void> _reload({int? daily}) {
    final query = daily != null ? '?daily_minutes=$daily' : '';
    return _show(api('/api/today$query'));
  }

  Future<void> _loadQuiet() async {
    try {
      await _reload();
      if (mounted && _error != null) setState(() => _error = null);
    } on ApiError {
      // Gracefully stay hidden when /api/today is unavailable or unmocked.
    }
  }

  Future<void> _act(String key, Future<void> Function() work) async {
    if (mounted) {
      setState(() {
        _busy = key;
        _error = null;
        _notice = null;
      });
    }
    try {
      await work();
    } on ApiError catch (e) {
      if (mounted) setState(() => _error = e.message);
      try {
        await _reload();
      } on ApiError {
        // Keep the original error message visible.
      }
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  Future<void> _setRule(Json body) => _act('rule', () => _show(api('/api/today/rules', method: 'PUT', body: body)));
  Future<void> _dropRule(int id) => _act('rule', () => _show(api('/api/today/rules/$id', method: 'DELETE')));

  Future<void> _savePlan(Json card) => _act('plan', () async {
        final daily = (card['daily_minutes'] as num).toInt();
        final version = '${card['version']}';
        final saved = await api('/api/today/plan', method: 'POST', body: {'daily_minutes': daily, 'version': version});
        await _reload();
        final result = saved['result'];
        final message = result is Map ? '${result['message'] ?? ''}' : '';
        if (mounted && message.isNotEmpty) setState(() => _notice = message);
      });

  Future<void> _finishSession(int id) => _act('session-$id', () async {
        await api('/api/today/sessions/$id/done', method: 'POST');
        await _reload();
      });

  Future<void> _openRulesSheet() async {
    await sheet<void>(
      context,
      _t('My rules', 'Kurallarım'),
      (ctx) => ValueListenableBuilder<Json?>(
        valueListenable: _data,
        builder: (ctx, d, _) {
          if (d == null) return const SizedBox.shrink();
          final limits = (d['limits'] is Map) ? Map<String, dynamic>.from(d['limits'] as Map) : <String, dynamic>{};
          final rules = listOf(d['rules']);
          final att = (limits['attendance_hours'] as num?)?.toInt() ?? 3;
          final exDays = (limits['exam_days'] as num?)?.toInt() ?? 7;
          final daily = (limits['daily_minutes'] as num?)?.toInt() ?? 150;
          final isBusy = _busy != null;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: spaced([
              Pick<int>(
                value: att,
                options: {for (final n in _withCurrent(_attendanceOptions, att)) n: '$n ${_t('h', 'saat')}'},
                label: _t('Warn when absence left', 'Devamsızlığı şu kadar kala söyle'),
                onChanged: (v) {
                  if (!isBusy) _setRule({'kind': 'attendance_hours', 'value': v});
                },
              ),
              Pick<int>(
                value: exDays,
                options: {for (final n in _withCurrent(_examDayOptions, exDays)) n: '$n ${_t('days', 'gün')}'},
                label: _t('Show exams ahead', 'Sınavları şu kadar kala söyle'),
                onChanged: (v) {
                  if (!isBusy) _setRule({'kind': 'exam_days', 'value': v});
                },
              ),
              Pick<int>(
                value: daily,
                options: {for (final n in _withCurrent(_dailyMinuteOptions, daily)) n: '$n ${_t('min', 'dk')}'},
                label: _t('Daily study time', 'Günlük çalışma süresi'),
                onChanged: (v) {
                  if (!isBusy) _setRule({'kind': 'daily_minutes', 'value': v});
                },
              ),
              const Divider(height: 8),
              small(
                rules.isEmpty
                    ? _t('No rules yet. This screen only changes with rules shown here.', 'Henüz kural koymadın. Ekran yalnız burada gördüğün kurallara göre değişir.')
                    : _t('Your rules. Delete one to restore the card.', 'Koyduğun kurallar. Sildiğinde ekran eski haline döner.'),
                raw: true,
              ),
              for (final r in rules)
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        _ruleText(r),
                        style: TextStyle(fontSize: 13.5, color: ctx.colors.text),
                      ),
                    ),
                    IconButton(
                      tooltip: _t('Delete rule', 'Kuralı sil'),
                      onPressed: isBusy ? null : () => _dropRule((r['id'] as num).toInt()),
                      icon: const Icon(Icons.close, size: 18),
                    ),
                  ],
                ),
            ], 12),
          );
        },
      ),
    );
  }

  Widget _hideButton(BuildContext context, String cardId) {
    final c = context.colors;
    return Align(
      alignment: Alignment.centerLeft,
      child: TextButton(
        style: TextButton.styleFrom(
          padding: const EdgeInsets.symmetric(horizontal: 2, vertical: 2),
          minimumSize: Size.zero,
          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
          foregroundColor: c.muted,
        ),
        onPressed: _busy != null ? null : () => _setRule({'kind': 'hide', 'card': cardId}),
        child: Text(
          _t('Don\'t show this', 'Bunu gösterme'),
          style: const TextStyle(fontSize: 12, decoration: TextDecoration.underline),
        ),
      ),
    );
  }

  Widget _cardHeader(BuildContext context, IconData icon, Color color, String title) => Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 1),
            child: Icon(icon, size: 18, color: color),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              title,
              style: TextStyle(fontSize: 14.5, fontWeight: FontWeight.w700, color: context.colors.text, height: 1.25),
            ),
          ),
        ],
      );

  Widget _buildCard(BuildContext context, Json card) {
    final c = context.colors;
    final id = '${card['id']}';
    final kind = '${card['kind']}';

    if (kind == 'exam') {
      final course = '${card['course'] ?? ''}';
      final daysLeft = (card['days_left'] as num?)?.toInt() ?? 0;
      final time = '${card['time'] ?? ''}';
      final place = '${card['place'] ?? ''}'.trim();
      final meta = [
        if (time.isNotEmpty) _t('At $time', 'Saat $time'),
        if (place.isNotEmpty) place,
        _goal(card),
      ].where((s) => s.isNotEmpty).join(' · ');
      return Panel(
        tone: Tone.warning,
        gap: 8,
        children: [
          _cardHeader(context, Icons.event_outlined, c.tone(Tone.warning).base, '$course ${_t('final', 'finali')} ${_when(daysLeft)}'),
          if (meta.isNotEmpty) small(meta, raw: true),
          _hideButton(context, id),
        ],
      );
    }

    if (kind == 'attendance') {
      final course = card['course'] is Map ? Map<String, dynamic>.from(card['course'] as Map) : <String, dynamic>{};
      final name = '${course['name'] ?? course['code'] ?? ''}';
      final hoursLeft = (card['hours_left'] as num?)?.toInt() ?? 0;
      final absent = (card['absent'] as num?)?.toInt() ?? 0;
      final limit = (card['limit'] as num?)?.toInt() ?? 0;
      final day = _dayName(card['day']?.toString());
      final starts = '${card['starts'] ?? ''}'.trim();
      final room = '${card['room'] ?? ''}'.trim();
      final heading = hoursLeft > 0
          ? _t('$name: $hoursLeft h of absence left', '$name: $hoursLeft saat devamsızlık hakkın kaldı')
          : hoursLeft == 0
              ? _t('$name: absence limit reached', '$name: devamsızlık hakkın bitti')
              : _t('$name: absence limit exceeded', '$name: devamsızlık sınırını aştın');
      final classInfo = day.isNotEmpty
          ? ' ${_t('Class:', 'Ders:')} $day${starts.isNotEmpty ? ' $starts' : ''}${room.isNotEmpty ? ', $room' : ''}.'
          : '';
      return Panel(
        tone: Tone.danger,
        gap: 8,
        children: [
          _cardHeader(context, Icons.warning_amber_rounded, c.tone(Tone.danger).base, heading),
          small('${_t('Used $absent of $limit h.', '$limit saatin $absent saatini kullandın.')}$classInfo', raw: true),
          _hideButton(context, id),
        ],
      );
    }

    if (kind == 'sessions') {
      final sessions = listOf(card['sessions']);
      return Panel(
        gap: 10,
        children: [
          _cardHeader(context, Icons.school_outlined, c.primary, _t('Today\'s study', 'Bugünkü çalışman')),
          for (final s in sessions)
            Row(
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '${s['course'] ?? ''} · ${s['minutes'] ?? 0} ${_t('min', 'dk')}',
                        style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600, color: c.text),
                      ),
                      if ('${s['topic'] ?? ''}'.isNotEmpty) small('${s['topic']}', raw: true),
                    ],
                  ),
                ),
                const SizedBox(width: 8),
                Btn(
                  _t('Done', 'Bitirdim'),
                  _busy != null ? null : () => _finishSession((s['id'] as num).toInt()),
                  icon: Icons.check,
                  tonal: true,
                  busy: _busy == 'session-${s['id']}',
                ),
              ],
            ),
          _hideButton(context, id),
        ],
      );
    }

    // kind == 'plan'
    final exams = listOf(card['exams']);
    final missed = (card['missed'] as num?)?.toInt() ?? 0;
    final daily = (card['daily_minutes'] as num?)?.toInt() ?? 150;
    final details = (card['details'] is Map) ? Map<String, dynamic>.from(card['details'] as Map) : <String, dynamic>{};
    final first = ((details['First sessions'] as List?) ?? const []).map((e) => '$e').toList();
    final extraDetails = details.entries.where((e) => e.key != 'Daily' && e.key != 'First sessions').toList();

    return Panel(
      tone: Tone.primary,
      gap: 10,
      children: [
        _cardHeader(
          context,
          Icons.school_outlined,
          c.primary,
          missed > 0
              ? _t('$missed study sessions missed; updated plan ready', '$missed çalışman yapılmadı, planı yeniledim')
              : _t('Study plan ready for your exams', 'Sınavların için çalışma planı hazır'),
        ),
        for (final e in exams)
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '${e['course'] ?? ''} · ${_when((e['days_left'] as num?)?.toInt() ?? 0)}',
                style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600, color: c.text),
              ),
              if (_goal(e).isNotEmpty) small(_goal(e), raw: true),
            ],
          ),
        Pick<int>(
          value: daily,
          options: {for (final m in _withCurrent(_dailyMinuteOptions, daily)) m: '$m ${_t('min', 'dk')}'},
          label: _t('Daily study', 'Günde'),
          onChanged: (m) {
            if (_busy == null) _act('preview', () => _reload(daily: m));
          },
        ),
        if (first.isNotEmpty || extraDetails.isNotEmpty)
          ExpansionTile(
            shape: const Border(),
            collapsedShape: const Border(),
            tilePadding: EdgeInsets.zero,
            childrenPadding: const EdgeInsets.only(bottom: 4),
            dense: true,
            title: Text(
              _t('See first ${first.length} sessions', 'İlk ${first.length} çalışmayı gör'),
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: c.primary),
            ),
            children: [
              for (final s in first)
                Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: Align(
                    alignment: Alignment.centerLeft,
                    child: small(
                      s.length > 12 ? '${_formatIsoDay(s.substring(0, 10))}: ${language.value == 'tr' ? s.substring(12).replaceAll(' min', ' dk') : s.substring(12)}' : s,
                      raw: true,
                    ),
                  ),
                ),
              for (final entry in extraDetails)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Align(
                    alignment: Alignment.centerLeft,
                    child: small('${_detailLabel(entry.key)}: ${_detailValue(entry.value)}', raw: true),
                  ),
                ),
            ],
          ),
        Row(
          children: [
            Btn(
              _t('Approve', 'Onayla'),
              _busy != null ? null : () => _savePlan(card),
              icon: Icons.check,
              busy: _busy == 'plan',
            ),
            const SizedBox(width: 14),
            Expanded(child: _hideButton(context, id)),
          ],
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) => ValueListenableBuilder<Json?>(
        valueListenable: _data,
        builder: (context, data, _) {
          if (data == null) return const SizedBox.shrink();
          final allCards = listOf(data['cards']);
          final visible = _showAll ? allCards : allCards.take(_shown).toList();
          final rest = allCards.length - visible.length;
          final rules = listOf(data['rules']);
          final skipped = ((data['skipped'] as List?) ?? const []).map((e) => '$e').toList();

          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: spaced([
              Row(
                children: [
                  Expanded(
                    child: Text(
                      _t('Today', 'Bugün'),
                      style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700, color: context.colors.text),
                    ),
                  ),
                  Btn(
                    rules.isEmpty ? _t('My rules', 'Kurallarım') : '${_t('My rules', 'Kurallarım')} (${rules.length})',
                    _openRulesSheet,
                    icon: Icons.tune,
                    tonal: true,
                    tone: Tone.neutral,
                  ),
                ],
              ),
              if (_notice != null) Notice(_notice!, tone: Tone.success),
              if (_error != null) Notice(_error!, tone: Tone.danger),
              if (visible.isEmpty)
                Panel(
                  children: [small(_t('Nothing waiting for you today.', 'Bugün senden bekleyen bir şey yok.'), raw: true)],
                )
              else
                for (final card in visible) _buildCard(context, card),
              if (rest > 0)
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton(
                    onPressed: () => setState(() => _showAll = true),
                    child: Text(
                      _t(rest == 1 ? '$rest more card' : '$rest more cards', '$rest kart daha'),
                      style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: context.colors.primary, decoration: TextDecoration.underline),
                    ),
                  ),
                ),
              if (skipped.isNotEmpty)
                Wrap(
                  crossAxisAlignment: WrapCrossAlignment.center,
                  spacing: 4,
                  children: [
                    small(
                      _t('Unreadable exam date: ${skipped.join(', ')}.', 'Tarihi okunamayan sınav: ${skipped.join(', ')}.'),
                      tone: Tone.warning,
                      raw: true,
                    ),
                    if (widget.onStudy != null)
                      GestureDetector(
                        onTap: widget.onStudy,
                        child: Text(
                          _t('Fix in Study', 'Study sayfasında düzelt'),
                          style: TextStyle(fontSize: 12.5, color: context.colors.tone(Tone.warning).text, decoration: TextDecoration.underline),
                        ),
                      ),
                  ],
                ),
            ], 10),
          );
        },
      );
}
