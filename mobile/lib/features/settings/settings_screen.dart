import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../auth/auth_controller.dart';
import '../../auth/secure_store.dart';
import '../../config/api_config.dart';
import '../../theme/v2d_theme.dart';
import '../voice/genai_config.dart';

/// Device-setup screen: point the handset at the ERP server it should
/// talk to. Reachable from the login screen (the operator may need to
/// set the server *before* pairing). Normally the server URL is filled
/// automatically by scanning a pairing QR — this screen is the manual
/// fallback / override.
class SettingsScreen extends ConsumerStatefulWidget {
  const SettingsScreen({super.key});

  @override
  ConsumerState<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends ConsumerState<SettingsScreen> {
  late final TextEditingController _urlCtrl;
  String? _error;
  bool _saved = false;
  bool _refreshingKey = false;

  @override
  void initState() {
    super.initState();
    _urlCtrl = TextEditingController(text: ref.read(apiBaseUrlProvider));
  }

  @override
  void dispose() {
    _urlCtrl.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final normalized = normalizeApiBase(_urlCtrl.text);
    if (normalized == null) {
      setState(() {
        _error = 'Enter a valid http(s) URL, e.g. https://erp.example.com/api/v1';
        _saved = false;
      });
      return;
    }
    await ref.read(v2dSecureStoreProvider).writeApiBaseUrl(normalized);
    ref.read(apiBaseUrlProvider.notifier).state = normalized;
    if (!mounted) return;
    setState(() {
      _urlCtrl.text = normalized;
      _error = null;
      _saved = true;
    });
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Server URL saved')),
    );
  }

  Future<void> _refreshAiKey() async {
    setState(() => _refreshingKey = true);
    try {
      final cfg = await ref.read(geminiConfigServiceProvider).refresh();
      ref.invalidate(geminiConfigProvider);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(cfg.configured
            ? 'AI key refreshed (${cfg.model})'
            : 'Server has no AI key configured'),
      ));
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not refresh AI key: $e')),
        );
      }
    } finally {
      if (mounted) setState(() => _refreshingKey = false);
    }
  }

  Future<void> _resetToDefault() async {
    await ref.read(v2dSecureStoreProvider).writeApiBaseUrl(null);
    ref.read(apiBaseUrlProvider.notifier).state = defaultApiBase;
    if (!mounted) return;
    setState(() {
      _urlCtrl.text = defaultApiBase;
      _error = null;
      _saved = true;
    });
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Reset to default server URL')),
    );
  }

  @override
  Widget build(BuildContext context) {
    final current = ref.watch(apiBaseUrlProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Settings')),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Text(
                'Server',
                style: TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
              ),
              const SizedBox(height: 4),
              const Text(
                'The API base URL this device connects to. Include the '
                '/api/v1 path. Tip: scanning a pairing QR fills this in '
                'automatically.',
                style: TextStyle(color: V2dColors.textMuted, fontSize: 13),
              ),
              const SizedBox(height: 16),
              TextField(
                controller: _urlCtrl,
                keyboardType: TextInputType.url,
                autocorrect: false,
                textInputAction: TextInputAction.done,
                inputFormatters: [FilteringTextInputFormatter.deny(RegExp(r'\s'))],
                onSubmitted: (_) => _save(),
                decoration: const InputDecoration(
                  labelText: 'API base URL',
                  hintText: 'https://erp.example.com/api/v1',
                  prefixIcon: Icon(Icons.dns_outlined),
                ),
              ),
              if (_error != null) ...[
                const SizedBox(height: 10),
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: V2dColors.danger.withValues(alpha: 0.08),
                    border: Border.all(color: V2dColors.danger.withValues(alpha: 0.3)),
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: Text(_error!, style: const TextStyle(color: V2dColors.danger)),
                ),
              ],
              const SizedBox(height: 20),
              ElevatedButton.icon(
                onPressed: _save,
                icon: const Icon(Icons.save_outlined, size: 18),
                label: const Text('Save'),
              ),
              const SizedBox(height: 8),
              TextButton(
                onPressed: _resetToDefault,
                child: const Text('Reset to default'),
              ),
              const SizedBox(height: 24),
              const Divider(),
              const SizedBox(height: 12),
              _InfoRow(label: 'Currently connecting to', value: current),
              const SizedBox(height: 8),
              _InfoRow(label: 'Built-in default', value: defaultApiBase),
              const SizedBox(height: 24),
              const Divider(),
              const SizedBox(height: 12),
              _buildAiSection(),
              if (_saved) ...[
                const SizedBox(height: 16),
                Row(
                  children: const [
                    Icon(Icons.check_circle, color: V2dColors.brand, size: 18),
                    SizedBox(width: 6),
                    Expanded(
                      child: Text(
                        'Saved. You can go back and pair / sign in.',
                        style: TextStyle(color: V2dColors.textMuted, fontSize: 13),
                      ),
                    ),
                  ],
                ),
              ],
              const SizedBox(height: 24),
              OutlinedButton.icon(
                onPressed: () => context.pop(),
                icon: const Icon(Icons.arrow_back, size: 18),
                label: const Text('Back'),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildAiSection() {
    final signedIn = ref.watch(v2dAuthProvider).status == V2dAuthStatus.signedIn;
    final cfgAsync = ref.watch(geminiConfigProvider);
    final cfg = cfgAsync.asData?.value;
    final configured = cfg?.configured ?? false;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text(
          'Voice AI (Gemini)',
          style: TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
        ),
        const SizedBox(height: 4),
        const Text(
          'The voice screen uses a Gemini key fetched from the server. '
          'It refreshes automatically at login; use this if voice says '
          'the AI key is missing.',
          style: TextStyle(color: V2dColors.textMuted, fontSize: 13),
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            Icon(
              configured ? Icons.check_circle : Icons.cancel_outlined,
              size: 18,
              color: configured ? V2dColors.brand : V2dColors.textMuted,
            ),
            const SizedBox(width: 6),
            Text(
              configured
                  ? 'AI key configured · ${cfg?.model ?? ''}'
                  : 'No AI key on this device',
              style: const TextStyle(fontSize: 13),
            ),
          ],
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: (signedIn && !_refreshingKey) ? _refreshAiKey : null,
          icon: _refreshingKey
              ? const SizedBox(
                  width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
              : const Icon(Icons.refresh, size: 18),
          label: const Text('Refresh AI key'),
        ),
        if (!signedIn)
          const Padding(
            padding: EdgeInsets.only(top: 6),
            child: Text(
              'Sign in first to fetch the AI key.',
              style: TextStyle(color: V2dColors.textMuted, fontSize: 12),
            ),
          ),
      ],
    );
  }
}

class _InfoRow extends StatelessWidget {
  const _InfoRow({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: const TextStyle(color: V2dColors.textMuted, fontSize: 12)),
        const SizedBox(height: 2),
        SelectableText(value, style: const TextStyle(fontFamily: 'monospace', fontSize: 13)),
      ],
    );
  }
}
