import 'dart:math';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

int _yearOf(int semester) => (semester / 2).ceil();
final _semesters = {for (var s = 1; s <= 8; s++) s: 'Year ${_yearOf(s)} · Sem $s (${s.isOdd ? 'Fall' : 'Spring'})'};

class StudyScreen extends StatefulWidget {
  const StudyScreen({super.key, required this.onGoLibrary});
  final VoidCallback onGoLibrary;

  @override
  State<StudyScreen> createState() => _StudyScreenState();
}

class _StudyScreenState extends LoaderState<StudyScreen> {
  Json? data, curriculum;
  int year = 0; // 0 = this semester
  final question = TextEditingController(text: tr('I have finals starting soon. Where should I start today?'));
  String? plan;
  bool planning = false;
  bool filterActiveSem = true;
  bool importing = false;
  String? importNotice;
  Tone importTone = Tone.success;

  @override
  Future<void> load() async {
    final (d, c) = await (api('/api/study/summary'), api('/api/curriculum')).wait.onError<ParallelWaitError>((e, _) => throw ApiError('Study data could not be loaded.'));
    update(() {
      data = d;
      curriculum = c;
    });
  }

  @override
  void dispose() {
    question.dispose();
    super.dispose();
  }

  Future<void> send(String path, String method, [Json? body]) => act(() async {
        await api(path, method: method, body: body);
        await load();
      });

  Future<void> ask() async {
    FocusScope.of(context).unfocus();
    setState(() => planning = true);
    await act(() async {
      final res = await api('/api/study/plan', method: 'POST', body: {'question': question.text}, usesModel: true);
      update(() => plan = '${res['plan']}');
    });
    update(() => planning = false);
  }

  Future<void> importFinals() async {
    if (importing) return;
    final picked = await FilePicker.platform.pickFiles(
      type: FileType.custom,
      allowedExtensions: const ['xlsx', 'xlsm', 'csv', 'pdf', 'txt', 'png', 'jpg', 'jpeg', 'webp'],
      withData: true,
    );
    if (picked == null || picked.files.isEmpty) return;
    final f = picked.files.first;
    final bytes = f.bytes;
    if (bytes == null || bytes.isEmpty) {
      update(() {
        importTone = Tone.danger;
        importNotice = 'Could not read ${f.name}.';
      });
      return;
    }
    setState(() {
      importing = true;
      importNotice = null;
    });
    try {
      final res = await apiForm(
        '/api/study/finals/import',
        {'filter_active_semester': '$filterActiveSem'},
        fileBytes: bytes,
        fileField: 'file',
        filename: f.name,
      );
      final added = (res['added_count'] as num?)?.toInt() ?? 0;
      final updated = (res['updated_count'] as num?)?.toInt() ?? 0;
      await load();
      update(() {
        importTone = (added + updated) > 0 ? Tone.success : Tone.warning;
        importNotice = 'Imported ${f.name}: $added added, $updated updated.';
      });
    } on ApiError catch (e) {
      update(() {
        importTone = Tone.danger;
        importNotice = e.message;
      });
    } finally {
      update(() => importing = false);
    }
  }

  /// Opens a form that returns a request body, then sends it.
  Future<void> form(String title, Widget body, String path) async {
    final result = await sheet<Json>(context, title, (_) => body);
    if (result != null && mounted) await send(path, 'POST', result);
  }

  @override
  Widget build(BuildContext context) {
    final d = data, c = curriculum;
    return page(title: 'Study Assistant', subtitle: 'Weekly focus log, courses, finals and planner.', action: Btn('Start a study session', widget.onGoLibrary), children: [
      if (d == null && error == null) Center(child: small('Loading…')),
      if (d != null) ...[_numbers(d), _week(listOf(d['daily'])), _planner()],
      if (c != null) _courses(c),
      if (d != null) _finals(listOf(d['finals'])),
    ]);
  }

  Widget _numbers(Json d) {
    Widget cell(String label, String value, String sub, [Tone tone = Tone.neutral]) => Expanded(child: Panel(gap: 3, children: [small(label), Text(tr(value), style: TextStyle(fontSize: 23, fontWeight: FontWeight.w700, color: context.colors.tone(tone).text)), small(sub)]));
    return Column(children: [
      Row(children: [cell('Last 7 days', '${d['total_hours']}h', '${d['session_count']} sessions'), const SizedBox(width: 10), cell('Focus score', '${d['avg_focus_score']}/100', 'average', Tone.success)]),
      const SizedBox(height: 10),
      Row(children: [cell('App switches', '${d['total_distractions']}', '${d['total_away_seconds']}s away', Tone.warning), const SizedBox(width: 10), cell('Streak', '${d['streak_days']}d', 'study days', Tone.primary)]),
    ]);
  }

