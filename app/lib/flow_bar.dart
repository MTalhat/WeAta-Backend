import 'dart:math';

import 'package:flutter/material.dart';

import 'ui.dart';

typedef FlowItem = ({String label, IconData icon, bool selected, VoidCallback onTap});

/// Bottom bar with three places: [home] stays fixed in the center while [others]
/// flow smoothly around it and switch tabs immediately on swipe or arrow tap.
class FlowBar extends StatefulWidget {
  const FlowBar({super.key, required this.home, required this.others});
  final FlowItem home;
  final List<FlowItem> others;

  @override
  State<FlowBar> createState() => _FlowBarState();
}

class _FlowBarState extends State<FlowBar> with SingleTickerProviderStateMixin {
  static const _arrow = 28.0, _height = 56.0;

  /// Continuous ring index of the feature in the left slot; right slot is `_pos + 1`.
  late final _pos = AnimationController.unbounded(vsync: this);
  double _slot = 100;
  double _dragDx = 0;

  int get _count => widget.others.length;
  int get _selected => widget.others.indexWhere((x) => x.selected);

  int _mod(int i) => _count == 0 ? 0 : ((i % _count) + _count) % _count;

  /// Shortest signed delta from [from] to ring index [target].
  double _shortestTo(double from, int target) {
    final cur = from % _count;
    var diff = target - cur;
    if (diff > _count / 2) diff -= _count;
    if (diff < -_count / 2) diff += _count;
    return from + diff;
  }

  @override
  void initState() {
    super.initState();
    if (_selected > 1) _pos.value = _selected.toDouble();
  }

  @override
  void didUpdateWidget(FlowBar old) {
    super.didUpdateWidget(old);
    final sel = _selected;
    if (sel < 0 || _count == 0) return;
    final left = _mod(_pos.value.round());
    final right = _mod(left + 1);
    if (sel != left && sel != right) {
      _slideTo(_shortestTo(_pos.value, sel));
    }
  }

  @override
  void dispose() {
    _pos.dispose();
    super.dispose();
  }

  void _slideTo(double goal) => _pos.animateTo(
        goal,
        duration: const Duration(milliseconds: 240),
        curve: Curves.easeOutCubic,
      );

