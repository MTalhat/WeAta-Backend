import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';

import '../api.dart';
import '../ui.dart';

/// A point on campus and the closest known place.
typedef Spot = ({LatLng point, String place});

/// Map pictures. Replaced in tests.
TileProvider Function() mapTiles = () => NetworkTileProvider(silenceExceptions: true);

Json? _campus;

/// Opens the campus map. Returns the chosen point, or null when closed.
Future<Spot?> pickSpot(BuildContext context, {LatLng? start}) async {
  final campus = _campus ??= await api('/api/complaints/places');
  if (!context.mounted) return null;
  return Navigator.of(context).push(MaterialPageRoute<Spot>(builder: (_) => _MapPage(campus: campus, start: start)));
}

/// Shows a saved point without letting it change.
Future<void> showSpot(BuildContext context, LatLng point, String place) =>
    Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => _MapPage(start: point, title: place)));

class _MapPage extends StatefulWidget {
  const _MapPage({this.campus, this.start, this.title});
  final Json? campus; // null: view only
  final LatLng? start;
  final String? title;

  @override
  State<_MapPage> createState() => _MapPageState();
}

class _MapPageState extends State<_MapPage> {
  final map = MapController();
  late LatLng? point = widget.start;
  late final places = listOf(widget.campus?['places']);
  late final LatLngBounds? bounds = _bounds(widget.campus?['bounds']);
  bool outside = false;

  static LatLngBounds? _bounds(dynamic b) =>
      b == null ? null : LatLngBounds(LatLng((b['south'] as num).toDouble(), (b['west'] as num).toDouble()), LatLng((b['north'] as num).toDouble(), (b['east'] as num).toDouble()));

  static LatLng _at(Json p) => LatLng((p['lat'] as num).toDouble(), (p['lng'] as num).toDouble());

  @override
  void dispose() {
    map.dispose();
    super.dispose();
  }

  String nearest(LatLng at) {
    const distance = Distance();
    return '${places.reduce((a, b) => distance(at, _at(a)) <= distance(at, _at(b)) ? a : b)['name']}';
  }

  void choose(LatLng at) => setState(() {
        outside = !bounds!.contains(at);
        if (!outside) point = at;
      });

  void jump(String name) {
    final place = places.where((p) => p['name'] == name).firstOrNull;
    if (place == null) return;
    choose(_at(place));
    map.move(_at(place), 17.5);
  }

  @override
  Widget build(BuildContext context) {
    final at = point, pick = widget.campus != null;
    return Scaffold(
      appBar: AppBar(title: Text(widget.title ?? 'Where is the problem?', style: const TextStyle(fontSize: 17))),
      body: Column(children: [
        if (pick)
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 10),
            child: Pick(value: '', options: {'': 'Go to a building…', for (final p in places) '${p['name']}': '${p['name']}'}, onChanged: jump),
          ),
        Expanded(
          child: FlutterMap(
            mapController: map,
            options: MapOptions(
              initialCenter: at ?? const LatLng(39.9005, 41.2455),
              initialZoom: at == null ? 15.5 : 17.5,
              minZoom: 14,
              maxZoom: 19,
              cameraConstraint: bounds == null ? const CameraConstraint.unconstrained() : CameraConstraint.containCenter(bounds: bounds!),
              interactionOptions: const InteractionOptions(flags: InteractiveFlag.all & ~InteractiveFlag.rotate),
              onTap: pick ? (_, at) => choose(at) : null,
            ),
            children: [
              TileLayer(urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', userAgentPackageName: 'campus_map_app', tileProvider: mapTiles()),
              if (at != null)
                MarkerLayer(markers: [Marker(point: at, width: 44, height: 44, alignment: Alignment.topCenter, child: Icon(Icons.location_on, size: 44, color: AppColors.light.tone(Tone.danger).text))]),
              Align(alignment: Alignment.bottomRight, child: Container(color: context.colors.surface.withValues(alpha: .8), padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3), child: small('© OpenStreetMap contributors'))),
            ],
          ),
        ),
        if (pick)
          SafeArea(
            top: false,
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: spaced([
                if (outside) const Notice('That point is outside the campus.', tone: Tone.warning),
                small(at == null ? 'Tap the map where the problem is.' : 'Near ${nearest(at)}', tone: Tone.neutral),
                Btn('Use this location', at == null ? null : () => Navigator.pop(context, (point: at, place: nearest(at))), icon: Icons.check),
              ], 10)),
            ),
          ),
      ]),
    );
  }
}