  Widget _week(List<Json> days) {
    final top = days.fold<num>(60, (m, x) => max(m, x['minutes'] as num));
    return Panel(gap: 14, children: [
      section('Study minutes this week'),
      Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
        for (final x in days)
          Expanded(
            child: Column(children: [
              FittedBox(child: small('${x['minutes']}', tone: Tone.neutral)),
              const SizedBox(height: 4),
              Container(height: max(4, 90 * (x['minutes'] as num) / top).toDouble(), margin: const EdgeInsets.symmetric(horizontal: 5), decoration: BoxDecoration(color: x['distractions'] >= 2 ? context.colors.tone(Tone.warning).base : context.colors.chart, borderRadius: BorderRadius.circular(5))),
              const SizedBox(height: 5),
              FittedBox(child: small('${x['label']}')),
            ]),
          ),
      ]),
      small('Yellow days had two or more app switches.'),
    ]);
  }

  Widget _planner() => Panel(children: [
        section('Where should I start?'),
        Field(question, 'Your question', lines: 2),
        Btn(planning ? 'Planning…' : 'Ask AI', ask, busy: planning, icon: Icons.auto_awesome_outlined),
        if (plan != null) MarkdownBody(plan!),
      ]);

  Widget _courses(Json c) {
    final all = listOf(c['courses']), now = listOf(c['current_courses']);
    final current = c['profile']['current_semester'] as int;
    final faculties = (c['faculties'] is List) ? (c['faculties'] as List).map((e) => '$e').toList() : const <String>['Bilgisayar Mühendisliği'];
    final activeFaculty = '${c['active_faculty'] ?? c['profile']?['major'] ?? faculties.first}';
    return Panel(children: [
      section('Curriculum'),
      Pick(
        value: faculties.contains(activeFaculty) ? activeFaculty : faculties.first,
        options: {for (final f in faculties) f: f},
        label: 'Faculty / Major',
        onChanged: (fac) => send('/api/curriculum/profile', 'PUT', {'major': fac, 'current_year': _yearOf(current), 'current_semester': current}),
      ),
      Pick(value: current, options: _semesters, label: 'Active semester', onChanged: (s) => send('/api/curriculum/profile', 'PUT', {'major': activeFaculty, 'current_year': _yearOf(s), 'current_semester': s})),
      Row(children: [
        Expanded(child: Btn('Add class', () => form('Add class', _CourseForm(current), '/api/curriculum/courses'), tonal: true, icon: Icons.add)),
        const SizedBox(width: 8),
        Expanded(child: Btn('Paste list', () => form('Paste classes', const _BulkForm(), '/api/curriculum/bulk'), tone: Tone.neutral, tonal: true)),
      ]),
      Tabs(value: year, options: {0: 'This semester (${now.length})', for (var y = 1; y <= 4; y++) y: 'Year $y'}, onChanged: (y) => setState(() => year = y)),
      for (final x in year == 0 ? now : all.where((x) => x['year'] == year))
        Row(key: ValueKey('c${x['id']}'), children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Flexible(child: small('${x['code']} · ${x['name']}', tone: Tone.neutral, weight: FontWeight.w600)),
                if (x['grade'] != null && '${x['grade']}'.isNotEmpty) ...[
                  const SizedBox(width: 6),
                  Pill('${x['grade']}', tone: '${x['grade']}' == 'FF' ? Tone.danger : Tone.success),
                ],
              ]),
              if (x['instructor'] != null && '${x['instructor']}'.isNotEmpty) small('${x['instructor']}'),
              small('Sem ${x['semester']} (${x['term']}) · ${x['credits']} cr'),
            ]),
          ),
          IconButton(tooltip: tr('Delete ${x['name']}'), onPressed: () => send('/api/curriculum/courses/${x['id']}', 'DELETE'), icon: const Icon(Icons.delete_outline, size: 20)),
        ]),
    ]);
  }

  Widget _finals(List<Json> finals) => Panel(children: [
        Row(children: [Expanded(child: section('Finals')), Btn('Add exam', () => form('Add exam', const _ExamForm(), '/api/study/finals'), tonal: true, icon: Icons.add)]),
        CheckboxListTile(
          dense: true,
          contentPadding: EdgeInsets.zero,
          controlAffinity: ListTileControlAffinity.leading,
          value: filterActiveSem,
          onChanged: importing ? null : (v) => setState(() => filterActiveSem = v ?? true),
          title: small('Active semester only', tone: Tone.neutral),
        ),
        small("Fotoğraf incelenmek için OpenRouter'a gönderilir. Kimlik kartı yüklüyorsan numarayı kapat.", tone: Tone.warning),
        Btn(
          importing ? 'Importing…' : 'Import .xlsx / PDF / Img',
          importing ? null : importFinals,
          tone: Tone.primary,
          tonal: true,
          busy: importing,
          icon: Icons.upload_file_outlined,
        ),
        if (importNotice != null) Notice(importNotice!, tone: importTone),
        for (final f in finals) ...[
          const Divider(height: 1),
          Row(key: ValueKey('f${f['id']}'), crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: spaced([
                Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [strong('${f['course']}'), Pill(_when(f['days_left']), tone: f['days_left'] <= 3 ? Tone.danger : Tone.info)]),
                small(['${f['exam_date']} at ${f['exam_time']}', if ('${f['location'] ?? ''}'.isNotEmpty) f['location']].join(' · ')),
                small('Difficulty ${f['difficulty']}/5 · Confidence ${f['confidence']}/5 · ${f['hours_logged_week']}h this week', tone: Tone.neutral),
                if ('${f['notes'] ?? ''}'.isNotEmpty) small('${f['notes']}'),
              ], 3)),
            ),
            IconButton(tooltip: tr('Delete ${f['course']}'), onPressed: () => send('/api/study/finals/${f['id']}', 'DELETE'), icon: const Icon(Icons.delete_outline, size: 20)),
          ]),
        ],
      ]);

  String _when(num days) => days < 0 ? 'past' : days == 0 ? 'today' : 'in ${days}d';
}