  /// Steps the ring by [delta] (+1 next / -1 previous) and switches to that feature.
  void _switchBy(int delta) {
    if (_count == 0) return;
    final base = _pos.value.round();
    final nextSlot = base + delta;
    final targetIdx = _selected < 0
        ? _mod(delta > 0 ? nextSlot : base - 1)
        : _mod(_selected + delta);
    // Keep target visible on screen: advance ring by delta so arrows & swipes always move slots.
    final goalLeft = _mod(nextSlot) == targetIdx || _mod(nextSlot + 1) == targetIdx
        ? nextSlot.toDouble()
        : _shortestTo(_pos.value, targetIdx);
    _slideTo(goalLeft);
    widget.others[targetIdx].onTap();
  }

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    return SafeArea(
      top: false,
      child: Container(
        margin: const EdgeInsets.fromLTRB(12, 4, 12, 10),
        padding: const EdgeInsets.fromLTRB(4, 6, 4, 6),
        decoration: BoxDecoration(
          color: c.surface,
          borderRadius: BorderRadius.circular(28),
          border: Border.all(color: c.line),
          boxShadow: c.cardShadow,
        ),
        child: AnimatedBuilder(
          animation: _pos,
          builder: (context, _) => Column(mainAxisSize: MainAxisSize.min, children: [
            SizedBox(
              height: _height,
              child: Row(children: [
                _arrowButton(c, Icons.chevron_left, 'Previous features', () => _switchBy(-1)),
                Expanded(
                  child: LayoutBuilder(builder: (context, box) {
                    _slot = box.maxWidth / 3;
                    return GestureDetector(
                      behavior: HitTestBehavior.opaque,
                      onHorizontalDragStart: (_) {
                        _dragDx = 0;
                        _pos.stop();
                      },
                      onHorizontalDragUpdate: (d) {
                        _dragDx += d.delta.dx;
                        if (_slot > 0) _pos.value -= d.delta.dx / _slot;
                      },
                      onHorizontalDragEnd: (d) {
                        final v = d.primaryVelocity ?? 0;
                        var steps = _slot > 0 ? (-_dragDx / _slot).round() : 0;
                        if (steps == 0) {
                          if (v < -140 || _dragDx < -22) {
                            steps = 1;
                          } else if (v > 140 || _dragDx > 22) {
                            steps = -1;
                          }
                        }
                        if (steps != 0) {
                          // Switch relative to current drag landing slot.
                          final landed = _pos.value.round();
                          final target = _selected < 0
                              ? _mod(landed)
                              : _mod(_selected + steps);
                          final goal = _mod(landed) == target || _mod(landed + 1) == target
                              ? landed.toDouble()
                              : _shortestTo(_pos.value, target);
                          _slideTo(goal);
                          widget.others[target].onTap();
                        } else {
                          _slideTo(_pos.value.roundToDouble());
                        }
                      },
                      child: _track(c),
                    );
                  }),
                ),
                _arrowButton(c, Icons.chevron_right, 'More features', () => _switchBy(1)),
              ]),
            ),
            if (_count > 2) ...[
              const SizedBox(height: 4),
              _dots(c),
            ],
          ]),
        ),
      ),
    );
  }

  Widget _arrowButton(AppColors c, IconData icon, String tip, VoidCallback onTap) => Tooltip(
        message: tr(tip),
        child: InkResponse(
          onTap: onTap,
          radius: 18,
          child: SizedBox(width: _arrow, height: _height, child: Icon(icon, size: 20, color: c.muted)),
        ),
      );

  /// Maps ring coordinate [x] (0 = left slot, 1 = right slot) to pixel offset, skipping the center slot.
  double _xFor(double slotCoord) {
    if (slotCoord <= 0) return slotCoord * _slot;
    if (slotCoord <= 1) return slotCoord * 2 * _slot;
    return (slotCoord + 1) * _slot;
  }

  Widget _track(AppColors c) {
    final pos = _pos.value;
    final base = pos.floor();
    final frac = pos - base;
    // Render only the slots currently visible (2 at rest, 3 while sliding).
    final offsets = frac.abs() < 0.001 ? const [0, 1] : const [0, 1, 2];
    return ClipRect(
      child: Stack(children: [
        for (final k in offsets)
          Positioned(
            left: _xFor(k - frac),
            width: _slot,
            top: 0,
            bottom: 0,
            child: _place(c, widget.others[_mod(base + k)]),
          ),
        Positioned(
          left: _slot,
          width: _slot,
          top: 0,
          bottom: 0,
          child: ColoredBox(color: c.surface, child: _place(c, widget.home)),
        ),
      ]),
    );
  }

  Widget _place(AppColors c, FlowItem item) => Semantics(
        selected: item.selected,
        button: true,
        child: InkWell(
          onTap: item.onTap,
          borderRadius: BorderRadius.circular(16),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 2),
            child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
              AnimatedContainer(
                duration: const Duration(milliseconds: 180),
                width: 48,
                height: 28,
                decoration: BoxDecoration(
                  color: item.selected ? c.primary : null,
                  borderRadius: BorderRadius.circular(14),
                ),
                child: Icon(item.icon, size: 20, color: item.selected ? c.activeIcon : c.muted),
              ),
              const SizedBox(height: 3),
              Flexible(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(
                    tr(item.label),
                    maxLines: 1,
                    softWrap: false,
                    style: TextStyle(
                      fontSize: 11.5,
                      fontWeight: item.selected ? FontWeight.w700 : FontWeight.w500,
                      color: item.selected ? c.tone(Tone.primary).text : c.muted,
                    ),
                  ),
                ),
              ),
            ]),
          ),
        ),
      );

  Widget _dots(AppColors c) {
    final pos = ((_pos.value % _count) + _count) % _count;
    final sel = _selected;
    return ExcludeSemantics(
      child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
        for (var i = 0; i < _count; i++)
          Builder(builder: (_) {
            final double d = (i - pos) % _count;
            final double near = max(0.0, 1.0 - min(min(d, _count - d), (d - 1.0).abs()));
            final isSel = i == sel;
            return AnimatedContainer(
              duration: const Duration(milliseconds: 180),
              width: isSel ? 14.0 : (5.0 + 5.0 * near),
              height: 4,
              margin: const EdgeInsets.symmetric(horizontal: 2),
              decoration: BoxDecoration(
                color: isSel ? Brand.gold : Color.lerp(c.muted.withValues(alpha: .28), c.muted.withValues(alpha: .65), near),
                borderRadius: BorderRadius.circular(2),
              ),
            );
          }),
      ]),
    );
  }
}
