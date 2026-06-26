// Shared top-left navigation + logout dropdown.
//
// Used as the AppBar `leading` on the operator screens (Voice, Scan,
// Stock, Home) so every screen has a consistent way to jump between
// surfaces and to sign out. Logout clears the operator session; the
// router redirect then lands the handset on /login (the paired device
// token is kept, so no re-pairing is needed).

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../auth/auth_controller.dart';

class V2dNavMenu extends ConsumerWidget {
  const V2dNavMenu({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return PopupMenuButton<String>(
      icon: const Icon(Icons.menu),
      tooltip: 'Menu',
      position: PopupMenuPosition.under,
      onSelected: (value) async {
        switch (value) {
          case 'home':
            context.go('/home');
            break;
          case 'voice':
            context.go('/voice');
            break;
          case 'scan':
            context.go('/scan');
            break;
          case 'stock':
            context.go('/stock');
            break;
          case 'stock-report':
            context.go('/stock-report');
            break;
          case 'scan-invoice':
            context.go('/scan-invoice');
            break;
          case 'invoices':
            context.go('/invoices');
            break;
          case 'cost-centres':
            context.push('/cost-centres');
            break;
          case 'settings':
            context.push('/settings');
            break;
          case 'about':
            context.push('/about');
            break;
          case 'logout':
            // signOut() flips auth state → enrolled; the router redirect
            // moves us to /login automatically.
            await ref.read(v2dAuthProvider.notifier).signOut();
            break;
        }
      },
      itemBuilder: (_) => const [
        PopupMenuItem(
          value: 'home',
          child: ListTile(leading: Icon(Icons.home_outlined), title: Text('Home')),
        ),
        PopupMenuItem(
          value: 'voice',
          child: ListTile(leading: Icon(Icons.mic_none), title: Text('Voice')),
        ),
        PopupMenuItem(
          value: 'scan',
          child: ListTile(leading: Icon(Icons.qr_code_scanner), title: Text('Scan')),
        ),
        PopupMenuItem(
          value: 'stock',
          child: ListTile(leading: Icon(Icons.warehouse_outlined), title: Text('Stock')),
        ),
        PopupMenuItem(
          value: 'stock-report',
          child: ListTile(leading: Icon(Icons.assessment_outlined), title: Text('Stock report')),
        ),
        PopupMenuItem(
          value: 'scan-invoice',
          child: ListTile(leading: Icon(Icons.document_scanner_outlined), title: Text('Scan invoice')),
        ),
        PopupMenuItem(
          value: 'invoices',
          child: ListTile(leading: Icon(Icons.receipt_long_outlined), title: Text('Invoices')),
        ),
        PopupMenuItem(
          value: 'cost-centres',
          child: ListTile(leading: Icon(Icons.account_tree_outlined), title: Text('Cost centres')),
        ),
        PopupMenuItem(
          value: 'settings',
          child: ListTile(leading: Icon(Icons.settings_outlined), title: Text('Settings')),
        ),
        PopupMenuItem(
          value: 'about',
          child: ListTile(leading: Icon(Icons.info_outline), title: Text('About')),
        ),
        PopupMenuDivider(),
        PopupMenuItem(
          value: 'logout',
          child: ListTile(leading: Icon(Icons.logout), title: Text('Logout')),
        ),
      ],
    );
  }
}
