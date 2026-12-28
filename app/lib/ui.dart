import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:url_launcher/url_launcher.dart';

import 'api.dart';
import 'l10n.dart';
import 'theme.dart';

export 'l10n.dart';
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

  Widget page({required String title, String? subtitle, bool showSubtitle = false, required List<Widget> children, Widget? action}) {
    return RefreshIndicator(
      onRefresh: refresh,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: const EdgeInsets.fromLTRB(16, 18, 16, 24),
        children: spaced([
          Column(crossAxisAlignment: CrossAxisAlignment.center, children: [
            Builder(
              builder: (context) => Text(
                tr(title),
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 21, fontWeight: FontWeight.w700, color: context.colors.text),
              ),
            ),
            if (showSubtitle && subtitle != null && subtitle.isNotEmpty) ...[
              const SizedBox(height: 3),
              Builder(
                builder: (context) => Text(
                  tr(subtitle),
                  textAlign: TextAlign.center,
                  style: TextStyle(fontSize: 12.5, height: 1.4, color: context.colors.muted),
                ),
              ),
            ],
          ]),
          ?action,
          if (error != null) errorBanner(error!, onRetry: refresh),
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
/// `raw` keeps text written by a person or the AI as it is, without looking up a translation.
Widget small(String text, {Tone? tone, FontWeight? weight, bool raw = false}) => Builder(
      builder: (context) => Text(raw ? text : tr(text), style: TextStyle(fontSize: 12.5, height: 1.4, color: tone == null ? context.colors.muted : context.colors.tone(tone).text, fontWeight: weight)),
    );

Widget strong(String text, {double size = 14.5, FontWeight weight = FontWeight.w600, bool raw = false}) =>
    Builder(builder: (context) => Text(raw ? text : tr(text), style: TextStyle(fontSize: size, fontWeight: weight, color: context.colors.text)));

/// Compact, low-noise inline status pill for server/offline errors.
Widget errorBanner(String text, {VoidCallback? onRetry}) => Builder(
      builder: (context) {
        final c = context.colors;
        return Center(
          child: Material(
            color: c.surface,
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20), side: BorderSide(color: c.line)),
            clipBehavior: Clip.antiAlias,
            child: InkWell(
              onTap: onRetry,
              borderRadius: BorderRadius.circular(20),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                child: Row(mainAxisSize: MainAxisSize.min, children: [
                  Container(
                    width: 6,
                    height: 6,
                    decoration: BoxDecoration(color: c.tone(Tone.danger).base, shape: BoxShape.circle),
                  ),
                  const SizedBox(width: 7),
                  Flexible(
                    child: Text(
                      tr(text),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 11.5, color: c.muted),
                    ),
                  ),
                  if (onRetry != null) ...[
                    const SizedBox(width: 6),
                    Icon(Icons.refresh, size: 13, color: c.muted),
                  ],
                ]),
              ),
            ),
          ),
        );
      },
    );

/// Centered section heading with a subtle gold underline.
Widget section(String text, {double size = 14.5}) => Center(
      child: Container(
        padding: const EdgeInsets.only(bottom: 4),
        decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: Brand.gold, width: 2))),
        child: Builder(
          builder: (context) => Text(
            tr(text),
            textAlign: TextAlign.center,
            style: TextStyle(fontSize: size, fontWeight: FontWeight.w600, color: context.colors.text),
          ),
        ),
      ),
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
            if (back) IconButton(tooltip: tr('Back'), color: Brand.onHeader, onPressed: () => Navigator.maybePop(context), icon: const Icon(Icons.arrow_back)),
            if (leading != null) Padding(padding: const EdgeInsets.only(right: 10), child: leading),
            Expanded(
              child: FittedBox(
                fit: BoxFit.scaleDown,
                alignment: Alignment.centerLeft,
                child: Semantics(
                  header: true,
                  child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(tr(title), style: const TextStyle(fontSize: 17, height: 1.25, fontWeight: FontWeight.w700, color: Brand.onHeader)),
                    Text(tr(subtitle), style: const TextStyle(fontSize: 12, height: 1.3, color: Brand.onHeaderMuted)),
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
        Flexible(child: Text(tr(text), style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: t.text))),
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
        child: Text(tr(text), style: TextStyle(fontSize: 13, height: 1.4, color: t.text)),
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
        Flexible(child: Text(tr(label), textAlign: TextAlign.center, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5))),
      ]),
    );
  }
}

