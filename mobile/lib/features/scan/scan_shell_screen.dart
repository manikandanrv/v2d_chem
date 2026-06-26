// Phase MMI-MOBILE — Scan & voice shell.
//
// Five tabs sharing the same ScanApi + ScanOutbox. Touch-optimized
// (48dp+ tap targets, haptic on submit, autoscroll-to-error toast,
// number-pad keyboards for qty / cost inputs). When offline, the
// outbox swallows the submit and drains via /scan/batch once
// connectivity returns.

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../common/nav_menu.dart';
import '../../theme/v2d_theme.dart';
import 'scan_api.dart';
import 'scan_outbox.dart';

class ScanShellScreen extends ConsumerStatefulWidget {
  const ScanShellScreen({super.key});

  @override
  ConsumerState<ScanShellScreen> createState() => _ScanShellScreenState();
}

class _ScanShellScreenState extends ConsumerState<ScanShellScreen>
    with SingleTickerProviderStateMixin {
  late final TabController _tab;

  @override
  void initState() {
    super.initState();
    _tab = TabController(length: 5, vsync: this);
  }

  @override
  void dispose() {
    _tab.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        leading: const V2dNavMenu(),
        title: const Text('Scan & voice'),
        bottom: TabBar(
          controller: _tab,
          isScrollable: true,
          tabs: const [
            Tab(text: 'Resolve'),
            Tab(text: 'Receive'),
            Tab(text: 'Issue'),
            Tab(text: 'Count'),
            Tab(text: 'Voice'),
          ],
        ),
        actions: [
          IconButton(
            tooltip: 'Force drain outbox',
            icon: const Icon(Icons.cloud_sync),
            onPressed: () async {
              final messenger = ScaffoldMessenger.of(context);
              await ref.read(scanOutboxProvider).drain();
              final n = await ref.read(scanOutboxProvider).pendingCount();
              if (!mounted) return;
              messenger.showSnackBar(
                SnackBar(content: Text('$n action(s) still pending.')),
              );
            },
          ),
        ],
      ),
      body: TabBarView(
        controller: _tab,
        children: const [
          _ResolveTab(),
          _ReceiveTab(),
          _IssueTab(),
          _CountTab(),
          _VoiceTab(),
        ],
      ),
    );
  }
}


// ---------------------------------------------------------------------------
// Shared helpers
// ---------------------------------------------------------------------------


Widget _bigField({
  required String label,
  required TextEditingController controller,
  TextInputType keyboard = TextInputType.text,
  bool autoUpper = false,
  String? hint,
}) {
  return Padding(
    padding: const EdgeInsets.symmetric(vertical: 8),
    child: TextField(
      controller: controller,
      keyboardType: keyboard,
      textCapitalization: autoUpper
          ? TextCapitalization.characters
          : TextCapitalization.none,
      style: const TextStyle(fontSize: 18),
      decoration: InputDecoration(
        labelText: label,
        hintText: hint,
        border: const OutlineInputBorder(),
        contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 16),
      ),
    ),
  );
}


Widget _primary({
  required String label,
  required VoidCallback? onPressed,
  bool busy = false,
}) {
  return SizedBox(
    width: double.infinity,
    height: 56,
    child: ElevatedButton(
      onPressed: busy ? null : onPressed,
      style: ElevatedButton.styleFrom(
        backgroundColor: V2dColors.brand,
        foregroundColor: Colors.white,
        textStyle: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
      ),
      child: busy
          ? const SizedBox(
              height: 20, width: 20,
              child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
            )
          : Text(label),
    ),
  );
}


void _toast(BuildContext c, String msg, {bool error = false}) {
  ScaffoldMessenger.of(c).showSnackBar(SnackBar(
    backgroundColor: error ? Colors.red.shade700 : null,
    content: Text(msg),
    duration: Duration(seconds: error ? 5 : 3),
  ));
}


// ---------------------------------------------------------------------------
// Resolve tab
// ---------------------------------------------------------------------------


