// Phase MMI-GRN-OCR — typed bindings for the V2D-MMI receiving endpoints
// the mobile app needs:
//
//   · GET  /purchasing/gate-entries   — list pending gate entries so
//                                       the operator can pick the one
//                                       they're receiving against.
//   · POST /purchasing/grn/ocr-scan   — multipart upload of a photo
//                                       captured via image_picker
//                                       (camera or gallery). Returns
//                                       a proposed-GRN body the
//                                       operator hands off to the
//                                       web team for review + save.
//   · GET  /purchasing/grns/{id}/documents — list previously uploaded
//                                       documents on an open GRN.
//
// Multipart is dropped onto Dio directly (FormData) since V2dApi.post
// only handles JSON bodies — we still go through `_api.dio` so the
// shared auth + retry + error-envelope interceptors apply.

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/v2d_api.dart';

class GoodsReceiptApi {
  GoodsReceiptApi(this._api);
  final V2dApi _api;

  Future<List<GateEntrySummary>> listGateEntries() async {
    final raw = await _api.getList('/purchasing/gate-entries');
    return raw
        .cast<Map<String, dynamic>>()
        .map(GateEntrySummary.fromJson)
        .toList();
  }

  Future<List<GrnSummary>> listGrns() async {
    final raw = await _api.getList('/purchasing/grns');
    return raw.cast<Map<String, dynamic>>().map(GrnSummary.fromJson).toList();
  }

  Future<Map<String, dynamic>> ocrScan({
    required String filePath,
    required String fileName,
    required String mimeType,
    required String kind,
    String? gateEntryId,
    String? grnId,
  }) async {
    final form = FormData.fromMap({
      'kind': kind,
      if (gateEntryId != null) 'gate_entry_id': gateEntryId,
      if (grnId != null) 'grn_id': grnId,
      'file': await MultipartFile.fromFile(
        filePath,
        filename: fileName,
        contentType: DioMediaType.parse(mimeType),
      ),
    });
    final r = await _api.dio.post<Map<String, dynamic>>(
      '/purchasing/grn/ocr-scan',
      data: form,
      options: Options(contentType: 'multipart/form-data'),
    );
    return r.data ?? const {};
  }

  /// Commit a scanned invoice end-to-end: match/create supplier + items,
  /// receive the quantities into [locationCode], and record the bill in
  /// Accounts Payable. [proposed] is the body returned by [ocrScan].
  Future<Map<String, dynamic>> commitInvoiceReceipt({
    required Map<String, dynamic> proposed,
    required String locationCode,
    bool autoCreate = true,
  }) async {
    return _api.post('/purchasing/invoice-receipt/commit', body: {
      'proposed': proposed,
      'location_code': locationCode,
      'auto_create': autoCreate,
    });
  }

  /// Vendor invoices enriched with supplier name, lines, and received
  /// items — for the stock-management Invoices screen.
  Future<List<Map<String, dynamic>>> listVendorInvoices() async {
    final raw = await _api.getList('/purchasing/vendor-invoices');
    return raw.cast<Map<String, dynamic>>();
  }

  Future<Map<String, dynamic>> uploadOnly({
    required String grnId,
    required String filePath,
    required String fileName,
    required String mimeType,
    required String kind,
  }) async {
    final form = FormData.fromMap({
      'kind': kind,
      'file': await MultipartFile.fromFile(
        filePath,
        filename: fileName,
        contentType: DioMediaType.parse(mimeType),
      ),
    });
    final r = await _api.dio.post<Map<String, dynamic>>(
      '/purchasing/grns/$grnId/documents',
      data: form,
      options: Options(contentType: 'multipart/form-data'),
    );
    return r.data ?? const {};
  }
}

class GateEntrySummary {
  GateEntrySummary({
    required this.id,
    required this.number,
    required this.receiptType,
    required this.status,
    this.supplierId,
    this.billDcDaNo,
  });
  final String id;
  final String number;
  final String receiptType;
  final String status;
  final String? supplierId;
  final String? billDcDaNo;

  bool get canReceive => status == 'NEW' || status == 'ACKNOWLEDGED';

  factory GateEntrySummary.fromJson(Map<String, dynamic> j) => GateEntrySummary(
        id: j['id'] as String,
        number: j['number'] as String,
        receiptType: (j['receipt_type'] as String?) ?? 'GOODS',
        status: (j['status'] as String?) ?? 'NEW',
        supplierId: j['supplier_id'] as String?,
        billDcDaNo: j['bill_dc_da_no'] as String?,
      );
}

class GrnSummary {
  GrnSummary({
    required this.id,
    required this.number,
    required this.status,
    this.dcInvoiceNo,
  });
  final String id;
  final String number;
  final String status;
  final String? dcInvoiceNo;

  factory GrnSummary.fromJson(Map<String, dynamic> j) => GrnSummary(
        id: j['id'] as String,
        number: j['number'] as String,
        status: (j['status'] as String?) ?? 'DRAFT',
        dcInvoiceNo: j['dc_invoice_no'] as String?,
      );
}

final goodsReceiptApiProvider = Provider<GoodsReceiptApi>((ref) {
  return GoodsReceiptApi(ref.watch(v2dApiProvider));
});
