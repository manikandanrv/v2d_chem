// V2D-CHM · BMF — in-process parameter capture screen.
//
// Pick an open batch ticket, choose a parameter, enter the measured value
// and unit, and submit. Capture-only by design (review/edit stays on the
// web desk), matching the other shop-floor capture flows.

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'batch_capture_api.dart';

const _kParameters = <String>[
  'temperature',
  'pH',
  'viscosity',
  'conductivity',
  'density',
  'mix_duration',
];

class BatchCaptureScreen extends ConsumerStatefulWidget {
  const BatchCaptureScreen({super.key});

  @override
  ConsumerState<BatchCaptureScreen> createState() => _BatchCaptureScreenState();
}

class _BatchCaptureScreenState extends ConsumerState<BatchCaptureScreen> {
  List<BatchTicketSummary> _tickets = const [];
  String? _ticketId;
  String _parameter = _kParameters.first;
  final _valueCtrl = TextEditingController();
  final _unitCtrl = TextEditingController();
  bool _loading = true;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _valueCtrl.dispose();
    _unitCtrl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final tickets = await ref.read(batchCaptureApiProvider).openTickets();
      setState(() {
        _tickets = tickets;
        _ticketId = tickets.isNotEmpty ? tickets.first.id : null;
        _loading = false;
      });
    } catch (e) {
      setState(() {
        _error = '$e';
        _loading = false;
      });
    }
  }

  Future<void> _submit() async {
    final ticketId = _ticketId;
    if (ticketId == null) return;
    setState(() => _busy = true);
    try {
      await ref.read(batchCaptureApiProvider).captureObservation(
            ticketId: ticketId,
            parameterCode: _parameter,
            value: _valueCtrl.text.trim(),
            unit: _unitCtrl.text.trim(),
          );
      if (!mounted) return;
      _valueCtrl.clear();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Captured $_parameter')),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Failed: $e')));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('In-process capture')),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
              ? Center(child: Text(_error!))
              : _tickets.isEmpty
                  ? const Center(child: Text('No open batch tickets.'))
                  : Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          DropdownButtonFormField<String>(
                            initialValue: _ticketId,
                            decoration: const InputDecoration(labelText: 'Batch ticket'),
                            items: [
                              for (final t in _tickets)
                                DropdownMenuItem(
                                  value: t.id,
                                  child: Text('${t.id.substring(0, 8)} · ${t.status}'),
                                ),
                            ],
                            onChanged: (v) => setState(() => _ticketId = v),
                          ),
                          const SizedBox(height: 12),
                          DropdownButtonFormField<String>(
                            initialValue: _parameter,
                            decoration: const InputDecoration(labelText: 'Parameter'),
                            items: [
                              for (final p in _kParameters)
                                DropdownMenuItem(value: p, child: Text(p)),
                            ],
                            onChanged: (v) => setState(() => _parameter = v ?? _parameter),
                          ),
                          const SizedBox(height: 12),
                          TextField(
                            controller: _valueCtrl,
                            keyboardType: const TextInputType.numberWithOptions(decimal: true),
                            decoration: const InputDecoration(labelText: 'Measured value'),
                          ),
                          const SizedBox(height: 12),
                          TextField(
                            controller: _unitCtrl,
                            decoration: const InputDecoration(labelText: 'Unit (optional)'),
                          ),
                          const SizedBox(height: 24),
                          FilledButton(
                            onPressed: _busy ? null : _submit,
                            child: Text(_busy ? 'Saving…' : 'Capture observation'),
                          ),
                        ],
                      ),
                    ),
    );
  }
}