class _ResolveTab extends ConsumerStatefulWidget {
  const _ResolveTab();

  @override
  ConsumerState<_ResolveTab> createState() => _ResolveTabState();
}

class _ResolveTabState extends ConsumerState<_ResolveTab> {
  final _code = TextEditingController();
  Map<String, dynamic>? _result;
  bool _busy = false;

  Future<void> _resolve() async {
    setState(() {
      _busy = true;
      _result = null;
    });
    try {
      final r = await ref.read(scanApiProvider).resolve(_code.text);
      setState(() => _result = r);
      HapticFeedback.lightImpact();
    } catch (e) {
      if (!mounted) return;
      _toast(context, 'Resolve failed: $e', error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _bigField(
            label: 'QR / scan code',
            controller: _code,
            autoUpper: true,
            hint: 'e.g. ABC23456',
          ),
          const SizedBox(height: 8),
          _primary(label: 'Resolve', busy: _busy, onPressed: _code.text.isEmpty ? null : _resolve),
          if (_result != null) ...[
            const SizedBox(height: 16),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            _result!['label']?.toString() ?? _result!['code']?.toString() ?? '?',
                            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
                          ),
                        ),
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                          decoration: BoxDecoration(
                            color: Colors.grey.shade200,
                            borderRadius: BorderRadius.circular(4),
                          ),
                          child: Text(
                            '${_result!['kind']}',
                            style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w500),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    ..._renderContext(_result!['context'] as Map<String, dynamic>? ?? {}),
                  ],
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }

  List<Widget> _renderContext(Map<String, dynamic> ctx) {
    return ctx.entries.map((e) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(
          children: [
            Expanded(
              flex: 2,
              child: Text(
                e.key,
                style: TextStyle(fontSize: 13, color: Colors.grey.shade700),
              ),
            ),
            Expanded(
              flex: 3,
              child: Text(
                e.value?.toString() ?? '—',
                style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w500),
              ),
            ),
          ],
        ),
      );
    }).toList();
  }
}


// ---------------------------------------------------------------------------
// Receive tab
// ---------------------------------------------------------------------------


class _ReceiveTab extends ConsumerStatefulWidget {
  const _ReceiveTab();

  @override
  ConsumerState<_ReceiveTab> createState() => _ReceiveTabState();
}

class _ReceiveTabState extends ConsumerState<_ReceiveTab> {
  final _loc = TextEditingController();
  final _variant = TextEditingController();
  final _qty = TextEditingController();
  final _uom = TextEditingController(text: 'KG');
  final _cost = TextEditingController();
  final _lot = TextEditingController();
  bool _busy = false;

  Future<void> _submit() async {
    if (_loc.text.isEmpty || _variant.text.isEmpty || _qty.text.isEmpty) {
      _toast(context, 'Fill location, variant, qty.', error: true);
      return;
    }
    setState(() => _busy = true);
    final params = {
      'location_code': _loc.text.trim(),
      'variant_code': _variant.text.trim(),
      'qty': _qty.text.trim(),
      'primary_uom_code': _uom.text.trim().toUpperCase(),
      if (_cost.text.isNotEmpty) 'unit_cost': _cost.text.trim(),
      if (_lot.text.isNotEmpty) 'lot_code': _lot.text.trim(),
    };
    try {
      await ref.read(scanOutboxProvider).enqueue(
        action: 'receive', parameters: params,
      );
      HapticFeedback.mediumImpact();
      if (!mounted) return;
      _toast(context, 'Queued — drains when online.');
      _qty.clear();
      _cost.clear();
      _lot.clear();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Column(
        children: [
          _bigField(label: 'Location code', controller: _loc, autoUpper: true),
          _bigField(label: 'Variant code', controller: _variant, autoUpper: true),
          _bigField(label: 'Qty', controller: _qty, keyboard: const TextInputType.numberWithOptions(decimal: true)),
          _bigField(label: 'UoM (KG / PCS / M)', controller: _uom, autoUpper: true),
          _bigField(label: 'Unit cost (optional)', controller: _cost, keyboard: const TextInputType.numberWithOptions(decimal: true)),
          _bigField(label: 'Lot code (optional)', controller: _lot, autoUpper: true),
          const SizedBox(height: 16),
          _primary(label: 'Receive stock', busy: _busy, onPressed: _submit),
        ],
      ),
    );
  }
}


