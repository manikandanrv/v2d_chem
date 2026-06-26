// Phase MMI-VOICE5 — multi-order voice inventory capture.
//
// Flow:
//   1. Resolve tenant defaults (plant / warehouse / location / lot /
//      kitchen) and pin them as a chip strip.
//   2. Pick ONE language for the screen (en-IN / ta-IN). Press the
//      mic and speak a full command in that language; speech_to_text
//      runs in continuous dictation mode (manual stop, doesn't cut off
//      on a short pause).
//   3. Tap "Add order" to push the spoken/typed command onto a list.
//      Repeat to queue many orders ("Receive 100 kg rice", "Issue 50
//      kg rice to kitchen", …). Each queued order is editable + and
//      deletable.
//   4. Tap "Parse all" → the whole list + grounding (item names/ids +
//      store names) goes to Gemini (gemini-3.1-flash-lite) in one
//      call, which returns one executable command per order.
//   5. Review the parsed commands (drop any that are wrong), then tap
//      "Execute all" → each runs via /inventory/voice/execute and the
//      per-order result is shown neatly.

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;

import '../../api/v2d_api.dart';
import '../common/nav_menu.dart';
import '../../theme/v2d_theme.dart';
import 'defaults_service.dart';
import 'gemini_voice_client.dart';
import 'genai_config.dart';
import 'voice_api.dart';
import 'voice_items.dart';

class VoiceScreen extends ConsumerStatefulWidget {
  const VoiceScreen({super.key});

  @override
  ConsumerState<VoiceScreen> createState() => _VoiceScreenState();
}

/// One parsed command + its execution outcome (filled on Execute all).
class _CmdRow {
  _CmdRow(this.order, this.cmd);
  final String order;
  GeminiCommand cmd;
  bool executed = false;
  String? resultText;
  String? errorText;
}

class _VoiceScreenState extends ConsumerState<VoiceScreen> {
  final stt.SpeechToText _speech = stt.SpeechToText();
  bool _sttAvailable = false;
  bool _listening = false;
  String _locale = 'en_IN'; // single screen language

  final TextEditingController _draftCtrl = TextEditingController();
  final List<String> _orders = [];
  List<_CmdRow>? _commands; // null until "Parse all" runs
  bool _busy = false;

  bool get _ta => _locale.startsWith('ta');

  String _t(String en, String ta) => _ta ? ta : en;

  @override
  void initState() {
    super.initState();
    _initSpeech();
  }

  @override
  void dispose() {
    _draftCtrl.dispose();
    super.dispose();
  }

  Future<void> _initSpeech() async {
    try {
      final ok = await _speech.initialize(
        onError: (e) => _toast('STT: ${e.errorMsg}'),
        onStatus: (status) {
          if (mounted && (status == 'done' || status == 'notListening')) {
            setState(() => _listening = false);
          }
        },
      );
      if (mounted) setState(() => _sttAvailable = ok);
    } catch (e) {
      if (mounted) _toast('Voice unavailable: $e');
    }
  }

  /// Continuous dictation: long ``listenFor`` + ``pauseFor`` so a normal
  /// speaking pause doesn't end the session; the operator stops it with
  /// the mic button.
  Future<void> _toggleListen() async {
    if (!_sttAvailable) {
      _toast(_t('Speech recognition not available on this device.',
          'இந்த சாதனத்தில் குரல் அறிதல் கிடைக்கவில்லை.'));
      return;
    }
    if (_listening) {
      await _speech.stop();
      setState(() => _listening = false);
      return;
    }
    setState(() => _listening = true);
    await _speech.listen(
      onResult: (r) {
        if (!mounted) return;
        setState(() => _draftCtrl.text = r.recognizedWords);
      },
      listenOptions: stt.SpeechListenOptions(
        listenMode: stt.ListenMode.dictation,
        partialResults: true,
        localeId: _locale,
        listenFor: const Duration(minutes: 5),
        pauseFor: const Duration(seconds: 30),
        cancelOnError: false,
      ),
    );
  }

  void _addOrder() {
    final text = _draftCtrl.text.trim();
    if (text.isEmpty) return;
    setState(() {
      _orders.add(text);
      _draftCtrl.clear();
      _commands = null; // orders changed → stale parse
    });
  }

