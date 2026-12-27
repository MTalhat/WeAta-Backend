import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

class ExamPrepScreen extends StatefulWidget {
  const ExamPrepScreen({super.key});

  @override
  State<ExamPrepScreen> createState() => _ExamPrepScreenState();
}

class _ExamPrepScreenState extends LoaderState<ExamPrepScreen> {
  List<Json> courses = [];
  String? code;
  Json? coursePage;
  Json? question;
  int? chosenIndex;
  Json? result;
  String? notice;
  bool busy = false;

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
      question = null;
      chosenIndex = null;
      result = null;
      notice = null;
      busy = true;
    });
    await act(() async {
      final nextPage = await api('/api/exam-prep/courses/$nextCode');
      update(() => coursePage = nextPage);
    });
    update(() => busy = false);
  }

  Future<void> loadSample() async {
    final c = code;
    if (c == null) return;
    setState(() {
      busy = true;
      notice = null;
    });
    await act(() async {
      await api('/api/exam-prep/courses/$c/sample', method: 'POST');
      final nextPage = await api('/api/exam-prep/courses/$c');
      update(() {
        coursePage = nextPage;
        notice = 'Sample lecture slides loaded for $c.';
      });
    });
    update(() => busy = false);
  }

  Future<void> generateQuestion() async {
    final c = code;
    if (c == null) return;
    setState(() {
      busy = true;
      question = null;
      chosenIndex = null;
      result = null;
      notice = null;
    });
    await act(() async {
      final weeks = listOf(coursePage?['weeks']).map((w) => w['week']).toList();
      final res = await api(
        '/api/exam-prep/courses/$c/questions',
        method: 'POST',
        body: {'weeks': weeks},
        usesModel: true,
      );
      if (res['question'] is Json) {
        update(() => question = res['question'] as Json);
      } else {
        update(() => notice = '${res['message'] ?? res['note'] ?? 'No question generated — try loading sample slides first.'}');
      }
    });
    update(() => busy = false);
  }

  Future<void> submitAnswer(int idx) async {
    final q = question;
    if (q == null || busy) return;
    setState(() {
      busy = true;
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
    update(() => busy = false);
  }

  Future<void> flagQuestion() async {
    final q = question;
    if (q == null || busy) return;
    setState(() => busy = true);
    await act(() async {
      final nextPage = await api('/api/exam-prep/questions/${q['id']}/flag', method: 'POST');
      update(() {
        coursePage = nextPage;
        question = null;
        chosenIndex = null;
        result = null;
        notice = 'Question flagged and removed.';
      });
    });
    update(() => busy = false);
  }

  @override
  Widget build(BuildContext context) {
    final courseOptions = {for (final c in courses) '${c['code']}': '${c['code']} — ${c['name']}'};
    final weeks = listOf(coursePage?['weeks']);
    final answered = (coursePage?['answered'] is num) ? (coursePage!['answered'] as num).toInt() : 0;
    final correct = (coursePage?['correct'] is num) ? (coursePage!['correct'] as num).toInt() : 0;
    final weakTopics = (coursePage?['weak_topics'] is List) ? (coursePage!['weak_topics'] as List).cast<String>() : const <String>[];
    final q = question;
    final options = (q != null && q['options'] is List) ? (q['options'] as List).map((e) => '$e').toList() : const <String>[];
    final r = result;
    final source = (r != null && r['source'] is Json) ? r['source'] as Json : null;

    return page(
      title: 'Exam Prep',
      subtitle: 'Practice questions generated and double-checked against course slides.',
      children: [
        if (courseOptions.isNotEmpty && code != null)
          Pick(value: code!, options: courseOptions, onChanged: selectCourse),
        if (notice != null) Notice(notice!, tone: Tone.success),
        if (coursePage != null)
          Panel(children: [
            Wrap(spacing: 8, runSpacing: 6, children: [
              Pill('${weeks.length} slide week${weeks.length == 1 ? '' : 's'}', tone: Tone.info),
              Pill('Score: $correct / $answered', tone: Tone.success),
              for (final t in weakTopics.take(3)) Pill('Review: $t', tone: Tone.warning),
            ]),
            if (weeks.isEmpty)
              small('No slides uploaded for $code yet. Load the sample lecture slides to start practicing right away.'),
            Btn('Load sample slides', busy ? null : loadSample, tone: Tone.neutral, tonal: true, busy: busy && weeks.isEmpty, icon: Icons.file_download_outlined),
            Btn(
              busy && weeks.isNotEmpty ? 'Writing & checking question…' : 'Generate practice question',
              (busy || weeks.isEmpty) ? null : generateQuestion,
              busy: busy && weeks.isNotEmpty,
              icon: Icons.quiz_outlined,
            ),
          ]),
        if (q != null)
          Panel(
            children: [
              Wrap(spacing: 6, runSpacing: 6, children: [
                Pill('${q['topic'] ?? 'Topic'}', tone: Tone.primary),
                Pill('Week ${q['week'] ?? 1}', tone: Tone.info),
              ]),
              strong('${q['question']}', size: 15.5),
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
      ],
    );
  }
}
