// Phase MMI — Daily stock report on mobile: movements + opening/closing
// balances for a chosen day, with an Excel (.xlsx) download/share.

import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import '../../api/v2d_api.dart';
import '../common/nav_menu.dart';
import '../../theme/v2d_theme.dart';

class StockReportScreen extends ConsumerStatefulWidget {
  const StockReportScreen({super.key});

  @override
  ConsumerState<StockReportScreen> createState() => _StockReportScreenState();
}

class _StockReportScreenState extends ConsumerState<StockReportScreen> {
  DateTime _date = DateTime.now();
  bool _loading = false;
  bool _downloading = false;
  Map<String, dynamic>? _report;
  String? _error;

  String get _dateStr =>
      '${_date.year.toString().padLeft(4, '0')}-${_date.month.toString().padLeft(2, '0')}-${_date.day.toString().padLeft(2, '0')}';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final r = await ref.read(v2dApiProvider).get('/inventory/reports/daily-stock?date=$_dateStr');
      if (mounted) setState(() => _report = r);
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _pickDate() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: _date,
      firstDate: DateTime(2024),
      lastDate: DateTime.now().add(const Duration(days: 1)),
    );
    if (picked != null) {
      setState(() => _date = picked);
      _load();
    }
  }

  Future<void> _download() async {
    setState(() => _downloading = true);
    try {
      final resp = await ref.read(v2dApiProvider).dio.get<List<int>>(
            '/inventory/reports/daily-stock.xlsx?date=$_dateStr',
            options: Options(responseType: ResponseType.bytes),
          );
      final dir = await getTemporaryDirectory();
      final file = File('${dir.path}/stock-report-$_dateStr.xlsx');
      await file.writeAsBytes(resp.data ?? const []);
      await Share.shareXFiles([XFile(file.path)], text: 'Stock report $_dateStr');
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Download failed: $e')));
      }
    } finally {
      if (mounted) setState(() => _downloading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final report = _report;
    return Scaffold(
      appBar: AppBar(
        leading: const V2dNavMenu(),
        title: const Text('Stock report'),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            icon: const Icon(Icons.refresh),
            onPressed: _loading ? null : _load,
          ),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 10, 12, 4),
              child: Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: _pickDate,
                      icon: const Icon(Icons.calendar_today, size: 16),
                      label: Text(_dateStr),
                    ),
                  ),
                  const SizedBox(width: 8),
                  FilledButton.icon(
                    onPressed: (_downloading || report == null) ? null : _download,
                    icon: _downloading
                        ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                        : const Icon(Icons.download),
                    label: const Text('Excel'),
                  ),
                ],
              ),
            ),
            if (report != null) _summaryBar(report),
            Expanded(
              child: _loading
                  ? const Center(child: CircularProgressIndicator())
                  : _error != null
                      ? Center(
                          child: Padding(
                            padding: const EdgeInsets.all(24),
                            child: Text('Could not load report.\n$_error',
                                textAlign: TextAlign.center,
                                style: const TextStyle(color: V2dColors.textMuted)),
                          ),
                        )
                      : report == null
                          ? const SizedBox.shrink()
                          : _body(report),
            ),
          ],
        ),
      ),
    );
  }

  Widget _summaryBar(Map<String, dynamic> report) {
    final s = (report['summary'] as Map?) ?? const {};
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
      child: Wrap(spacing: 12, children: [
        _chip('${s['items'] ?? 0} items'),
        _chip('${s['movements'] ?? 0} moves'),
        _chip('Recv ${s['total_receipts'] ?? 0}'),
        _chip('Issue ${s['total_issues'] ?? 0}'),
      ]),
    );
  }

  Widget _chip(String t) => Text(t, style: const TextStyle(fontSize: 12, color: V2dColors.textMuted));

  Widget _body(Map<String, dynamic> report) {
    final balances = (report['balances'] as List?) ?? const [];
    final movements = (report['movements'] as List?) ?? const [];
    return ListView(
      padding: const EdgeInsets.fromLTRB(12, 6, 12, 24),
      children: [
        _section('Daily stock balance'),
        if (balances.isEmpty) _empty('No balances.'),
        ...balances.map((e) => _balanceCard(Map<String, dynamic>.from(e as Map))),
        const SizedBox(height: 14),
        _section('Daily stock movement'),
        if (movements.isEmpty) _empty('No movements.'),
        ...movements.map((e) => _movementRow(Map<String, dynamic>.from(e as Map))),
      ],
    );
  }

  Widget _section(String t) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Text(t, style: const TextStyle(fontWeight: FontWeight.w700)),
      );

  Widget _empty(String t) =>
      Padding(padding: const EdgeInsets.all(8), child: Text(t, style: const TextStyle(color: V2dColors.textMuted)));

  Widget _balanceCard(Map<String, dynamic> b) {
    final uom = b['uom_code'] ?? '';
    return Container(
      margin: const EdgeInsets.only(bottom: 6),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: V2dColors.surface,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: V2dColors.surfaceMuted),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            Expanded(
              child: Text(b['item_name']?.toString() ?? b['variant_code']?.toString() ?? 'Item',
                  style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
            ),
            Text('${b['closing']} $uom', style: const TextStyle(fontWeight: FontWeight.w700)),
          ]),
          const SizedBox(height: 2),
          Text(
            'Opening ${b['opening']} · +Recv ${b['receipts']} · −Issue ${b['issues']}'
            '${(num.tryParse('${b['adjustments']}') ?? 0) != 0 ? ' · Adj ${b['adjustments']}' : ''} $uom',
            style: const TextStyle(color: V2dColors.textMuted, fontSize: 11),
          ),
        ],
      ),
    );
  }

  Widget _movementRow(Map<String, dynamic> m) {
    final t = (m['time']?.toString() ?? '');
    final time = t.length >= 19 ? t.substring(11, 19) : t;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(width: 56, child: Text(time, style: const TextStyle(fontSize: 11, color: V2dColors.textMuted))),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('${m['kind']} · ${m['variant_code'] ?? ''}',
                    style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
                Text(
                  '${m['qty']} ${m['uom_code'] ?? ''} @ ${m['location_code'] ?? '—'}'
                  '${m['cost_centre'] != null ? ' → ${m['cost_centre']}' : ''}'
                  '${m['reference'] != null ? ' · ${m['reference']}' : ''}',
                  style: const TextStyle(fontSize: 11, color: V2dColors.textMuted),
                ),
                if (m['by'] != null)
                  Text('by ${m['by']}',
                      style: const TextStyle(fontSize: 10, color: V2dColors.textMuted, fontStyle: FontStyle.italic)),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