  Future<void> _editOrder(int i) async {
    final ctrl = TextEditingController(text: _orders[i]);
    final edited = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(_t('Edit order', 'கட்டளையை திருத்து')),
        content: TextField(
          controller: ctrl,
          autofocus: true,
          minLines: 1,
          maxLines: 4,
          decoration: const InputDecoration(border: OutlineInputBorder()),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: Text(_t('Cancel', 'ரத்து')),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, ctrl.text.trim()),
            child: Text(_t('Save', 'சேமி')),
          ),
        ],
      ),
    );
    if (edited != null && edited.isNotEmpty) {
      setState(() {
        _orders[i] = edited;
        _commands = null;
      });
    }
  }

  void _deleteOrder(int i) => setState(() {
        _orders.removeAt(i);
        _commands = null;
      });

  Future<void> _parseAll(VoiceDefaults defaults) async {
    if (_orders.isEmpty) {
      _toast(_t('Add at least one order first.',
          'முதலில் ஒரு கட்டளையையாவது சேர்க்கவும்.'));
      return;
    }
    setState(() => _busy = true);
    try {
      final cfg = await ref.read(geminiConfigServiceProvider).load();
      if (!cfg.configured) {
        _toast(_t('No AI key on this device — refresh it in Settings.',
            'AI விசை இல்லை — அமைப்புகளில் புதுப்பிக்கவும்.'));
        return;
      }
      final grounding = await ref.read(voiceGroundingProvider.future);
      final cmds = await ref.read(geminiVoiceClientProvider).parseCommands(
            apiKey: cfg.apiKey!,
            model: cfg.model,
            orders: List<String>.from(_orders),
            items: grounding.items,
            stores: grounding.stores,
            costCentres: grounding.costCentres,
            defaults: defaults.toJson(),
            locale: _ta ? 'ta' : 'en',
          );
      if (!mounted) return;
      // Pair each command back to its order (same index; pad/truncate
      // defensively if the model returned a different count).
      final rows = <_CmdRow>[];
      for (var i = 0; i < _orders.length; i++) {
        final cmd = i < cmds.length
            ? cmds[i]
            : GeminiCommand(
                action: null, parameters: const {},
                error: _t('No response for this order.',
                    'இந்த கட்டளைக்கு பதில் இல்லை.'));
        rows.add(_CmdRow(_orders[i], cmd));
      }
      setState(() => _commands = rows);
      final ok = rows.where((r) => r.cmd.ok).length;
      _toast(_t('Parsed $ok of ${rows.length} order(s).',
          '${rows.length} இல் $ok பகுக்கப்பட்டது.'));
    } on DioException catch (e) {
      if (mounted) _toast('${_t("Parse failed", "பகுப்பு தோல்வி")}: ${_dioMsg(e)}');
    } catch (e) {
      if (mounted) _toast('${_t("Parse failed", "பகுப்பு தோல்வி")}: $e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _executeAll() async {
    final rows = _commands;
    if (rows == null) return;
    final pending = rows.where((r) => r.cmd.ok && !r.executed).toList();
    if (pending.isEmpty) {
      _toast(_t('Nothing to execute.', 'செயல்படுத்த எதுவும் இல்லை.'));
      return;
    }
    setState(() => _busy = true);
    final api = ref.read(voiceApiProvider);
    var done = 0, failed = 0;
    for (final row in pending) {
      try {
        final result = await api.execute(
          action: row.cmd.action!,
          parameters: row.cmd.parameters,
        );
        row
          ..executed = true
          ..resultText = _localizedResult(row.cmd.action!, result, _ta)
          ..errorText = null;
        done++;
      } on DioException catch (e) {
        row
          ..executed = false
          ..errorText = _dioMsg(e);
        failed++;
      } catch (e) {
        row
          ..executed = false
          ..errorText = '$e';
        failed++;
      }
      if (mounted) setState(() {});
    }
    if (mounted) {
      setState(() => _busy = false);
      _toast(_t('Executed $done · $failed failed', '$done செயல்படுத்தப்பட்டது · $failed தோல்வி'));
    }
  }

  String _dioMsg(DioException e) {
    final inner = e.error;
    if (inner is ApiError) return inner.message;
    return e.message ?? 'request failed';
  }

  String _localizedResult(String action, Map<String, dynamic> result, bool ta) {
    if (!ta) return _summariseExecute(action, result);
    switch (action) {
      case 'receive':
        return '${result['variant_code']} ${result['qty']} ${result['uom_code']} '
            '${result['location_code']}-இல் பெறப்பட்டது.';
      case 'issue_to_kitchen':
        final issued = (result['issued'] as List?) ?? const [];
        final cc = result['cost_centre_code'];
        return '${result['dish_qty']} × ${result['dish_code']} '
            '${result['source_code']}-இல் இருந்து சமையலறைக்கு பயன்படுத்தப்பட்டது '
            '(${issued.length} பொருட்கள்)${cc != null ? ' · செலவு மையம் $cc' : ''}.';
      case 'issue':
        return 'MR ${result['number']} · நிலை ${result['status']}.';
      case 'count':
        return '${result['variant_code']} ${result['counted_qty']} '
            '${result['primary_uom_code']} எண்ணப்பட்டது.';
      default:
        return 'முடிந்தது.';
    }
  }

  String _summariseExecute(String action, Map<String, dynamic> result) {
    switch (action) {
      case 'receive':
        return 'Received ${result['qty']} ${result['uom_code']} of '
            '${result['variant_code']} at ${result['location_code']}.';
      case 'issue_to_kitchen':
        final issued = (result['issued'] as List?) ?? const [];
        final skipped = (result['skipped'] as List?) ?? const [];
        final cc = result['cost_centre_code'];
        return 'Consumed ${result['dish_qty']} × ${result['dish_code']} '
            'from ${result['source_code']} '
            '(${issued.length} component(s)${skipped.isEmpty ? '' : ', ${skipped.length} skipped'})'
            '${cc != null ? ' · cost centre $cc' : ''}.';
      case 'issue':
        return 'Issued against MR ${result['number']} · status ${result['status']}.';
      case 'count':
        return 'Counted ${result['counted_qty']} ${result['primary_uom_code']} '
            'of ${result['variant_code']}.';
      default:
        return 'Done.';
    }
  }

  void _toast(String msg) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
  }

  @override
  Widget build(BuildContext context) {
    final defaultsAsync = ref.watch(voiceDefaultsProvider);
    return Scaffold(
      appBar: AppBar(
        leading: const V2dNavMenu(),
        title: Text(_t('Voice commands', 'குரல் கட்டளைகள்')),
        actions: [
          IconButton(
            tooltip: _t('Settings', 'அமைப்புகள்'),
            icon: const Icon(Icons.settings_outlined),
            onPressed: () => context.push('/settings'),
          ),
        ],
      ),
      body: SafeArea(
        child: defaultsAsync.when(
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, _) => _MissingDefaultsCard(error: e.toString()),
          data: (defaults) => SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _DefaultsHeader(defaults: defaults),
                const SizedBox(height: 16),
                _dictationCard(),
                const SizedBox(height: 16),
                _ordersSection(),
                const SizedBox(height: 8),
                FilledButton.tonalIcon(
                  onPressed: (_busy || _orders.isEmpty) ? null : () => _parseAll(defaults),
                  icon: const Icon(Icons.auto_awesome),
                  label: Text(_t('Parse all', 'அனைத்தையும் பகு')),
                ),
                if (_commands != null) ...[
                  const SizedBox(height: 16),
                  _commandsSection(),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }

  // -- dictation card -----------------------------------------------

  Widget _dictationCard() {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: V2dColors.surface,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
          color: _listening ? V2dColors.brand : V2dColors.surfaceMuted,
          width: _listening ? 2 : 1,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            Text(
              _t('Speak a command', 'ஒரு கட்டளையை பேசுங்கள்'),
              style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13),
            ),
            const Spacer(),
            _LangToggle(
              isTa: _ta,
              onChanged: (loc) => setState(() => _locale = loc),
            ),
          ]),
          const SizedBox(height: 8),
          Row(children: [
            Expanded(
              child: TextField(
                controller: _draftCtrl,
                minLines: 1,
                maxLines: 3,
                decoration: InputDecoration(
                  isDense: true,
                  hintText: _listening
                      ? _t('Listening… speak now', 'கேட்கிறது… பேசவும்')
                      : _t('Speak or type a full command',
                          'முழு கட்டளையை பேசவும் அல்லது தட்டச்சு செய்யவும்'),
                  border: const OutlineInputBorder(),
                  contentPadding:
                      const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
                ),
              ),
            ),
            const SizedBox(width: 8),
            _MicButton(listening: _listening, onTap: _toggleListen),
          ]),
          const SizedBox(height: 8),
          Align(
            alignment: Alignment.centerRight,
            child: FilledButton.icon(
              onPressed: _addOrder,
              icon: const Icon(Icons.add, size: 18),
              label: Text(_t('Add order', 'கட்டளை சேர்')),
            ),
          ),
        ],
      ),
    );
  }

  // -- orders list --------------------------------------------------

  Widget _ordersSection() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          _t('Orders (${_orders.length})', 'கட்டளைகள் (${_orders.length})'),
          style: const TextStyle(
            fontSize: 11, fontWeight: FontWeight.w600,
            color: V2dColors.textMuted, letterSpacing: 0.5,
          ),
        ),
        const SizedBox(height: 6),
        if (_orders.isEmpty)
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: V2dColors.surfaceMuted,
              borderRadius: BorderRadius.circular(8),
            ),
            child: Text(
              _t('No orders yet — speak one and tap "Add order".',
                  'இன்னும் கட்டளைகள் இல்லை — ஒன்றை பேசி "கட்டளை சேர்" தட்டவும்.'),
              style: const TextStyle(
                  color: V2dColors.textMuted, fontStyle: FontStyle.italic, fontSize: 13),
            ),
          ),
        for (int i = 0; i < _orders.length; i++)
          Container(
            margin: const EdgeInsets.only(bottom: 6),
            padding: const EdgeInsets.fromLTRB(12, 4, 4, 4),
            decoration: BoxDecoration(
              color: V2dColors.surface,
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: V2dColors.surfaceMuted),
            ),
            child: Row(children: [
              CircleAvatar(
                radius: 11,
                backgroundColor: V2dColors.brand.withValues(alpha: 0.12),
                child: Text('${i + 1}',
                    style: const TextStyle(fontSize: 11, color: V2dColors.brand)),
              ),
              const SizedBox(width: 10),
              Expanded(child: Text(_orders[i], style: const TextStyle(fontSize: 14))),
              IconButton(
                visualDensity: VisualDensity.compact,
                icon: const Icon(Icons.edit_outlined, size: 18),
                onPressed: () => _editOrder(i),
              ),
              IconButton(
                visualDensity: VisualDensity.compact,
                icon: const Icon(Icons.delete_outline, size: 18, color: V2dColors.danger),
                onPressed: () => _deleteOrder(i),
              ),
            ]),
          ),
      ],
    );
  }

  // -- parsed commands + execute ------------------------------------

  Widget _commandsSection() {
    final rows = _commands!;
    final executable = rows.where((r) => r.cmd.ok && !r.executed).length;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          _t('Parsed commands', 'பகுக்கப்பட்ட கட்டளைகள்'),
          style: const TextStyle(
            fontSize: 11, fontWeight: FontWeight.w600,
            color: V2dColors.textMuted, letterSpacing: 0.5,
          ),
        ),
        const SizedBox(height: 6),
        for (int i = 0; i < rows.length; i++) _commandTile(rows[i], i),
        const SizedBox(height: 8),
        FilledButton.icon(
          onPressed: (_busy || executable == 0) ? null : _executeAll,
          icon: const Icon(Icons.send),
          label: Text(_t('Execute all ($executable)', 'அனைத்தையும் செயல்படுத்து ($executable)')),
        ),
      ],
    );
  }

  Widget _commandTile(_CmdRow row, int i) {
    final cmd = row.cmd;
    final Color tone;
    final IconData icon;
    if (row.errorText != null) {
      tone = V2dColors.danger;
      icon = Icons.error_outline;
    } else if (row.executed) {
      tone = V2dColors.success;
      icon = Icons.check_circle;
    } else if (cmd.ok) {
      tone = V2dColors.brand;
      icon = Icons.bolt;
    } else {
      tone = V2dColors.danger;
      icon = Icons.help_outline;
    }
    final title = (cmd.summary != null && cmd.summary!.trim().isNotEmpty)
        ? cmd.summary!.trim()
        : row.order;
    return Container(
      margin: const EdgeInsets.only(bottom: 6),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: tone.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: tone.withValues(alpha: 0.3)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            Icon(icon, color: tone, size: 18),
            const SizedBox(width: 6),
            Expanded(
              child: Text(title,
                  style: TextStyle(fontWeight: FontWeight.w600, color: tone)),
            ),
            if (!row.executed)
              IconButton(
                visualDensity: VisualDensity.compact,
                icon: const Icon(Icons.delete_outline, size: 18),
                onPressed: _busy ? null : () => setState(() => _commands!.removeAt(i)),
              ),
          ]),
          if (cmd.action != null)
            Padding(
              padding: const EdgeInsets.only(left: 24, top: 2),
              child: Text(
                '${cmd.action} · ${cmd.parameters}',
                style: const TextStyle(fontSize: 11, color: V2dColors.textMuted),
              ),
            ),
          if (cmd.error != null && !row.executed)
            Padding(
              padding: const EdgeInsets.only(left: 24, top: 2),
              child: Text(cmd.error!,
                  style: const TextStyle(fontSize: 12, color: V2dColors.danger)),
            ),
          if (row.resultText != null)
            Padding(
              padding: const EdgeInsets.only(left: 24, top: 4),
              child: Text('✓ ${row.resultText!}',
                  style: const TextStyle(fontSize: 12, color: V2dColors.success)),
            ),
          if (row.errorText != null)
            Padding(
              padding: const EdgeInsets.only(left: 24, top: 4),
              child: Text('✗ ${row.errorText!}',
                  style: const TextStyle(fontSize: 12, color: V2dColors.danger)),
            ),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Defaults header — chip strip