class Field extends StatelessWidget {
  const Field(this.controller, this.hint, {super.key, this.lines = 1, this.max, this.number = false, this.hidden = false, this.onChanged, this.onSubmitted});
  final TextEditingController controller;
  final String hint;
  final int lines;
  final int? max;
  final bool number, hidden;
  final ValueChanged<String>? onChanged, onSubmitted;

  @override
  Widget build(BuildContext context) => TextField(
        controller: controller,
        minLines: lines,
        maxLines: lines == 1 ? 1 : lines + 3,
        maxLength: max,
        obscureText: hidden,
        keyboardType: number ? TextInputType.number : null,
        onChanged: onChanged,
        onSubmitted: onSubmitted,
        style: const TextStyle(fontSize: 15),
        decoration: InputDecoration(hintText: tr(hint), counterText: ''),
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
        decoration: InputDecoration(labelText: label == null ? null : tr(label!), contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 2)),
        child: DropdownButtonHideUnderline(
          child: DropdownButton<T>(
            value: value,
            isExpanded: true,
            dropdownColor: context.colors.surface,
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(fontSize: 15, color: context.colors.text),
            items: [for (final e in options.entries) DropdownMenuItem(value: e.key, child: Text(tr(e.value), overflow: TextOverflow.ellipsis))],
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
  Widget build(BuildContext context) => Center(
        child: Wrap(
          alignment: WrapAlignment.center,
          runAlignment: WrapAlignment.center,
          spacing: 6,
          runSpacing: 6,
          children: [
            for (final e in options.entries)
              ChoiceChip(
                label: Text(tr(e.value), maxLines: 1, softWrap: false),
                selected: e.key == value,
                onSelected: (_) => onChanged(e.key),
                showCheckmark: false,
                visualDensity: VisualDensity.compact,
                materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 0),
                labelPadding: const EdgeInsets.symmetric(horizontal: 6),
                side: BorderSide(color: e.key == value ? context.colors.primary : context.colors.line),
                labelStyle: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: e.key == value ? context.colors.onPrimary : context.colors.muted),
              ),
          ],
        ),
      );
}

/// Opens a web page over the app. Replaced in tests.
Future<void> Function(String url) openLink = (url) => launchUrl(Uri.parse(url), mode: LaunchMode.inAppBrowserView);

/// Asks camera or gallery, then returns a photo already reduced for upload. Replaced in tests.
Future<Uint8List?> Function(BuildContext context) pickPhoto = _pickPhoto;

Future<Uint8List?> _pickPhoto(BuildContext context) async {
  final source = await showModalBottomSheet<ImageSource>(
    context: context,
    builder: (context) => SafeArea(
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        ListTile(leading: const Icon(Icons.photo_camera_outlined), title: Text(tr('Take a photo')), onTap: () => Navigator.pop(context, ImageSource.camera)),
        ListTile(leading: const Icon(Icons.photo_library_outlined), title: Text(tr('Choose from gallery')), onTap: () => Navigator.pop(context, ImageSource.gallery)),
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
    builder: (context) => SafeArea(
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        ListTile(leading: const Icon(Icons.videocam_outlined), title: Text(tr('Video çek')), onTap: () => Navigator.pop(context, ImageSource.camera)),
        ListTile(leading: const Icon(Icons.video_library_outlined), title: Text(tr('Galeriden video seç')), onTap: () => Navigator.pop(context, ImageSource.gallery)),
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
                : ClipRRect(borderRadius: BorderRadius.circular(12), child: Image.memory(photo!, height: 180, fit: BoxFit.contain, semanticLabel: tr('Selected photo'))),
          ),
        ),
        if (photo != null)
          Positioned(top: 4, right: 4, child: IconButton.filledTonal(tooltip: tr('Remove photo'), onPressed: () => onChanged(null), icon: const Icon(Icons.close, size: 18))),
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

void toast(BuildContext context, String text) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(tr(text))));

Future<bool> confirm(BuildContext context, String title, String text, String yes) async =>
    await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(tr(title)),
        content: Text(tr(text)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel'))),
          TextButton(onPressed: () => Navigator.pop(context, true), child: Text(tr(yes))),
        ],
      ),
    ) ==
    true;

