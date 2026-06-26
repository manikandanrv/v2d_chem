// Phase MMI-INVOICE — scan a supplier invoice and receive it end-to-end
// from the handset: capture → Gemini OCR → review → commit (match/create
// supplier + items, receive stock into the default store, record the bill
// in Accounts Payable).

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';

import '../../api/v2d_api.dart';
import '../common/nav_menu.dart';
import '../voice/defaults_service.dart';
import '../voice/genai_config.dart';
import '../voice/gemini_voice_client.dart';
import '../../theme/v2d_theme.dart';
import 'goods_receipt_api.dart';

class InvoiceReceiptScreen extends ConsumerStatefulWidget {
  const InvoiceReceiptScreen({super.key});

  @override
  ConsumerState<InvoiceReceiptScreen> createState() => _InvoiceReceiptScreenState();
}

class _InvoiceReceiptScreenState extends ConsumerState<InvoiceReceiptScreen> {
  XFile? _file;
  bool _busy = false;
  Map<String, dynamic>? _proposed; // the parsed invoice body
  Map<String, dynamic>? _result; // commit summary

  Future<void> _pick(ImageSource src) async {
    final x = await ImagePicker().pickImage(source: src, maxWidth: 2400, imageQuality: 85);
    if (x != null) {
      setState(() {
        _file = x;
        _proposed = null;
        _result = null;
      });
    }
  }

  String _mime(String name) {
    final l = name.toLowerCase();
    if (l.endsWith('.pdf')) return 'application/pdf';
    if (l.endsWith('.png')) return 'image/png';
    if (l.endsWith('.webp')) return 'image/webp';
    return 'image/jpeg';
  }

