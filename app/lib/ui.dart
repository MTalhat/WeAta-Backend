import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import 'api.dart';

// Same palette as the web mockup (Tailwind slate + accents).
const bg = Color(0xFF090D16);
const cardColor = Color(0xFF101726);
const fieldColor = Color(0xFF0F172A);
const line = Color(0xFF293548);
const muted = Color(0xFF94A3B8);
const soft = Color(0xFFCBD5E1);
const emerald = Color(0xFF34D399);
const cyan = Color(0xFF22D3EE);
const amber = Color(0xFFFBBF24);
const rose = Color(0xFFFB7185);
const sky = Color(0xFF38BDF8);
const violet = Color(0xFFA78BFA);
const indigo = Color(0xFF818CF8);

ThemeData appTheme() {
  OutlineInputBorder border(Color c) => OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide(color: c));
  return ThemeData(
    colorScheme: ColorScheme.fromSeed(seedColor: emerald, brightness: Brightness.dark, surface: bg),
    scaffoldBackgroundColor: bg,
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: fieldColor,
      isDense: true,
      contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 13),
      hintStyle: const TextStyle(color: Color(0xFF7C8BA1), fontSize: 14),
      border: border(line),
      enabledBorder: border(line),
      focusedBorder: border(emerald),
    ),
  );
}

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
            Text(title, style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w700, color: Colors.white)),
            const SizedBox(height: 2),
            small(subtitle),
          ]),
          ?action,
          if (error != null) Notice(error!, color: rose),
          ...children,
        ], 14),
      ),
    );
  }
}

List<Widget> spaced(List<Widget> items, double gap) => [
      for (final (i, w) in items.indexed) ...[if (i > 0) SizedBox(height: gap), w],
    ];

Text small(String text, {Color color = muted, FontWeight? weight}) => Text(text, style: TextStyle(fontSize: 12.5, height: 1.4, color: color, fontWeight: weight));
Text strong(String text, {double size = 14.5}) => Text(text, style: TextStyle(fontSize: size, fontWeight: FontWeight.w600, color: Colors.white));

class Panel extends StatelessWidget {
  const Panel({super.key, required this.children, this.border = line, this.gap = 10, this.onTap});
  final List<Widget> children;
  final Color border;
  final double gap;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) => Material(
        color: cardColor,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16), side: BorderSide(color: border)),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced(children, gap)),
          ),
        ),
      );
}

class Pill extends StatelessWidget {
  const Pill(this.text, {super.key, this.color = soft, this.icon});
  final String text;
  final Color color;
  final IconData? icon;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
        decoration: BoxDecoration(
          color: color.withValues(alpha: .15),
          borderRadius: BorderRadius.circular(20),
          border: Border.all(color: color.withValues(alpha: .3)),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          if (icon != null) Padding(padding: const EdgeInsets.only(right: 4), child: Icon(icon, size: 12, color: color)),
          Flexible(child: Text(text, style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: color))),
        ]),
      );
}

class Notice extends StatelessWidget {
  const Notice(this.text, {super.key, this.color = emerald});
  final String text;
  final Color color;

  @override
  Widget build(BuildContext context) => Semantics(
        liveRegion: true,
        child: Container(
          width: double.infinity,
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
          decoration: BoxDecoration(
            color: color.withValues(alpha: .1),
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: color.withValues(alpha: .3)),
          ),
          child: Text(text, style: TextStyle(fontSize: 13, height: 1.4, color: Color.lerp(color, Colors.white, .45))),
        ),
      );
}

/// Filled button. `tonal` is the quieter version. Shows a spinner while busy.
class Btn extends StatelessWidget {
  const Btn(this.label, this.onTap, {super.key, this.color = emerald, this.icon, this.busy = false, this.tonal = false});
  final String label;
  final VoidCallback? onTap;
  final Color color;
  final IconData? icon;
  final bool busy, tonal;