// ---------------------------------------------------------------------------
// Issue tab
// ---------------------------------------------------------------------------


class _IssueTab extends ConsumerStatefulWidget {
  const _IssueTab();

  @override
  ConsumerState<_IssueTab> createState() => _IssueTabState();
}

class _IssueTabState extends ConsumerState<_IssueTab> {
  final _mr = TextEditingController();
  final _line = TextEditingController(text: '1');
  final _qty = TextEditingController();
  final _lot = TextEditingController();
  bool _busy = false;

  Future<void> _submit() async {
    if (_mr.text.isEmpty || _line.text.isEmpty || _qty.text.isEmpty) {
      _toast(context, 'Fill request, line, qty.', error: true);
      return;
    }
    setState(() => _busy = true);
    final params = {
      'material_request_number': _mr.text.trim(),
      'line_no': int.tryParse(_line.text.trim()) ?? 1,
      'qty': _qty.text.trim(),
      if (_lot.text.isNotEmpty) 'lot_code': _lot.text.trim(),
    };
    try {
      await ref.read(scanOutboxProvider).enqueue(
        action: 'issue', parameters: params,
      );
      HapticFeedback.mediumImpact();
      if (!mounted) return;
      _toast(context, 'Queued — drains when online.');
      _qty.clear();
      _lot.clear();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Column(
        children: [
          _bigField(label: 'Material request #', controller: _mr, autoUpper: true),
          _bigField(label: 'Line #', controller: _line, keyboard: TextInputType.number),
          _bigField(label: 'Qty', controller: _qty, keyboard: const TextInputType.numberWithOptions(decimal: true)),
          _bigField(label: 'Lot code (optional)', controller: _lot, autoUpper: true),
          const SizedBox(height: 16),
          _primary(label: 'Issue stock', busy: _busy, onPressed: _submit),
        ],
      ),
    );
  }
}


// ---------------------------------------------------------------------------
// Count tab
// ---------------------------------------------------------------------------


class _CountTab extends ConsumerStatefulWidget {
  const _CountTab();

  @override
  ConsumerState<_CountTab> createState() => _CountTabState();
}

class _CountTabState extends ConsumerState<_CountTab> {
  final _sc = TextEditingController();
  final _loc = TextEditingController();
  final _variant = TextEditingController();
  final _counted = TextEditingController();
  final _uom = TextEditingController(text: 'KG');
  final _lot = TextEditingController();
  bool _busy = false;

  Future<void> _submit() async {
    if (_sc.text.isEmpty || _loc.text.isEmpty || _variant.text.isEmpty || _counted.text.isEmpty) {
      _toast(context, 'Fill count #, location, variant, counted qty.', error: true);
      return;
    }
    setState(() => _busy = true);
    final params = {
      'stock_count_number': _sc.text.trim(),
      'location_code': _loc.text.trim(),
      'variant_code': _variant.text.trim(),
      'counted_qty': _counted.text.trim(),
      'primary_uom_code': _uom.text.trim().toUpperCase(),
      if (_lot.text.isNotEmpty) 'lot_code': _lot.text.trim(),
    };
    try {
      await ref.read(scanOutboxProvider).enqueue(
        action: 'count', parameters: params,
      );
      HapticFeedback.mediumImpact();
      if (!mounted) return;
      _toast(context, 'Queued — drains when online.');
      _counted.clear();
      _lot.clear();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Column(
        children: [
          _bigField(label: 'Stock count #', controller: _sc, autoUpper: true),
          _bigField(label: 'Location code', controller: _loc, autoUpper: true),
          _bigField(label: 'Variant code', controller: _variant, autoUpper: true),
          _bigField(label: 'Counted qty', controller: _counted, keyboard: const TextInputType.numberWithOptions(decimal: true)),
          _bigField(label: 'UoM', controller: _uom, autoUpper: true),
          _bigField(label: 'Lot code (optional)', controller: _lot, autoUpper: true),
          const SizedBox(height: 16),
          _primary(label: 'Save count', busy: _busy, onPressed: _submit),
        ],
      ),
    );
  }
}


