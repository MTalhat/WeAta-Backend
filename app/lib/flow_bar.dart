import 'dart:math';

import 'package:flutter/material.dart';

import 'ui.dart';

typedef FlowItem = ({String label, IconData icon, bool selected, VoidCallback onTap});

/// Bottom bar with three places. [home] stays in the middle; [others] flow past it, one step per swipe or arrow.
class FlowBar extends StatefulWidget {
  const FlowBar({super.key, required this.home, required this.others});
  final FlowItem home;
  final List<FlowItem> others;

  @override
  State<FlowBar> createState() => _FlowBarState();
}

class _FlowBarState extends State<FlowBar> with SingleTickerProviderStateMixin {
  static const _arrow = 30.0, _height = 58.0;

  /// Index of the item on the left. The one on its right is index + 1. Runs in a ring, so any number is fine.
  late final _position = AnimationController.unbounded(vsync: this);
  double _slot = 100;

  int get _count => widget.others.length;
  int get _selected => widget.others.indexWhere((x) => x.selected);

  @override
  void initState() {
    super.initState();
    if (_selected > 1) _position.value = _selected.toDouble();
    WidgetsBinding.instance.addPostFrameCallback((_) => _hint());
  }

  @override
  void didUpdateWidget(FlowBar old) {
    super.didUpdateWidget(old);
    // A page opened from somewhere else must be visible in the bar.
    final i = _selected;
    if (i < 0 || i == old.others.indexWhere((x) => x.selected)) return;
    final now = _position.value.round(), left = (i - now) % _count;
    if (left <= 1) return;
    final forward = left - 1, back = _count - left;
    _go(now + (forward <= back ? forward : -back));
  }

  @override
  void dispose() {
    _position.dispose();
    super.dispose();
  }

  /// A small nudge on opening shows that the bar moves.
  Future<void> _hint() async {
    if (!mounted || MediaQuery.disableAnimationsOf(context)) return;
    final at = _position.value;
    try {
      await _position.animateTo(at + .22, duration: const Duration(milliseconds: 380), curve: Curves.easeOut).orCancel;
      await _position.animateTo(at, duration: const Duration(milliseconds: 380), curve: Curves.easeInOut).orCancel;
    } on TickerCanceled {
      // The user already moved the bar or left the screen.
    }
  }

  void _go(int target) {
    if (MediaQuery.disableAnimationsOf(context)) {
      _position.value = target.toDouble();
    } else {
      _position.animateTo(target.toDouble(), duration: const Duration(milliseconds: 280), curve: Curves.easeOutCubic);
    }
  }

  void _drag(DragUpdateDetails d) {
    _position.stop();
    _position.value -= d.primaryDelta! / (_slot * 1.5);
  }

  void _release(DragEndDetails d) {
    final v = d.primaryVelocity ?? 0, at = _position.value;
    _go(v < -250 ? at.ceil() : v > 250 ? at.floor() : at.round());
  }

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    return SafeArea(
      top: false,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(24, 6, 24, 8),
        child: Center(
          heightFactor: 1,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 340),
            child: Container(
              decoration: BoxDecoration(color: c.surface, borderRadius: BorderRadius.circular(28), border: Border.all(color: c.line), boxShadow: c.cardShadow),
              padding: const EdgeInsets.fromLTRB(2, 6, 2, 6),
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onHorizontalDragUpdate: _drag,
                onHorizontalDragEnd: _release,
                child: Column(mainAxisSize: MainAxisSize.min, children: [
                  Row(children: [
                    _step(Icons.chevron_left, 'Previous features', -1),
                    Expanded(child: SizedBox(height: _height, child: LayoutBuilder(builder: (context, box) {
                      _slot = box.maxWidth / 3;
                      return AnimatedBuilder(animation: _position, builder: (context, _) => _places(c));
                    }))),
                    _step(Icons.chevron_right, 'More features', 1),
                  ]),
                  const SizedBox(height: 4),
                  AnimatedBuilder(animation: _position, builder: (context, _) => _dots(c)),
                ]),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _step(IconData icon, String label, int by) => SizedBox(
        width: _arrow,
        height: _height,
        child: IconButton(padding: EdgeInsets.zero, tooltip: tr(label), onPressed: () => _go(_position.value.round() + by), icon: Icon(icon, size: 22, color: context.colors.tone(Tone.primary).text)),
      );

  Widget _places(AppColors c) {
    final moving = <Widget>[];
    for (final (i, item) in widget.others.indexed) {
      double d = (i - _position.value) % _count; // 0: left place, 1: right place, between: behind home
      if (d > _count - 1) d -= _count;
      if (d <= -1 || d >= 2) continue;
      final double x = d < 0 ? d * _slot : d <= 1 ? d * 2 * _slot : (d + 1) * _slot;
      final seen = d < 0 ? 1 + d : d <= 1 ? (2 * d - 1).abs() : 2 - d;
      moving.add(Positioned(left: x, width: _slot, top: 0, bottom: 0, child: Opacity(opacity: seen.clamp(0, 1).toDouble(), child: _place(c, item))));
    }
    return ClipRect(
      child: Stack(children: [
        ...moving,
        Positioned(left: _slot, width: _slot, top: 0, bottom: 0, child: ColoredBox(color: c.surface, child: _place(c, widget.home))),
      ]),
    );
  }

  Widget _place(AppColors c, FlowItem item) => Semantics(
        selected: item.selected,
        button: true,
        child: InkWell(
          onTap: item.onTap,
          borderRadius: BorderRadius.circular(16),
          child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
            Container(
              width: 52,
              height: 30,
              decoration: BoxDecoration(color: item.selected ? c.primary : null, borderRadius: BorderRadius.circular(15)),
              child: Icon(item.icon, size: 22, color: item.selected ? c.activeIcon : c.muted),
            ),
            const SizedBox(height: 3),
            Flexible(child: FittedBox(fit: BoxFit.scaleDown, child: Text(tr(item.label), style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: item.selected ? c.tone(Tone.primary).text : c.muted)))),
          ]),
        ),
      );

  /// One dot per feature. The two that are in view are longer.
  Widget _dots(AppColors c) => ExcludeSemantics(
        child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          for (var i = 0; i < _count; i++)
            Builder(builder: (_) {
              final double d = (i - _position.value) % _count;
              final double near = max(0.0, 1 - min(min(d, _count - d), (d - 1).abs()));
              return Container(
                width: 5 + 7 * near,
                height: 5,
                margin: const EdgeInsets.symmetric(horizontal: 2),
                decoration: BoxDecoration(color: Color.lerp(c.muted.withValues(alpha: .35), Brand.gold, near), borderRadius: BorderRadius.circular(3)),
              );
            }),
        ]),
      );
}
