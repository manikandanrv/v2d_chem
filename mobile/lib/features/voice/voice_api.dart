// Phase MMI-VOICE2 — typed bindings for the v2 voice endpoints.
//
// /inventory/voice/parse  — rule-based parser (English + Tamil).
// /inventory/voice/execute — dispatches to receive / issue /
//                            count / issue_to_kitchen.
//
// Kept thin: the JSON shapes mirror the FastAPI schemas exactly.

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/v2d_api.dart';

class VoiceApi {
  VoiceApi(this._api);
  final V2dApi _api;

  /// Parse a transcript. ``defaults`` lets the caller pre-fill
  /// location / lot / destination so the spoken command can omit
  /// them ("100 kg rice வாங்கு" works when defaults are set).
  Future<ParsedAction> parse(
    String transcript, {
    String locale = 'en',
    Map<String, dynamic> defaults = const {},
  }) async {
    final r = await _api.post('/inventory/voice/parse', body: {
      'transcript': transcript,
      'locale': locale,
      'defaults': defaults,
    });
    return ParsedAction.fromJson(r);
  }

  /// Execute a confirmed action. Returns the executor's raw
  /// response — varies by action (receive returns txn ids; issue
  /// returns the updated MR; issue_to_kitchen returns the issued
  /// list).
  Future<Map<String, dynamic>> execute({
    required String action,
    required Map<String, dynamic> parameters,
  }) {
    return _api.post('/inventory/voice/execute', body: {
      'action': action,
      'parameters': parameters,
    });
  }
}


class ParsedAction {
  ParsedAction({
    required this.transcript,
    required this.action,
    required this.confidence,
    required this.parameters,
    required this.needs,
    required this.defaultsApplied,
    this.error,
  });

  final String transcript;
  /// ``receive`` | ``issue`` | ``issue_to_kitchen`` | ``count`` |
  /// ``null`` (couldn't parse).
  final String? action;
  final double confidence;
  final Map<String, dynamic> parameters;
  final List<String> needs;
  final Map<String, dynamic> defaultsApplied;
  final String? error;

  bool get ok => action != null && needs.isEmpty;

  factory ParsedAction.fromJson(Map<String, dynamic> j) => ParsedAction(
        transcript: j['transcript'] as String? ?? '',
        action: j['action'] as String?,
        confidence: (j['confidence'] as num?)?.toDouble() ?? 0.0,
        parameters: Map<String, dynamic>.from(j['parameters'] as Map? ?? {}),
        needs: List<String>.from(j['needs'] as List? ?? const []),
        defaultsApplied:
            Map<String, dynamic>.from(j['defaults_applied'] as Map? ?? {}),
        error: j['error'] as String?,
      );
}


final voiceApiProvider = Provider<VoiceApi>((ref) {
  return VoiceApi(ref.watch(v2dApiProvider));
});
