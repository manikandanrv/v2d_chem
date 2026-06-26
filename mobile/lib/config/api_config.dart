import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';

/// Compile-time fallback for the API base. Debug builds can still point
/// at a laptop's local FastAPI via `--dart-define=V2D_API_BASE=...`
/// without recompiling; at runtime the Settings screen (or a pairing
/// QR that carries the server URL) overrides it and the value is
/// persisted in secure storage.
const String defaultApiBase = String.fromEnvironment(
  'V2D_API_BASE',
  defaultValue: 'http://10.0.2.2:8000/api/v1',
);

/// The live API base URL the [V2dApi] client builds its Dio instance
/// from. Hydrated at startup in `main()` (from secure storage, falling
/// back to [defaultApiBase]) via a [ProviderScope] override, and
/// mutated by the Settings screen / pairing flow. Changing it rebuilds
/// the api client (and, transitively, the auth controller).
final apiBaseUrlProvider = StateProvider<String>((ref) => defaultApiBase);

/// Normalise an operator-entered base URL: trim, drop any trailing
/// slash so path joins don't double up. Returns `null` when the input
/// isn't a usable absolute http(s) URL.
String? normalizeApiBase(String raw) {
  final trimmed = raw.trim();
  if (trimmed.isEmpty) return null;
  final uri = Uri.tryParse(trimmed);
  if (uri == null || !uri.hasScheme || !(uri.isScheme('http') || uri.isScheme('https'))) {
    return null;
  }
  if (!uri.hasAuthority) return null;
  return trimmed.endsWith('/') ? trimmed.substring(0, trimmed.length - 1) : trimmed;
}

/// A pairing QR payload. The web Devices console wraps the one-time
/// enrollment secret together with the server's API base URL so a
/// single scan both points the handset at the right backend *and*
/// enrolls it.
///
/// Wire format (matches the web `buildPairingPayload`):
///
///     v2dpair:<base64url(JSON {"api": "...", "p": "<enrollment>"})>
///
/// A bare enrollment string (no `v2dpair:` prefix) is still accepted
/// for backward compatibility — see [PairingPayload.parse].
class PairingPayload {
  const PairingPayload({required this.enrollmentPayload, this.apiBase});

  /// The inner enrollment secret POSTed to `/mes/devices/enroll`.
  final String enrollmentPayload;

  /// The API base URL to switch to before enrolling, if the QR carried
  /// one. `null` for a legacy bare-payload QR.
  final String? apiBase;

  static const _prefix = 'v2dpair:';

  /// Parse a scanned / pasted string. Never throws: a malformed
  /// wrapper degrades to treating the whole string as a bare
  /// enrollment payload, so an old-format QR keeps working.
  factory PairingPayload.parse(String raw) {
    final value = raw.trim();
    if (!value.startsWith(_prefix)) {
      return PairingPayload(enrollmentPayload: value);
    }
    try {
      final b64 = value.substring(_prefix.length);
      final json = jsonDecode(utf8.decode(base64Url.decode(base64.normalize(b64))));
      if (json is Map &&
          json['p'] is String &&
          (json['p'] as String).isNotEmpty) {
        final api = json['api'];
        return PairingPayload(
          enrollmentPayload: json['p'] as String,
          apiBase: (api is String && normalizeApiBase(api) != null)
              ? normalizeApiBase(api)
              : null,
        );
      }
    } catch (_) {
      // fall through to bare-payload handling
    }
    return PairingPayload(enrollmentPayload: value);
  }
}
