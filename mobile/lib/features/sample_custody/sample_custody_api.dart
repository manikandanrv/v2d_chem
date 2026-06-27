// V2D-CHM · LAB — lab-sample chain-of-custody bindings.
//
// Operators view registered lab/retained samples and hand off custody
// (HANDOFF / RETURN / DISPOSE). Posts to ``/lab/lab-samples/{id}/handoff``;
// the device token is attached automatically by the auth interceptor.

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/v2d_api.dart';

class LabSampleSummary {
  LabSampleSummary({
    required this.id,
    required this.code,
    required this.sampleType,
    required this.status,
  });

  final String id;
  final String code;
  final String sampleType;
  final String status;

  factory LabSampleSummary.fromJson(Map<String, dynamic> j) => LabSampleSummary(
        id: j['id'] as String,
        code: (j['code'] as String?) ?? '',
        sampleType: (j['sample_type'] as String?) ?? '',
        status: (j['status'] as String?) ?? '',
      );
}

class SampleCustodyApi {
  SampleCustodyApi(this._api);
  final V2dApi _api;

  Future<List<LabSampleSummary>> samples() async {
    final raw = await _api.getList('/lab/lab-samples');
    return raw
        .cast<Map<String, dynamic>>()
        .map(LabSampleSummary.fromJson)
        .where((s) => s.status != 'DISPOSED')
        .toList();
  }

  Future<void> handoff({
    required String sampleId,
    required String action, // HANDOFF | RETURN | DISPOSE
    String? note,
  }) =>
      _api.post('/lab/lab-samples/$sampleId/handoff', body: {
        'action': action,
        if (note != null && note.isNotEmpty) 'note': note,
      });
}

final sampleCustodyApiProvider =
    Provider<SampleCustodyApi>((ref) => SampleCustodyApi(ref.watch(v2dApiProvider)));
