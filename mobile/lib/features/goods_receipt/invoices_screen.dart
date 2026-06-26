// Phase MMI-INVOICE — read-only list of received supplier invoices, their
// line items, and the stock that was received against each (part of stock
// management). Backed by GET /purchasing/vendor-invoices.

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../common/nav_menu.dart';
import '../../theme/v2d_theme.dart';
import 'goods_receipt_api.dart';

final vendorInvoicesProvider =
    FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  return ref.watch(goodsReceiptApiProvider).listVendorInvoices();
});

class InvoicesScreen extends ConsumerWidget {
  const InvoicesScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(vendorInvoicesProvider);
    return Scaffold(
      appBar: AppBar(
        leading: const V2dNavMenu(),
        title: const Text('Invoices'),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            icon: const Icon(Icons.refresh),
            onPressed: () => ref.invalidate(vendorInvoicesProvider),
          ),
        ],
      ),
      body: SafeArea(
        child: async.when(
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, _) => Center(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Text('Could not load invoices.\n$e',
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: V2dColors.textMuted)),
            ),
          ),
          data: (rows) {
            if (rows.isEmpty) {
              return const Center(
                child: Text('No invoices yet. Scan one from the menu.',
                    style: TextStyle(color: V2dColors.textMuted)),
              );
            }
            return RefreshIndicator(
              onRefresh: () async => ref.invalidate(vendorInvoicesProvider),
              child: ListView.separated(
                padding: const EdgeInsets.all(12),
                itemCount: rows.length,
                separatorBuilder: (_, __) => const SizedBox(height: 8),
                itemBuilder: (_, i) => _InvoiceCard(invoice: rows[i]),
              ),
            );
          },
        ),
      ),
    );
  }
}

class _InvoiceCard extends StatelessWidget {
  const _InvoiceCard({required this.invoice});
  final Map<String, dynamic> invoice;

  @override
  Widget build(BuildContext context) {
    final lines = (invoice['lines'] as List?) ?? const [];
    final received = (invoice['received'] as List?) ?? const [];
    return Material(
      color: V2dColors.surface,
      borderRadius: BorderRadius.circular(12),
      elevation: 1,
      child: Container(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: V2dColors.surfaceMuted),
        ),
        child: Theme(
          data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
          child: ExpansionTile(
            tilePadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
            childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
            title: Text(invoice['supplier_name']?.toString() ?? 'Supplier',
                style: const TextStyle(fontWeight: FontWeight.w700)),
            subtitle: Text(
              '#${invoice['number'] ?? '—'} · ${invoice['invoice_date'] ?? '—'} · ${invoice['status'] ?? ''}',
              style: const TextStyle(color: V2dColors.textMuted, fontSize: 12),
            ),
            trailing: Text('₹${invoice['total'] ?? '0'}',
                style: const TextStyle(fontWeight: FontWeight.w700)),
            children: [
              _section('Invoice items'),
              ...lines.map((e) {
                final m = Map<String, dynamic>.from(e as Map);
                return _row(
                  m['item_name']?.toString() ?? m['variant_code']?.toString() ?? 'Item',
                  '${m['qty'] ?? ''} ${m['uom_code'] ?? ''} @ ₹${m['unit_price'] ?? '0'}',
                  '₹${m['line_total'] ?? '0'}',
                );
              }),
              if (received.isNotEmpty) ...[
                const SizedBox(height: 8),
                _section('Received into stock'),
                ...received.map((e) {
                  final m = Map<String, dynamic>.from(e as Map);
                  return _row(
                    m['variant_code']?.toString() ?? 'Item',
                    '${m['qty'] ?? ''} ${m['uom_code'] ?? ''}',
                    '',
                  );
                }),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _section(String t) => Padding(
        padding: const EdgeInsets.only(top: 4, bottom: 4),
        child: Text(t.toUpperCase(),
            style: const TextStyle(
                fontSize: 10, letterSpacing: 0.5, color: V2dColors.textMuted)),
      );

  Widget _row(String name, String mid, String right) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(name, style: const TextStyle(fontSize: 13)),
                  Text(mid, style: const TextStyle(color: V2dColors.textMuted, fontSize: 11)),
                ],
              ),
            ),
            if (right.isNotEmpty)
              Text(right, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
          ],
        ),
      );
}
