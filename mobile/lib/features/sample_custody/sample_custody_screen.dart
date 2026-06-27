// V2D-CHM · LAB — lab-sample chain-of-custody screen.
//
// Pick a registered lab/retained sample, choose a custody action, add an
// optional note, and submit. Capture-only by design, matching the other
// shop-floor flows.

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'sample_custody_api.dart';

const _kActions = <String>['HANDOFF', 'RETURN', 'DISPOSE'];

class SampleCustodyScreen extends ConsumerStatefulWidget {
  const SampleCustodyScreen({super.key});

  @override
  ConsumerState<SampleCustodyScreen> createState() => _SampleCustodyScreenState();
}

class _SampleCustodyScreenState extends ConsumerState<SampleCustodyScreen> {
  List<LabSampleSummary> _samples = const [];
  String? _sampleId;
  String _action = _kActions.first;
  final _noteCtrl = TextEditingController();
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
    _noteCtrl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final samples = await ref.read(sampleCustodyApiProvider).samples();
      setState(() {
        _samples = samples;
        _sampleId = samples.isNotEmpty ? samples.first.id : null;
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
    final sampleId = _sampleId;
    if (sampleId == null) return;
    setState(() => _busy = true);
    try {
      await ref.read(sampleCustodyApiProvider).handoff(
            sampleId: sampleId,
            action: _action,
            note: _noteCtrl.text.trim(),
          );
      if (!mounted) return;
      _noteCtrl.clear();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Custody $_action recorded')),
      );
      await _load();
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
      appBar: AppBar(title: const Text('Sample custody')),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
              ? Center(child: Text(_error!))
              : _samples.isEmpty
                  ? const Center(child: Text('No active lab samples.'))
                  : Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          DropdownButtonFormField<String>(
                            initialValue: _sampleId,
                            decoration: const InputDecoration(labelText: 'Lab sample'),
                            items: [
                              for (final s in _samples)
                                DropdownMenuItem(
                                  value: s.id,
                                  child: Text('${s.code} · ${s.sampleType} · ${s.status}'),
                                ),
                            ],
                            onChanged: (v) => setState(() => _sampleId = v),
                          ),
                          const SizedBox(height: 12),
                          DropdownButtonFormField<String>(
                            initialValue: _action,
                            decoration: const InputDecoration(labelText: 'Action'),
                            items: [
                              for (final a in _kActions)
                                DropdownMenuItem(value: a, child: Text(a)),
                            ],
                            onChanged: (v) => setState(() => _action = v ?? _action),
                          ),
                          const SizedBox(height: 12),
                          TextField(
                            controller: _noteCtrl,
                            decoration: const InputDecoration(labelText: 'Note (optional)'),
                          ),
                          const SizedBox(height: 24),
                          FilledButton(
                            onPressed: _busy ? null : _submit,
                            child: Text(_busy ? 'Saving…' : 'Record custody'),
                          ),
                        ],
                      ),
                    ),
    );
  }
}
