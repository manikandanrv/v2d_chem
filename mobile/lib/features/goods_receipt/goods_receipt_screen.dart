// Phase MMI-GRN-OCR — Goods Receipt mobile capture screen.
//
// What the operator does on this screen:
//   1. Pick a gate entry (or pick an open DRAFT GRN to attach docs to).
//   2. Tap "Camera" or "Gallery" to capture / pick a photo of the
//      supplier's invoice or packing list.
//   3. Tap "Upload + OCR" to POST it to /purchasing/grn/ocr-scan; the
//      response carries a proposed-GRN body + a `needs` list that the
//      web-side reviewer will resolve. The mobile screen surfaces a
//      one-line summary ("12 lines, 2 need review") and gracefully
//      hands off — review + edit + save happens on the web.
//   4. Optional QR scan tap routes back into the existing /scan
//      surface so the operator can scan QR labels on packages they
//      just received (the QA-approve flow on the web side wires
//      those codes into handling units).
//
// We intentionally keep mobile *capture-only* per the user's spec —
// no per-line edit / QA approve on the phone. The web reviewer does
// the resolution.

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';

import '../../theme/v2d_theme.dart';
import 'goods_receipt_api.dart';

class GoodsReceiptScreen extends ConsumerStatefulWidget {
  const GoodsReceiptScreen({super.key});

  @override
  ConsumerState<GoodsReceiptScreen> createState() => _GoodsReceiptScreenState();
}

class _GoodsReceiptScreenState extends ConsumerState<GoodsReceiptScreen> {
  GateEntrySummary? _gate;
  GrnSummary? _grn;
  String _kind = 'INVOICE';
  XFile? _pickedFile;
  bool _busy = false;
  String? _lastSummary;

  Future<void> _pick(ImageSource src) async {
    final picker = ImagePicker();
    final x = await picker.pickImage(
      source: src,
      maxWidth: 2400,
      imageQuality: 85,
    );
    if (x != null) {
      setState(() => _pickedFile = x);
    }
  }

