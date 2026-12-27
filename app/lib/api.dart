import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:http/http.dart' as http;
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
  ApiError(this.message);
  final String message;
  @override
  String toString() => message;
}

/// Replaced in tests.
http.Client httpClient = http.Client();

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
  throw ApiError(detail is String ? detail : 'The server could not do that (${r.statusCode}).');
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

/// The local model can take up to two minutes (LLM_TIMEOUT in llm.py).
const _slow = Duration(seconds: 130);

Future<Json> api(String path, {String method = 'GET', Object? body, Map<String, String>? headers, bool usesModel = false}) {
  return _guard(() async {
    final request = http.Request(method, _uri(path));
    if (headers != null) request.headers.addAll(headers);
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }
    return http.Response.fromStream(await httpClient.send(request));
  }, usesModel ? _slow : _quick);
}

Future<Json> apiForm(String path, Map<String, String> fields, {Uint8List? image, Map<String, String>? headers}) {
  return _guard(() async {
    final request = http.MultipartRequest('POST', _uri(path))..fields.addAll(fields);
    if (headers != null) request.headers.addAll(headers);
    if (image != null) request.files.add(http.MultipartFile.fromBytes('image', image, filename: 'photo.jpg'));
    return http.Response.fromStream(await httpClient.send(request));
  }, _slow);
}

/// Temporary identity until the shared campus login exists: a random id kept on this phone.
Future<Map<String, String>> asMe() async {
  final prefs = await SharedPreferences.getInstance();
  var id = prefs.getString('weata-user-id');
  if (id == null) {
    final random = Random.secure();
    id = List.generate(16, (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
    await prefs.setString('weata-user-id', id);
  }
  return {'X-User-Id': id};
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
