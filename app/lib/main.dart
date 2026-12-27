import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import 'api.dart';
import 'flow_bar.dart';
import 'screens/agent.dart';
import 'screens/clubs.dart';
import 'screens/complaints.dart';
import 'screens/desk.dart';
import 'screens/exam_prep.dart';
import 'screens/library.dart';
import 'screens/lost_found.dart';
import 'screens/rag.dart';
import 'screens/settings.dart';
import 'screens/snap.dart';
import 'screens/study.dart';
import 'screens/yogunluk.dart';
import 'ui.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await loadLanguage();
  runApp(const WeAtaApp());
}

class WeAtaApp extends StatelessWidget {
  const WeAtaApp({super.key});

  @override
  Widget build(BuildContext context) => ValueListenableBuilder(
        valueListenable: language,
        builder: (context, code, _) => MaterialApp(
          title: 'WeATA',
          debugShowCheckedModeBanner: false,
          theme: appTheme(AppColors.light),
          darkTheme: appTheme(AppColors.dark),
          locale: Locale(code),
          supportedLocales: const [Locale('tr'), Locale('en')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: Shell(code),
        ),
      );
}

enum AppTab {
  home('Board', Icons.home_outlined),
  library('Library', Icons.menu_book_outlined),
  yogunluk('Yoğunluk', Icons.groups_outlined),
  rag('Ask', Icons.auto_awesome_outlined),
  lostFound('Lost & Found', Icons.search),
  complaints('Reports', Icons.report_problem_outlined),
  study('Study', Icons.school_outlined),
  agent('Agent', Icons.smart_toy_outlined),
  clubs('Clubs', Icons.diversity_3_outlined),
  examPrep('Exam', Icons.quiz_outlined),
  settings('Settings', Icons.settings_outlined);

  const AppTab(this.label, this.icon);
  final String label;
  final IconData icon;
}

/// Features that flow around home in the bottom bar, in order. Ask Campus opens from the home page only.
const _flowing = [AppTab.agent, AppTab.library, AppTab.complaints, AppTab.yogunluk, AppTab.study, AppTab.lostFound, AppTab.examPrep, AppTab.clubs, AppTab.settings];

class Shell extends StatefulWidget {
  const Shell(this.code, {super.key});
  final String code; // language: a change rebuilds the open screen

  @override
  State<Shell> createState() => _ShellState();
}

class _ShellState extends State<Shell> {
  AppTab tab = AppTab.home;
  String? deskId, deskCode;

  void go(AppTab next) => setState(() {
        tab = next;
        deskId = null;
      });

  Future<void> snap() async {
    final route = await openSnap(context);
    if (!mounted || route == null) return;
    go(switch (route) { 'meal' || 'yogunluk' => AppTab.yogunluk, 'lost_found' => AppTab.lostFound, 'complaint' => AppTab.complaints, _ => AppTab.home });
  }