  Future<void> _scan() async {
    final file = _pickedFile;
    if (file == null) {
      _toast('Pick or capture a document first.');
      return;
    }
    if (_gate == null && _grn == null) {
      _toast('Pick a gate entry or open GRN first.');
      return;
    }
    setState(() {
      _busy = true;
      _lastSummary = null;
    });
    try {
      final api = ref.read(goodsReceiptApiProvider);
      final r = await api.ocrScan(
        filePath: file.path,
        fileName: file.name,
        mimeType: file.mimeType ?? _guessMime(file.name),
        kind: _kind,
        gateEntryId: _gate?.id,
        grnId: _grn?.id,
      );
      final lines = (r['proposed'] as Map?)?['lines'] as List? ?? const [];
      final needs = (r['needs'] as List?)?.length ?? 0;
      setState(() {
        _lastSummary = needs == 0
            ? '${lines.length} line(s) extracted — ready for web review.'
            : '${lines.length} line(s) extracted · $needs need review on the web.';
        _pickedFile = null;
      });
      _toast(_lastSummary!);
    } on DioException catch (e) {
      final detail = e.response?.data is Map
          ? (e.response!.data as Map)['detail']
          : e.message;
      _toast('OCR failed: $detail');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _uploadOnly() async {
    final file = _pickedFile;
    if (file == null) {
      _toast('Pick or capture a document first.');
      return;
    }
    if (_grn == null) {
      _toast('Pick an open GRN to attach to.');
      return;
    }
    setState(() => _busy = true);
    try {
      final api = ref.read(goodsReceiptApiProvider);
      await api.uploadOnly(
        grnId: _grn!.id,
        filePath: file.path,
        fileName: file.name,
        mimeType: file.mimeType ?? _guessMime(file.name),
        kind: _kind,
      );
      setState(() => _pickedFile = null);
      _toast('Uploaded to GRN ${_grn!.number}.');
    } on DioException catch (e) {
      final detail = e.response?.data is Map
          ? (e.response!.data as Map)['detail']
          : e.message;
      _toast('Upload failed: $detail');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _toast(String msg) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
  }

  String _guessMime(String name) {
    final lower = name.toLowerCase();
    if (lower.endsWith('.pdf')) return 'application/pdf';
    if (lower.endsWith('.png')) return 'image/png';
    if (lower.endsWith('.webp')) return 'image/webp';
    return 'image/jpeg';
  }

  @override
  Widget build(BuildContext context) {
    final gateAsync = ref.watch(_gateEntriesProvider);
    final grnAsync = ref.watch(_grnsProvider);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Goods receipt'),
        actions: [
          IconButton(
            tooltip: 'Scan QR / package codes',
            icon: const Icon(Icons.qr_code_scanner),
            onPressed: () => context.go('/scan'),
          ),
        ],
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const _SectionLabel('1. What are you receiving?'),
              gateAsync.when(
                loading: () => const LinearProgressIndicator(),
                error: (e, _) => Text('Failed to load gate entries: $e'),
                data: (entries) => _GatePicker(
                  entries: entries,
                  selected: _gate,
                  onChanged: (g) => setState(() {
                    _gate = g;
                    _grn = null;
                  }),
                ),
              ),
              const SizedBox(height: 8),
              Row(children: const [
                Expanded(child: Divider()),
                Padding(
                  padding: EdgeInsets.symmetric(horizontal: 8),
                  child: Text('or attach to an open GRN', style: TextStyle(color: V2dColors.textMuted)),
                ),
                Expanded(child: Divider()),
              ]),
              grnAsync.when(
                loading: () => const LinearProgressIndicator(),
                error: (e, _) => Text('Failed to load GRNs: $e'),
                data: (grns) => _GrnPicker(
                  grns: grns.where((g) => g.status == 'DRAFT').toList(),
                  selected: _grn,
                  onChanged: (g) => setState(() {
                    _grn = g;
                    _gate = null;
                  }),
                ),
              ),
              const SizedBox(height: 24),
              const _SectionLabel('2. Document type'),
              Wrap(
                spacing: 8,
                children: const [
                  _ChipValue(label: 'INVOICE'),
                  _ChipValue(label: 'PACKING_LIST'),
                  _ChipValue(label: 'DELIVERY_CHALLAN'),
                  _ChipValue(label: 'TEST_CERTIFICATE'),
                  _ChipValue(label: 'OTHER'),
                ].map((c) => _KindChip(
                      label: c.label,
                      selected: _kind == c.label,
                      onTap: () => setState(() => _kind = c.label),
                    )).toList(),
              ),
              const SizedBox(height: 24),
              const _SectionLabel('3. Capture the document'),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      icon: const Icon(Icons.photo_camera),
                      label: const Text('Camera'),
                      onPressed: _busy ? null : () => _pick(ImageSource.camera),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: OutlinedButton.icon(
                      icon: const Icon(Icons.photo_library),
                      label: const Text('Gallery'),
                      onPressed: _busy ? null : () => _pick(ImageSource.gallery),
                    ),
                  ),
                ],
              ),
              if (_pickedFile != null) ...[
                const SizedBox(height: 12),
                _FilePreview(file: _pickedFile!),
              ],
              const SizedBox(height: 24),
              const _SectionLabel('4. Send'),
              FilledButton.icon(
                icon: const Icon(Icons.auto_awesome),
                label: Text(_busy ? 'Sending…' : 'Upload + OCR (Gemini)'),
                onPressed: _busy ? null : _scan,
              ),
              const SizedBox(height: 8),
              OutlinedButton.icon(
                icon: const Icon(Icons.cloud_upload_outlined),
                label: const Text('Upload only (no OCR)'),
                onPressed: _busy || _grn == null ? null : _uploadOnly,
              ),
              if (_lastSummary != null) ...[
                const SizedBox(height: 16),
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: V2dColors.brand.withValues(alpha: 0.08),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Row(children: [
                    const Icon(Icons.check_circle, color: V2dColors.brand),
                    const SizedBox(width: 8),
                    Expanded(child: Text(_lastSummary!)),
                  ]),
                ),
              ],
              const SizedBox(height: 32),
              const Padding(
                padding: EdgeInsets.symmetric(horizontal: 4),
                child: Text(
                  'Tip: a stores user reviews + edits the extracted lines '
                  'on the web (Inventory → Goods receipts). The mobile app '
                  'is the capture surface — the editor / QA approver lives '
                  'on the desk.',
                  style: TextStyle(color: V2dColors.textMuted, fontSize: 12),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}


// ---------------------------------------------------------------------------
// Sub-widgets
// ---------------------------------------------------------------------------


class _SectionLabel extends StatelessWidget {
  const _SectionLabel(this.text);
  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Text(text, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14)),
    );
  }
}