// ---------------------------------------------------------------------------

class _DefaultsHeader extends ConsumerWidget {
  const _DefaultsHeader({required this.defaults});
  final VoiceDefaults defaults;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = defaults.counts;
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: V2dColors.surfaceMuted,
        borderRadius: BorderRadius.circular(10),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Expanded(
                child: Text('Defaults for these commands',
                    style: TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
              ),
              if (defaults.hasAny)
                TextButton.icon(
                  onPressed: () => _showDefaultsEditor(context, ref, defaults),
                  icon: const Icon(Icons.edit_outlined, size: 16),
                  label: const Text('Edit'),
                  style: TextButton.styleFrom(
                    padding: const EdgeInsets.symmetric(horizontal: 8),
                    minimumSize: const Size(0, 32),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 6),
          if (!defaults.hasAny)
            const Text(
              'No master data found — provision a plant + warehouse + '
              'location before using voice.',
              style: TextStyle(color: V2dColors.danger, fontSize: 12),
            ),
          if (defaults.hasAny)
            Wrap(spacing: 6, runSpacing: 6, children: [
              _Chip(label: 'Store', value: defaults.locationCode ?? '—',
                  annotation: c.locations > 1 ? '${c.locations} total' : null),
              _Chip(label: 'Plant', value: defaults.plantCode ?? '—',
                  annotation: c.plants > 1 ? '${c.plants} total' : null),
              _Chip(label: 'Warehouse', value: defaults.warehouseCode ?? '—',
                  annotation: c.warehouses > 1 ? '${c.warehouses} total' : null),
              _Chip(label: 'Lot', value: defaults.lotCode ?? '—',
                  annotation: c.lots > 1 ? '${c.lots} total' : null),
            ]),
        ],
      ),
    );
  }
}

