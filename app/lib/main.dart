import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import 'api.dart';
import 'flow_bar.dart';
import 'logo.dart';
import 'notify.dart';
import 'screens/agent.dart';
import 'screens/clubs.dart';
import 'screens/complaints.dart';
import 'screens/desk.dart';
import 'screens/exam_prep.dart';
import 'screens/library.dart';
import 'screens/lost_found.dart';
import 'screens/settings.dart';
import 'screens/snap.dart';
import 'screens/study.dart';
import 'screens/today_panel.dart';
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

/// Features that flow around home in the bottom bar, in order.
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
  StreamSubscription<Json>? _globalLive;
  String _lfId = '';

  @override
  void initState() {
    super.initState();
    notify.requestPermission();
    Future.wait([watcherId(), asLostFound()]).then((res) {
      if (!mounted) return;
      final w = res[0] as String;
      final lf = (res[1] as Map<String, String>)['X-User-Id'] ?? '';
      _lfId = lf;
      final ids = lf.isNotEmpty && lf != w ? '$w,$lf' : w;
      _globalLive = liveEvents(ids).listen(_onGlobalEvent);
    });
  }

  @override
  void dispose() {
    _globalLive?.cancel();
    super.dispose();
  }

  void _banner(String text, AppTab target) {
    if (!mounted) return;
    HapticFeedback.vibrate();
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(tr(text)),
        action: SnackBarAction(label: tr('Open'), onPressed: () => go(target)),
      ),
    );
  }

  void _onGlobalEvent(Json ev) {
    final type = '${ev['type']}';
    if (type == 'seat_opened') {
      final label = '${ev['label'] ?? ev['table_id'] ?? 'Desk'}';
      final body = '$label just opened up! Tap to scan & claim.';
      notify.show(id: 2100 + label.hashCode.abs() % 500, title: 'Desk opened!', body: body);
      if (tab != AppTab.library) _banner('$label just opened up!', AppTab.library);
    } else if (type == 'lf_match') {
      final mid = (ev['match_id'] is num) ? (ev['match_id'] as num).toInt() : 0;
      notify.show(id: 3000 + mid, title: 'Lost & Found match!', body: 'A match was found for your listing. Open chat to arrange pickup.');
      if (tab != AppTab.lostFound) _banner('A match was found', AppTab.lostFound);
    } else if (type == 'lf_message') {
      final mid = (ev['match_id'] is num) ? (ev['match_id'] as num).toInt() : 0;
      final msg = ev['message'];
      if (msg is Json && '${msg['sender_id']}' != _lfId && '${msg['sender_id']}' != 'system' && mid != notify.activeLfChatMatchId) {
        final preview = '${msg['content'] ?? 'New message'}';
        notify.show(id: 4000 + mid, title: 'Lost & Found message', body: preview);
        if (tab != AppTab.lostFound) _banner('New message about your match', AppTab.lostFound);
      }
    }
  }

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
          leading: const WeAtaLogo(size: 42),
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
          AppTab.lostFound => const LostFoundScreen(),
          AppTab.complaints => const ComplaintsScreen(),
          AppTab.study => StudyScreen(onGoLibrary: () => go(AppTab.library)),
          AppTab.agent => AgentScreen(
              onOpen: (page) => go(switch (page) {
                'clubs' => AppTab.clubs,
                'exam_prep' => AppTab.examPrep,
                'library' => AppTab.library,
                'meal' => AppTab.yogunluk, // the server still calls the crowd page this
                'rag' => AppTab.agent,
                'lost-found' => AppTab.lostFound,
                'complaints' => AppTab.complaints,
                'study' => AppTab.study,
                _ => AppTab.home,
              }),
            ),
          AppTab.clubs => const ClubsScreen(),
          AppTab.examPrep => ExamPrepScreen(onOpenAgent: () => go(AppTab.agent)),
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
  Json? curriculum;
  int _todayTick = 0;

  @override
  Duration get every => const Duration(seconds: 12);

  @override
  Future<void> load() async {
    final next = await api('/api/overview');
    Json? curr;
    try {
      curr = await api('/api/curriculum');
    } on ApiError {
      curr = null;
    }
    update(() {
      data = next;
      if (curr != null) curriculum = curr;
      _todayTick++;
    });
  }

  Future<void> _pickAcademicProfile() async {
    final curr = curriculum;
    if (curr == null) return;
    final faculties = (curr['faculties'] is List)
        ? (curr['faculties'] as List).map((e) => '$e').toList()
        : const <String>[
            'Bilgisayar Mühendisliği',
            'Endüstri Mühendisliği',
            'Yazılım Mühendisliği',
            'Yapay Zeka Mühendisliği',
          ];
    String major = '${curr['active_faculty'] ?? curr['profile']?['major'] ?? faculties.first}';
    if (!faculties.contains(major)) major = faculties.first;
    final savedSem = (curr['profile']?['current_semester'] as num?)?.toInt() ?? 3;
    int year = ((savedSem - 1) ~/ 2 + 1).clamp(1, 4);
    bool spring = savedSem % 2 == 0;

    final saved = await sheet<bool>(
      context,
      'Academic Profile',
      (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) {
          final sem = (year - 1) * 2 + (spring ? 2 : 1);
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: spaced([
              Pick(
                value: major,
                options: {for (final f in faculties) f: f},
                label: 'Faculty / Major',
                onChanged: (v) => setLocal(() => major = v),
              ),
              Pick(
                value: year,
                options: {for (var y = 1; y <= 4; y++) y: '$y. Sınıf'},
                label: 'Year',
                onChanged: (v) => setLocal(() => year = v),
              ),
              Tabs(
                value: spring ? 1 : 0,
                options: const {0: 'Güz', 1: 'Bahar'},
                onChanged: (v) => setLocal(() => spring = v == 1),
              ),
              small('$sem. Yarıyıl'),
              Btn('Save', () async {
                final next = await api(
                  '/api/curriculum/profile',
                  method: 'PUT',
                  body: {'major': major, 'current_year': year, 'current_semester': sem},
                );
                if (mounted) setState(() => curriculum = next);
                if (ctx.mounted) Navigator.pop(ctx, true);
              }),
            ], 12),
          );
        },
      ),
    );
    if (saved == true) await load();
  }

  @override
  Widget build(BuildContext context) {
    final d = data;
    String badge(String fallback, String Function(Json) text) => d == null ? fallback : text(d);
    final gridTiles = [
      (AppTab.library, 'Library & Seats', badge('QR & boş masalar', (d) => '${d['library']['free_library']} lib · ${d['library']['free_campus']} campus free')),
      (AppTab.yogunluk, 'Yoğunluk', badge('Canlı yoğunluk', (d) {
        final y = d['yogunluk'] ?? d['meal'];
        return 'Quietest: ~${y['best_wait_min']} min (${y['best_venue'] ?? 'Campus'})';
      })),
      (AppTab.lostFound, 'Kayıp Eşya', badge('Gizli eşleştirme', (d) => '${d['lost_found']['active']} gizli kayıt')),
      (AppTab.complaints, 'Campus Reports', badge('Kampüs bildirimleri', (d) => '${d['complaints']['open']} open · ${d['complaints']['urgent']} urgent')),
      (AppTab.study, 'Study Assistant', badge('Haftalık takip', (d) => '${d['study']['weekly_hours']}h wk · ${d['study']['avg_focus']}% focus')),
      (AppTab.examPrep, 'Exam Prep', 'Slide practice'),
      (AppTab.clubs, 'Clubs & Events', 'Directory'),
      (AppTab.settings, 'Settings', badge('Ayarlar & dil', (d) =>
          truthy(d['ai']?['budget_exhausted']) ? 'AI spending limit reached'
          : truthy(d['ai']?['online']) ? 'OpenRouter connected' : 'AI is not connected')),
    ];
    final curr = curriculum;
    final profSem = (curr?['profile']?['current_semester'] as num?)?.toInt() ?? 3;
    final profYear = ((profSem - 1) ~/ 2 + 1).clamp(1, 4);
    final profTerm = profSem % 2 == 0 ? 'Bahar' : 'Güz';
    final profMajor = '${curr?['active_faculty'] ?? curr?['profile']?['major'] ?? 'Bilgisayar Mühendisliği'}';
    return page(title: 'Your whole campus, one app.', children: [
      _HomeBannerCard(
        icon: AppTab.agent.icon,
        title: 'Campus Agent',
        subtitle: 'Ask anything about campus, timetable, crowds & approvals in chat',
        onTap: () => widget.onOpen(AppTab.agent),
      ),
      TodayPanel(refreshTick: _todayTick, onStudy: () => widget.onOpen(AppTab.study)),
      section('Quick access', size: 15),
      for (var i = 0; i < gridTiles.length; i += 2)
        IntrinsicHeight(
          child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Expanded(child: _HomeGridTile(tab: gridTiles[i].$1, title: gridTiles[i].$2, meta: gridTiles[i].$3, onTap: () => widget.onOpen(gridTiles[i].$1))),
            const SizedBox(width: 10),
            Expanded(
              child: i + 1 < gridTiles.length
                  ? _HomeGridTile(tab: gridTiles[i + 1].$1, title: gridTiles[i + 1].$2, meta: gridTiles[i + 1].$3, onTap: () => widget.onOpen(gridTiles[i + 1].$1))
                  : const SizedBox.shrink(),
            ),
          ]),
        ),
      if (curr != null)
        InkWell(
          borderRadius: BorderRadius.circular(10),
          onTap: _pickAcademicProfile,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 6),
            child: Row(children: [
              Icon(Icons.school_outlined, size: 16, color: context.colors.primary),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  '$profMajor · $profYear. Sınıf · $profSem. Yarıyıl ($profTerm)',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: context.colors.text),
                ),
              ),
              const SizedBox(width: 4),
              Icon(Icons.edit_outlined, size: 15, color: context.colors.muted),
            ]),
          ),
        ),
    ]);
  }
}

