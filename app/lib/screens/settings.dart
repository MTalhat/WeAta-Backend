import 'package:flutter/material.dart';

import '../ui.dart';

const _languages = {'tr': 'Türkçe', 'en': 'English'};

class SettingsScreen extends StatelessWidget {
  const SettingsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 20, 16, 24),
      children: spaced([
        Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          strong('Settings', size: 21, weight: FontWeight.w700),
          const SizedBox(height: 2),
          small('Choose how WeATA looks and speaks.'),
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
