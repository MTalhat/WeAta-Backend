import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

const _sampleCourse = 'CS201';

class ExamPrepScreen extends StatefulWidget {
  const ExamPrepScreen({super.key, this.onOpenAgent});
  final VoidCallback? onOpenAgent;

  @override
  State<ExamPrepScreen> createState() => _ExamPrepScreenState();
}

class _ExamPrepScreenState extends LoaderState<ExamPrepScreen> {
  List<Json> courses = [];
  String? code;
  Json? coursePage;
  Set<int> skippedWeeks = {};
  Json? question;
  int? chosenIndex;
  Json? result;
  String? notice;
  Tone noticeTone = Tone.success;
  bool busy = false;
  String busyLabel = '';

  String _weekName(int week) => week == 0 ? 'No week' : 'Week $week';

  List<int> get _usableWeeks {
    final weeks = listOf(coursePage?['weeks']);
    return [
      for (final w in weeks)
        if (listOf(w['files']).any((f) => f['status'] == 'used'))
          (w['week'] as num).toInt(),
    ];
  }

  List<int> get _chosenWeeks => _usableWeeks.where((w) => !skippedWeeks.contains(w)).toList();

  @override
  Future<void> load() async {
    final res = await api('/api/exam-prep/courses');
    final list = listOf(res['courses']);
    final nextCode = code ?? (list.isNotEmpty ? '${list.first['code']}' : null);
    Json? nextPage;
    if (nextCode != null) {
      nextPage = await api('/api/exam-prep/courses/$nextCode');
    }
    update(() {
      courses = list;
      code = nextCode;
      coursePage = nextPage;
    });
  }

  Future<void> selectCourse(String nextCode) async {
    setState(() {
      code = nextCode;
      skippedWeeks = {};
      question = null;
      chosenIndex = null;
      result = null;
      notice = null;
      busy = true;
      busyLabel = 'Loading course…';
    });
    await act(() async {
      final nextPage = await api('/api/exam-prep/courses/$nextCode');
      update(() => coursePage = nextPage);
    });
    update(() {
      busy = false;
      busyLabel = '';
    });
  }

  Future<void> addFiles() async {
    final c = code;
    if (c == null || busy) return;
    final picked = await FilePicker.platform.pickFiles(
      type: FileType.custom,
      allowedExtensions: const ['pdf', 'pptx'],
      allowMultiple: true,
      withData: true,
    );
    if (picked == null || picked.files.isEmpty) return;

    setState(() {
      busy = true;
      busyLabel = 'Reading slides…';
      notice = null;
    });
    final failed = <String>[];
    var added = 0;
    var skipped = 0;
    await act(() async {
      for (final f in picked.files) {
        final bytes = f.bytes;
        if (bytes == null || bytes.isEmpty) {
          failed.add('${f.name}: Could not read file bytes.');
          continue;
        }
        try {
          final res = await apiForm(
            '/api/exam-prep/courses/$c/files',
            const {},
            fileBytes: bytes,
            fileField: 'file',
            filename: f.name,
          );
          if (res['status'] == 'skipped') {
            skipped++;
            failed.add('${f.name}: skipped — ${res['reason']}');
          } else {
            added++;
          }
        } on ApiError catch (e) {
          failed.add('${f.name}: ${e.message}');
        }
      }
      final nextPage = await api('/api/exam-prep/courses/$c');
      update(() {
        coursePage = nextPage;
        if (failed.isEmpty) {
          noticeTone = Tone.success;
          notice = 'Uploaded $added slide file${added == 1 ? '' : 's'} for $c.';
        } else {
          noticeTone = added > 0 ? Tone.warning : Tone.danger;
          final head = added > 0 ? 'Uploaded $added file${added == 1 ? '' : 's'} ($skipped skipped).\n' : '';
          notice = '$head${failed.join('\n')}';
        }
      });
    });
    update(() {
      busy = false;
      busyLabel = '';
    });
  }