  @override
  Widget build(BuildContext context) {
    final desk = deskId;
    FlowItem place(AppTab t) => (label: t.label, icon: t.icon, selected: t == tab, onTap: () => go(t));
    return PopScope(
      canPop: tab == AppTab.home,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) go(desk != null ? AppTab.library : AppTab.home);
      },
      child: Scaffold(
        appBar: HeaderBar(
          title: 'WeATA',
          subtitle: 'Atatürk Üniversitesi',
          leading: Container(
            width: 40,
            height: 40,
            alignment: Alignment.center,
            decoration: BoxDecoration(shape: BoxShape.circle, color: Brand.night, border: Border.all(color: Brand.gold, width: 2)),
            child: const Text('W', style: TextStyle(color: Brand.onHeader, fontWeight: FontWeight.w900, fontSize: 17)),
          ),
          action: Btn('Snap', snap, gold: true, icon: Icons.photo_camera_outlined),
        ),
        body: KeyedSubtree(key: ValueKey(widget.code), child: switch (tab) {
          AppTab.settings => const SettingsScreen(),
          AppTab.home => HomeScreen(onOpen: go),
          AppTab.library => desk == null
              ? LibraryScreen(
                  onOpenDesk: (id, code) => setState(() {
                    deskId = id;
                    deskCode = code;
                  }),
                )
              : DeskScreen(key: ValueKey(desk), tableId: desk, qrCode: deskCode, onBack: () => go(AppTab.library)),
          AppTab.yogunluk => const YogunlukScreen(),
          AppTab.rag => const RagScreen(),
          AppTab.lostFound => const LostFoundScreen(),
          AppTab.complaints => const ComplaintsScreen(),
          AppTab.study => StudyScreen(onGoLibrary: () => go(AppTab.library)),
          AppTab.agent => AgentScreen(
              onOpen: (page) => go(switch (page) {
                'clubs' => AppTab.clubs,
                'exam_prep' => AppTab.examPrep,
                'library' => AppTab.library,
                'meal' => AppTab.yogunluk, // the server still calls the crowd page this
                'rag' => AppTab.rag,
                'lost-found' => AppTab.lostFound,
                'complaints' => AppTab.complaints,
                'study' => AppTab.study,
                _ => AppTab.home,
              }),
            ),
          AppTab.clubs => const ClubsScreen(),
          AppTab.examPrep => const ExamPrepScreen(),
        }),
        bottomNavigationBar: FlowBar(home: place(AppTab.home), others: [for (final t in _flowing) place(t)]),
      ),
    );
  }
}

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.onOpen});
  final ValueChanged<AppTab> onOpen;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends LoaderState<HomeScreen> {
  Json? data;

  @override
  Duration get every => const Duration(seconds: 12);

  @override
  Future<void> load() async {
    final next = await api('/api/overview');
    update(() => data = next);
  }

  @override
  Widget build(BuildContext context) {
    final d = data;
    String badge(String Function(Json) text) => d == null ? '…' : text(d);
    final tiles = [
      (AppTab.agent, 'Campus Agent', 'Timetable, errands & approvals in chat', 'Approval-gated AI'),
      (AppTab.clubs, 'Clubs & Events', 'Browse clubs, join & RSVP with approval', 'Directory'),
      (AppTab.examPrep, 'Exam Prep', 'Verified quiz questions from lecture slides', 'Slide practice'),
      (AppTab.library, 'Library & Seats', 'Free desks, focus timer and collab', badge((d) => '${d['library']['free_library']} lib · ${d['library']['free_campus']} campus free')),
      (AppTab.yogunluk, 'Yoğunluk', 'Videodan canlı yoğunluk analizi', badge((d) {
        final y = d['yogunluk'] ?? d['meal'];
        return 'Quietest: ~${y['best_wait_min']} min (${y['best_venue'] ?? 'Campus'})';
      })),
      (AppTab.rag, 'Ask Campus', 'Questions about live campus data', badge((d) => truthy(d['ai']?['online']) ? 'Local model ready' : 'Local model offline')),
      (AppTab.lostFound, 'Kayıp Eşya', 'Gizli havuz · yalnızca eşleşen kişi görür', badge((d) => '${d['lost_found']['active']} gizli kayıt')),
      (AppTab.complaints, 'Campus Reports', 'Report a problem and follow it', badge((d) => '${d['complaints']['open']} open · ${d['complaints']['urgent']} urgent')),
      (AppTab.study, 'Study Assistant', 'Weekly log, finals and planner', badge((d) => '${d['study']['weekly_hours']}h wk · ${d['study']['avg_focus']}% focus')),
    ];
    return page(title: 'Your whole campus, one app.', subtitle: 'Seats, food, lost items, reports and study in one place.', children: [
      section('Quick access', size: 16),
      for (final (tab, title, text, info) in tiles)
        Panel(onTap: () => widget.onOpen(tab), children: [
          Row(children: [
            Container(
              width: 40,
              height: 40,
              decoration: BoxDecoration(color: context.colors.soft, borderRadius: BorderRadius.circular(12)),
              child: Icon(tab.icon, size: 22, color: context.colors.primary),
            ),
            const SizedBox(width: 10),
            Expanded(child: Align(alignment: Alignment.centerRight, child: Pill(info))),
          ]),
          strong(title, size: 17),
          small(text),
        ]),
    ]);
  }
}
