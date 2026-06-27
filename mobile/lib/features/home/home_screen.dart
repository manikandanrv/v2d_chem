// Phase MMI-VOICE2 — Post-login landing.
//
// Two large tap targets for the floor operator:
//
//   · **Voice** — opens the speech-to-text inventory screen
//     (English + Tamil).
//   · **QR scan** — opens the existing /scan shell (resolve /
//     receive / issue / count).
//
// The classic /picker (station picker for shop-floor MES capture)
// still exists; it's reachable from the topbar so users who run
// production captures aren't pushed through the kitchen-flavoured
// home page.

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../common/nav_menu.dart';
import '../../theme/v2d_theme.dart';

class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(
        leading: const V2dNavMenu(),
        title: const Text('Voice2Data'),
        actions: [
          IconButton(
            tooltip: 'Stock on hand',
            icon: const Icon(Icons.warehouse_outlined),
            onPressed: () => context.go('/stock'),
          ),
          IconButton(
            tooltip: 'Goods receipt',
            icon: const Icon(Icons.inventory_2_outlined),
            onPressed: () => context.go('/goods-receipt'),
          ),
          IconButton(
            tooltip: 'Shop-floor (work-center capture)',
            icon: const Icon(Icons.precision_manufacturing),
            onPressed: () => context.go('/picker'),
          ),
          IconButton(
            tooltip: 'Settings',
            icon: const Icon(Icons.settings_outlined),
            onPressed: () => context.push('/settings'),
          ),
        ],
      ),
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: 16),
              Text(
                'What would you like to do?',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: 4),
              const Text(
                'Speak inventory commands in English or Tamil, or '
                'scan a QR label.',
                style: TextStyle(color: V2dColors.textMuted, fontSize: 13),
              ),
              const SizedBox(height: 24),
              Expanded(
                child: LayoutBuilder(
                  builder: (context, c) {
                    // Single-column on phones; the cards are big tap
                    // targets and we want generous vertical reach.
                    return Column(
                      children: [
                        Expanded(
                          child: _Card(
                            icon: Icons.mic_none,
                            iconColor: V2dColors.brand,
                            label: 'Voice command',
                            subtitle:
                                'Receive · Issue to kitchen · Count\n'
                                'English + Tamil',
                            onTap: () => context.go('/voice'),
                          ),
                        ),
                        const SizedBox(height: 16),
                        Expanded(
                          child: _Card(
                            icon: Icons.qr_code_scanner,
                            iconColor: V2dColors.brand,
                            label: 'QR scanner',
                            subtitle:
                                'Resolve · Receive · Issue · Count\n'
                                'Scan a label and act on it',
                            onTap: () => context.go('/scan'),
                          ),
                        ),
                        const SizedBox(height: 16),
                        Expanded(
                          child: _Card(
                            icon: Icons.warehouse_outlined,
                            iconColor: V2dColors.brand,
                            label: 'Stock on hand',
                            subtitle:
                                'Cumulative qty per item · store\n'
                                'Tap to break up by lot (FIFO)',
                            onTap: () => context.go('/stock'),
                          ),
                        ),
                        const SizedBox(height: 16),
                        Expanded(
                          child: _Card(
                            icon: Icons.science_outlined,
                            iconColor: V2dColors.brand,
                            label: 'Batch capture',
                            subtitle:
                                'In-process parameters · pH · temp · viscosity\n'
                                'Capture against an open batch ticket',
                            onTap: () => context.go('/batch-capture'),
                          ),
                        ),
                        const SizedBox(height: 16),
                        Expanded(
                          child: _Card(
                            icon: Icons.qr_code_2_outlined,
                            iconColor: V2dColors.brand,
                            label: 'Sample custody',
                            subtitle:
                                'Hand off · return · dispose lab/retained samples\n'
                                'Chain-of-custody capture',
                            onTap: () => context.go('/sample-custody'),
                          ),
                        ),
                      ],
                    );
                  },
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}


class _Card extends StatelessWidget {
  const _Card({
    required this.icon,
    required this.iconColor,
    required this.label,
    required this.subtitle,
    required this.onTap,
  });

  final IconData icon;
  final Color iconColor;
  final String label;
  final String subtitle;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: V2dColors.surface,
      borderRadius: BorderRadius.circular(16),
      elevation: 1,
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.all(24),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: V2dColors.surfaceMuted),
          ),
          child: Row(
            children: [
              Container(
                width: 72,
                height: 72,
                decoration: BoxDecoration(
                  color: iconColor.withValues(alpha: 0.1),
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Icon(icon, color: iconColor, size: 40),
              ),
              const SizedBox(width: 20),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(label,
                        style: const TextStyle(
                          fontWeight: FontWeight.w700,
                          fontSize: 20,
                        )),
                    const SizedBox(height: 6),
                    Text(subtitle,
                        style: const TextStyle(
                          color: V2dColors.textMuted,
                          fontSize: 13,
                          height: 1.4,
                        )),
                  ],
                ),
              ),
              const Icon(Icons.chevron_right, color: V2dColors.textMuted),
            ],
          ),
        ),
      ),
    );
  }
}