  Future<void> removeFile(Json f) async {
    final c = code;
    if (c == null || busy) return;
    setState(() {
      busy = true;
      busyLabel = 'Removing file…';
      notice = null;
    });
    await act(() async {
      await api('/api/exam-prep/files/${f['id']}', method: 'DELETE');
      final nextPage = await api('/api/exam-prep/courses/$c');
      update(() {
        coursePage = nextPage;
        question = null;
        chosenIndex = null;
        result = null;
        noticeTone = Tone.neutral;
        notice = 'Removed ${f['name']}.';
      });
    });
    update(() {
      busy = false;
      busyLabel = '';
    });
  }

  Future<void> loadSample() async {
    final c = code;
    if (c == null) return;
    setState(() {
      busy = true;
      busyLabel = 'Loading sample slides…';
      notice = null;
    });
    await act(() async {
      await api('/api/exam-prep/courses/$c/sample', method: 'POST');
      final nextPage = await api('/api/exam-prep/courses/$c');
      update(() {
        coursePage = nextPage;
        noticeTone = Tone.success;
        notice = 'Sample lecture slides loaded for $c.';
      });
    });
    update(() {
      busy = false;
      busyLabel = '';
    });
  }

  Future<void> generateQuestion() async {
    final c = code;
    final chosen = _chosenWeeks;
    if (c == null || chosen.isEmpty) return;
    setState(() {
      busy = true;
      busyLabel = 'Writing & checking question…';
      question = null;
      chosenIndex = null;
      result = null;
      notice = null;
    });
    await act(() async {
      final res = await api(
        '/api/exam-prep/courses/$c/questions',
        method: 'POST',
        body: {'weeks': chosen},
        usesModel: true,
      );
      if (res['question'] is Json) {
        update(() => question = res['question'] as Json);
      } else {
        update(() {
          noticeTone = Tone.warning;
          notice = '${res['message'] ?? res['note'] ?? 'No question passed the source check this time. Try again or select more weeks.'}';
        });
      }
    });
    update(() {
      busy = false;
      busyLabel = '';
    });
  }

  Future<void> submitAnswer(int idx) async {
    final q = question;
    if (q == null || busy) return;
    setState(() {
      busy = true;
      busyLabel = 'Checking answer…';
      chosenIndex = idx;
    });
    await act(() async {
      final res = await api(
        '/api/exam-prep/questions/${q['id']}/answer',
        method: 'POST',
        body: {'choice': idx},
      );
      final nextPage = code != null ? await api('/api/exam-prep/courses/$code') : coursePage;
      update(() {
        result = res;
        coursePage = nextPage;
      });
    });
    update(() {
      busy = false;
      busyLabel = '';
    });
  }

  Future<void> flagQuestion() async {
    final q = question;
    if (q == null || busy) return;
    setState(() {
      busy = true;
      busyLabel = 'Removing question…';
    });
    await act(() async {
      final nextPage = await api('/api/exam-prep/questions/${q['id']}/flag', method: 'POST');
      update(() {
        coursePage = nextPage;
        question = null;
        chosenIndex = null;
        result = null;
        noticeTone = Tone.neutral;
        notice = 'Question removed. It no longer counts toward your score or study schedule.';
      });
    });
    update(() {
      busy = false;
      busyLabel = '';
    });
  }

  Future<void> putInStudySchedule() async {
    if (busy) return;
    setState(() {
      busy = true;
      busyLabel = 'Preparing study schedule…';
      notice = null;
    });
    await act(() async {
      final res = await api(
        '/api/agent/run',
        method: 'POST',
        body: {'tool': 'prepare_study_schedule', 'args': const {}},
      );
      update(() {
        if (truthy(res['ok'])) {
          noticeTone = Tone.success;
          notice = 'Study schedule draft created! Open Campus Agent to review and approve it.';
        } else {
          noticeTone = Tone.danger;
          notice = '${res['error'] ?? 'Could not prepare study schedule.'}';
        }
      });
    });
    update(() {
      busy = false;
      busyLabel = '';
    });
  }

