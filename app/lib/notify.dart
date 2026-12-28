import 'package:flutter/services.dart';

import 'l10n.dart';

/// Native Android heads-up notifications & Pomodoro timer alarm.
/// Silently no-ops on platforms/tests where the MethodChannel isn't registered.
class AppNotify {
  static const _ch = MethodChannel('com.weata.weata/notify');

  /// Currently open Lost & Found P2P chat match id (suppresses duplicate banner).
  int? activeLfChatMatchId;

  Future<void> requestPermission() async {
    try {
      await _ch.invokeMethod('requestPermission');
    } on MissingPluginException {
      // widget tests / non-Android
    } on PlatformException {
      // ignored
    }
  }

  Future<void> show({
    required int id,
    required String title,
    required String body,
    bool alarm = false,
  }) async {
    try {
      await _ch.invokeMethod('show', {
        'id': id,
        'title': tr(title),
        'body': tr(body),
        'alarm': alarm,
      });
    } on MissingPluginException {
      // widget tests / non-Android
    } on PlatformException {
      // ignored
    }
  }

  Future<void> schedulePomodoro(Duration delay, String tableLabel) async {
    if (delay <= Duration.zero) return;
    try {
      await _ch.invokeMethod('schedulePomodoro', {
        'delayMs': delay.inMilliseconds,
        'title': tr('Focus session complete!'),
        'body': tr('Your timer at $tableLabel finished. Take a break or wrap up.'),
      });
    } on MissingPluginException {
      // widget tests / non-Android
    } on PlatformException {
      // ignored
    }
  }

  Future<void> cancelPomodoro() async {
    try {
      await _ch.invokeMethod('cancelPomodoro');
    } on MissingPluginException {
      // widget tests / non-Android
    } on PlatformException {
      // ignored
    }
  }
}

final notify = AppNotify();
