// Phase MMI — read-only Stock-on-hand browser.
//
// Lists balances CONSOLIDATED to one card per (item, location) — the
// cumulative quantity summed across lots — with an expandable accordion
// that breaks the total down per lot in FIFO order (oldest first, the
// order an issue to the kitchen consumes them). Backed by
// `GET /inventory/balances/by-item`.

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/v2d_api.dart';
import '../common/nav_menu.dart';
import '../../theme/v2d_theme.dart';

class StockLotBalance {
  StockLotBalance({
    required this.lotCode,
    required this.qty,
    required this.available,
  });

  final String? lotCode;
  final String qty;
  final String available;

  factory StockLotBalance.fromJson(Map<String, dynamic> j) => StockLotBalance(
        lotCode: j['lot_code'] as String?,
        qty: (j['qty_primary'] ?? '0').toString(),
        available: (j['available_qty'] ?? '0').toString(),
      );
}

class StockBalance {
  StockBalance({
    required this.variantCode,
    required this.variantName,
    required this.uomCode,
    required this.locationCode,
    required this.locationName,
    required this.warehouseCode,
    required this.qty,
    required this.reserved,
    required this.available,
    required this.packUomCode,
    required this.packCount,
    required this.looseQty,
    required this.looseUomCode,
    required this.simpleQty,
    required this.lots,
  });

  final String? variantCode;
  final String? variantName;
  final String? uomCode;
  final String? locationCode;
  final String? locationName;
  final String? warehouseCode;
  final String qty;
  final String reserved;
  final String available;
  final String? packUomCode;
  final int? packCount;
  final String? looseQty;
  final String? looseUomCode;
  final String? simpleQty;
  final List<StockLotBalance> lots;

  /// True when there's a real per-lot split worth expanding (more than
  /// one lot, or a single lot that actually carries a lot code).
  bool get hasLotBreakup =>
      lots.length > 1 || (lots.length == 1 && lots.first.lotCode != null);

  factory StockBalance.fromJson(Map<String, dynamic> j) => StockBalance(
        variantCode: j['variant_code'] as String?,
        variantName: j['variant_name'] as String?,
        uomCode: j['uom_code'] as String?,
        locationCode: j['location_code'] as String?,
        locationName: j['location_name'] as String?,
        warehouseCode: j['warehouse_code'] as String?,
        qty: (j['qty_primary'] ?? '0').toString(),
        reserved: (j['reserved_qty'] ?? '0').toString(),
        available: (j['available_qty'] ?? '0').toString(),
        packUomCode: j['pack_uom_code'] as String?,
        packCount: (j['pack_count'] as num?)?.toInt(),
        looseQty: j['loose_qty'] as String?,
        looseUomCode: j['loose_uom_code'] as String?,
        simpleQty: j['simple_qty'] as String?,
        lots: ((j['lots'] as List?) ?? const [])
            .map((e) => StockLotBalance.fromJson(Map<String, dynamic>.from(e as Map)))
            .toList(),
      );
}

final stockBalancesProvider =
    FutureProvider.autoDispose<List<StockBalance>>((ref) async {
  final api = ref.watch(v2dApiProvider);
  final rows = await api.getList('/inventory/balances/by-item');
  return rows
      .map((e) => StockBalance.fromJson(Map<String, dynamic>.from(e as Map)))
      .toList();
});

String _fmtQty(String raw) {
  final n = num.tryParse(raw);
  if (n == null) return raw;
  // Trim trailing zeros (e.g. "10.000000" → "10", "2.500000" → "2.5").
  var s = n.toStringAsFixed(3);
  if (s.contains('.')) s = s.replaceFirst(RegExp(r'0+$'), '').replaceFirst(RegExp(r'\.$'), '');
  return s;
}

class StockScreen extends ConsumerStatefulWidget {
  const StockScreen({super.key});

  @override
  ConsumerState<StockScreen> createState() => _StockScreenState();
}

