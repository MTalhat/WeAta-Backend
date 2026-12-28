import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';

class ClubsScreen extends StatefulWidget {
  const ClubsScreen({super.key});

  @override
  State<ClubsScreen> createState() => _ClubsScreenState();
}

class _ClubsScreenState extends LoaderState<ClubsScreen> {
  List<Json> clubs = [], events = [];
  String view = 'clubs';
  String query = '';
  bool busy = false;
  Json? pendingAction;
  String? notice;
  final search = TextEditingController();

  @override
  Future<void> load() async {
    final d = await api('/api/clubs');
    update(() {
      clubs = listOf(d['clubs']);
      events = listOf(d['events']);
    });
  }

  @override
  void dispose() {
    search.dispose();
    super.dispose();
  }

  Future<void> prepare(String tool, Json args) async {
    FocusScope.of(context).unfocus();
    setState(() {
      busy = true;
      notice = null;
      pendingAction = null;
    });
    await act(() async {
      final res = await api('/api/agent/run', method: 'POST', body: {'tool': tool, 'args': args});
      if (!truthy(res['ok'])) {
        update(() => error = '${res['error'] ?? 'Could not prepare request.'}');
        return;
      }
      if (truthy(res['needs_approval']) && res['action'] is Json) {
        update(() => pendingAction = res['action'] as Json);
      } else {
        update(() => notice = '${res['note'] ?? 'Done.'}');
      }
      await load();
    });
    update(() => busy = false);
  }

  Future<void> decide(String decision) async {
    final a = pendingAction;
    if (a == null) return;
    setState(() => busy = true);
    await act(() async {
      final updated = await api('/api/agent/actions/${a['id']}/$decision', method: 'POST');
      final result = updated['result'];
      final msg = result is Json ? '${result['message'] ?? ''}' : '';
      update(() {
        pendingAction = null;
        notice = msg.isNotEmpty
            ? msg
            : (decision == 'approve' ? 'Approved and completed.' : 'Request cancelled.');
      });
      await load();
    });
    update(() => busy = false);
  }

  bool _matches(List<String> fields) {
    final q = query.trim().toLowerCase();
    if (q.isEmpty) return true;
    return fields.join(' ').toLowerCase().contains(q);
  }

  @override
  Widget build(BuildContext context) {
    final shownClubs = clubs.where((c) => _matches(['${c['name']}', '${c['category']}'])).toList();
    final shownEvents = events.where((e) => _matches(['${e['name']}', '${e['club']}', '${e['location']}'])).toList();
    final action = pendingAction;
    final details = action != null && action['details'] is Map ? (action['details'] as Map) : const {};

    return page(
      title: 'Clubs & Events',
      subtitle: 'Browse campus clubs and events. Membership changes always ask your approval first.',
      action: Tabs(
        value: view,
        options: {'clubs': 'Clubs (${clubs.length})', 'events': 'Events (${events.length})'},
        onChanged: (v) => setState(() {
          view = v;
          query = '';
          search.clear();
        }),
      ),
      children: [
        if (notice != null) Notice(notice!, tone: Tone.success),
        if (action != null)
          Panel(
            tone: Tone.warning,
            children: [
              Row(children: [
                Icon(Icons.shield_outlined, color: context.colors.tone(Tone.warning).base, size: 18),
                const SizedBox(width: 8),
                Expanded(child: strong('${action['title'] ?? 'Approval required'}')),
                const Pill('Pending', tone: Tone.warning),
              ]),
              for (final entry in details.entries)
                if (entry.key != 'operation')
                  small('${entry.key}: ${entry.value is List ? (entry.value as List).join(', ') : entry.value}', tone: Tone.neutral),
              Row(children: [
                Expanded(child: Btn('Approve', busy ? null : () => decide('approve'), busy: busy, icon: Icons.check)),
                const SizedBox(width: 8),
                Expanded(child: Btn('Cancel', busy ? null : () => decide('cancel'), tone: Tone.danger, tonal: true, icon: Icons.close)),
              ]),
            ],
          ),
        Field(
          search,
          view == 'clubs' ? 'Search clubs or category…' : 'Search events, club, or location…',
          onChanged: (v) => setState(() => query = v),
        ),
        if (view == 'clubs') ...[
          if (shownClubs.isEmpty)
            const Notice('No matching clubs found.', tone: Tone.neutral)
          else
            for (final c in shownClubs)
              Panel(
                children: [
                  Row(children: [
                    Expanded(child: strong('${c['name']}')),
                    if (truthy(c['member'])) const Pill('Member', tone: Tone.success, icon: Icons.check),
                  ]),
                  small('${c['category']}'),
                  Btn(
                    truthy(c['member']) ? 'Request to leave' : 'Request to join',
                    busy
                        ? null
                        : () => prepare('prepare_membership', {
                              'club_id': c['id'],
                              'operation': truthy(c['member']) ? 'leave' : 'join',
                            }),
                    tone: truthy(c['member']) ? Tone.danger : Tone.primary,
                    tonal: true,
                    icon: truthy(c['member']) ? Icons.logout : Icons.group_add_outlined,
                  ),
                ],
              ),
        ] else ...[
          if (shownEvents.isEmpty)
            const Notice('No matching events found.', tone: Tone.neutral)
          else
            for (final e in shownEvents)
              Panel(
                children: [
                  Wrap(spacing: 6, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
                    Pill('${e['club']}', tone: Tone.info),
                    if (truthy(e['registered'])) const Pill('Registered', tone: Tone.success, icon: Icons.check),
                    if (truthy(e['needs_member']) && !truthy(e['registered'])) const Pill('Members only', tone: Tone.warning),
                  ]),
                  strong('${e['name']}'),
                  small('${e['starts']} · ${e['location']}'),
                  Btn(
                    truthy(e['registered'])
                        ? 'Already registered'
                        : truthy(e['needs_member'])
                            ? 'Club membership required'
                            : 'Prepare registration',
                    (busy || truthy(e['registered']) || truthy(e['needs_member']))
                        ? null
                        : () => prepare('prepare_event', {'event_id': e['id']}),
                    tonal: true,
                    icon: Icons.event_available_outlined,
                  ),
                ],
              ),
        ],
      ],
    );
  }
}
