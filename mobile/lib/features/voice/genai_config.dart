// Phase MMI-VOICE4 — Gemini config for the direct-from-handset voice
// parser.
//
// The server vends its Gemini API key + model id from `.env` via
// `GET /inventory/voice/genai-config` (operator-authenticated). We
// fetch it on operator login and on demand from the Settings
// "Refresh AI key" button, and stash it in secure storage so the
// voice screen can call Gemini directly without a round-trip each
// time.

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/v2d_api.dart';
import '../../auth/secure_store.dart';

class GeminiConfig {
  const GeminiConfig({required this.apiKey, required this.model});
  final String? apiKey;
  final String model;

  bool get configured => apiKey != null && apiKey!.isNotEmpty;

  static const fallbackModel = 'gemini-3.1-flash-lite';
}

/// Loads + persists the Gemini config. Fetching is best-effort: a
/// failure (offline, server has no key) leaves any previously-stored
/// key untouched and surfaces ``configured=false`` only when nothing
/// is stored.
class GeminiConfigService {
  GeminiConfigService(this._api, this._store);
  final V2dApi _api;
  final V2dSecureStore _store;

  /// Pull the latest key/model from the server and persist it. Returns
  /// the resulting config. On HTTP error, falls back to whatever is in
  /// secure storage (so a transient failure doesn't wipe a good key).
  Future<GeminiConfig> refresh() async {
    try {
      final r = await _api.get('/inventory/voice/genai-config');
      final configured = r['configured'] == true;
      final key = r['api_key'] as String?;
      final model = (r['model'] as String?) ?? GeminiConfig.fallbackModel;
      await _store.writeGeminiModel(model);
      if (configured && key != null && key.isNotEmpty) {
        await _store.writeGeminiKey(key);
        return GeminiConfig(apiKey: key, model: model);
      }
      // Server has no key configured — clear any stale local key.
      await _store.writeGeminiKey(null);
      return GeminiConfig(apiKey: null, model: model);
    } catch (_) {
      return load();
    }
  }

  /// Read the persisted config without hitting the network.
  Future<GeminiConfig> load() async {
    final key = await _store.readGeminiKey();
    final model = await _store.readGeminiModel() ?? GeminiConfig.fallbackModel;
    return GeminiConfig(apiKey: key, model: model);
  }
}

final geminiConfigServiceProvider = Provider<GeminiConfigService>((ref) {
  return GeminiConfigService(
    ref.watch(v2dApiProvider),
    ref.watch(v2dSecureStoreProvider),
  );
});

/// The current persisted Gemini config, used by the voice screen and
/// the Settings "AI" section. Refreshed via
/// ``ref.invalidate(geminiConfigProvider)`` after a server refresh.
final geminiConfigProvider = FutureProvider<GeminiConfig>((ref) {
  return ref.watch(geminiConfigServiceProvider).load();
});