class _StockScreenState extends ConsumerState<StockScreen> {
  String _filter = '';
  bool _hideZero = true;

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(stockBalancesProvider);
    return Scaffold(
      appBar: AppBar(
        leading: const V2dNavMenu(),
        title: const Text('Stock on hand'),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            icon: const Icon(Icons.refresh),
            onPressed: () => ref.invalidate(stockBalancesProvider),
          ),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
              child: TextField(
                decoration: const InputDecoration(
                  prefixIcon: Icon(Icons.search),
                  hintText: 'Filter by item / lot / store…',
                  isDense: true,
                  border: OutlineInputBorder(),
                ),
                onChanged: (v) => setState(() => _filter = v.trim().toLowerCase()),
              ),
            ),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 8),
              child: Row(
                children: [
                  Checkbox(
                    value: _hideZero,
                    onChanged: (v) => setState(() => _hideZero = v ?? true),
                  ),
                  const Text('Hide zero-qty', style: TextStyle(fontSize: 13)),
                ],
              ),
            ),
            Expanded(
              child: async.when(
                loading: () => const Center(child: CircularProgressIndicator()),
                error: (e, _) => _ErrorView(
                  message: '$e',
                  onRetry: () => ref.invalidate(stockBalancesProvider),
                ),
                data: (rows) {
                  final filtered = rows.where((r) {
                    if (_hideZero && (num.tryParse(r.qty) ?? 0) == 0) return false;
                    if (_filter.isEmpty) return true;
                    final hay = [
                      r.variantCode,
                      r.variantName,
                      r.locationCode,
                      r.locationName,
                      r.warehouseCode,
                      ...r.lots.map((l) => l.lotCode),
                    ].whereType<String>().map((s) => s.toLowerCase());
                    return hay.any((s) => s.contains(_filter));
                  }).toList()
                    ..sort((a, b) =>
                        (num.tryParse(b.qty) ?? 0).compareTo(num.tryParse(a.qty) ?? 0));

                  if (filtered.isEmpty) {
                    return const Center(
                      child: Text('No stock matches.',
                          style: TextStyle(color: V2dColors.textMuted)),
                    );
                  }
                  return RefreshIndicator(
                    onRefresh: () async => ref.invalidate(stockBalancesProvider),
                    child: ListView.separated(
                      padding: const EdgeInsets.fromLTRB(12, 4, 12, 24),
                      itemCount: filtered.length,
                      itemBuilder: (_, i) => _StockCard(balance: filtered[i]),
                      separatorBuilder: (_, __) => const SizedBox(height: 8),
                    ),
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _StockCard extends StatelessWidget {
  const _StockCard({required this.balance});
  final StockBalance balance;

  @override
  Widget build(BuildContext context) {
    final uom = balance.uomCode ?? '';
    final header = Padding(
      padding: const EdgeInsets.all(12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(balance.variantCode ?? '—',
                    style: const TextStyle(
                        fontFamily: 'monospace', fontWeight: FontWeight.w700)),
                if (balance.variantName != null)
                  Text(balance.variantName!,
                      style: const TextStyle(
                          color: V2dColors.textMuted, fontSize: 12)),
                const SizedBox(height: 2),
                Text(
                  '${balance.warehouseCode ?? '—'} · ${balance.locationCode ?? '—'}',
                  style: const TextStyle(color: V2dColors.textMuted, fontSize: 12),
                ),
              ],
            ),
          ),
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              if (balance.packUomCode != null && balance.packCount != null) ...[
                // Composite items: "10 BAG26 (260 KG)" — the on-hand in the
                // composite unit, with the converted simple total in parens
                // (plus a loose remainder when a partial pack is left).
                Text(
                  '${balance.packCount} ${balance.packUomCode}'
                  '${(num.tryParse(balance.looseQty ?? '0') ?? 0) > 0 ? ' + ${_fmtQty(balance.looseQty!)} ${balance.looseUomCode ?? ''}' : ''}',
                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
                ),
                Text('(${_fmtQty(balance.simpleQty ?? balance.qty)} ${balance.looseUomCode ?? uom})',
                    style: const TextStyle(color: V2dColors.textMuted, fontSize: 11)),
              ] else
                Text('${_fmtQty(balance.qty)} $uom',
                    style: const TextStyle(
                        fontWeight: FontWeight.w700, fontSize: 16)),
              if ((num.tryParse(balance.reserved) ?? 0) != 0)
                Text('avail ${_fmtQty(balance.available)} $uom',
                    style: const TextStyle(
                        color: V2dColors.textMuted, fontSize: 11)),
              Text(
                balance.hasLotBreakup ? '${balance.lots.length} lot(s)' : '',
                style: const TextStyle(color: V2dColors.textMuted, fontSize: 11),
              ),
            ],
          ),
        ],
      ),
    );

    final card = Material(
      color: V2dColors.surface,
      borderRadius: BorderRadius.circular(12),
      elevation: 1,
      child: Container(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: V2dColors.surfaceMuted),
        ),
        child: balance.hasLotBreakup
            ? Theme(
                data: Theme.of(context)
                    .copyWith(dividerColor: Colors.transparent),
                child: ExpansionTile(
                  tilePadding: EdgeInsets.zero,
                  childrenPadding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
                  title: header,
                  children: [
                    for (var i = 0; i < balance.lots.length; i++)
                      _LotRow(lot: balance.lots[i], index: i, uom: uom),
                  ],
                ),
              )
            : header,
      ),
    );
    return card;
  }
}

class _LotRow extends StatelessWidget {
  const _LotRow({required this.lot, required this.index, required this.uom});
  final StockLotBalance lot;
  final int index;
  final String uom;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(vertical: 6, horizontal: 8),
      decoration: BoxDecoration(
        color: V2dColors.surfaceMuted,
        borderRadius: BorderRadius.circular(8),
      ),
      margin: const EdgeInsets.only(bottom: 6),
      child: Row(
        children: [
          Text('#${index + 1}',
              style: const TextStyle(color: V2dColors.textMuted, fontSize: 11)),
          const SizedBox(width: 8),
          Expanded(
            child: Row(
              children: [
                Text(lot.lotCode ?? 'no lot',
                    style: TextStyle(
                      fontFamily: lot.lotCode != null ? 'monospace' : null,
                      color: lot.lotCode != null
                          ? V2dColors.textPrimary
                          : V2dColors.textMuted,
                      fontSize: 12,
                    )),
                if (index == 0) ...[
                  const SizedBox(width: 6),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
                    decoration: BoxDecoration(
                      color: V2dColors.success.withValues(alpha: 0.12),
                      borderRadius: BorderRadius.circular(4),
                    ),
                    child: const Text('FIFO next',
                        style: TextStyle(color: V2dColors.success, fontSize: 10)),
                  ),
                ],
              ],
            ),
          ),
          Text('${_fmtQty(lot.qty)} $uom',
              style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
        ],
      ),
    );
  }
}

class _ErrorView extends StatelessWidget {
  const _ErrorView({required this.message, required this.onRetry});
  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.cloud_off, color: V2dColors.textMuted, size: 40),
            const SizedBox(height: 12),
            Text('Could not load stock.\n$message',
                textAlign: TextAlign.center,
                style: const TextStyle(color: V2dColors.textMuted, fontSize: 13)),
            const SizedBox(height: 16),
            FilledButton(onPressed: onRetry, child: const Text('Retry')),
          ],
        ),
      ),
    );
  }
}
