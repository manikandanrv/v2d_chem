// Cost-centre management bindings — finance.cost_centre CRUD.

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/v2d_api.dart';

class CostCentre {
  CostCentre({required this.id, required this.code, required this.name, required this.isActive});
  final String id;
  final String code;
  final String name;
  final bool isActive;

  factory CostCentre.fromJson(Map<String, dynamic> j) => CostCentre(
        id: j['id'] as String,
        code: (j['code'] as String?) ?? '',
        name: (j['name'] as String?) ?? '',
        isActive: (j['is_active'] as bool?) ?? true,
      );
}

class CostCentreApi {
  CostCentreApi(this._api);
  final V2dApi _api;

  Future<List<CostCentre>> list() async {
    final raw = await _api.getList('/finance/cost-centres');
    return raw.cast<Map<String, dynamic>>().map(CostCentre.fromJson).toList()
      ..sort((a, b) => a.code.compareTo(b.code));
  }

  Future<void> create({required String code, required String name}) =>
      _api.post('/finance/cost-centres', body: {'code': code, 'name': name});

  Future<void> update(String id, {String? name, bool? isActive}) async {
    await _api.dio.patch<Map<String, dynamic>>(
      '/finance/cost-centres/$id',
      data: {
        if (name != null) 'name': name,
        if (isActive != null) 'is_active': isActive,
      },
    );
  }

  Future<void> remove(String id) async {
    await _api.dio.delete<void>('/finance/cost-centres/$id');
  }
}

final costCentreApiProvider = Provider<CostCentreApi>((ref) => CostCentreApi(ref.watch(v2dApiProvider)));

final costCentresProvider =
    FutureProvider.autoDispose<List<CostCentre>>((ref) => ref.watch(costCentreApiProvider).list());
