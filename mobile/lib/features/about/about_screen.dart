// About screen — app identity, description and version/build number.

import 'package:flutter/material.dart';
import 'package:package_info_plus/package_info_plus.dart';

import '../../branding/v2d_logo.dart';
import '../common/nav_menu.dart';
import '../../theme/v2d_theme.dart';

class AboutScreen extends StatelessWidget {
  const AboutScreen({super.key});

  static const _description =
      'ERP with voice data capturing for Small, Medium and Large Organizations.';

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        leading: const V2dNavMenu(),
        title: const Text('About'),
      ),
      body: SafeArea(
        child: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: FutureBuilder<PackageInfo>(
              future: PackageInfo.fromPlatform(),
              builder: (context, snap) {
                final info = snap.data;
                final version = info?.version ?? '—';
                final build = info?.buildNumber ?? '—';
                final appName = (info?.appName.isNotEmpty ?? false) ? info!.appName : 'Voice2Data';
                return Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const V2dLogo(size: 96),
                    const SizedBox(height: 16),
                    Text(
                      appName,
                      style: const TextStyle(
                        fontSize: 22, fontWeight: FontWeight.w700, color: V2dColors.brand),
                    ),
                    const SizedBox(height: 12),
                    const Text(
                      _description,
                      textAlign: TextAlign.center,
                      style: TextStyle(color: V2dColors.textMuted, height: 1.4),
                    ),
                    const SizedBox(height: 24),
                    _InfoRow(label: 'Version', value: version),
                    _InfoRow(label: 'Build', value: build),
                    const SizedBox(height: 24),
                    const Text(
                      '© Voice2Data',
                      style: TextStyle(fontSize: 12, color: V2dColors.textMuted),
                    ),
                  ],
                );
              },
            ),
          ),
        ),
      ),
    );
  }
}

class _InfoRow extends StatelessWidget {
  const _InfoRow({required this.label, required this.value});
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          SizedBox(
            width: 80,
            child: Text(label,
                textAlign: TextAlign.right,
                style: const TextStyle(color: V2dColors.textMuted, fontSize: 13)),
          ),
          const SizedBox(width: 12),
          Text(value, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14)),
        ],
      ),
    );
  }
}
