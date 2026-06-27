// V2D-CHM · BMF — in-process parameter capture bindings.
//
// Shop-floor operators capture in-process observations (temperature, pH,
// viscosity, density, mix duration …) against an open batch ticket. The
// capture posts to ``/batch/observations``; the device token is attached
// automatically by the auth interceptor.

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/v2d_api.dart';

class BatchTicketSummary {
  BatchTicketSummary({
    required this.id,
    required this.batchOrderId,
    required this.status,
  });

  final String id;
  final String batchOrderId;
  final String status;

  factory BatchTicketSummary.fromJson(Map<String, dynamic> j) => BatchTicketSummary(
        id: j['id'] as String,
        batchOrderId: (j['batch_order_id'] as String?) ?? '',
        status: (j['status'] as String?) ?? '',
      );
}

class BatchCaptureApi {
  BatchCaptureApi(this._api);
  final V2dApi _api;

  /// Open tickets the operator can capture against.
  Future<List<BatchTicketSummary>> openTickets() async {
    final raw = await _api.getList('/batch/tickets');
    return raw
        .cast<Map<String, dynamic>>()
        .map(BatchTicketSummary.fromJson)
        .where((t) => t.status == 'IN_PROGRESS' || t.status == 'OPEN')
        .toList();
  }

  Future<void> captureObservation({
    required String ticketId,
    required String parameterCode,
    String? value,
    String? unit,
  }) =>
      _api.post('/batch/observations', body: {
        'batch_ticket_id': ticketId,
        'parameter_code': parameterCode,
        if (value != null && value.isNotEmpty) 'value': value,
        if (unit != null && unit.isNotEmpty) 'unit': unit,
      });
}

final batchCaptureApiProvider =
    Provider<BatchCaptureApi>((ref) => BatchCaptureApi(ref.watch(v2dApiProvider)));
