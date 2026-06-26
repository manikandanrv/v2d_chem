// Manage cost centres (finance.cost_centre): list, add, rename,
// activate/deactivate, delete. The dimension store issues are charged to.

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../common/nav_menu.dart';
import '../../theme/v2d_theme.dart';
import 'cost_centre_api.dart';

class CostCentresScreen extends ConsumerWidget {
  const CostCentresScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(costCentresProvider);
    return Scaffold(
      appBar: AppBar(
        leading: const V2dNavMenu(),
        title: const Text('Cost centres'),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            icon: const Icon(Icons.refresh),
            onPressed: () => ref.invalidate(costCentresProvider),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _edit(context, ref, null),
        icon: const Icon(Icons.add),
        label: const Text('Add'),
      ),
      body: SafeArea(
        child: async.when(
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (e, _) => Center(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Text('Could not load cost centres.\n$e',
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: V2dColors.textMuted)),
            ),
          ),
          data: (rows) {
            if (rows.isEmpty) {
              return const Center(
                child: Text('No cost centres yet. Tap Add.',
                    style: TextStyle(color: V2dColors.textMuted)),
              );
            }
            return RefreshIndicator(
              onRefresh: () async => ref.invalidate(costCentresProvider),
              child: ListView.separated(
                padding: const EdgeInsets.fromLTRB(12, 8, 12, 88),
                itemCount: rows.length,
                separatorBuilder: (_, __) => const SizedBox(height: 6),
                itemBuilder: (_, i) => _CostCentreCard(
                  cc: rows[i],
                  onEdit: () => _edit(context, ref, rows[i]),
                  onToggle: () => _toggle(context, ref, rows[i]),
                  onDelete: () => _delete(context, ref, rows[i]),
                ),
              ),
            );
          },
        ),
      ),
    );
  }

  Future<void> _edit(BuildContext context, WidgetRef ref, CostCentre? cc) async {
    final isEdit = cc != null;
    final codeCtrl = TextEditingController(text: cc?.code ?? '');
    final nameCtrl = TextEditingController(text: cc?.name ?? '');
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(isEdit ? 'Edit ${cc.code}' : 'Add cost centre'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: codeCtrl,
              enabled: !isEdit,
              textCapitalization: TextCapitalization.characters,
              decoration: const InputDecoration(labelText: 'Code (e.g. TEMPLE)'),
            ),
            TextField(
              controller: nameCtrl,
              decoration: const InputDecoration(labelText: 'Name (e.g. Temple)'),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
        ],
      ),
    );
    if (ok != true) return;
    final api = ref.read(costCentreApiProvider);
    final name = nameCtrl.text.trim();
    final code = codeCtrl.text.trim().toUpperCase().replaceAll(RegExp(r'[^A-Z0-9_]'), '_');
    try {
      if (isEdit) {
        await api.update(cc.id, name: name);
      } else {
        if (code.isEmpty || name.isEmpty) return;
        await api.create(code: code, name: name);
      }
      ref.invalidate(costCentresProvider);
    } catch (e) {
      if (context.mounted) _toast(context, 'Save failed: $e');
    }
  }

  Future<void> _toggle(BuildContext context, WidgetRef ref, CostCentre cc) async {
    try {
      await ref.read(costCentreApiProvider).update(cc.id, isActive: !cc.isActive);
      ref.invalidate(costCentresProvider);
    } catch (e) {
      if (context.mounted) _toast(context, 'Update failed: $e');
    }
  }

  Future<void> _delete(BuildContext context, WidgetRef ref, CostCentre cc) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Delete ${cc.name}?'),
        content: const Text('Past postings keep their history (the link is cleared).'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Delete')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await ref.read(costCentreApiProvider).remove(cc.id);
      ref.invalidate(costCentresProvider);
    } catch (e) {
      if (context.mounted) _toast(context, 'Delete failed: $e');
    }
  }

  void _toast(BuildContext context, String m) {
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(m)));
    }
  }
}

class _CostCentreCard extends StatelessWidget {
  const _CostCentreCard({
    required this.cc,
    required this.onEdit,
    required this.onToggle,
    required this.onDelete,
  });
  final CostCentre cc;
  final VoidCallback onEdit;
  final VoidCallback onToggle;
  final VoidCallback onDelete;

  @override
  Widget build(BuildContext context) {
    return Opacity(
      opacity: cc.isActive ? 1 : 0.6,
      child: Container(
        padding: const EdgeInsets.fromLTRB(12, 8, 4, 8),
        decoration: BoxDecoration(
          color: V2dColors.surface,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: V2dColors.surfaceMuted),
        ),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(cc.name, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14)),
                  Text('${cc.code}${cc.isActive ? '' : ' · inactive'}',
                      style: const TextStyle(fontFamily: 'monospace', fontSize: 11, color: V2dColors.textMuted)),
                ],
              ),
            ),
            IconButton(tooltip: 'Edit', icon: const Icon(Icons.edit_outlined, size: 20), onPressed: onEdit),
            IconButton(
              tooltip: cc.isActive ? 'Deactivate' : 'Activate',
              icon: Icon(cc.isActive ? Icons.toggle_on : Icons.toggle_off_outlined,
                  size: 22, color: cc.isActive ? V2dColors.success : V2dColors.textMuted),
              onPressed: onToggle,
            ),
            IconButton(
              tooltip: 'Delete',
              icon: const Icon(Icons.delete_outline, size: 20, color: V2dColors.danger),
              onPressed: onDelete,
            ),
          ],
        ),
      ),
    );
  }
}
