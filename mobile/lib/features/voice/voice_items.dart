// Phase MMI-VOICE4 — grounding items for the Gemini voice parser.
//
// We hand Gemini the tenant's item catalogue (code + name + uom) so it
// can map a spoken item ("rice", "அரிசி") to the exact variant *code*
// the execute endpoint needs. Cached for the session — the catalogue
// changes slowly.

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/v2d_api.dart';

class VoiceItem {
  const VoiceItem({
    required this.variantId,
    required this.code,
    required this.name,
    required this.uomCode,
  });

  final String variantId;
  final String code;
  final String name;
  final String uomCode;

  factory VoiceItem.fromJson(Map<String, dynamic> j) => VoiceItem(
        variantId: j['variant_id'] as String? ?? '',
        code: j['code'] as String? ?? '',
        name: j['name'] as String? ?? '',
        uomCode: j['uom_code'] as String? ?? '',
      );
}

/// A store (storage location) the operator receives / issues against.
/// The execute endpoints key on ``code`` (``location_code``).
class VoiceStore {
  const VoiceStore({required this.code, required this.name});
  final String code;
  final String name;

  factory VoiceStore.fromJson(Map<String, dynamic> j) => VoiceStore(
        code: j['code'] as String? ?? '',
        name: j['name'] as String? ?? '',
      );
}

/// A cost centre a store issue can be charged to (kitchen issues →
/// the Kitchen centre).
class VoiceCostCentre {
  const VoiceCostCentre({required this.code, required this.name});
  final String code;
  final String name;

  factory VoiceCostCentre.fromJson(Map<String, dynamic> j) => VoiceCostCentre(
        code: j['code'] as String? ?? '',
        name: j['name'] as String? ?? '',
      );
}

/// Grounding bundle handed to Gemini: the tenant's items + stores +
/// cost centres so the model resolves spoken names to exact codes.
class VoiceGrounding {
  const VoiceGrounding({
    required this.items,
    required this.stores,
    required this.costCentres,
  });
  final List<VoiceItem> items;
  final List<VoiceStore> stores;
  final List<VoiceCostCentre> costCentres;
}

/// Fetches the tenant's item catalogue for grounding. Cached by
/// Riverpod for the session; call ``ref.invalidate(voiceItemsProvider)``
/// to force a refresh.
final voiceItemsProvider = FutureProvider<List<VoiceItem>>((ref) async {
  final api = ref.watch(v2dApiProvider);
  final rows = await api.getList('/inventory/voice/items');
  return rows
      .whereType<Map>()
      .map((m) => VoiceItem.fromJson(Map<String, dynamic>.from(m)))
      .toList();
});

/// Fetches items + stores in one call for the multi-order parser.
final voiceGroundingProvider = FutureProvider<VoiceGrounding>((ref) async {
  final api = ref.watch(v2dApiProvider);
  final r = await api.get('/inventory/voice/grounding');
  final items = (r['items'] as List? ?? const [])
      .whereType<Map>()
      .map((m) => VoiceItem.fromJson(Map<String, dynamic>.from(m)))
      .toList();
  final stores = (r['stores'] as List? ?? const [])
      .whereType<Map>()
      .map((m) => VoiceStore.fromJson(Map<String, dynamic>.from(m)))
      .toList();
  final costCentres = (r['cost_centres'] as List? ?? const [])
      .whereType<Map>()
      .map((m) => VoiceCostCentre.fromJson(Map<String, dynamic>.from(m)))
      .toList();
  return VoiceGrounding(items: items, stores: stores, costCentres: costCentres);
});
