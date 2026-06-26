import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Wraps `flutter_secure_storage` so the rest of the app talks in
/// domain terms (sessionToken, deviceToken). The keys are namespaced
/// `v2d.*` to keep tokens partitioned from other apps that share the
/// keychain group on iOS.
class V2dSecureStore {
  V2dSecureStore({FlutterSecureStorage? storage})
      : _storage = storage ??
            const FlutterSecureStorage(
              aOptions: AndroidOptions(encryptedSharedPreferences: true),
              iOptions: IOSOptions(accessibility: KeychainAccessibility.first_unlock),
            );

  final FlutterSecureStorage _storage;

  static const _kSessionToken = 'v2d.session_token';
  static const _kDeviceToken = 'v2d.device_token';
  static const _kDeviceId = 'v2d.device_id';
  // Stable per-handset hardware id, kept SEPARATE from the server's
  // device_id so enrollment can't overwrite it (they used to share a
  // key, which let the hardware id drift into a server UUID).
  static const _kHardwareId = 'v2d.hardware_id';
  static const _kTenantId = 'v2d.tenant_id';
  static const _kUserId = 'v2d.user_id';
  static const _kApiBaseUrl = 'v2d.api_base_url';
  static const _kGeminiKey = 'v2d.gemini_api_key';
  static const _kGeminiModel = 'v2d.gemini_model';
  // Operator-chosen voice-command defaults (plant / warehouse / location
  // / lot / destination codes), persisted so a saved selection survives.
  static const _kVoiceDefaults = 'v2d.voice_defaults';

  Future<String?> readSessionToken() => _storage.read(key: _kSessionToken);
  Future<void> writeSessionToken(String? value) =>
      value == null ? _storage.delete(key: _kSessionToken) : _storage.write(key: _kSessionToken, value: value);

  Future<String?> readDeviceToken() => _storage.read(key: _kDeviceToken);
  Future<void> writeDeviceToken(String? value) =>
      value == null ? _storage.delete(key: _kDeviceToken) : _storage.write(key: _kDeviceToken, value: value);

  Future<String?> readDeviceId() => _storage.read(key: _kDeviceId);
  Future<void> writeDeviceId(String? value) =>
      value == null ? _storage.delete(key: _kDeviceId) : _storage.write(key: _kDeviceId, value: value);

  Future<String?> readHardwareId() => _storage.read(key: _kHardwareId);
  Future<void> writeHardwareId(String? value) =>
      value == null ? _storage.delete(key: _kHardwareId) : _storage.write(key: _kHardwareId, value: value);

  Future<String?> readTenantId() => _storage.read(key: _kTenantId);
  Future<void> writeTenantId(String? value) =>
      value == null ? _storage.delete(key: _kTenantId) : _storage.write(key: _kTenantId, value: value);

  Future<String?> readUserId() => _storage.read(key: _kUserId);
  Future<void> writeUserId(String? value) =>
      value == null ? _storage.delete(key: _kUserId) : _storage.write(key: _kUserId, value: value);

  /// The operator-configurable API base URL (set via the Settings
  /// screen or auto-applied from a pairing QR). ``null`` means "fall
  /// back to the compile-time default" (see ``api_config.dart``).
  Future<String?> readApiBaseUrl() => _storage.read(key: _kApiBaseUrl);
  Future<void> writeApiBaseUrl(String? value) =>
      value == null ? _storage.delete(key: _kApiBaseUrl) : _storage.write(key: _kApiBaseUrl, value: value);

  /// Gemini API key + model, vended by the server (``/inventory/voice/
  /// genai-config``) on login and refreshable from Settings. Used by
  /// the voice screen to call Gemini directly.
  Future<String?> readGeminiKey() => _storage.read(key: _kGeminiKey);
  Future<void> writeGeminiKey(String? value) =>
      value == null ? _storage.delete(key: _kGeminiKey) : _storage.write(key: _kGeminiKey, value: value);

  Future<String?> readGeminiModel() => _storage.read(key: _kGeminiModel);
  Future<void> writeGeminiModel(String? value) =>
      value == null ? _storage.delete(key: _kGeminiModel) : _storage.write(key: _kGeminiModel, value: value);

  /// Operator's saved voice-command defaults as a ``{plant_code, …}`` map.
  /// Returns ``null`` when nothing has been saved yet.
  Future<Map<String, dynamic>?> readVoiceDefaults() async {
    final raw = await _storage.read(key: _kVoiceDefaults);
    if (raw == null) return null;
    try {
      return jsonDecode(raw) as Map<String, dynamic>;
    } catch (_) {
      return null;
    }
  }

  Future<void> writeVoiceDefaults(Map<String, dynamic> value) =>
      _storage.write(key: _kVoiceDefaults, value: jsonEncode(value));

  Future<void> wipeOperator() async {
    await Future.wait([
      _storage.delete(key: _kSessionToken),
      _storage.delete(key: _kUserId),
      // The Gemini key is vended per operator session — don't let it
      // outlive the operator on a shared shop-floor handset.
      _storage.delete(key: _kGeminiKey),
    ]);
  }

  Future<void> wipeAll() async {
    // Preserve the API base URL — it's device configuration, not
    // operator/enrollment state, so a "reset & re-pair" shouldn't
    // strand the handset by forgetting which server to talk to.
    final apiBase = await _storage.read(key: _kApiBaseUrl);
    await _storage.deleteAll();
    if (apiBase != null) await _storage.write(key: _kApiBaseUrl, value: apiBase);
  }
}

final v2dSecureStoreProvider = Provider<V2dSecureStore>((ref) => V2dSecureStore());
