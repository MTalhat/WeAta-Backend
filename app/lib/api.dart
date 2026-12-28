import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// 127.0.0.1 works on a USB phone after `adb reverse tcp:8000 tcp:8000`.
/// Other setups: flutter run --dart-define=API_URL=http://<address>:8000
const apiUrl = String.fromEnvironment('API_URL', defaultValue: 'http://127.0.0.1:8000');

const buildings = ['Central Library', 'Engineering Hall', 'CS Building', 'Student Union', 'North Lawn', 'Innovation Lab'];
const venues = ['Main Dining Hall', 'Engineering Cafe', 'North Bistro'];

typedef Json = Map<String, dynamic>;

List<Json> listOf(dynamic v) => ((v as List?) ?? const []).cast<Json>();

/// SQLite sends booleans as 0/1.
bool truthy(dynamic v) => v == true || (v is num && v != 0);

class ApiError implements Exception {
  ApiError(this.message, [this.status]);
  final String message;
  final int? status;
  @override
  String toString() => message;
}

/// Replaced in tests. The server drops idle connections after 5 s, so never reuse one that old.
http.Client httpClient = IOClient(HttpClient()..idleTimeout = const Duration(seconds: 3));

Uri _uri(String path) => Uri.parse('$apiUrl$path');
String mediaUrl(String path) => '$apiUrl$path';

Json _read(http.Response r) {
  dynamic body;
  try {
    body = jsonDecode(utf8.decode(r.bodyBytes));
  } on FormatException {
    body = null;
  }
  if (r.statusCode >= 200 && r.statusCode < 300 && body is Json) return body;
  final detail = body is Json ? body['detail'] : null;
  throw ApiError(detail is String ? detail : 'The server could not do that (${r.statusCode}).', r.statusCode);
}

Future<Json> _guard(Future<http.Response> Function() send, Duration timeout) async {
  try {
    return _read(await send().timeout(timeout));
  } on TimeoutException {
    throw ApiError('The server took too long. Please try again.');
  } on http.ClientException {
    throw ApiError('Could not reach the server. Is it running?');
  }
}

const _quick = Duration(seconds: 20);

/// Allow extra time for requests that use an AI service.
const _slow = Duration(seconds: 130);

const _personal = ['/api/agent', '/api/clubs', '/api/exam-prep', '/api/today', '/api/curriculum', '/api/study', '/api/overview', '/api/tables', '/api/memory'];

Future<Json> api(String path, {String method = 'GET', Object? body, Map<String, String>? headers, bool usesModel = false}) {
  return _guard(() async {
    final request = http.Request(method, _uri(path));
    // Memberships, approvals and exam practice belong to one student.
    if (_personal.any(path.startsWith)) request.headers.addAll(await asMe());
    if (headers != null) request.headers.addAll(headers);
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }
    return http.Response.fromStream(await httpClient.send(request));
  }, usesModel ? _slow : _quick);
}

/// One JSON object per line, as the server writes them.
Stream<Json> apiLines(String path, Object body) async* {
  try {
    final request = http.Request('POST', _uri(path))
      ..headers['Content-Type'] = 'application/json'
      ..body = jsonEncode(body);
    if (_personal.any(path.startsWith)) request.headers.addAll(await asMe());
    final r = await httpClient.send(request).timeout(_slow);
    if (r.statusCode != 200) _read(await http.Response.fromStream(r)); // throws the server's message
    await for (final line in r.stream.transform(utf8.decoder).transform(const LineSplitter()).timeout(_slow)) {
      if (line.isNotEmpty) yield jsonDecode(line) as Json;
    }
  } on TimeoutException {
    throw ApiError('The server took too long. Please try again.');
  } on http.ClientException {
    throw ApiError('Could not reach the server. Is it running?');
  }
}

