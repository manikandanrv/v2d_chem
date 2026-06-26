import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:record/record.dart' as rec;

/// Wraps `package:record` so the rest of the capture screen doesn't
/// have to know recorder lifecycles. Each session:
///   1. Asks for the mic permission if not yet granted.
///   2. Starts an AAC-LC recording into the app cache directory.
///   3. Awaits the caller's stop signal (`stop()`).
///   4. Returns the file path + base64-encoded bytes ready to POST to
///      `/ai/transcribe` (the audio_b64 path).
///
/// We intentionally avoid streaming uploads in v1 — the operator's
/// utterance is short (a few seconds), and base64 keeps the
/// surface uniform with the rest of the JSON-only API contract.
class AudioRecorder {
  AudioRecorder() : _recorder = rec.AudioRecorder();

  final rec.AudioRecorder _recorder;

  Future<bool> requestPermission() async {
    final status = await Permission.microphone.request();
    return status.isGranted;
  }

  Future<String> _newFilePath() async {
    final dir = await getTemporaryDirectory();
    final name = 'v2d_${DateTime.now().millisecondsSinceEpoch}.m4a';
    return p.join(dir.path, name);
  }

  Future<void> start() async {
    final path = await _newFilePath();
    await _recorder.start(
      const rec.RecordConfig(
        encoder: rec.AudioEncoder.aacLc,
        bitRate: 64000,
        sampleRate: 16000,
        numChannels: 1,
      ),
      path: path,
    );
  }

  Future<RecordedAudio?> stop() async {
    final path = await _recorder.stop();
    if (path == null) return null;
    final file = File(path);
    if (!await file.exists()) return null;
    final bytes = await file.readAsBytes();
    return RecordedAudio(path: path, bytes: bytes, mimeType: 'audio/m4a');
  }

  Future<void> dispose() async {
    try {
      await _recorder.stop();
    } catch (_) {
      // best-effort cleanup
    }
    await _recorder.dispose();
  }
}

class RecordedAudio {
  RecordedAudio({required this.path, required this.bytes, required this.mimeType});

  final String path;
  final List<int> bytes;
  final String mimeType;

  String toBase64() => base64Encode(bytes);
}