  Future<void> _scan() async {
    final file = _file;
    if (file == null) {
      _toast('Capture or pick the invoice first.');
      return;
    }
    setState(() => _busy = true);
    try {
      // Extract on the handset via Gemini Vision (same direct-call path
      // as voice — no server-side genai SDK required), then the commit
      // endpoint matches/creates against the masters.
      final cfg = await ref.read(geminiConfigServiceProvider).refresh();
      if (!cfg.configured) {
        _toast('No AI key on this device — refresh it in Settings.');
        return;
      }
      final bytes = await file.readAsBytes();
      final proposed = await ref.read(geminiVoiceClientProvider).parseInvoiceImage(
            apiKey: cfg.apiKey!,
            model: cfg.model,
            imageBytes: bytes,
            mimeType: file.mimeType ?? _mime(file.name),
          );
      if ((proposed['lines'] as List?)?.isEmpty ?? true) {
        _toast('Could not read any line items — try a clearer photo.');
        return;
      }
      setState(() => _proposed = proposed);
    } on DioException catch (e) {
      _toast('Scan failed: ${_msg(e)}');
    } catch (e) {
      _toast('Scan failed: $e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _commit(String storeCode) async {
    final proposed = _proposed;
    if (proposed == null) return;
    setState(() => _busy = true);
    try {
      final api = ref.read(goodsReceiptApiProvider);
      final r = await api.commitInvoiceReceipt(
        proposed: proposed,
        locationCode: storeCode,
        autoCreate: true,
      );
      if (!mounted) return;
      setState(() {
        _result = r;
        _proposed = null;
        _file = null;
      });
    } on DioException catch (e) {
      _toast('Receive failed: ${_msg(e)}');
    } catch (e) {
      _toast('Receive failed: $e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _msg(DioException e) {
    final inner = e.error;
    return inner is ApiError ? inner.message : (e.message ?? 'error');
  }

  void _toast(String m) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(m)));
  }

  @override
  Widget build(BuildContext context) {
    final defaultsAsync = ref.watch(voiceDefaultsProvider);
    final storeCode = defaultsAsync.asData?.value.locationCode;

    return Scaffold(
      appBar: AppBar(
        leading: const V2dNavMenu(),
        title: const Text('Scan invoice'),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (_result != null) _resultCard(_result!),
              if (_result == null) ...[
                _captureCard(),
                const SizedBox(height: 12),
                if (_proposed != null) _reviewCard(storeCode),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _captureCard() {
    return _card(Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Capture the supplier invoice',
            style: TextStyle(fontWeight: FontWeight.w700)),
        const SizedBox(height: 4),
        const Text('Photograph the bill; the app reads supplier, items, '
            'quantity and price.',
            style: TextStyle(color: V2dColors.textMuted, fontSize: 12)),
        const SizedBox(height: 12),
        if (_file != null)
          Text('📄 ${_file!.name}', style: const TextStyle(fontSize: 12)),
        const SizedBox(height: 8),
        Row(children: [
          Expanded(
            child: OutlinedButton.icon(
              onPressed: _busy ? null : () => _pick(ImageSource.camera),
              icon: const Icon(Icons.photo_camera),
              label: const Text('Camera'),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: OutlinedButton.icon(
              onPressed: _busy ? null : () => _pick(ImageSource.gallery),
              icon: const Icon(Icons.photo_library_outlined),
              label: const Text('Gallery'),
            ),
          ),
        ]),
        const SizedBox(height: 8),
        FilledButton.icon(
          onPressed: (_busy || _file == null) ? null : _scan,
          icon: _busy
              ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
              : const Icon(Icons.document_scanner_outlined),
          label: Text(_busy ? 'Scanning…' : 'Scan invoice'),
        ),
      ],
    ));
  }

  Widget _reviewCard(String? storeCode) {
    final p = _proposed!;
    final lines = (p['lines'] as List?) ?? const [];
    return _card(Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Review & receive', style: TextStyle(fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        _kv('Supplier', p['supplier_name']?.toString() ?? '—'),
        _kv('Invoice #', p['dc_invoice_no']?.toString() ?? '—'),
        _kv('Date', p['invoice_date']?.toString() ?? '—'),
        _kv('Receive into', storeCode ?? '— set a default store —'),
        const Divider(height: 20),
        ...lines.map((e) {
          final m = Map<String, dynamic>.from(e as Map);
          return Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Padding(
                  padding: EdgeInsets.only(top: 2),
                  child: Icon(Icons.fiber_manual_record, size: 8, color: V2dColors.textMuted),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(m['description']?.toString() ?? 'Item',
                          style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
                      Text(
                        '${m['qty'] ?? '?'} ${m['uom_code'] ?? ''}'
                        '${m['unit_price'] != null ? ' @ ₹${m['unit_price']}' : ''}',
                        style: const TextStyle(color: V2dColors.textMuted, fontSize: 12),
                      ),
                    ],
                  ),
                ),
                if (m['line_total'] != null)
                  Text('₹${m['line_total']}',
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
              ],
            ),
          );
        }),
        const SizedBox(height: 4),
        const Text('On receive, items are matched to your catalog; '
            'unmatched items and the supplier are created automatically.',
            style: TextStyle(color: V2dColors.textMuted, fontSize: 11)),
        const SizedBox(height: 12),
        FilledButton.icon(
          onPressed: (_busy || storeCode == null) ? null : () => _commit(storeCode),
          icon: const Icon(Icons.inventory_2_outlined),
          label: Text(_busy ? 'Receiving…' : 'Receive & record invoice'),
        ),
        if (storeCode == null)
          const Padding(
            padding: EdgeInsets.only(top: 6),
            child: Text('Set a default store in Voice → Defaults first.',
                style: TextStyle(color: V2dColors.danger, fontSize: 11)),
          ),
      ],
    ));
  }

  Widget _resultCard(Map<String, dynamic> r) {
    final received = (r['received'] as List?) ?? const [];
    final created = (r['created_items'] as List?) ?? const [];
    return _card(Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(children: const [
          Icon(Icons.check_circle, color: V2dColors.success),
          SizedBox(width: 8),
          Text('Invoice received', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
        ]),
        const SizedBox(height: 8),
        _kv('Invoice #', r['invoice_number']?.toString() ?? '—'),
        _kv('Into store', r['store_code']?.toString() ?? '—'),
        _kv('Total', '₹${r['total'] ?? '0'}'),
        _kv('Items received', '${received.length}'),
        if (created.isNotEmpty) _kv('New items created', '${created.length}'),
        if (r['supplier_created'] == true) _kv('Supplier', 'created new'),
        const SizedBox(height: 12),
        FilledButton.tonalIcon(
          onPressed: () => setState(() => _result = null),
          icon: const Icon(Icons.add),
          label: const Text('Scan another'),
        ),
      ],
    ));
  }

  Widget _card(Widget child) => Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: V2dColors.surface,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: V2dColors.surfaceMuted),
        ),
        child: child,
      );

  Widget _kv(String k, String v) => Padding(
        padding: const EdgeInsets.only(bottom: 4),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            SizedBox(width: 110, child: Text(k, style: const TextStyle(color: V2dColors.textMuted, fontSize: 12))),
            Expanded(child: Text(v, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13))),
          ],
        ),
      );
}
