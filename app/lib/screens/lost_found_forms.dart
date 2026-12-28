import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../api.dart';
import '../ui.dart';
import 'lost_found_chat.dart';

/// Categories the server matches on.
const itemCategories = {
  'headphones': 'Headphones',
  'keys': 'Keys',
  'wallet': 'Wallet',
  'bag': 'Bag',
  'clothing': 'Clothing / scarf',
  'glasses': 'Glasses',
  'bottle': 'Thermos / bottle',
  'charger': 'Charger / cable',
  'mouse': 'Computer mouse',
  'electronics': 'Phone / electronics',
  'book': 'Book / notebook',
  'id_card': 'Student ID card (private)',
  'bank_card': 'Bank / debit card (private)',
  'passport': 'Passport (private)',
  'license': 'Driving licence (private)',
  'other': 'Other item',
};
const _private = {'id_card', 'bank_card', 'passport', 'license'};
const _auto = 'auto'; // the server decides from the text or the photo

// The server compares these Turkish names.
const _zones = ['Mühendislik', 'Bilgisayar Mühendisliği', 'Kütüphane', 'Yemekhane', 'Fen Edebiyat', 'Spor Salonu', 'Yurtlar', 'Ring Durağı'];

/// The place in the AI's words ("mühendislik", "bilgisayar müh. binası") as one of [_zones].
String? _zoneOf(String place) {
  final p = place.toLowerCase();
  const words = {'bilgisayar': 1, 'mühendis': 0, 'kütüphane': 2, 'yemekhane': 3, 'fen': 4, 'edebiyat': 4, 'spor': 5, 'yurt': 6, 'ring': 7, 'durak': 7};
  for (final e in words.entries) {
    if (p.contains(e.key)) return _zones[e.value];
  }
  return null;
}

const _unknown = ''; // sent as no place, so it does not count against a match

const sizes = {'kucuk': 'Small', 'orta': 'Medium size', 'buyuk': 'Large'};

/// Shown to the matched person when no name was written. Not a fixed word: the server also treats
/// a listing as yours when its name equals your id.
Future<String> _alias(TextEditingController field, String word) async {
  final own = field.text.trim();
  return own.isNotEmpty ? own : '${tr(word)} ${1000 + (await asLostFound())['X-User-Id'].hashCode % 9000}';
}

typedef Sent = void Function(String message, {required bool matched});

abstract class _ItemForm<T extends StatefulWidget> extends State<T> {
  String category = _auto;
  String? size, when;
  DateTime? exact;
  bool sending = false, filling = false;
  String? error, filled;
  final text = TextEditingController(), spot = TextEditingController(), alias = TextEditingController();
  final color = TextEditingController(), color2 = TextEditingController(), brand = TextEditingController(), material = TextEditingController(), tags = TextEditingController();

  bool get busy => sending || filling;
  bool get secret => _private.contains(category);

  @override
  void initState() {
    super.initState();
    text.addListener(_changed);
  }

  void _changed() => setState(() {});

