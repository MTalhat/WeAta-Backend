import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

const _languages = {'tr': 'Türkçe', 'en': 'English'};

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  Json? curriculum;

  @override
  void initState() {
    super.initState();
    _loadCurriculum();
  }

  Future<void> _loadCurriculum() async {
    try {
      final c = await api('/api/curriculum');
      if (mounted) setState(() => curriculum = c);
    } on ApiError {
      // keep Settings usable offline or in tests without curriculum mock
    }
  }

  Future<void> _updateProfile(String major, int year, int sem) async {
    try {
      final next = await api(
        '/api/curriculum/profile',
        method: 'PUT',
        body: {'major': major, 'current_year': year, 'current_semester': sem},
      );
      if (mounted) setState(() => curriculum = next);
    } on ApiError catch (e) {
      if (mounted) toast(context, e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    final curr = curriculum;
    final faculties = (curr?['faculties'] is List)
        ? (curr!['faculties'] as List).map((e) => '$e').toList()
        : const <String>[];
    final activeMajor = curr != null && faculties.contains('${curr['active_faculty']}')
        ? '${curr['active_faculty']}'
        : (faculties.isNotEmpty ? faculties.first : 'Bilgisayar Mühendisliği');
    final sem = (curr?['profile']?['current_semester'] as num?)?.toInt() ?? 3;
    final year = ((sem - 1) ~/ 2 + 1).clamp(1, 4);
    final isSpring = sem % 2 == 0;

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 20, 16, 24),
      children: spaced([
        Center(
          child: Text(
            tr('Settings'),
            textAlign: TextAlign.center,
            style: TextStyle(fontSize: 21, fontWeight: FontWeight.w700, color: c.text),
          ),
        ),
        if (curr != null && faculties.isNotEmpty)
          Panel(children: [
            section('Curriculum'),
            Pick(
              value: activeMajor,
              options: {for (final f in faculties) f: f},
              label: 'Faculty / Major',
              onChanged: (fac) => _updateProfile(fac, year, sem),
            ),
            Pick(
              value: year,
              options: {for (var y = 1; y <= 4; y++) y: '$y. Sınıf'},
              label: 'Year',
              onChanged: (y) => _updateProfile(activeMajor, y, (y - 1) * 2 + (isSpring ? 2 : 1)),
            ),
            Tabs(
              value: isSpring ? 1 : 0,
              options: const {0: 'Güz', 1: 'Bahar'},
              onChanged: (t) => _updateProfile(activeMajor, year, (year - 1) * 2 + (t == 1 ? 2 : 1)),
            ),
          ]),
        Panel(children: [
          section('Language'),
          for (final e in _languages.entries)
            Semantics(
              selected: e.key == language.value,
              button: true,
              child: Material(
                color: e.key == language.value ? c.soft : c.surface,
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12), side: BorderSide(color: e.key == language.value ? c.primary : c.line)),
                clipBehavior: Clip.antiAlias,
                child: ListTile(
                  // Each language is written in its own name, so it can be found from the other one.
                  title: Text(e.value, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
                  trailing: e.key == language.value ? Icon(Icons.check_circle, color: c.primary) : null,
                  onTap: () => saveLanguage(e.key),
                ),
              ),
            ),
          small('Texts written by other people and sample records stay in their own language.'),
        ]),
      ], 14),
    );
  }
}