/// Edit / select / save the voice-command defaults. Persists the chosen
/// codes; the defaults provider re-resolves on save so the chips + the
/// parser pick them up immediately.
Future<void> _showDefaultsEditor(
    BuildContext context, WidgetRef ref, VoiceDefaults d) async {
  String? store = d.locationCode;
  String? warehouse = d.warehouseCode;
  String? plant = d.plantCode;
  String? lot = d.lotCode;

  final saved = await showDialog<bool>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: const Text('Default store & masters'),
      content: StatefulBuilder(
        builder: (ctx, setLocal) {
          Widget field(String label, List<VoiceOption> opts, String? value,
                  ValueChanged<String?> onChanged) =>
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: InputDecorator(
                  decoration: InputDecoration(
                    labelText: label,
                    border: const OutlineInputBorder(),
                    isDense: true,
                  ),
                  child: DropdownButtonHideUnderline(
                    child: DropdownButton<String?>(
                      isExpanded: true,
                      value: opts.any((o) => o.code == value) ? value : null,
                      hint: const Text('—'),
                      items: [
                        const DropdownMenuItem<String?>(value: null, child: Text('—')),
                        for (final o in opts)
                          DropdownMenuItem<String?>(
                            value: o.code,
                            child: Text('${o.code} · ${o.name}',
                                overflow: TextOverflow.ellipsis),
                          ),
                      ],
                      onChanged: onChanged,
                    ),
                  ),
                ),
              );
          return SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                field('Store (location)', d.locations, store,
                    (v) => setLocal(() => store = v)),
                field('Warehouse', d.warehouses, warehouse,
                    (v) => setLocal(() => warehouse = v)),
                field('Plant', d.plants, plant, (v) => setLocal(() => plant = v)),
                field('Lot', d.lots, lot, (v) => setLocal(() => lot = v)),
              ],
            ),
          );
        },
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
        FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
      ],
    ),
  );

  if (saved == true) {
    await ref.read(voiceDefaultsServiceProvider).save({
      'location_code': store,
      'warehouse_code': warehouse,
      'plant_code': plant,
      'lot_code': lot,
    });
    ref.invalidate(voiceDefaultsProvider);
  }
}

