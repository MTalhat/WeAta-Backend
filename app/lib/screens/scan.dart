import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../api.dart';
import '../ui.dart';

/// Opens the camera and returns the scanned desk, or null. Replaced in tests.
Future<SeatQr?> Function(BuildContext context, {String? expected}) scanSeat = _openScanner;

Future<SeatQr?> _openScanner(BuildContext context, {String? expected}) =>
    Navigator.of(context).push(MaterialPageRoute<SeatQr>(builder: (_) => _ScanPage(expected)));

class _ScanPage extends StatefulWidget {
  const _ScanPage(this.expected);
  final String? expected;

  @override
  State<_ScanPage> createState() => _ScanPageState();
}

class _ScanPageState extends State<_ScanPage> {
  bool done = false;
  String? problem;

  void found(BarcodeCapture capture) {
    if (done) return;
    for (final text in capture.barcodes.map((b) => b.rawValue).nonNulls) {
      final seat = parseSeatQr(text);
      if (seat != null && (widget.expected == null || seat.table == widget.expected)) {
        done = true;
        return Navigator.pop(context, seat);
      }
      final next = seat == null ? 'This is not a WeATA desk QR.' : 'This is ${seat.table}. Scan the QR on ${widget.expected}.';
      if (next != problem) setState(() => problem = next);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(backgroundColor: bg, title: Text(widget.expected == null ? 'Scan desk QR' : 'Scan ${widget.expected}', style: const TextStyle(fontSize: 17))),
        body: Column(children: [
          Expanded(
            child: MobileScanner(
              onDetect: found,
              errorBuilder: (_, e) => Center(
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Notice(e.errorCode == MobileScannerErrorCode.permissionDenied ? 'Camera access is off. Allow it for WeATA in the phone settings.' : 'The camera could not be opened.', color: rose),
                ),
              ),
            ),
          ),
          SafeArea(
            top: false,
            child: Padding(padding: const EdgeInsets.all(16), child: problem == null ? small('Point the camera at the QR sticker on the desk.') : Notice(problem!, color: amber)),
          ),
        ]),
      );
}
