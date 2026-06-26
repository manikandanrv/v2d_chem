// Phase MMI-MOBILE — typed bindings for the V2D-MMI scan +
// voice + batch endpoints.
//
// Kept thin: the wire shape mirrors the FastAPI request bodies
// exactly so the offline queue can serialize a row by JSON-
// encoding the same map it would post directly.
//
// All calls go through V2dApi.post / .get so the auth + retry
// + error-envelope interceptors apply uniformly.

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/v2d_api.dart';

class ScanApi {
  ScanApi(this._api);
  final V2dApi _api;

  // --- resolve ----------------------------------------------------

  Future<Map<String, dynamic>> resolve(String code) {
    return _api.post('/inventory/scan/resolve', body: {
      'code': code.trim().toUpperCase(),
    });
  }

  // --- receive / issue / count (single-call) ----------------------

  Future<Map<String, dynamic>> receive(Map<String, dynamic> body) =>
      _api.post('/inventory/scan/receive', body: body);

  Future<Map<String, dynamic>> issue(Map<String, dynamic> body) =>
      _api.post('/inventory/scan/issue', body: body);

  Future<Map<String, dynamic>> count(Map<String, dynamic> body) =>
      _api.post('/inventory/scan/count', body: body);

  // --- voice ------------------------------------------------------

  Future<Map<String, dynamic>> voiceParse(String transcript, {String? locale}) =>
      _api.post('/inventory/voice/parse', body: {
        'transcript': transcript,
        if (locale != null) 'locale': locale,
      });

  Future<Map<String, dynamic>> voiceExecute(String action, Map<String, dynamic> parameters) =>
      _api.post('/inventory/voice/execute', body: {
        'action': action,
        'parameters': parameters,
      });

  // --- batch drain (offline queue) --------------------------------
  //
  // Posted as a List body. Each entry must carry an `idempotency_key`
  // unique within the tenant for 24 h; replays return the cached
  // response. We sidestep V2dApi.post because the body is a list
  // (not a map) — we want the same auth / retry / envelope
  // interceptors though.

  Future<List<dynamic>> drainBatch(List<Map<String, dynamic>> items) async {
    final r = await _api.dio.post<Map<String, dynamic>>(
      '/inventory/scan/batch',
      data: items,
    );
    return (r.data?['results'] as List?) ?? const [];
  }
}

final scanApiProvider = Provider<ScanApi>((ref) {
  return ScanApi(ref.watch(v2dApiProvider));
});