class _Chip extends StatelessWidget {
  const _Chip({required this.label, required this.value, this.annotation});
  final String label;
  final String value;
  final String? annotation;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: V2dColors.surface,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: V2dColors.surfaceMuted),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(label,
              style: const TextStyle(
                  fontSize: 10, color: V2dColors.textMuted, letterSpacing: 0.4)),
          Text(value, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
          if (annotation != null)
            Text(annotation!,
                style: const TextStyle(fontSize: 10, color: V2dColors.textMuted)),
        ],
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Language toggle + mic
// ---------------------------------------------------------------------------

class _LangToggle extends StatelessWidget {
  const _LangToggle({required this.isTa, required this.onChanged});
  final bool isTa;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) {
    return ToggleButtons(
      isSelected: [!isTa, isTa],
      onPressed: (i) => onChanged(i == 0 ? 'en_IN' : 'ta_IN'),
      borderRadius: BorderRadius.circular(6),
      constraints: const BoxConstraints(minWidth: 36, minHeight: 28),
      selectedColor: Colors.white,
      fillColor: V2dColors.brand,
      color: V2dColors.textMuted,
      textStyle: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600),
      children: const [Text('EN'), Text('TA')],
    );
  }
}

class _MicButton extends StatelessWidget {
  const _MicButton({required this.listening, required this.onTap});
  final bool listening;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: listening ? V2dColors.danger : V2dColors.brand,
      shape: const CircleBorder(),
      child: InkWell(
        customBorder: const CircleBorder(),
        onTap: onTap,
        child: SizedBox(
          width: 44, height: 44,
          child: Icon(listening ? Icons.stop : Icons.mic, color: Colors.white, size: 22),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------------------
// Error card when defaults can't be resolved
// ---------------------------------------------------------------------------

class _MissingDefaultsCard extends StatelessWidget {
  const _MissingDefaultsCard({required this.error});
  final String error;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(24),
      child: Column(children: [
        const Icon(Icons.error_outline, size: 48, color: V2dColors.danger),
        const SizedBox(height: 8),
        const Text("Couldn't load your tenant defaults",
            style: TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
        const SizedBox(height: 4),
        Text(error,
            textAlign: TextAlign.center,
            style: const TextStyle(color: V2dColors.textMuted, fontSize: 12)),
      ]),
    );
  }
}
