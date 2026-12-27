import 'package:flutter/material.dart';

import 'api.dart';
import 'screens/complaints.dart';
import 'screens/desk.dart';
import 'screens/library.dart';
import 'screens/lost_found.dart';
import 'screens/rag.dart';
import 'screens/snap.dart';
import 'screens/study.dart';
import 'screens/yogunluk.dart';
import 'ui.dart';

void main() => runApp(const WeAtaApp());

class WeAtaApp extends StatelessWidget {
  const WeAtaApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(title: 'WeATA', debugShowCheckedModeBanner: false, theme: appTheme(), home: const Shell());
}

enum AppTab {
  home('Board', Icons.home_outlined),
  library('Library', Icons.menu_book_outlined),
  yogunluk('Yoğunluk', Icons.groups_outlined),
  rag('Ask', Icons.auto_awesome_outlined),
  lostFound('L&F', Icons.search),
  complaints('Reports', Icons.report_problem_outlined),
  study('Study', Icons.school_outlined);

  const AppTab(this.label, this.icon);
  final String label;
  final IconData icon;
}

class Shell extends StatefulWidget {
  const Shell({super.key});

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
    return PopScope(
      canPop: tab == AppTab.home,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) go(desk != null ? AppTab.library : AppTab.home);
      },
      child: Scaffold(
        appBar: AppBar(
          backgroundColor: bg,
          surfaceTintColor: Colors.transparent,
          shape: const Border(bottom: BorderSide(color: line)),
          title: Row(children: [
            Container(
              width: 34,
              height: 34,
              alignment: Alignment.center,
              decoration: BoxDecoration(borderRadius: BorderRadius.circular(11), gradient: const LinearGradient(colors: [emerald, cyan])),
              child: const Text('W', style: TextStyle(color: bg, fontWeight: FontWeight.w900, fontSize: 17)),
            ),
            const SizedBox(width: 10),
            const Text('WeATA', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
          ]),
          actions: [Padding(padding: const EdgeInsets.only(right: 12), child: Btn('Snap', snap, icon: Icons.photo_camera_outlined))],
        ),
        body: switch (tab) {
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
        },
        bottomNavigationBar: DecoratedBox(
          decoration: const BoxDecoration(color: bg, border: Border(top: BorderSide(color: line))),
          child: SafeArea(
            top: false,
            child: Row(children: [
              for (final t in AppTab.values)
                Expanded(
                  child: Semantics(
                    selected: t == tab,
                    button: true,
                    child: InkWell(
                      onTap: () => go(t),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(vertical: 9),
                        child: Column(mainAxisSize: MainAxisSize.min, children: [
                          Icon(t.icon, size: 21, color: t == tab ? emerald : muted),
                          const SizedBox(height: 3),
                          FittedBox(child: Text(t.label, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: t == tab ? emerald : muted))),
                        ]),
                      ),
                    ),
                  ),
                ),
            ]),
          ),
        ),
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
      (AppTab.library, 'Library & Seats', 'Free desks, focus timer and collab', indigo, badge((d) => '${d['library']['free_library']} lib · ${d['library']['free_campus']} campus free')),
      (AppTab.yogunluk, 'Yoğunluk', 'Videodan canlı yoğunluk analizi', amber, badge((d) {
        final y = d['yogunluk'] ?? d['meal'];
        return 'En sakin: ~${y['best_wait_min']} dk (${y['best_venue'] ?? 'Kampüs'})';
      })),
      (AppTab.rag, 'Ask Campus', 'Questions about live campus data', violet, badge((d) => truthy(d['ai']?['online']) ? 'Local model ready' : 'Local model offline')),
      (AppTab.lostFound, 'Kayıp Eşya', 'Gizli havuz · yalnızca eşleşen kişi görür', emerald, badge((d) => '${d['lost_found']['active']} gizli kayıt')),
      (AppTab.complaints, 'Campus Reports', 'Report a problem and follow it', rose, badge((d) => '${d['complaints']['open']} open · ${d['complaints']['urgent']} urgent')),
      (AppTab.study, 'Study Assistant', 'Weekly log, finals and planner', sky, badge((d) => '${d['study']['weekly_hours']}h wk · ${d['study']['avg_focus']}% focus')),
    ];
    return page(title: 'Your whole campus, one app.', subtitle: 'Seats, food, lost items, reports and study in one place.', children: [
      for (final (tab, title, text, color, info) in tiles)
        Panel(border: color.withValues(alpha: .35), onTap: () => widget.onOpen(tab), children: [
          Row(children: [
            Icon(tab.icon, color: color),
            const SizedBox(width: 10),
            Expanded(child: Align(alignment: Alignment.centerRight, child: Pill(info))),
          ]),
          strong(title, size: 17),
          small(text),
        ]),
    ]);
  }
}