  @override
  Widget build(BuildContext context) {
    final fg = tonal ? Color.lerp(color, Colors.white, .35)! : const Color(0xFF020617);
    return FilledButton(
      onPressed: busy ? null : onTap,
      style: FilledButton.styleFrom(
        backgroundColor: tonal ? color.withValues(alpha: .18) : color,
        foregroundColor: fg,
        disabledBackgroundColor: color.withValues(alpha: .25),
        disabledForegroundColor: soft,
        minimumSize: const Size(48, 46),
        padding: const EdgeInsets.symmetric(horizontal: 14),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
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
            dropdownColor: fieldColor,
            style: const TextStyle(fontSize: 15, color: Colors.white),
            items: [for (final e in options.entries) DropdownMenuItem(value: e.key, child: Text(e.value, overflow: TextOverflow.ellipsis))],
            onChanged: (v) => v == null ? null : onChanged(v),
          ),
        ),
      );
}

Map<String, String> same(Iterable<String> values) => {for (final v in values) v: v};

class Tabs<T> extends StatelessWidget {
  const Tabs({super.key, required this.value, required this.options, required this.onChanged, this.color = soft});
  final T value;
  final Map<T, String> options;
  final ValueChanged<T> onChanged;
  final Color color;

  @override
  Widget build(BuildContext context) => Wrap(spacing: 6, runSpacing: 0, children: [
        for (final e in options.entries)
          ChoiceChip(
            label: Text(e.value),
            selected: e.key == value,
            onSelected: (_) => onChanged(e.key),
            showCheckmark: false,
            backgroundColor: fieldColor,
            selectedColor: color.withValues(alpha: .25),
            side: BorderSide(color: e.key == value ? color.withValues(alpha: .5) : line),
            labelStyle: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: e.key == value ? Colors.white : muted),
          ),
      ]);
}

/// Asks camera or gallery, then returns a photo already reduced for upload.
Future<Uint8List?> pickPhoto(BuildContext context) async {
  final source = await showModalBottomSheet<ImageSource>(
    context: context,
    backgroundColor: cardColor,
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

/// Asks camera or gallery, then returns a short video clip for local Qwen4 density analysis.
Future<({Uint8List bytes, String filename})?> pickVideo(BuildContext context) async {
  final source = await showModalBottomSheet<ImageSource>(
    context: context,
    backgroundColor: cardColor,
    builder: (context) => SafeArea(
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        ListTile(leading: const Icon(Icons.videocam_outlined), title: const Text('Video çek'), onTap: () => Navigator.pop(context, ImageSource.camera)),
        ListTile(leading: const Icon(Icons.video_library_outlined), title: const Text('Galeriden video seç'), onTap: () => Navigator.pop(context, ImageSource.gallery)),
      ]),
    ),
  );
  if (source == null) return null;
  final file = await ImagePicker().pickVideo(source: source, maxDuration: const Duration(seconds: 30));
  if (file == null) return null;
  final bytes = await file.readAsBytes();
  final name = file.name.isNotEmpty ? file.name : 'crowd.mp4';
  return (bytes: bytes, filename: name);
}

class PhotoBox extends StatelessWidget {
  const PhotoBox({super.key, required this.photo, required this.onChanged, required this.label, this.color = emerald});
  final Uint8List? photo;
  final ValueChanged<Uint8List?> onChanged;
  final String label;
  final Color color;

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
            decoration: BoxDecoration(color: fieldColor, borderRadius: BorderRadius.circular(16), border: Border.all(color: line, width: 1.5)),
            child: photo == null
                ? Column(mainAxisSize: MainAxisSize.min, children: [Icon(Icons.photo_camera_outlined, color: color, size: 28), const SizedBox(height: 6), small(label, color: soft)])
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
              errorBuilder: (_, _, _) => Container(width: size, height: size, color: fieldColor, child: const Icon(Icons.image_not_supported_outlined, color: muted, size: 20))),
        ),
      );
}

void toast(BuildContext context, String text) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));

Future<T?> sheet<T>(BuildContext context, String title, Widget Function(BuildContext) body) => showModalBottomSheet<T>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      backgroundColor: cardColor,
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