Future<T?> sheet<T>(BuildContext context, String title, Widget Function(BuildContext) body) => showModalBottomSheet<T>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (context) => Padding(
        padding: EdgeInsets.fromLTRB(20, 14, 20, 20 + MediaQuery.viewInsetsOf(context).bottom),
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Row(children: [Expanded(child: strong(title, size: 17)), IconButton(tooltip: tr('Close'), onPressed: () => Navigator.pop(context), icon: const Icon(Icons.close))]),
            const SizedBox(height: 8),
            body(context),
          ]),
        ),
      ),
    );

/// Shared Markdown renderer for AI replies (headings, bold/italic, code, lists, pipe tables).
class MarkdownBody extends StatelessWidget {
  const MarkdownBody(this.text, {super.key});
  final String text;

  static final RegExp _inlinePattern = RegExp(
    r'(\*\*\*(.+?)\*\*\*|\*\*(.+?)\*\*|__(.+?)__|`([^`]+)`|\*([^*\n]+)\*)',
  );
  static final RegExp _headingPattern = RegExp(r'^(#{1,3})\s+(.+)$');
  static final RegExp _bulletPattern = RegExp(r'^[-*•]\s+(.+)$');
  static final RegExp _numberedPattern = RegExp(r'^(\d+\.)\s+(.+)$');
  static final RegExp _tableSepPattern = RegExp(r'^\|?[\s:-]+\|[\s|:-]*$');

  static List<String> _splitTableRow(String line) {
    var s = line.trim();
    if (s.startsWith('|')) s = s.substring(1);
    if (s.endsWith('|')) s = s.substring(0, s.length - 1);
    return s.split('|').map((cell) => cell.trim()).toList();
  }

  List<InlineSpan> _parseInline(String input, TextStyle base, AppColors c) {
    final spans = <InlineSpan>[];
    var pos = 0;
    for (final m in _inlinePattern.allMatches(input)) {
      if (m.start > pos) {
        spans.add(TextSpan(text: input.substring(pos, m.start), style: base));
      }
      if (m.group(2) != null) {
        spans.add(TextSpan(
          text: m.group(2),
          style: base.copyWith(fontWeight: FontWeight.w700, fontStyle: FontStyle.italic, color: c.text),
        ));
      } else if (m.group(3) != null) {
        spans.add(TextSpan(text: m.group(3), style: base.copyWith(fontWeight: FontWeight.w700, color: c.text)));
      } else if (m.group(4) != null) {
        spans.add(TextSpan(text: m.group(4), style: base.copyWith(fontWeight: FontWeight.w700, color: c.text)));
      } else if (m.group(5) != null) {
        spans.add(TextSpan(
          text: m.group(5),
          style: base.copyWith(fontFamily: 'monospace', fontSize: 12.5, color: c.tone(Tone.primary).text, backgroundColor: c.background),
        ));
      } else if (m.group(6) != null) {
        spans.add(TextSpan(text: m.group(6), style: base.copyWith(fontStyle: FontStyle.italic)));
      }
      pos = m.end;
    }
    if (pos < input.length) {
      spans.add(TextSpan(text: input.substring(pos), style: base));
    }
    return spans;
  }

