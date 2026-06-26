import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../../api/v2d_api.dart';
import '../../auth/auth_controller.dart';
import '../../auth/secure_store.dart';
import '../../branding/v2d_logo.dart';
import '../../config/api_config.dart';
import '../../i18n/error_translator.dart';
import '../../theme/v2d_theme.dart';

/// Phase 3a enrollment flow.
///
/// 1. Operator (or shop-floor admin) opens the app on first launch
///    → state is `unenrolled` → this screen renders.
/// 2. They scan the one-time QR shown by the web admin console.
/// 3. We POST the encoded payload + a stable hardware id to
///    `/mes/devices/enroll` and persist the returned device JWT in
///    secure storage. The auth state moves to `enrolled` and the
///    router pushes the operator-PIN login screen.
class EnrollmentScreen extends ConsumerStatefulWidget {
  const EnrollmentScreen({super.key});

  @override
  ConsumerState<EnrollmentScreen> createState() => _EnrollmentScreenState();
}

class _EnrollmentScreenState extends ConsumerState<EnrollmentScreen> {
  bool _scanning = false;
  bool _busy = false;
  String? _errorCode;

  Future<void> _onScan(String raw) async {
    if (_busy) return;
    setState(() {
      _scanning = false;
      _busy = true;
      _errorCode = null;
    });
    try {
      // A pairing QR may wrap the API base URL together with the
      // enrollment secret. Apply the server URL first (persist +
      // update the live provider) so the enroll POST below targets
      // the right backend, then re-read the api client.
      final pairing = PairingPayload.parse(raw);
      if (pairing.apiBase != null && pairing.apiBase != ref.read(apiBaseUrlProvider)) {
        await ref.read(v2dSecureStoreProvider).writeApiBaseUrl(pairing.apiBase);
        ref.read(apiBaseUrlProvider.notifier).state = pairing.apiBase!;
      }
      final api = ref.read(v2dApiProvider);
      // The hardware UUID is intentionally pseudo-stable in v1: a
      // persisted random id is the simplest cross-platform option
      // until we wire `device_info_plus` for Android ANDROID_ID and
      // iOS identifierForVendor.
      final hwId = await _hardwareId(ref);
      final resp = await api.post('/mes/devices/enroll', body: {
        'enrollment_payload': pairing.enrollmentPayload,
        'device_uuid': hwId,
        'model': 'flutter',
        'os_version': 'unknown',
        'app_version': '0.1.0',
      });
      await ref.read(v2dAuthProvider.notifier).completeEnrollment(
            deviceToken: resp['device_token'] as String,
            deviceId: resp['device_id'] as String,
            tenantId: resp['tenant_id'] as String,
            preferredLocale: resp['preferred_locale'] as String? ?? 'en',
          );
      // Leave the scan screen explicitly — the router allows /enroll for
      // an enrolled device (so re-pairing is reachable), so a successful
      // pair won't navigate on its own.
      if (mounted) context.go('/login');
    } on DioException catch (e) {
      final inner = e.error;
      setState(() {
        _errorCode = inner is ApiError ? inner.errorCode : 'unknown.error';
      });
    } catch (_) {
      setState(() => _errorCode = 'unknown.error');
    } finally {
      setState(() => _busy = false);
    }
  }

  /// Operator-facing fallback when the camera path doesn't work
  /// (broken / missing camera, iOS simulator, kiosk mount, etc.).
  /// Accepts the same enrollment payload string the QR carries.
  Future<void> _showPastePayloadDialog(BuildContext context) async {
    final controller = TextEditingController();
    final pasted = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Enter enrollment payload'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Paste the enrollment payload string from your '
              'platform admin. This is the same value the QR code '
              'carries.',
              style: TextStyle(fontSize: 12),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: controller,
              minLines: 3, maxLines: 6,
              autofocus: true,
              decoration: const InputDecoration(
                hintText: 'eyJraWQiOiJ2MmQiLCJ0aWQiOiI...',
                border: OutlineInputBorder(),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () {
              final v = controller.text.trim();
              Navigator.of(ctx).pop(v.isEmpty ? null : v);
            },
            child: const Text('Pair'),
          ),
        ],
      ),
    );
    if (pasted != null && pasted.isNotEmpty) {
      await _onScan(pasted);
    }
  }

  @override
  Widget build(BuildContext context) {
    final translate = errorTranslator(context);
    return Scaffold(
      backgroundColor: V2dColors.brand,
      body: SafeArea(
        child: _scanning
            ? Stack(
                children: [
                  MobileScanner(
                    onDetect: (capture) {
                      final raw = capture.barcodes.firstOrNull?.rawValue;
                      if (raw != null) _onScan(raw);
                    },
                  ),
                  Positioned(
                    bottom: 32,
                    left: 0,
                    right: 0,
                    child: Center(
                      child: ElevatedButton(
                        onPressed: () => setState(() => _scanning = false),
                        child: const Text('Cancel'),
                      ),
                    ),
                  ),
                ],
              )
            : Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.center,
                  children: [
                    const SizedBox(height: 32),
                    const V2dLogo(size: 96, onDark: true),
                    const SizedBox(height: 24),
                    const Text(
                      'Voice2Data',
                      style: TextStyle(
                        color: Colors.white,
                        fontSize: 22,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 12),
                    const Text(
                      'Pair this device with your factory.',
                      style: TextStyle(color: Colors.white70),
                    ),
                    const Spacer(),
                    if (_errorCode != null) ...[
                      Container(
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: V2dColors.danger.withValues(alpha: 0.15),
                          borderRadius: BorderRadius.circular(8),
                        ),
                        child: Text(
                          translate(_errorCode!),
                          style: const TextStyle(color: Colors.white),
                        ),
                      ),
                      const SizedBox(height: 16),
                    ],
                    SizedBox(
                      width: double.infinity,
                      child: ElevatedButton.icon(
                        onPressed: _busy ? null : () => setState(() => _scanning = true),
                        icon: const Icon(Icons.qr_code_scanner),
                        label: Text(_busy ? 'Pairing…' : 'Scan QR'),
                        style: ElevatedButton.styleFrom(
                          backgroundColor: V2dColors.accent,
                          foregroundColor: Colors.black,
                        ),
                      ),
                    ),
                    const SizedBox(height: 8),
                    SizedBox(
                      width: double.infinity,
                      child: TextButton.icon(
                        onPressed: _busy ? null : () => _showPastePayloadDialog(context),
                        icon: const Icon(Icons.keyboard_alt_outlined, color: Colors.white70),
                        label: const Text(
                          'Enter payload manually',
                          style: TextStyle(color: Colors.white70),
                        ),
                      ),
                    ),
                    const SizedBox(height: 24),
                  ],
                ),
              ),
      ),
    );
  }
}

Future<String> _hardwareId(WidgetRef ref) async {
  // Stub: read/write a UUID into secure storage so it survives reinstall
  // on iOS (keychain) and stays put on Android (encrypted prefs). Phase
  // 3c+ swaps in `device_info_plus` for the platform-native ids.
  final store = ref.read(v2dSecureStoreProvider);
  final existing = await store.readHardwareId();
  if (existing != null && existing.length > 8) return existing;
  final fresh = DateTime.now().microsecondsSinceEpoch.toRadixString(16);
  await store.writeHardwareId(fresh);
  return fresh;
}