class _HomeBannerCard extends StatelessWidget {
  const _HomeBannerCard({required this.icon, required this.title, required this.subtitle, required this.onTap});
  final IconData icon;
  final String title, subtitle;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.colors, radius = BorderRadius.circular(14);
    return DecoratedBox(
      decoration: BoxDecoration(borderRadius: radius, boxShadow: c.cardShadow),
      child: Material(
        color: c.surface,
        shape: RoundedRectangleBorder(borderRadius: radius, side: BorderSide(color: c.tone(Tone.primary).base.withValues(alpha: .35))),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Container(
                width: 40,
                height: 40,
                decoration: BoxDecoration(color: c.soft, borderRadius: BorderRadius.circular(12)),
                child: Icon(icon, size: 21, color: c.primary),
              ),
              const SizedBox(height: 8),
              Text(tr(title), textAlign: TextAlign.center, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: c.text)),
              const SizedBox(height: 2),
              Text(tr(subtitle), textAlign: TextAlign.center, maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 12, color: c.muted, height: 1.25)),
            ]),
          ),
        ),
      ),
    );
  }
}

class _HomeGridTile extends StatelessWidget {
  const _HomeGridTile({required this.tab, required this.title, required this.meta, required this.onTap});
  final AppTab tab;
  final String title, meta;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.colors, radius = BorderRadius.circular(14);
    return DecoratedBox(
      decoration: BoxDecoration(borderRadius: radius, boxShadow: c.cardShadow),
      child: Material(
        color: c.surface,
        shape: RoundedRectangleBorder(borderRadius: radius, side: BorderSide(color: c.line)),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 14),
            child: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.center, children: [
              Container(
                width: 38,
                height: 38,
                decoration: BoxDecoration(color: c.soft, borderRadius: BorderRadius.circular(11)),
                child: Icon(tab.icon, size: 20, color: c.primary),
              ),
              const SizedBox(height: 9),
              Text(
                tr(title),
                textAlign: TextAlign.center,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700, color: c.text, height: 1.2),
              ),
              const SizedBox(height: 4),
              Text(
                tr(meta),
                textAlign: TextAlign.center,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 11.5, color: c.muted, height: 1.25),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}