Future<Json> apiForm(
  String path,
  Map<String, String> fields, {
  Uint8List? image,
  Uint8List? fileBytes,
  String fileField = 'image',
  String filename = 'photo.jpg',
  Map<String, String>? headers,
}) {
  return _guard(() async {
    final request = http.MultipartRequest('POST', _uri(path))..fields.addAll(fields);
    if (_personal.any(path.startsWith)) request.headers.addAll(await asMe());
    if (headers != null) request.headers.addAll(headers);
    final payload = fileBytes ?? image;
    if (payload != null) {
      request.files.add(http.MultipartFile.fromBytes(fileField, payload, filename: filename));
    }
    return http.Response.fromStream(await httpClient.send(request));
  }, _slow);
}

/// A random id kept on this phone.
Future<String> _savedId(String key) async {
  final prefs = await SharedPreferences.getInstance();
  var id = prefs.getString(key);
  if (id == null) {
    final random = Random.secure();
    id = List.generate(16, (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
    await prefs.setString(key, id);
  }
  return id;
}

/// Temporary identity until the shared campus login exists.
Future<Map<String, String>> asMe() async => {'X-User-Id': await _savedId('weata-user-id')};

/// Lost & Found sends this id to everyone who is connected, so it must not be the user id.
Future<Map<String, String>> asLostFound() async => {'X-User-Id': await _savedId('weata-lost-found-id')};

/// Who gets "seat is free" alerts. The server shows it to every client, so it must not be the user id.
Future<String> watcherId() => _savedId('weata-watcher-id');

/// Proof that this phone opened the desk session. The server returns it once, at check-in.
String _seatKey(String tableId) => 'weata-seat-${tableId.toUpperCase()}';
Future<String?> seatToken(String tableId) async => (await SharedPreferences.getInstance()).getString(_seatKey(tableId));
Future<void> saveSeatToken(String tableId, String token) async => (await SharedPreferences.getInstance()).setString(_seatKey(tableId), token);
Future<void> dropSeatToken(String tableId) async => (await SharedPreferences.getInstance()).remove(_seatKey(tableId));

typedef SeatQr = ({String table, String code});

/// Reads a desk sticker, e.g. `http://192.168.1.5:8000/t/LIB-01?zone=library&code=SECRET`.
SeatQr? parseSeatQr(String text) {
  final uri = Uri.tryParse(text.trim());
  if (uri == null || uri.pathSegments.length != 2 || uri.pathSegments.first != 't') return null;
  final table = uri.pathSegments.last.toUpperCase(), code = uri.queryParameters['code'] ?? '';
  return RegExp(r'^[A-Z0-9-]{1,20}$').hasMatch(table) && code.isNotEmpty ? (table: table, code: code) : null;
}

/// Live events from the server. Replaced in tests.
Stream<Json> Function(String watcher) liveEvents = _socketEvents;

Stream<Json> _socketEvents(String watcher) {
  WebSocket? socket;
  Timer? retry;
  var closed = false;
  late final StreamController<Json> out;
  Future<void> connect() async {
    try {
      final s = await WebSocket.connect('${apiUrl.replaceFirst('http', 'ws')}/ws?user=$watcher').timeout(const Duration(seconds: 10));
      if (closed) {
        await s.close();
        return;
      }
      socket = s..pingInterval = const Duration(seconds: 20);
      await for (final m in s) {
        final event = jsonDecode('$m');
        if (event is Json && !closed) out.add(event);
      }
    } on Exception {
      // Offline or the server restarted: try again below. Screens also refresh on a timer.
    }
    if (!closed) retry = Timer(const Duration(seconds: 3), connect);
  }

  out = StreamController<Json>(
    onListen: connect,
    onCancel: () {
      closed = true;
      retry?.cancel();
      socket?.close();
    },
  );
  return out.stream;
}

String timeAgo(dynamic iso) {
  final time = DateTime.tryParse('$iso');
  if (time == null) return '';
  final s = max(0, DateTime.now().difference(time).inSeconds);
  if (s < 60) return '${s}s ago';
  if (s < 3600) return '${s ~/ 60}m ago';
  if (s < 86400) return '${s ~/ 3600}h ago';
  return '${s ~/ 86400}d ago';
}

String seconds(dynamic ms) => '${((ms as num) / 1000).toStringAsFixed(1)}s';
