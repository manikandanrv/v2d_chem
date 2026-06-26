// Phase MMI-VOICE2 — the tenant's "default" plant / warehouse /
// location / lot for voice commands, with operator overrides.
//
// Auto-resolution picks a sensible default for each (the MAIN store for
// the location, first row otherwise). The operator can override any of
// them from the voice screen (edit → select → save); the choice is
// persisted in secure storage and wins on the next resolve.

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/v2d_api.dart';
import '../../auth/secure_store.dart';

/// One selectable master row (code + human name) for the defaults editor.
class VoiceOption {
  const VoiceOption(this.code, this.name);
  final String code;
  final String name;
}

class VoiceDefaults {
  const VoiceDefaults({
    this.plantCode,
    this.warehouseCode,
    this.locationCode,
    this.lotCode,
    this.destinationCode,
    this.plants = const [],
    this.warehouses = const [],
    this.locations = const [],
    this.lots = const [],
  });

  final String? plantCode;
  final String? warehouseCode;
  final String? locationCode;
  final String? lotCode;
  final String? destinationCode;

  // Full option lists so the editor can render dropdowns.
  final List<VoiceOption> plants;
  final List<VoiceOption> warehouses;
  final List<VoiceOption> locations;
  final List<VoiceOption> lots;

  /// How many of each master the tenant has (used for the chip annotation).
  ({int plants, int warehouses, int locations, int lots}) get counts => (
        plants: plants.length,
        warehouses: warehouses.length,
        locations: locations.length,
        lots: lots.length,
      );

  /// The dict shape the Gemini parser / execute expects so the operator
  /// can omit these fields in the spoken command.
  Map<String, dynamic> toJson() => {
        if (locationCode != null) 'location_code': locationCode,
        if (lotCode != null) 'lot_code': lotCode,
        if (warehouseCode != null) 'warehouse_code': warehouseCode,
        if (destinationCode != null) 'destination_code': destinationCode,
      };

  bool get hasAny =>
      plantCode != null ||
      warehouseCode != null ||
      locationCode != null ||
      lotCode != null;
}

class VoiceDefaultsService {
  VoiceDefaultsService(this._api, this._store);
  final V2dApi _api;
  final V2dSecureStore _store;

  Future<VoiceDefaults> resolve() async {
    final plants = _opts(await _api.getList('/base/plants'));
    final warehouses = _opts(await _api.getList('/base/warehouses'));
    final locations = _opts(await _api.getList('/inventory/locations'));
    final lots = _opts(await _api.getList('/inventory/lots'));

    final saved = await _store.readVoiceDefaults();

    // A saved override wins, but only if it still points at a real row;
    // otherwise fall back to the auto-pick.
    String? pick(List<VoiceOption> list, String key, String? Function() auto) {
      final s = saved?[key] as String?;
      if (s != null && list.any((o) => o.code == s)) return s;
      return auto();
    }

    String? firstCode(List<VoiceOption> list) => list.isEmpty ? null : list.first.code;

    // The default store is the MAIN store (e.g. SRM-MAIN) — match by code
    // or name containing "main"; else the first location.
    String? mainStore() {
      for (final o in locations) {
        if (o.code.toLowerCase().contains('main') ||
            o.name.toLowerCase().contains('main')) {
          return o.code;
        }
      }
      return firstCode(locations);
    }

    return VoiceDefaults(
      plantCode: pick(plants, 'plant_code', () => firstCode(plants)),
      warehouseCode: pick(warehouses, 'warehouse_code', () => firstCode(warehouses)),
      locationCode: pick(locations, 'location_code', mainStore),
      lotCode: pick(lots, 'lot_code', () => firstCode(lots)),
      destinationCode: saved?['destination_code'] as String?,
      plants: plants,
      warehouses: warehouses,
      locations: locations,
      lots: lots,
    );
  }

  /// Persist the operator's chosen default codes. ``null`` values clear
  /// that override (revert to auto-pick).
  Future<void> save(Map<String, String?> overrides) async {
    final clean = <String, dynamic>{};
    overrides.forEach((k, v) {
      if (v != null && v.isNotEmpty) clean[k] = v;
    });
    await _store.writeVoiceDefaults(clean);
  }

  List<VoiceOption> _opts(List<dynamic> rows) => [
        for (final r in rows)
          VoiceOption(
            (r as Map<String, dynamic>)['code'] as String? ?? '',
            (r['name'] as String?) ?? (r['code'] as String? ?? ''),
          ),
      ].where((o) => o.code.isNotEmpty).toList();
}

final voiceDefaultsServiceProvider = Provider<VoiceDefaultsService>((ref) {
  return VoiceDefaultsService(
    ref.watch(v2dApiProvider),
    ref.watch(v2dSecureStoreProvider),
  );
});

/// One-shot fetch of the current tenant's defaults (auto-pick + saved
/// overrides). ``ref.invalidate`` re-resolves after the operator saves.
final voiceDefaultsProvider = FutureProvider<VoiceDefaults>((ref) {
  return ref.watch(voiceDefaultsServiceProvider).resolve();
});