class _CourseForm extends StatefulWidget {
  const _CourseForm(this.semester);
  final int semester;

  @override
  State<_CourseForm> createState() => _CourseFormState();
}

class _CourseFormState extends State<_CourseForm> {
  final code = TextEditingController(), name = TextEditingController();
  late int semester = widget.semester;
  int credits = 3;

  @override
  void dispose() {
    code.dispose();
    name.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ready = code.text.trim().isNotEmpty && name.text.trim().isNotEmpty;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced([
      Field(code, 'Code, e.g. CS205', onChanged: (_) => setState(() {})),
      Field(name, 'Course name', onChanged: (_) => setState(() {})),
      Pick(value: semester, options: _semesters, onChanged: (v) => setState(() => semester = v)),
      Pick(value: credits, options: {for (var i = 1; i <= 10; i++) i: '$i credits'}, onChanged: (v) => setState(() => credits = v)),
      Btn('Add', ready ? () => Navigator.pop<Json>(context, {'code': code.text.trim(), 'name': name.text.trim(), 'year': _yearOf(semester), 'semester': semester, 'term': semester.isOdd ? 'Fall' : 'Spring', 'credits': credits}) : null),
    ], 10));
  }
}

class _BulkForm extends StatefulWidget {
  const _BulkForm();

  @override
  State<_BulkForm> createState() => _BulkFormState();
}

class _BulkFormState extends State<_BulkForm> {
  final text = TextEditingController();

  @override
  void dispose() {
    text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced([
        small('One class per line: Y2 S3 | CS201 | Data Structures | 4'),
        Field(text, 'Y2 S3 | CS201 | Data Structures | 4', lines: 4, onChanged: (_) => setState(() {})),
        Btn('Import', text.text.trim().isEmpty ? null : () => Navigator.pop<Json>(context, {'text': text.text})),
      ], 10));
}

class _ExamForm extends StatefulWidget {
  const _ExamForm();

  @override
  State<_ExamForm> createState() => _ExamFormState();
}

class _ExamFormState extends State<_ExamForm> {
  final course = TextEditingController(), notes = TextEditingController();
  DateTime? date;
  TimeOfDay time = const TimeOfDay(hour: 9, minute: 30);
  double difficulty = 4, confidence = 2;

  @override
  void dispose() {
    course.dispose();
    notes.dispose();
    super.dispose();
  }

  String two(int n) => '$n'.padLeft(2, '0');
  String get day => '${date!.year}-${two(date!.month)}-${two(date!.day)}';
  String get clock => '${two(time.hour)}:${two(time.minute)}';

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced([
        Field(course, 'Course name', onChanged: (_) => setState(() {})),
        Row(children: [
          Expanded(
            child: Btn(date == null ? 'Pick a date' : day, () async {
              final now = DateTime.now();
              final d = await showDatePicker(context: context, firstDate: now, lastDate: now.add(const Duration(days: 730)));
              if (d != null && mounted) setState(() => date = d);
            }, tone: Tone.neutral, tonal: true, icon: Icons.event),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Btn(clock, () async {
              final t = await showTimePicker(context: context, initialTime: time);
              if (t != null && mounted) setState(() => time = t);
            }, tone: Tone.neutral, tonal: true, icon: Icons.schedule),
          ),
        ]),
        small('Difficulty: ${difficulty.round()}/5', tone: Tone.neutral),
        Slider(value: difficulty, min: 1, max: 5, divisions: 4, onChanged: (v) => setState(() => difficulty = v)),
        small('Confidence: ${confidence.round()}/5', tone: Tone.neutral),
        Slider(value: confidence, min: 1, max: 5, divisions: 4, onChanged: (v) => setState(() => confidence = v)),
        Field(notes, 'Key topics to review'),
        Btn('Save exam', course.text.trim().isEmpty || date == null ? null : () => Navigator.pop<Json>(context, {'course': course.text.trim(), 'exam_date': day, 'exam_time': clock, 'difficulty': difficulty.round(), 'confidence': confidence.round(), 'notes': notes.text})),
      ], 10));
}
