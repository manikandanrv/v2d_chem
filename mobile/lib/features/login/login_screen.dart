import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../api/v2d_api.dart';
import '../../auth/auth_controller.dart';
import '../../auth/secure_store.dart';
import '../../branding/v2d_logo.dart';
import '../../i18n/app_localizations.dart';
import '../../i18n/error_translator.dart';
import '../../i18n/locale_controller.dart';
import '../../theme/v2d_theme.dart';

/// Phase 3a operator PIN login. Requires the device JWT (already in
/// secure storage from the enrollment screen) plus email + PIN.
/// Mints a `kind=operator` session JWT bound to both ids.
class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _emailCtrl = TextEditingController();
  final _pinCtrl = TextEditingController();
  bool _busy = false;
  String? _errorCode;

  @override
  void dispose() {
    _emailCtrl.dispose();
    _pinCtrl.dispose();
    super.dispose();
  }

  Future<void> _onSubmit() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _errorCode = null;
    });
    try {
      // Read the device token explicitly and attach it directly, rather
      // than relying on the interceptor's marker header. If it's absent
      // this install isn't paired — guide the operator to pairing instead
      // of letting the server reject with an opaque "device token missing".
      final deviceToken = await ref.read(v2dSecureStoreProvider).readDeviceToken();
      if (deviceToken == null || deviceToken.isEmpty) {
        setState(() => _errorCode = 'device.missing_header');
        return;
      }
      final api = ref.read(v2dApiProvider);
      final resp = await api.post(
        '/auth/operator-login',
        body: {'email': _emailCtrl.text.trim(), 'pin': _pinCtrl.text.trim()},
        options: Options(headers: {'X-Device-Token': deviceToken}),
      );
      await ref.read(v2dAuthProvider.notifier).completeOperatorLogin(
            accessToken: resp['access_token'] as String,
            userId: resp['user_id'] as String,
            preferredLocale: resp['preferred_locale'] as String? ?? 'en',
          );
    } on DioException catch (e) {
      final inner = e.error;
      setState(() {
        _errorCode = inner is ApiError ? inner.errorCode : 'unknown.error';
      });
    } catch (_) {
      setState(() => _errorCode = 'unknown.error');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final translate = errorTranslator(context);
    final locale = ref.watch(localeProvider);
    final auth = ref.watch(v2dAuthProvider);
    final deviceNotPaired = auth.status == V2dAuthStatus.unenrolled;

    return Scaffold(
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Align(
                alignment: Alignment.centerRight,
                child: IconButton(
                  tooltip: 'Settings',
                  onPressed: () => context.push('/settings'),
                  icon: const Icon(Icons.settings_outlined, color: V2dColors.textMuted),
                ),
              ),
              Center(child: const V2dLogo(size: 80)),
              const SizedBox(height: 16),
              Text(
                l.appName,
                textAlign: TextAlign.center,
                style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700, color: V2dColors.brand),
              ),
              const SizedBox(height: 6),
              Text(l.tagline, textAlign: TextAlign.center, style: const TextStyle(color: V2dColors.textMuted)),
              const SizedBox(height: 32),
              Text(l.loginTitle, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600)),
              const SizedBox(height: 16),
              if (deviceNotPaired) ...[
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: V2dColors.accent.withValues(alpha: 0.12),
                    border: Border.all(color: V2dColors.accent.withValues(alpha: 0.4)),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: const Text(
                    "This device isn't paired yet. Pair it with a QR code "
                    "from the web app before signing in with your PIN.",
                    style: TextStyle(color: V2dColors.textPrimary, fontSize: 13),
                  ),
                ),
                const SizedBox(height: 12),
                ElevatedButton.icon(
                  onPressed: _busy ? null : () => context.go('/enroll'),
                  icon: const Icon(Icons.qr_code_scanner, size: 18),
                  label: const Text('Pair this device'),
                ),
                const SizedBox(height: 20),
              ],
              TextField(
                controller: _emailCtrl,
                enabled: !deviceNotPaired,
                keyboardType: TextInputType.emailAddress,
                autocorrect: false,
                decoration: InputDecoration(labelText: l.loginEmail),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: _pinCtrl,
                enabled: !deviceNotPaired,
                keyboardType: TextInputType.number,
                obscureText: true,
                maxLength: 6,
                decoration: InputDecoration(labelText: l.loginPin, counterText: ''),
              ),
              if (_errorCode != null) ...[
                const SizedBox(height: 12),
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: V2dColors.danger.withValues(alpha: 0.08),
                    border: Border.all(color: V2dColors.danger.withValues(alpha: 0.3)),
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: Text(translate(_errorCode!), style: const TextStyle(color: V2dColors.danger)),
                ),
              ],
              const SizedBox(height: 20),
              ElevatedButton(
                onPressed: _busy ? null : _onSubmit,
                child: Text(_busy ? l.loginSubmitting : l.loginSubmit),
              ),
              if (deviceNotPaired) ...[
                const SizedBox(height: 8),
                TextButton.icon(
                  onPressed: _busy ? null : () => context.go('/enroll'),
                  icon: const Icon(Icons.qr_code_scanner, size: 18),
                  label: const Text('Pair this device first'),
                ),
              ],
              const Spacer(),
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: supportedLocales.map((loc) {
                  final selected = locale.languageCode == loc.languageCode;
                  return Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 4),
                    child: TextButton(
                      onPressed: () => ref.read(localeProvider.notifier).setLocale(loc),
                      style: TextButton.styleFrom(
                        backgroundColor: selected ? V2dColors.brand : Colors.transparent,
                        foregroundColor: selected ? Colors.white : V2dColors.brand,
                      ),
                      child: Text(loc.languageCode.toUpperCase()),
                    ),
                  );
                }).toList(),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