  @override
  Widget build(BuildContext context) {
    final c = context.colors, accent = c.tone(Tone.primary).text;
    final baseStyle = TextStyle(color: c.text, fontSize: 13.5, height: 1.45);
    final widgets = <Widget>[];
    final lines = text.replaceAll('\r\n', '\n').split('\n');
    var inCode = false;
    final codeBuf = <String>[];
    final tableBuf = <String>[];

    void flushTable() {
      if (tableBuf.isEmpty) return;
      if (tableBuf.length >= 2 && _tableSepPattern.hasMatch(tableBuf[1].trim())) {
        final headerCells = _splitTableRow(tableBuf[0]);
        final bodyRows = tableBuf.skip(2).map(_splitTableRow).toList();
        var colCount = headerCells.length;
        for (final row in bodyRows) {
          if (row.length > colCount) colCount = row.length;
        }
        List<String> pad(List<String> row) => [
              for (var i = 0; i < colCount; i++) i < row.length ? row[i] : '',
            ];
        final headerStyle = baseStyle.copyWith(fontWeight: FontWeight.w700, fontSize: 12.5, color: c.text);
        final cellStyle = baseStyle.copyWith(fontSize: 12.5);
        widgets.add(Container(
          width: double.infinity,
          margin: const EdgeInsets.symmetric(vertical: 6),
          decoration: BoxDecoration(
            color: c.background,
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: c.line),
          ),
          clipBehavior: Clip.antiAlias,
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Table(
              defaultColumnWidth: const IntrinsicColumnWidth(),
              border: TableBorder.symmetric(inside: BorderSide(color: c.line)),
              children: [
                TableRow(
                  decoration: BoxDecoration(color: c.surface),
                  children: [
                    for (final cell in pad(headerCells))
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
                        child: Text.rich(TextSpan(children: _parseInline(cell, headerStyle, c))),
                      ),
                  ],
                ),
                for (final row in bodyRows)
                  TableRow(
                    children: [
                      for (final cell in pad(row))
                        Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                          child: Text.rich(TextSpan(children: _parseInline(cell, cellStyle, c))),
                        ),
                    ],
                  ),
              ],
            ),
          ),
        ));
      } else {
        for (final line in tableBuf) {
          widgets.add(Padding(
            padding: const EdgeInsets.symmetric(vertical: 1.5),
            child: Text.rich(TextSpan(children: _parseInline(line, baseStyle, c))),
          ));
        }
      }
      tableBuf.clear();
    }

    void flushCode() {
      if (codeBuf.isEmpty) return;
      widgets.add(Container(
        width: double.infinity,
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: c.background,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: c.line),
        ),
        child: Text(
          codeBuf.join('\n'),
          style: TextStyle(fontFamily: 'monospace', fontSize: 12, color: accent, height: 1.4),
        ),
      ));
      codeBuf.clear();
    }

    for (var idx = 0; idx < lines.length; idx++) {
      final raw = lines[idx];
      if (raw.trim().startsWith('```')) {
        flushTable();
        if (inCode) {
          flushCode();
          inCode = false;
        } else {
          inCode = true;
        }
        continue;
      }
      if (inCode) {
        codeBuf.add(raw);
        continue;
      }
      final trimmed = raw.trimRight();
      final tLeft = trimmed.trimLeft();
      final isTableLine = tLeft.startsWith('|') ||
          (tLeft.contains('|') &&
              (tableBuf.isNotEmpty ||
                  (idx + 1 < lines.length && _tableSepPattern.hasMatch(lines[idx + 1].trim()))));
      if (isTableLine) {
        tableBuf.add(trimmed);
        continue;
      }
      flushTable();
      if (trimmed.isEmpty) {
        widgets.add(const SizedBox(height: 6));
        continue;
      }
      final hMatch = _headingPattern.firstMatch(trimmed);
      if (hMatch != null) {
        final level = hMatch.group(1)!.length;
        final hStyle = baseStyle.copyWith(
          color: c.text,
          fontWeight: FontWeight.w700,
          fontSize: level == 1 ? 16 : (level == 2 ? 15 : 14),
        );
        widgets.add(Padding(
          padding: const EdgeInsets.only(top: 4, bottom: 2),
          child: Text.rich(TextSpan(children: _parseInline(hMatch.group(2)!, hStyle, c))),
        ));
        continue;
      }
      final bMatch = _bulletPattern.firstMatch(trimmed.trimLeft());
      if (bMatch != null) {
        widgets.add(Padding(
          padding: const EdgeInsets.symmetric(vertical: 1.5),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('•  ', style: TextStyle(color: accent, fontWeight: FontWeight.w700, fontSize: 13.5, height: 1.45)),
              Expanded(child: Text.rich(TextSpan(children: _parseInline(bMatch.group(1)!, baseStyle, c)))),
            ],
          ),
        ));
        continue;
      }
      final nMatch = _numberedPattern.firstMatch(trimmed.trimLeft());
      if (nMatch != null) {
        widgets.add(Padding(
          padding: const EdgeInsets.symmetric(vertical: 1.5),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('${nMatch.group(1)} ', style: TextStyle(color: accent, fontWeight: FontWeight.w600, fontSize: 13.5, height: 1.45)),
              Expanded(child: Text.rich(TextSpan(children: _parseInline(nMatch.group(2)!, baseStyle, c)))),
            ],
          ),
        ));
        continue;
      }
      widgets.add(Padding(
        padding: const EdgeInsets.symmetric(vertical: 1.5),
        child: Text.rich(TextSpan(children: _parseInline(trimmed, baseStyle, c))),
      ));
    }
    if (inCode) flushCode();
    flushTable();

    return Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: widgets);
  }
}
