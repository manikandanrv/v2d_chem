import 'dart:async';
import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/v2d_api.dart';
import 'secure_store.dart';

/// State machine the rest of the app navigates against:
///   - `unenrolled`: app launched, no device token in secure storage
///       → start the enrollment QR flow.
///   - `enrolled`: device token present, no operator session yet
///       → render the PIN login screen.
///   - `signedIn`: device + operator session both valid
///       → render the picker / capture flow.
///
/// The session JWT is short-lived (8h, one shift); when it expires
/// the API layer will 401 and the controller reverts to `enrolled`.
enum V2dAuthStatus { unknown, unenrolled, enrolled, signedIn }

class V2dAuthState {
  const V2dAuthState({
    required this.status,
    this.deviceId,
    this.tenantId,
    this.userId,
    this.preferredLocale,
  });

  factory V2dAuthState.unknown() => const V2dAuthState(status: V2dAuthStatus.unknown);

  final V2dAuthStatus status;
  final String? deviceId;
  final String? tenantId;
  final String? userId;
  final String? preferredLocale;

  V2dAuthState copyWith({
    V2dAuthStatus? status,
    String? deviceId,
    String? tenantId,
    String? userId,
    String? preferredLocale,
  }) =>
      V2dAuthState(
        status: status ?? this.status,
        deviceId: deviceId ?? this.deviceId,
        tenantId: tenantId ?? this.tenantId,
        userId: userId ?? this.userId,
        preferredLocale: preferredLocale ?? this.preferredLocale,
      );
}

class V2dAuthController extends StateNotifier<V2dAuthState> {
  V2dAuthController({required this.api, required this.store}) : super(V2dAuthState.unknown()) {
    // When the API rejects a request because the session expired, drop
    // to the login screen smoothly (keeps the device pairing).
    onAuthExpired = _onSessionExpired;
    _hydrate();
  }

  final V2dApi api;
  final V2dSecureStore store;

  void _onSessionExpired() {
    if (state.status != V2dAuthStatus.signedIn) return;
    store.wipeOperator();
    state = state.copyWith(status: V2dAuthStatus.enrolled, userId: null);
  }

  Future<void> _hydrate() async {
    final device = await store.readDeviceToken();
    final deviceId = await store.readDeviceId();
    final tenantId = await store.readTenantId();

    if (device == null) {
      state = state.copyWith(status: V2dAuthStatus.unenrolled);
      return;
    }
    // Auto-login: resume a saved operator session across cold launches
    // so the user stays signed in until the token actually expires or
    // they press Logout. Only fall back to /login when there's no
    // session token or it has expired.
    final session = await store.readSessionToken();
    if (session != null && !_isTokenExpired(session)) {
      state = state.copyWith(
        status: V2dAuthStatus.signedIn,
        deviceId: deviceId,
        tenantId: tenantId,
        userId: await store.readUserId(),
      );
      unawaited(_refreshGeminiConfig());
      return;
    }
    // No session, or it expired → clear the stale session and require a
    // fresh PIN login. The device token + tenant_id survive, so no
    // re-pairing is needed.
    await store.wipeOperator();
    state = state.copyWith(
      status: V2dAuthStatus.enrolled,
      deviceId: deviceId,
      tenantId: tenantId,
    );
  }

  /// Decode a JWT's ``exp`` claim (without verifying the signature — the
  /// server is the source of truth) to decide whether a cached session
  /// is still usable for auto-login. Returns ``true`` (expired) on any
  /// parse failure so we fail safe to the login screen.
  static bool _isTokenExpired(String token) {
    try {
      final parts = token.split('.');
      if (parts.length != 3) return true;
      var payload = parts[1].replaceAll('-', '+').replaceAll('_', '/');
      while (payload.length % 4 != 0) {
        payload += '=';
      }
      final claims = jsonDecode(utf8.decode(base64.decode(payload))) as Map<String, dynamic>;
      final exp = claims['exp'];
      if (exp is! int) return true;
      // 30s skew so a session about to expire isn't auto-resumed.
      final nowSec = DateTime.now().millisecondsSinceEpoch ~/ 1000;
      return nowSec >= (exp - 30);
    } catch (_) {
      return true;
    }
  }

  Future<void> completeEnrollment({
    required String deviceToken,
    required String deviceId,
    required String tenantId,
    required String preferredLocale,
  }) async {
    await store.writeDeviceToken(deviceToken);
    await store.writeDeviceId(deviceId);
    await store.writeTenantId(tenantId);
    state = state.copyWith(
      status: V2dAuthStatus.enrolled,
      deviceId: deviceId,
      tenantId: tenantId,
      preferredLocale: preferredLocale,
    );
  }

  Future<void> completeOperatorLogin({
    required String accessToken,
    required String userId,
    required String preferredLocale,
  }) async {
    await store.writeSessionToken(accessToken);
    await store.writeUserId(userId);
    state = state.copyWith(
      status: V2dAuthStatus.signedIn,
      userId: userId,
      preferredLocale: preferredLocale,
    );
    // Best-effort: pull the Gemini key the voice screen calls Gemini
    // with. Fire-and-forget so it never delays or blocks login; the
    // Settings "Refresh AI key" button is the manual fallback.
    unawaited(_refreshGeminiConfig());
  }

  /// Fetch + persist the server's Gemini API key/model for this
  /// operator session. Swallows all errors — voice falls back to the
  /// rule-based parser when no key is present.
  Future<void> _refreshGeminiConfig() async {
    try {
      final r = await api.get('/inventory/voice/genai-config');
      await store.writeGeminiModel(
        (r['model'] as String?) ?? 'gemini-3.1-flash-lite',
      );
      final key = r['api_key'] as String?;
      final ok = r['configured'] == true && key != null && key.isNotEmpty;
      await store.writeGeminiKey(ok ? key : null);
    } catch (_) {
      // ignore — keep any previously stored key
    }
  }

  Future<void> signOut() async {
    await store.wipeOperator();
    state = state.copyWith(status: V2dAuthStatus.enrolled, userId: null);
  }

  Future<void> resetEnrollment() async {
    await store.wipeAll();
    state = V2dAuthState.unknown().copyWith(status: V2dAuthStatus.unenrolled);
  }
}

final v2dAuthProvider = StateNotifierProvider<V2dAuthController, V2dAuthState>((ref) {
  return V2dAuthController(
    api: ref.watch(v2dApiProvider),
    store: ref.watch(v2dSecureStoreProvider),
  );
});