  @override
  Widget build(BuildContext context) {
    final courseOptions = {for (final c in courses) '${c['code']}': '${c['code']} — ${c['name']}'};
    final weeks = listOf(coursePage?['weeks']);
    final usable = _usableWeeks;
    final chosen = _chosenWeeks;
    final answered = (coursePage?['answered'] is num) ? (coursePage!['answered'] as num).toInt() : 0;
    final correct = (coursePage?['correct'] is num) ? (coursePage!['correct'] as num).toInt() : 0;
    final weakTopics = (coursePage?['weak_topics'] is List) ? (coursePage!['weak_topics'] as List).cast<String>() : const <String>[];
    final repeatList = listOf(coursePage?['repeat']);
    final q = question;
    final otherRepeats = repeatList.where((x) => x['id'] != q?['id']).toList();
    final nextRepeat = otherRepeats.isEmpty ? null : otherRepeats.first;
    final options = (q != null && q['options'] is List) ? (q['options'] as List).map((e) => '$e').toList() : const <String>[];
    final r = result;
    final source = (r != null && r['source'] is Json) ? r['source'] as Json : null;

    return page(
      title: 'Exam Prep',
      subtitle: 'Upload .pdf or .pptx slides to generate verified practice questions.',
      children: [
        if (courseOptions.isNotEmpty && code != null)
          Pick(value: code!, options: courseOptions, onChanged: selectCourse),
        if (notice != null) Notice(notice!, tone: noticeTone),
        if (notice != null && noticeTone == Tone.success && notice!.contains('Campus Agent') && widget.onOpenAgent != null)
          Btn('Open Campus Agent', widget.onOpenAgent, icon: Icons.smart_toy_outlined, tonal: true),
        if (coursePage != null)
          Panel(children: [
            Wrap(spacing: 8, runSpacing: 6, children: [
              Pill('${weeks.length} slide week${weeks.length == 1 ? '' : 's'}', tone: Tone.info),
              Pill('Score: $correct / $answered', tone: Tone.success),
              for (final t in weakTopics.take(3)) Pill('Review: $t', tone: Tone.warning),
            ]),
            if (weeks.isEmpty)
              small(
                code == _sampleCourse
                    ? 'Add your lecturer\'s .pdf or .pptx slides, or load the CS201 sample course below.'
                    : 'No slides uploaded for $code yet. Tap "Add slides (.pdf / .pptx)" to upload lecture notes for this course.',
              ),
            Btn(
              'Add slides (.pdf / .pptx)',
              busy ? null : addFiles,
              tone: Tone.primary,
              tonal: true,
              busy: busy && busyLabel == 'Reading slides…',
              icon: Icons.upload_file_outlined,
            ),
            if (code == _sampleCourse && weeks.isEmpty)
              Btn(
                'Load sample slides',
                busy ? null : loadSample,
                tone: Tone.neutral,
                tonal: true,
                busy: busy && busyLabel == 'Loading sample slides…',
                icon: Icons.file_download_outlined,
              ),
            Btn(
              busy && busyLabel.isNotEmpty ? busyLabel : (q == null ? 'Generate practice question' : 'Next question'),
              (busy || chosen.isEmpty || (q != null && r == null)) ? null : generateQuestion,
              busy: busy && busyLabel == 'Writing & checking question…',
              icon: Icons.quiz_outlined,
            ),
            if (nextRepeat != null && (q == null || r != null))
              Btn(
                'Repeat a wrong one',
                busy
                    ? null
                    : () => setState(() {
                          question = nextRepeat;
                          chosenIndex = null;
                          result = null;
                        }),
                tone: Tone.neutral,
                tonal: true,
                icon: Icons.replay_outlined,
              ),
          ]),
        if (q != null)
          Panel(
            children: [
              Wrap(spacing: 6, runSpacing: 6, children: [
                Pill('${q['topic'] ?? 'Topic'}', tone: Tone.primary),
                Pill(_weekName((q['week'] as num?)?.toInt() ?? 1), tone: Tone.info),
              ]),
              strong('${q['question']}', size: 15.5, raw: true),
              for (final (i, opt) in options.indexed) ...[
                Builder(builder: (_) {
                  final isChosen = chosenIndex == i;
                  final isCorrectOpt = r != null && r['answer'] == i;
                  final tone = r == null
                      ? (isChosen ? Tone.primary : Tone.neutral)
                      : isCorrectOpt
                          ? Tone.success
                          : isChosen
                              ? Tone.danger
                              : Tone.neutral;
                  return Btn(
                    '${String.fromCharCode(65 + i)}. $opt',
                    (busy || r != null) ? null : () => submitAnswer(i),
                    tone: tone,
                    tonal: true,
                  );
                }),
              ],
              if (r != null) ...[
                Notice(
                  '${truthy(r['correct']) ? 'Correct!' : 'Not quite.'} ${r['explanation'] ?? ''}',
                  tone: truthy(r['correct']) ? Tone.success : Tone.danger,
                ),
                if (source != null)
                  small(
                    'Source: ${source['file']} · p.${source['page']}\n"${source['quote']}"',
                    tone: Tone.neutral,
                  ),
              ],
              Btn('Flag / remove question', busy ? null : flagQuestion, tone: Tone.warning, tonal: true, icon: Icons.flag_outlined),
            ],
          ),
        if (weakTopics.isNotEmpty)
          Panel(children: [
            strong('Study these again'),
            for (final t in weakTopics) small('• $t', tone: Tone.neutral),
            Btn(
              'Put weak topics in study schedule',
              busy ? null : putInStudySchedule,
              tone: Tone.warning,
              tonal: true,
              icon: Icons.calendar_month_outlined,
            ),
          ]),
        if (weeks.isNotEmpty)
          Panel(children: [
            strong('Course files by week'),
            for (final w in weeks) ...[
              Builder(builder: (_) {
                final wk = (w['week'] as num).toInt();
                final isUsable = usable.contains(wk);
                final isChecked = chosen.contains(wk);
                final files = listOf(w['files']);
                return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  CheckboxListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    controlAffinity: ListTileControlAffinity.leading,
                    value: isChecked,
                    onChanged: isUsable
                        ? (_) => setState(() {
                              if (skippedWeeks.contains(wk)) {
                                skippedWeeks.remove(wk);
                              } else {
                                skippedWeeks.add(wk);
                              }
                            })
                        : null,
                    title: strong(_weekName(wk), size: 13.5),
                  ),
                  for (final f in files)
                    Padding(
                      padding: const EdgeInsets.only(left: 16, bottom: 4),
                      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Expanded(
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Text(
                              '${f['name']}',
                              style: TextStyle(
                                fontSize: 13,
                                color: f['status'] == 'used' ? context.colors.text : context.colors.muted,
                                decoration: f['status'] == 'used' ? null : TextDecoration.lineThrough,
                              ),
                            ),
                            small(
                              f['status'] == 'used'
                                  ? '${((f['pages'] as num?)?.toInt() ?? 0) - ((f['thin_pages'] as num?)?.toInt() ?? 0)} of ${f['pages']} pages have enough text'
                                  : '${f['reason']}',
                            ),
                          ]),
                        ),
                        IconButton(
                          tooltip: tr('Remove ${f['name']}'),
                          onPressed: busy ? null : () => removeFile(f),
                          icon: const Icon(Icons.delete_outline, size: 19),
                        ),
                      ]),
                    ),
                ]);
              }),
            ],
          ]),
      ],
    );
  }
}