// ---------------------------------------------------------------------------
// Voice tab — parse then confirm + execute.
// ---------------------------------------------------------------------------


class _VoiceTab extends ConsumerStatefulWidget {
  const _VoiceTab();

  @override
  ConsumerState<_VoiceTab> createState() => _VoiceTabState();
}

class _VoiceTabState extends ConsumerState<_VoiceTab> {
  final _transcript = TextEditingController();
  Map<String, dynamic>? _proposed;
  bool _busy = false;

  Future<void> _parse() async {
    if (_transcript.text.trim().isEmpty) return;
    setState(() {
      _busy = true;
      _proposed = null;
    });
    try {
      final r = await ref.read(scanApiProvider).voiceParse(_transcript.text);
      setState(() => _proposed = r);
    } catch (e) {
      if (mounted) _toast(context, 'Parse failed: $e', error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _execute() async {
    final p = _proposed;
    if (p == null) return;
    final action = p['action'] as String?;
    if (action == null) {
      _toast(context, 'No recognised action.', error: true);
      return;
    }
    setState(() => _busy = true);
    try {
      await ref.read(scanOutboxProvider).enqueue(
        action: action, parameters: (p['parameters'] as Map).cast<String, dynamic>(),
      );
      HapticFeedback.mediumImpact();
      if (!mounted) return;
      _toast(context, '$action queued — drains when online.');
      setState(() {
        _proposed = null;
        _transcript.clear();
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextField(
            controller: _transcript,
            maxLines: 3,
            decoration: const InputDecoration(
              labelText: 'Transcript',
              hintText: 'e.g. receive 30 KG of YRN-30s-V1 at BIN-A',
              border: OutlineInputBorder(),
            ),
          ),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(child: _primary(label: 'Parse', busy: _busy, onPressed: _parse)),
          ]),
          if (_proposed != null) ...[
            const SizedBox(height: 16),
            Card(
              color: (_proposed!['action'] != null)
                  ? Colors.green.shade50
                  : Colors.red.shade50,
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Action: ${_proposed!['action'] ?? '—'}',
                      style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
                    ),
                    Text(
                      'Confidence: ${((_proposed!['confidence'] as num? ?? 0) * 100).toStringAsFixed(0)}%',
                      style: const TextStyle(fontSize: 13),
                    ),
                    const SizedBox(height: 8),
                    if (_proposed!['error'] != null)
                      Text(_proposed!['error']!.toString(),
                          style: TextStyle(color: Colors.red.shade800, fontSize: 13)),
                    if ((_proposed!['needs'] as List?)?.isNotEmpty ?? false)
                      Text('Missing: ${(_proposed!['needs'] as List).join(', ')}',
                          style: TextStyle(color: Colors.red.shade800, fontSize: 13)),
                    const SizedBox(height: 8),
                    Container(
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        color: Colors.white,
                        borderRadius: BorderRadius.circular(4),
                      ),
                      child: Text(
                        _formatParams(_proposed!['parameters'] as Map<String, dynamic>? ?? {}),
                        style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
                      ),
                    ),
                    const SizedBox(height: 12),
                    if (_proposed!['action'] != null)
                      _primary(label: 'Confirm + queue', busy: _busy, onPressed: _execute),
                  ],
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }

  String _formatParams(Map<String, dynamic> m) {
    if (m.isEmpty) return '(empty)';
    return m.entries.map((e) => '${e.key}: ${e.value}').join('\n');
  }
}
