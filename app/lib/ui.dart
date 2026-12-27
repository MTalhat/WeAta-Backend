import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

import 'api.dart';
import 'theme.dart';

export 'theme.dart';

/// Loads on open, then on a timer. Failures show as a line at the top.
abstract class LoaderState<T extends StatefulWidget> extends State<T> {
  Timer? _timer;
  String? error;
  bool _loadFailed = false;
  Duration? get every => null;
  Future<void> load();

  @override
  void initState() {
    super.initState();
    refresh();
    if (every != null) _timer = Timer.periodic(every!, (_) => refresh(quiet: true));
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  void update(VoidCallback change) {
    if (mounted) setState(change);
  }

  Future<void> refresh({bool quiet = false}) async {
    try {
      await load();
      if (!quiet || _loadFailed) update(() => error = null);
      _loadFailed = false;
    } on ApiError catch (e) {
      if (quiet) return;
      _loadFailed = true;
      update(() => error = e.message);
    }
  }

  /// Runs a user action and reports a failure. Returns true if it worked.
  Future<bool> act(Future<void> Function() action) async {
    _loadFailed = false;
    update(() => error = null);
    try {
      await action();
      return true;
    } on ApiError catch (e) {
      update(() => error = e.message);
      return false;
    }
  }

  Widget page({required String title, required String subtitle, required List<Widget> children, Widget? action}) {
    return RefreshIndicator(
      onRefresh: refresh,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: const EdgeInsets.fromLTRB(16, 20, 16, 24),
        children: spaced([
          Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            strong(title, size: 21, weight: FontWeight.w700),
            const SizedBox(height: 2),
            small(subtitle),
          ]),
          ?action,
          if (error != null) Notice(error!, tone: Tone.danger),
          ...children,
        ], 14),
      ),
    );
  }
}

List<Widget> spaced(List<Widget> items, double gap) => [
      for (final (i, w) in items.indexed) ...[if (i > 0) SizedBox(height: gap), w],
    ];

/// Secondary text. A [tone] makes it stand out; [Tone.neutral] is the main text colour.
Widget small(String text, {Tone? tone, FontWeight? weight}) => Builder(
      builder: (context) => Text(text, style: TextStyle(fontSize: 12.5, height: 1.4, color: tone == null ? context.colors.muted : context.colors.tone(tone).text, fontWeight: weight)),
    );

Widget strong(String text, {double size = 14.5, FontWeight weight = FontWeight.w600}) =>
    Builder(builder: (context) => Text(text, style: TextStyle(fontSize: size, fontWeight: weight, color: context.colors.text)));

/// Section heading with the gold line on its left.
Widget section(String text, {double size = 14.5}) => Container(
      padding: const EdgeInsets.only(left: 9),
      decoration: const BoxDecoration(border: Border(left: BorderSide(color: Brand.gold, width: 3))),
      child: strong(text, size: size),
    );

/// Rounded gradient header, the same in both modes. Shows a back button on pushed screens.
class HeaderBar extends StatelessWidget implements PreferredSizeWidget {
  const HeaderBar({super.key, required this.title, required this.subtitle, this.leading, this.action});
  final String title, subtitle;
  final Widget? leading, action;

  @override
  Size get preferredSize => const Size.fromHeight(76);

  @override
  Widget build(BuildContext context) {
    final back = Navigator.canPop(context);
    final icons = context.colors.brightness == Brightness.dark ? SystemUiOverlayStyle.light : SystemUiOverlayStyle.dark;
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: icons,
      child: SafeArea(
        bottom: false,
        child: Container(
          height: 64,
          margin: const EdgeInsets.fromLTRB(12, 8, 12, 4),
          padding: EdgeInsets.only(left: back ? 4 : 12, right: 10),
          decoration: BoxDecoration(gradient: Brand.header, borderRadius: BorderRadius.circular(32)),
          child: Row(children: [
            if (back) IconButton(tooltip: 'Back', color: Brand.onHeader, onPressed: () => Navigator.maybePop(context), icon: const Icon(Icons.arrow_back)),
            if (leading != null) Padding(padding: const EdgeInsets.only(right: 10), child: leading),
            Expanded(
              child: FittedBox(
                fit: BoxFit.scaleDown,
                alignment: Alignment.centerLeft,
                child: Semantics(
                  header: true,
                  child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(title, style: const TextStyle(fontSize: 17, height: 1.25, fontWeight: FontWeight.w700, color: Brand.onHeader)),
                    Text(subtitle, style: const TextStyle(fontSize: 12, height: 1.3, color: Brand.onHeaderMuted)),
                  ]),
                ),
              ),
            ),
            if (action != null) Padding(padding: const EdgeInsets.only(left: 10), child: action),
          ]),
        ),
      ),
    );
  }
}

