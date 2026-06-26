import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../api/v2d_api.dart';
import '../../i18n/app_localizations.dart';
import '../../theme/v2d_theme.dart';

/// Plant → Work-center → Resource picker. Operators tap a station to
/// scope subsequent captures (the work_center_id is bound onto every
/// /mes/capture/* posted by this device-session for the rest of the
/// shift). v1 is a list-of-cards layout; SVG floor-plan overlay is a
/// post-MVP enhancement.
class StationPickerScreen extends ConsumerWidget {
  const StationPickerScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final l = AppLocalizations.of(context);
    final wcs = ref.watch(_workCentersProvider);

    return Scaffold(
      appBar: AppBar(
        title: Text(l.pickerTitle),
        actions: [
          // Phase MMI-GRN-OCR — Goods Receipt doc-capture surface.
          IconButton(
            tooltip: 'Goods receipt',
            icon: const Icon(Icons.inventory_2_outlined),
            onPressed: () => context.go('/goods-receipt'),
          ),
          // Phase MMI-MOBILE — scan & voice surface, reachable
          // without first picking a work-center.
          IconButton(
            tooltip: 'Scan & voice',
            icon: const Icon(Icons.qr_code_scanner),
            onPressed: () => context.go('/scan'),
          ),
        ],
      ),
      body: wcs.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Center(child: Text('$e')),
        data: (centers) {
          if (centers.isEmpty) {
            return Center(child: Text(l.pickerNoData));
          }
          return ListView.separated(
            padding: const EdgeInsets.all(16),
            itemCount: centers.length,
            separatorBuilder: (_, __) => const SizedBox(height: 12),
            itemBuilder: (_, i) {
              final wc = centers[i];
              return Material(
                color: V2dColors.surface,
                borderRadius: BorderRadius.circular(12),
                child: InkWell(
                  borderRadius: BorderRadius.circular(12),
                  onTap: () => context.go('/capture', extra: wc),
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Row(
                      children: [
                        Container(
                          width: 48,
                          height: 48,
                          decoration: BoxDecoration(
                            color: V2dColors.brand.withValues(alpha: 0.1),
                            borderRadius: BorderRadius.circular(8),
                          ),
                          child: const Icon(Icons.precision_manufacturing, color: V2dColors.brand),
                        ),
                        const SizedBox(width: 16),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                wc.name,
                                style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 16),
                              ),
                              Text('${wc.code} · ${wc.processFamily ?? ""}',
                                  style: const TextStyle(color: V2dColors.textMuted, fontSize: 12)),
                            ],
                          ),
                        ),
                        const Icon(Icons.chevron_right, color: V2dColors.textMuted),
                      ],
                    ),
                  ),
                ),
              );
            },
          );
        },
      ),
    );
  }
}

class WorkCenter {
  WorkCenter({required this.id, required this.code, required this.name, this.processFamily, required this.plantId});
  final String id;
  final String code;
  final String name;
  final String? processFamily;
  final String plantId;

  factory WorkCenter.fromJson(Map<String, dynamic> j) => WorkCenter(
        id: j['id'] as String,
        code: j['code'] as String,
        name: j['name'] as String,
        processFamily: j['process_family'] as String?,
        plantId: j['plant_id'] as String,
      );
}

final _workCentersProvider = FutureProvider<List<WorkCenter>>((ref) async {
  final api = ref.watch(v2dApiProvider);
  final raw = await api.getList('/base/work-centers');
  return raw.cast<Map<String, dynamic>>().map(WorkCenter.fromJson).toList();
});