class _GatePicker extends StatelessWidget {
  const _GatePicker({required this.entries, required this.selected, required this.onChanged});
  final List<GateEntrySummary> entries;
  final GateEntrySummary? selected;
  final ValueChanged<GateEntrySummary?> onChanged;

  @override
  Widget build(BuildContext context) {
    final pending = entries.where((g) => g.canReceive).toList();
    if (pending.isEmpty) {
      return const Text(
        'No NEW / ACKNOWLEDGED gate entries.',
        style: TextStyle(color: V2dColors.textMuted),
      );
    }
    return DropdownButtonFormField<GateEntrySummary?>(
      isExpanded: true,
      value: selected,
      decoration: const InputDecoration(
        labelText: 'Gate entry',
        border: OutlineInputBorder(),
        isDense: true,
      ),
      items: <DropdownMenuItem<GateEntrySummary?>>[
        const DropdownMenuItem<GateEntrySummary?>(value: null, child: Text('— none —')),
        ...pending.map((g) => DropdownMenuItem<GateEntrySummary?>(
              value: g,
              child: Text('${g.number} · ${g.status} · ${g.receiptType}'),
            )),
      ],
      onChanged: onChanged,
    );
  }
}


class _GrnPicker extends StatelessWidget {
  const _GrnPicker({required this.grns, required this.selected, required this.onChanged});
  final List<GrnSummary> grns;
  final GrnSummary? selected;
  final ValueChanged<GrnSummary?> onChanged;

  @override
  Widget build(BuildContext context) {
    if (grns.isEmpty) {
      return const Text(
        'No DRAFT GRNs.',
        style: TextStyle(color: V2dColors.textMuted),
      );
    }
    return DropdownButtonFormField<GrnSummary?>(
      isExpanded: true,
      value: selected,
      decoration: const InputDecoration(
        labelText: 'Open GRN',
        border: OutlineInputBorder(),
        isDense: true,
      ),
      items: <DropdownMenuItem<GrnSummary?>>[
        const DropdownMenuItem<GrnSummary?>(value: null, child: Text('— none —')),
        ...grns.map((g) => DropdownMenuItem<GrnSummary?>(
              value: g,
              child: Text('${g.number} · ${g.dcInvoiceNo ?? "—"}'),
            )),
      ],
      onChanged: onChanged,
    );
  }
}


class _ChipValue {
  const _ChipValue({required this.label});
  final String label;
}


class _KindChip extends StatelessWidget {
  const _KindChip({required this.label, required this.selected, required this.onTap});
  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return ChoiceChip(
      label: Text(label),
      selected: selected,
      onSelected: (_) => onTap(),
    );
  }
}


class _FilePreview extends StatelessWidget {
  const _FilePreview({required this.file});
  final XFile file;

  @override
  Widget build(BuildContext context) {
    final lower = file.name.toLowerCase();
    final isPdf = lower.endsWith('.pdf');
    return Container(
      padding: const EdgeInsets.all(8),
      decoration: BoxDecoration(
        color: V2dColors.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: V2dColors.surfaceMuted),
      ),
      child: Row(children: [
        Icon(isPdf ? Icons.picture_as_pdf : Icons.image, color: V2dColors.brand, size: 28),
        const SizedBox(width: 8),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(file.name, style: const TextStyle(fontWeight: FontWeight.w500)),
              Text('Ready to upload', style: const TextStyle(color: V2dColors.textMuted, fontSize: 12)),
            ],
          ),
        ),
      ]),
    );
  }
}


// ---------------------------------------------------------------------------
// Providers
// ---------------------------------------------------------------------------


final _gateEntriesProvider = FutureProvider<List<GateEntrySummary>>((ref) {
  return ref.watch(goodsReceiptApiProvider).listGateEntries();
});

final _grnsProvider = FutureProvider<List<GrnSummary>>((ref) {
  return ref.watch(goodsReceiptApiProvider).listGrns();
});