/// Card: soft shadow in light mode, only the border in dark mode.
class Panel extends StatelessWidget {
  const Panel({super.key, required this.children, this.tone, this.gap = 10, this.onTap});
  final List<Widget> children;
  final Tone? tone; // coloured border for cards that need attention
  final double gap;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.colors, radius = BorderRadius.circular(16);
    return DecoratedBox(
      decoration: BoxDecoration(borderRadius: radius, boxShadow: c.cardShadow),
      child: Material(
        color: c.surface,
        shape: RoundedRectangleBorder(borderRadius: radius, side: BorderSide(color: tone == null ? c.line : c.tone(tone!).base)),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced(children, gap)),
          ),
        ),
      ),
    );
  }
}

class Pill extends StatelessWidget {
  const Pill(this.text, {super.key, this.tone = Tone.neutral, this.icon});
  final String text;
  final Tone tone;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final c = context.colors, t = c.tone(tone), plain = tone == Tone.neutral;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
      decoration: BoxDecoration(
        color: t.tint,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: plain ? c.line : t.base.withValues(alpha: .3)),
      ),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        if (icon != null) Padding(padding: const EdgeInsets.only(right: 4), child: Icon(icon, size: 12, color: t.base)),
        Flexible(child: Text(text, style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: t.text))),
      ]),
    );
  }
}

class Notice extends StatelessWidget {
  const Notice(this.text, {super.key, this.tone = Tone.success});
  final String text;
  final Tone tone;

  @override
  Widget build(BuildContext context) {
    final c = context.colors, t = c.tone(tone);
    return Semantics(
      liveRegion: true,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        decoration: BoxDecoration(
          color: t.tint,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: tone == Tone.neutral ? c.line : t.base.withValues(alpha: .3)),
        ),
        child: Text(text, style: TextStyle(fontSize: 13, height: 1.4, color: t.text)),
      ),
    );
  }
}

/// Main action: filled with the primary colour. `gold` is for the header, where the primary colour would disappear. `tonal` is the quieter version, coloured by [tone]; neutral is the secondary button.
class Btn extends StatelessWidget {
  const Btn(this.label, this.onTap, {super.key, this.tone = Tone.primary, this.icon, this.busy = false, this.tonal = false, this.gold = false});
  final String label;
  final VoidCallback? onTap;
  final Tone tone;
  final IconData? icon;
  final bool busy, tonal, gold;

  @override
  Widget build(BuildContext context) {
    final c = context.colors, t = c.tone(tone);
    return FilledButton(
      onPressed: busy ? null : onTap,
      style: FilledButton.styleFrom(
        backgroundColor: gold ? Brand.gold : !tonal ? c.primary : tone == Tone.neutral ? c.secondary : t.tint,
        foregroundColor: gold ? Brand.ink : tonal ? t.text : c.onPrimary,
        disabledBackgroundColor: c.line,
        disabledForegroundColor: c.muted,
        side: tonal ? BorderSide(color: tone == Tone.neutral ? c.line : t.base.withValues(alpha: .3)) : null,
        minimumSize: const Size(48, 46),
        padding: const EdgeInsets.symmetric(horizontal: 14),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(gold ? 23 : 12)),
      ),
      child: Row(mainAxisSize: MainAxisSize.min, mainAxisAlignment: MainAxisAlignment.center, children: [
        if (busy)
          const Padding(padding: EdgeInsets.only(right: 8), child: SizedBox.square(dimension: 15, child: CircularProgressIndicator(strokeWidth: 2)))
        else if (icon != null)
          Padding(padding: const EdgeInsets.only(right: 6), child: Icon(icon, size: 17)),
        Flexible(child: Text(label, textAlign: TextAlign.center, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5))),
      ]),
    );
  }
}

class Field extends StatelessWidget {
  const Field(this.controller, this.hint, {super.key, this.lines = 1, this.max, this.number = false, this.onChanged, this.onSubmitted});
  final TextEditingController controller;
  final String hint;
  final int lines;
  final int? max;
  final bool number;
  final ValueChanged<String>? onChanged, onSubmitted;

  @override
  Widget build(BuildContext context) => TextField(
        controller: controller,
        minLines: lines,
        maxLines: lines == 1 ? 1 : lines + 3,
        maxLength: max,
        keyboardType: number ? TextInputType.number : null,
        onChanged: onChanged,
        onSubmitted: onSubmitted,
        style: const TextStyle(fontSize: 15),
        decoration: InputDecoration(hintText: hint, counterText: ''),
      );
}

class Pick<T> extends StatelessWidget {
  const Pick({super.key, required this.value, required this.options, required this.onChanged, this.label});
  final T value;
  final Map<T, String> options;
  final ValueChanged<T> onChanged;
  final String? label;