  @override
  void dispose() {
    for (final c in [text, spot, alias, color, color2, brand, material, tags]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> attempt(Future<void> Function() action) async {
    FocusScope.of(context).unfocus();
    try {
      await action();
    } on ApiError catch (e) {
      if (mounted) setState(() => error = e.message);
    }
    if (mounted) setState(() => sending = filling = false);
  }

  /// Fills the form from the AI reply. The user can still change everything.
  void fill(Json d) {
    if (!mounted) return;
    final a = d['attributes'] is Json ? d['attributes'] as Json : const <String, dynamic>{};
    setState(() {
      category = itemCategories.containsKey(d['category']) ? '${d['category']}' : 'other';
      color.text = '${a['primary_color'] ?? ''}';
      color2.text = '${a['secondary_color'] ?? ''}';
      brand.text = '${a['brand'] ?? ''}';
      material.text = '${a['material'] ?? ''}';
      tags.text = ((a['distinctive_tags'] as List?) ?? const []).join(', ');
      size = sizes.containsKey(a['size']) ? '${a['size']}' : null;
      filled = truthy(d['is_sensitive']) ? 'This is a private card. Its photo, name and number stay hidden.' : 'Filled in. Check it and correct what is wrong.';
    });
  }

  Json get attributes {
    String? or(TextEditingController c) => c.text.trim().isEmpty ? null : c.text.trim();
    return {
      'primary_color': or(color),
      'secondary_color': or(color2),
      'brand': or(brand),
      'material': or(material),
      'size': size,
      'distinctive_tags': [for (final x in tags.text.split(',')) if (x.trim().isNotEmpty) x.trim()],
    };
  }

  Future<void> pickTime(String value) async {
    if (value != 'exact') return setState(() => when = value);
    final now = DateTime.now();
    final day = await showDatePicker(context: context, initialDate: exact ?? now, firstDate: now.subtract(const Duration(days: 90)), lastDate: now);
    if (day == null || !mounted) return;
    final time = await showTimePicker(context: context, initialTime: TimeOfDay.fromDateTime(exact ?? now));
    if (time == null || !mounted) return;
    final picked = DateTime(day.year, day.month, day.day, time.hour, time.minute);
    setState(() {
      when = 'exact';
      exact = picked.isAfter(now) ? now : picked;
    });
  }

  String get exactLabel {
    final e = exact;
    if (when != 'exact' || e == null) return 'Pick date & time';
    String two(int n) => '$n'.padLeft(2, '0');
    return '${two(e.day)}.${two(e.month)}.${e.year} ${two(e.hour)}:${two(e.minute)}';
  }

  Widget get categoryPick => Pick(value: category, options: const {_auto: 'Let the AI decide', ...itemCategories}, label: 'Category', onChanged: (v) => setState(() => category = v));

  Widget get details => ExpansionTile(
        key: ValueKey(filled), // opens by itself after the AI has filled it
        initiallyExpanded: filled != null,
        shape: const Border(),
        tilePadding: EdgeInsets.zero,
        childrenPadding: const EdgeInsets.only(bottom: 4),
        title: strong('More details', size: 14),
        subtitle: small('Colour, brand and marks make the match stronger.'),
        children: spaced([
          Row(children: [Expanded(child: Field(color, 'Main colour')), const SizedBox(width: 8), Expanded(child: Field(color2, 'Second colour'))]),
          Row(children: [Expanded(child: Field(brand, 'Brand')), const SizedBox(width: 8), Expanded(child: Field(material, 'Material'))]),
          Align(alignment: Alignment.centerLeft, child: Tabs<String?>(value: size, options: sizes, onChanged: (v) => setState(() => size = v == size ? null : v))),
          Field(tags, 'Marks, separated by commas: sticker, scratch…'),
        ], 8),
      );

  Widget label(String text) => Align(alignment: Alignment.centerLeft, child: small(text, tone: Tone.neutral, weight: FontWeight.w600));
}

class LostForm extends StatefulWidget {
  const LostForm({super.key, required this.onSent});
  final Sent onSent;

  @override
  State<LostForm> createState() => _LostFormState();
}

class _LostFormState extends _ItemForm<LostForm> {
  String zone = _unknown, title = '';
  final owner = TextEditingController(), last4 = TextEditingController();

  @override
  void initState() {
    super.initState();
    owner.addListener(_changed);
    last4.addListener(_changed);
  }

  @override
  void dispose() {
    owner.dispose();
    last4.dispose();
    super.dispose();
  }

  bool get ready => when != null && (secret ? owner.text.trim().isNotEmpty || last4.text.trim().length == 4 : text.text.trim().isNotEmpty);

  /// The earliest moment it can have been lost. The server ignores items found before the loss.
  DateTime get lostAt {
    final now = DateTime.now(), today = DateTime(now.year, now.month, now.day);
    return switch (when) {
      'yesterday' => DateTime(now.year, now.month, now.day - 1),
      'week' => DateTime(now.year, now.month, now.day - 7),
      'exact' => exact ?? today,
      _ => today,
    };
  }

  void askAi() {
    setState(() {
      filling = true;
      error = null;
    });
    attempt(() async {
      final d = await api('$lostFoundUrl/extract-text', method: 'POST', body: {'text': text.text.trim()}, usesModel: true);
      fill(d);
      if (!mounted) return;
      final places = [for (final key in const ['building', 'location_zone']) '${d[key] ?? ''}'.trim()];
      setState(() {
        title = '${d['title'] ?? ''}';
        zone = places.map(_zoneOf).nonNulls.firstOrNull ?? zone;
        final exact = places.where((x) => x.isNotEmpty && _zoneOf(x) == null).firstOrNull;
        if (zone != _unknown && exact != null && spot.text.isEmpty) spot.text = exact;
      });
    });
  }

  void send() {
    setState(() {
      sending = true;
      error = null;
    });
    attempt(() async {
      final words = text.text.trim();
      final res = await api('$lostFoundUrl/lost', method: 'POST', headers: await asLostFound(), usesModel: true, body: {
        if (category != _auto) 'category': category,
        'title': secret ? '' : title,
        'description': words,
        // The text of a private card is not given to the AI.
        if (!secret) 'free_text': words,
        'use_ai': !secret && filled == null,
        if (secret && owner.text.trim().isNotEmpty) 'owner_name': owner.text.trim(),
        if (secret && last4.text.trim().isNotEmpty) 'id_last4': last4.text.trim(),
        'building': zone,
        'location_text': spot.text.trim().isEmpty ? (zone == _unknown ? 'Campus' : zone) : spot.text.trim(),
        'event_time': lostAt.toUtc().toIso8601String(),
        'attributes': attributes,
        'reporter_alias': await _alias(alias, 'Student'),
      });
      final matched = ((res['auto_matches_created'] as num?) ?? 0) > 0;
      widget.onSent(matched ? 'Match found! Open the chat and agree on the handoff.' : 'Your listing is saved privately. You will see an alert here when a match is found.', matched: matched);
    });
  }

  @override
  Widget build(BuildContext context) => Panel(gap: 12, children: [
        section('What did you lose?'),
        Field(text, 'e.g. I left my burgundy knitted scarf in the engineering canteen', lines: 3),
        if (!secret) Btn('Fill the form with AI', text.text.trim().isEmpty || sending ? null : askAi, busy: filling, tonal: true, icon: Icons.auto_awesome_outlined),
        if (filled != null) Notice(filled!),
        categoryPick,
        if (secret) ...[
          small('Kept private, used only for matching:', tone: Tone.warning),
          Field(owner, 'Full name on the ID'),
          Field(last4, 'Last 4 digits', max: 4, number: true),
        ],
        label('When did you lose it?'),
        Tabs<String?>(value: when, options: {'today': 'Today', 'yesterday': 'Yesterday', 'week': 'This week', 'exact': exactLabel}, onChanged: (v) => pickTime(v!)),
        Pick(value: zone, options: {_unknown: 'Not sure where', ...same(_zones)}, label: 'Where?', onChanged: (v) => setState(() => zone = v)),
        if (zone != _unknown) Field(spot, 'Last seen spot'),
        if (!secret) details,
        Field(alias, 'Your name or alias'),
        Btn('Save and look for a match', ready && !filling ? send : null, busy: sending),
        if (!ready) small(when == null ? 'Choose when you lost it to continue.' : secret ? 'Write the name or the last 4 digits to continue.' : 'Describe the item to continue.'),
        if (error != null) Notice(error!, tone: Tone.danger),
      ]);
}

class FoundForm extends StatefulWidget {
  const FoundForm({super.key, required this.onSent});
  final Sent onSent;

  @override
  State<FoundForm> createState() => _FoundFormState();
}

class _FoundFormState extends _ItemForm<FoundForm> {
  Uint8List? photo;
  String zone = _zones.first, custody = 'WITH_FINDER';
  final dropoff = TextEditingController();

  @override
  void initState() {
    super.initState();
    when = 'now';
    dropoff.addListener(_changed);
  }

  @override
  void dispose() {
    dropoff.dispose();
    super.dispose();
  }

  bool get left => custody == 'DROPPED_OFF';
  bool get described => photo != null || (category != _auto && text.text.trim().isNotEmpty);
  bool get ready => described && (!left || dropoff.text.trim().isNotEmpty);

  /// The latest moment it can have been found, for the same reason as in [LostForm].
  DateTime get foundAt {
    final now = DateTime.now();
    return switch (when) {
      'yesterday' => DateTime(now.year, now.month, now.day).subtract(const Duration(minutes: 1)),
      'exact' => exact ?? now,
      _ => now,
    };
  }

  void askAi() {
    setState(() {
      filling = true;
      error = null;
    });
    attempt(() async => fill(await apiForm('$lostFoundUrl/extract-image', {'hint': text.text.trim()}, image: photo)));
  }

  void send() {
    setState(() {
      sending = true;
      error = null;
    });
    attempt(() async {
      final res = await apiForm(
        '$lostFoundUrl/found',
        {
          if (category != _auto) 'category': category,
          'hint': text.text.trim(),
          'building': zone,
          'location_text': spot.text.trim().isEmpty ? zone : spot.text.trim(),
          'event_time': foundAt.toUtc().toIso8601String(),
          'custody_type': custody,
          if (left) 'dropoff_location': dropoff.text.trim(),
          'attributes_json': jsonEncode(attributes),
          'reporter_alias': await _alias(alias, 'Finder'),
          // A photo is always checked again: this check is what hides ID cards.
          'use_ai': '${photo != null}',
        },
        image: photo,
        headers: await asLostFound(),
      );
      widget.onSent('${res['privacy_action']}', matched: ((res['auto_matches_created'] as num?) ?? 0) > 0);
    });
  }

  @override
  Widget build(BuildContext context) => Panel(gap: 12, children: [
        section('What did you find?'),
        small("Fotoğraf incelenmek için OpenRouter'a gönderilir. Kimlik kartı yüklüyorsan numarayı kapat.", tone: Tone.warning),
        PhotoBox(
          photo: photo,
          label: 'Photo of the found item or ID card',
          onChanged: (p) => setState(() {
            photo = p;
            filled = null;
          }),
        ),
        Field(text, 'Short note, e.g. black JBL headphones'),
        if (photo != null) Btn('Fill the form with AI', sending ? null : askAi, busy: filling, tonal: true, icon: Icons.auto_awesome_outlined),
        if (filled != null) Notice(filled!),
        categoryPick,
        label('When did you find it?'),
        Tabs<String?>(value: when, options: {'now': 'Just now', 'yesterday': 'Yesterday', 'exact': exactLabel}, onChanged: (v) => pickTime(v!)),
        Pick(value: zone, options: same(_zones), label: 'Where?', onChanged: (v) => setState(() => zone = v)),
        Field(spot, 'Exact spot'),
        label('Where is the item now?'),
        Tabs(value: custody, options: const {'WITH_FINDER': 'I have it', 'DROPPED_OFF': 'I left it somewhere'}, onChanged: (v) => setState(() => custody = v)),
        if (left) Field(dropoff, 'e.g. Engineering gate B, security') else small('An anonymous chat opens with the owner.'),
        if (!secret) details,
        Field(alias, 'Your name or alias'),
        Btn(sending ? 'Checking for private details…' : 'Save and look for a match', ready && !filling ? send : null, busy: sending),
        if (!ready) small(described ? 'Write where you left it to continue.' : 'Add a photo, or choose a category and write a note.'),
        if (error != null) Notice(error!, tone: Tone.danger),
      ]);
}
