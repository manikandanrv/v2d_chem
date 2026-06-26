import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../../api/v2d_api.dart';
import '../../auth/auth_controller.dart';
import '../../i18n/app_localizations.dart';
import '../../i18n/error_translator.dart';
import '../../i18n/locale_controller.dart';
import '../../offline/capture_queue.dart';
import '../../theme/v2d_theme.dart';
import '../picker/station_picker.dart';
import 'audio_recorder.dart';

/// Three-tab capture surface: Voice / QR / Vision. Each posts to the
/// matching `/mes/capture/*` endpoint, gets back a HITL confirmation
/// payload, and shows the operator a confirm card. On confirm we
/// POST `/ai/confirm`. The voice tab is the v1 happy path; QR
/// shortcuts to the same flow with a scanned string in place of a
/// transcript; vision posts an `image_ref` placeholder until the
/// real upload pipeline lands in 3c+.
class CaptureScreen extends ConsumerStatefulWidget {
  const CaptureScreen({super.key, required this.workCenter});

  final WorkCenter workCenter;

  @override
  ConsumerState<CaptureScreen> createState() => _CaptureScreenState();
}

class _CaptureScreenState extends ConsumerState<CaptureScreen> with SingleTickerProviderStateMixin {
  late final TabController _tab = TabController(length: 3, vsync: this);

  @override
  void dispose() {
    _tab.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.workCenter.name),
        actions: [
          IconButton(
            icon: const Icon(Icons.logout),
            onPressed: () => ref.read(v2dAuthProvider.notifier).signOut(),
            tooltip: l.logout,
          ),
        ],
        bottom: TabBar(
          controller: _tab,
          tabs: [
            Tab(icon: const Icon(Icons.mic), text: l.captureVoice),
            Tab(icon: const Icon(Icons.qr_code_scanner), text: l.captureQr),
            Tab(icon: const Icon(Icons.photo_camera), text: l.captureVision),
          ],
        ),
      ),
      body: TabBarView(
        controller: _tab,
        children: [
          _VoiceTab(workCenter: widget.workCenter),
          _QrTab(workCenter: widget.workCenter),
          _VisionTab(workCenter: widget.workCenter),
        ],
      ),
    );
  }
}

class _VoiceTab extends ConsumerStatefulWidget {
  const _VoiceTab({required this.workCenter});

  final WorkCenter workCenter;

  @override
  ConsumerState<_VoiceTab> createState() => _VoiceTabState();
}

/// Press-and-hold to record. On release we POST the base64 audio to
/// `/ai/transcribe` (server-side Gemini transcribe; falls back to a
/// deterministic stub when no API key is configured) and forward the
/// resulting text to `/mes/capture/voice`. The operator can edit the
/// transcript before confirming — semi-literate users sometimes want
/// to nudge a stray word without re-recording.
class _VoiceTabState extends ConsumerState<_VoiceTab> {
  final _recorder = AudioRecorder();
  final _transcriptCtrl = TextEditingController();
  bool _recording = false;
  bool _busy = false;
  String? _statusKey;

  @override
  void dispose() {
    _transcriptCtrl.dispose();
    unawaited(_recorder.dispose());
    super.dispose();
  }

  Future<void> _onPressStart() async {
    if (_busy) return;
    final ok = await _recorder.requestPermission();
    if (!ok) {
      setState(() => _statusKey = 'errorUnknown');
      return;
    }
    await _recorder.start();
    setState(() {
      _recording = true;
      _statusKey = null;
    });
  }

  Future<void> _onPressEnd() async {
    if (!_recording) return;
    setState(() {
      _recording = false;
      _busy = true;
    });
    try {
      final captured = await _recorder.stop();
      if (captured == null) return;
      final api = ref.read(v2dApiProvider);
      final locale = ref.read(localeProvider).languageCode;
      final tr = await api.post('/ai/transcribe', body: {
        'audio_b64': captured.toBase64(),
        'audio_mime_type': captured.mimeType,
        'locale': locale,
      });
      final text = (tr['text'] as String? ?? '').trim();
      _transcriptCtrl.text = text;
    } on DioException catch (e) {
      final inner = e.error;
      setState(() => _statusKey = inner is ApiError ? inner.errorCode : 'unknown.error');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _onSend() async {
    final text = _transcriptCtrl.text.trim();
    if (text.isEmpty) return;
    await _send(context, ref, widget.workCenter, text);
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final translate = errorTranslator(context);
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          GestureDetector(
            onLongPressStart: (_) => _onPressStart(),
            onLongPressEnd: (_) => _onPressEnd(),
            child: Container(
              height: 140,
              decoration: BoxDecoration(
                color: _recording ? V2dColors.danger : V2dColors.brand,
                borderRadius: BorderRadius.circular(14),
              ),
              child: Center(
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Icon(_recording ? Icons.mic : Icons.mic_none, size: 48, color: Colors.white),
                    const SizedBox(height: 6),
                    Text(
                      _recording ? l.captureVoiceReleased : l.captureVoiceTap,
                      style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600),
                    ),
                  ],
                ),
              ),
            ),
          ),
          const SizedBox(height: 16),
          if (_busy) const LinearProgressIndicator(),
          if (_statusKey != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(translate(_statusKey!), style: const TextStyle(color: V2dColors.danger)),
            ),
          const SizedBox(height: 12),
          TextField(
            controller: _transcriptCtrl,
            maxLines: 3,
            decoration: const InputDecoration(),
          ),
          const SizedBox(height: 12),
          ElevatedButton.icon(
            icon: const Icon(Icons.send),
            label: Text(l.captureConfirmYes),
            onPressed: _busy ? null : _onSend,
          ),
        ],
      ),
    );
  }
}