  @override
  Widget build(BuildContext context) => InputDecorator(
        decoration: InputDecoration(labelText: label, contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 2)),
        child: DropdownButtonHideUnderline(
          child: DropdownButton<T>(
            value: value,
            isExpanded: true,
            dropdownColor: context.colors.surface,
            style: TextStyle(fontSize: 15, color: context.colors.text),
            items: [for (final e in options.entries) DropdownMenuItem(value: e.key, child: Text(e.value, overflow: TextOverflow.ellipsis))],
            onChanged: (v) => v == null ? null : onChanged(v),
          ),
        ),
      );
}

Map<String, String> same(Iterable<String> values) => {for (final v in values) v: v};

class Tabs<T> extends StatelessWidget {
  const Tabs({super.key, required this.value, required this.options, required this.onChanged});
  final T value;
  final Map<T, String> options;
  final ValueChanged<T> onChanged;

  @override
  Widget build(BuildContext context) => Wrap(spacing: 6, runSpacing: 0, children: [
        for (final e in options.entries)
          ChoiceChip(
            label: Text(e.value),
            selected: e.key == value,
            onSelected: (_) => onChanged(e.key),
            showCheckmark: false,
            side: BorderSide(color: e.key == value ? context.colors.primary : context.colors.line),
            labelStyle: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: e.key == value ? context.colors.onPrimary : context.colors.muted),
          ),
      ]);
}

/// Asks camera or gallery, then returns a photo already reduced for upload. Replaced in tests.
Future<Uint8List?> Function(BuildContext context) pickPhoto = _pickPhoto;

Future<Uint8List?> _pickPhoto(BuildContext context) async {
  final source = await showModalBottomSheet<ImageSource>(
    context: context,
    builder: (context) => SafeArea(
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        ListTile(leading: const Icon(Icons.photo_camera_outlined), title: const Text('Take a photo'), onTap: () => Navigator.pop(context, ImageSource.camera)),
        ListTile(leading: const Icon(Icons.photo_library_outlined), title: const Text('Choose from gallery'), onTap: () => Navigator.pop(context, ImageSource.gallery)),
      ]),
    ),
  );
  if (source == null) return null;
  final file = await ImagePicker().pickImage(source: source, maxWidth: 1024, maxHeight: 1024, imageQuality: 85);
  return file?.readAsBytes();
}

class PhotoBox extends StatelessWidget {
  const PhotoBox({super.key, required this.photo, required this.onChanged, required this.label});
  final Uint8List? photo;
  final ValueChanged<Uint8List?> onChanged;
  final String label;

  Future<void> _pick(BuildContext context) async {
    try {
      final picked = await pickPhoto(context);
      if (picked != null) onChanged(picked);
    } on Exception {
      if (context.mounted) toast(context, 'The photo could not be opened.');
    }
  }

  @override
  Widget build(BuildContext context) => Stack(children: [
        InkWell(
          onTap: () => _pick(context),
          borderRadius: BorderRadius.circular(16),
          child: Container(
            width: double.infinity,
            constraints: const BoxConstraints(minHeight: 112),
            padding: const EdgeInsets.all(12),
            alignment: Alignment.center,
            decoration: BoxDecoration(color: context.colors.background, borderRadius: BorderRadius.circular(16), border: Border.all(color: context.colors.line, width: 1.5)),
            child: photo == null
                ? Column(mainAxisSize: MainAxisSize.min, children: [Icon(Icons.photo_camera_outlined, color: context.colors.primary, size: 28), const SizedBox(height: 6), small(label, tone: Tone.neutral)])
                : ClipRRect(borderRadius: BorderRadius.circular(12), child: Image.memory(photo!, height: 180, fit: BoxFit.contain, semanticLabel: 'Selected photo')),
          ),
        ),
        if (photo != null)
          Positioned(top: 4, right: 4, child: IconButton.filledTonal(tooltip: 'Remove photo', onPressed: () => onChanged(null), icon: const Icon(Icons.close, size: 18))),
      ]);
}

class PhotoThumb extends StatelessWidget {
  const PhotoThumb(this.path, {super.key, this.size = 64});
  final String path;
  final double size;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(right: 12),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(12),
          child: Image.network(mediaUrl(path),
              width: size,
              height: size,
              fit: BoxFit.cover,
              errorBuilder: (_, _, _) => Container(width: size, height: size, color: context.colors.background, child: Icon(Icons.image_not_supported_outlined, color: context.colors.muted, size: 20))),
        ),
      );
}

void toast(BuildContext context, String text) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));

Future<T?> sheet<T>(BuildContext context, String title, Widget Function(BuildContext) body) => showModalBottomSheet<T>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (context) => Padding(
        padding: EdgeInsets.fromLTRB(20, 14, 20, 20 + MediaQuery.viewInsetsOf(context).bottom),
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Row(children: [Expanded(child: strong(title, size: 17)), IconButton(tooltip: 'Close', onPressed: () => Navigator.pop(context), icon: const Icon(Icons.close))]),
            const SizedBox(height: 8),
            body(context),
          ]),
        ),
      ),
    );