Future<void> _send(BuildContext context, WidgetRef ref, WorkCenter wc, String audioText) async {
  if (audioText.trim().isEmpty) return;
  final api = ref.read(v2dApiProvider);
  try {
    final resp = await api.post('/mes/capture/voice', body: {
      'audio_text': audioText.trim(),
      'work_center_id': wc.id,
    });
    if (!context.mounted) return;
    await _showConfirmDialog(context, ref, resp);
  } on DioException catch (e) {
    final inner = e.error;
    final code = inner is ApiError ? inner.errorCode : 'unknown.error';
    if (!context.mounted) return;
    ScaffoldMessenger.of(context)
      ..clearSnackBars()
      ..showSnackBar(SnackBar(content: Text(errorTranslator(context)(code))));
  }
}

class _QrTab extends ConsumerStatefulWidget {
  const _QrTab({required this.workCenter});

  final WorkCenter workCenter;

  @override
  ConsumerState<_QrTab> createState() => _QrTabState();
}

class _QrTabState extends ConsumerState<_QrTab> {
  bool _busy = false;

  Future<void> _onScan(String raw) async {
    if (_busy) return;
    setState(() => _busy = true);
    final api = ref.read(v2dApiProvider);
    try {
      final resp = await api.post('/mes/capture/qr', body: {
        'raw_qr': raw,
        'work_center_id': widget.workCenter.id,
      });
      if (!mounted) return;
      await _showConfirmDialog(context, ref, resp);
    } on DioException catch (e) {
      final inner = e.error;
      final code = inner is ApiError ? inner.errorCode : 'unknown.error';
      if (!mounted) return;
      ScaffoldMessenger.of(context)
        ..clearSnackBars()
        ..showSnackBar(SnackBar(content: Text(errorTranslator(context)(code))));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return MobileScanner(
      onDetect: (capture) {
        final raw = capture.barcodes.firstOrNull?.rawValue;
        if (raw != null) _onScan(raw);
      },
    );
  }
}

class _VisionTab extends ConsumerWidget {
  const _VisionTab({required this.workCenter});

  final WorkCenter workCenter;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final l = AppLocalizations.of(context);
    // Photo upload is not wired in this scaffold — reports "defect"
    // with a placeholder image_ref so the HITL gate is exercised.
    // Phase 3c+ replaces this with a `camera`-driven preview + S3
    // upload + Gemini multi-modal classify.
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            const Icon(Icons.photo_camera, size: 64, color: V2dColors.brand),
            const SizedBox(height: 12),
            Text(l.captureVision, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600)),
            const SizedBox(height: 16),
            ElevatedButton(
              onPressed: () async {
                final api = ref.read(v2dApiProvider);
                final resp = await api.post('/mes/capture/vision', body: {
                  'image_ref': 'placeholder://pending-upload',
                  'hint': 'defect',
                  'extracted_text': '',
                  'work_center_id': workCenter.id,
                });
                if (!context.mounted) return;
                await _showConfirmDialog(context, ref, resp);
              },
              child: Text(l.captureVision),
            ),
          ],
        ),
      ),
    );
  }
}

Future<void> _showConfirmDialog(BuildContext context, WidgetRef ref, Map<String, dynamic> capture) async {
  final l = AppLocalizations.of(context);
  final intentId = capture['intent_id'];
  final token = capture['confirmation_token'];
  if (intentId == null || token == null) {
    // FAILED captures (e.g. unresolved QR) come back without an intent.
    ScaffoldMessenger.of(context)
      ..clearSnackBars()
      ..showSnackBar(SnackBar(content: Text(l.captureFailed)));
    return;
  }
  final ok = await showDialog<bool>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text(l.captureConfirmTitle),
      content: Text('${capture['intent_kind']} · ${capture['parameters']}'),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(ctx).pop(false),
          child: Text(l.captureConfirmNo),
        ),
        ElevatedButton(
          onPressed: () => Navigator.of(ctx).pop(true),
          child: Text(l.captureConfirmYes),
        ),
      ],
    ),
  );
  if (ok != true) return;
  final queue = ref.read(captureQueueProvider);
  final flushed = await queue.postOrEnqueue('/ai/confirm', {
    'intent_id': intentId,
    'confirmation_token': token,
  });
  if (!context.mounted) return;
  ScaffoldMessenger.of(context)
    ..clearSnackBars()
    ..showSnackBar(SnackBar(content: Text(flushed ? l.captureSent : l.offlineQueued)));
}
