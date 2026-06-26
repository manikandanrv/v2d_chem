// Phase MMI-VOICE4 — direct-from-handset Gemini call for the voice
// parser.
//
// The handset calls the Gemini REST API itself (key vended by the
// server) with the spoken transcript + the tenant's item catalogue as
// grounding, and gets back ONE exact inventory action ready for
// `/inventory/voice/execute`. Kept independent of `V2dApi` because the
// host + auth model differ (api-key query param, Google endpoint, no
// bearer / device headers).

import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'voice_items.dart';

const _geminiBase = 'https://generativelanguage.googleapis.com/v1beta';

const _invoicePrompt = '''
You read a SUPPLIER INVOICE / bill photo (printed or handwritten, often in
Tamil) and extract its data. Return a SINGLE JSON object, fields:
  "supplier_name": the seller / shop name (the party issuing the bill), in
      English (transliterate Tamil), or null.
  "supplier_phone": the seller's phone number if printed, else null.
  "dc_invoice_no": the bill / invoice number, else null.
  "invoice_date": the bill date as "YYYY-MM-DD" (interpret dd/mm/yy as 20yy),
      else null.
  "lines": array of line items, each:
      "description": item name in English (translate/transliterate Tamil,
          e.g. "வாழை இலை" -> "Banana Leaf"),
      "qty": quantity as a number string,
      "uom_code": unit normalized to a code — KG (kg/கிலோ), L (litre), PCS
          (pieces/nos/எண்), BAG, BAG26 (bag of 26 kg), DOZEN, etc.; null if
          none stated,
      "unit_price": price per unit as a number string (no currency symbol),
      "line_total": the line amount as a number string.
Rules:
- Ignore the BUYER (e.g. "Sri Ramanasramam") — supplier_name is the SELLER.
- If a line shows "3500 x 3 = 10500", qty=3 (or the count), unit_price=3500,
  line_total=10500. If only an amount is shown, set qty=1, unit_price=amount.
- A service charge (e.g. "frying 40 kg @ 100") is still a line: description =
  the service, qty=40, uom_code=KG, unit_price=100.
- Numbers only for qty/unit_price/line_total — strip "Rs", "₹", commas.
- Return ONLY the JSON object.
''';

/// One parsed command from Gemini, ready to execute.
class GeminiCommand {
  GeminiCommand({
    required this.action,
    required this.parameters,
    this.itemCode,
    this.itemName,
    this.summary,
    this.confidence = 0.0,
    this.error,
  });

  /// ``receive`` | ``issue`` | ``issue_to_kitchen`` | ``count`` |
  /// ``null`` when Gemini couldn't map the utterance.
  final String? action;
  final Map<String, dynamic> parameters;
  final String? itemCode;
  final String? itemName;

  /// Human-readable one-liner Gemini produced, localized to the
  /// requested locale — shown to the operator on a toast.
  final String? summary;
  final double confidence;
  final String? error;

  bool get ok => action != null && error == null;
}

class GeminiVoiceClient {
  GeminiVoiceClient({Dio? dio}) : _dio = dio ?? Dio();
  final Dio _dio;

  /// Turn a spoken command into one inventory action. ``locale`` is
  /// ``en`` or ``ta`` and drives the language of ``summary``. Throws on
  /// transport / HTTP errors; a *recognised-but-unmappable* utterance
  /// comes back as a [GeminiCommand] with ``action == null`` + an
  /// ``error`` string (no throw).
  Future<GeminiCommand> parseCommand({
    required String apiKey,
    required String model,
    required String transcript,
    required List<VoiceItem> items,
    required Map<String, dynamic> defaults,
    required String locale,
  }) async {
    final prompt = _buildPrompt(
      transcript: transcript, items: items, defaults: defaults, locale: locale,
    );
    final resp = await _dio.post<Map<String, dynamic>>(
      '$_geminiBase/models/$model:generateContent',
      queryParameters: {'key': apiKey},
      options: Options(
        contentType: 'application/json',
        sendTimeout: const Duration(seconds: 20),
        receiveTimeout: const Duration(seconds: 30),
      ),
      data: {
        'contents': [
          {
            'parts': [
              {'text': prompt},
            ],
          },
        ],
        'generationConfig': {
          'temperature': 0,
          'responseMimeType': 'application/json',
        },
      },
    );
    final text = _extractText(resp.data);
    return _parseModelJson(text);
  }

  /// Batch variant: turn a LIST of spoken orders into a parallel list
  /// of commands (one per order, same index). Grounded with both items
  /// and stores. Throws on transport/HTTP errors; per-order failures
  /// come back as elements with ``action == null`` + ``error``.
  Future<List<GeminiCommand>> parseCommands({
    required String apiKey,
    required String model,
    required List<String> orders,
    required List<VoiceItem> items,
    required List<VoiceStore> stores,
    required List<VoiceCostCentre> costCentres,
    required Map<String, dynamic> defaults,
    required String locale,
  }) async {
    final prompt = _buildBatchPrompt(
      orders: orders, items: items, stores: stores, costCentres: costCentres,
      defaults: defaults, locale: locale,
    );
    final resp = await _dio.post<Map<String, dynamic>>(
      '$_geminiBase/models/$model:generateContent',
      queryParameters: {'key': apiKey},
      options: Options(
        contentType: 'application/json',
        sendTimeout: const Duration(seconds: 25),
        receiveTimeout: const Duration(seconds: 45),
      ),
      data: {
        'contents': [
          {'parts': [{'text': prompt}]},
        ],
        'generationConfig': {
          'temperature': 0,
          'responseMimeType': 'application/json',
        },
      },
    );
    final text = _extractText(resp.data);
    return _parseModelJsonList(text, orders.length);
  }

  // -- invoice vision (handset-side, like the voice parser) ---------

  /// Extract a supplier invoice from a photo using Gemini Vision on the
  /// handset (the same direct-call path as voice — no server-side genai
  /// SDK needed). Returns a *proposed* body the
  /// ``/purchasing/invoice-receipt/commit`` endpoint accepts.
  Future<Map<String, dynamic>> parseInvoiceImage({
    required String apiKey,
    required String model,
    required Uint8List imageBytes,
    required String mimeType,
  }) async {
    final resp = await _dio.post<Map<String, dynamic>>(
      '$_geminiBase/models/$model:generateContent',
      queryParameters: {'key': apiKey},
      options: Options(
        contentType: 'application/json',
        sendTimeout: const Duration(seconds: 30),
        receiveTimeout: const Duration(seconds: 60),
      ),
      data: {
        'contents': [
          {
            'parts': [
              {
                'inline_data': {
                  'mime_type': mimeType,
                  'data': base64Encode(imageBytes),
                }
              },
              {'text': _invoicePrompt},
            ]
          },
        ],
        'generationConfig': {'temperature': 0, 'responseMimeType': 'application/json'},
      },
    );
    return _parseInvoiceJson(_extractText(resp.data));
  }

  Map<String, dynamic> _parseInvoiceJson(String text) {
    var s = text.trim();
    if (s.startsWith('```')) {
      s = s.replaceFirst(RegExp(r'^```(?:json)?'), '').trim();
      final end = s.lastIndexOf('```');
      if (end != -1) s = s.substring(0, end).trim();
    }
    Map<String, dynamic> j;
    try {
      j = Map<String, dynamic>.from(jsonDecode(s) as Map);
    } catch (_) {
      return {'supplier_name': null, 'lines': <dynamic>[]};
    }
    final rawLines = (j['lines'] is List) ? (j['lines'] as List) : const [];
    return {
      'supplier_name': j['supplier_name'],
      'supplier_phone': j['supplier_phone']?.toString(),
      'dc_invoice_no': j['dc_invoice_no']?.toString(),
      'invoice_date': j['invoice_date']?.toString(),
      'lines': [
        for (final e in rawLines)
          if (e is Map)
            {
              'description': e['description']?.toString(),
              'qty': e['qty']?.toString(),
              'uom_code': (e['uom_code'] as String?)?.toUpperCase(),
              'unit_price': e['unit_price']?.toString(),
              'line_total': e['line_total']?.toString(),
            },
      ],
    };
  }

  // -- prompt -------------------------------------------------------

  String _buildPrompt({
    required String transcript,
    required List<VoiceItem> items,
    required Map<String, dynamic> defaults,
    required String locale,
  }) {
    // One line per item keeps the catalogue compact. The model must
    // only ever emit a `code` that appears here.
    final catalogue = items
        .map((i) => '- ${i.code} | ${i.name} | ${i.uomCode}')
        .join('\n');
    final defaultsJson = jsonEncode(defaults);
    final lang = locale.startsWith('ta') ? 'Tamil' : 'English';
    return '''
You convert ONE shop-floor inventory voice command (spoken in English or Tamil)
into ONE structured inventory action for an ERP. Be strict and literal.

Return a SINGLE JSON object with these fields:
  "action": one of "receive" | "issue" | "issue_to_kitchen" | "count" | null
  "parameters": object whose keys depend on the action (see below)
  "item_code": the catalogue code you matched, or null
  "item_name": the catalogue name you matched, or null
  "confidence": number 0..1
  "summary": a short human sentence describing the action, written in $lang
  "error": null, or a short reason if you cannot map the command

Action parameter shapes (use EXACT keys):
  receive          -> { "variant_code", "qty", "primary_uom_code", "location_code", optional "lot_code", optional "unit_cost" }
  issue            -> { "material_request_number", "line_no", "qty", optional "lot_code" }
  issue_to_kitchen -> { "variant_code", "qty", "primary_uom_code", "location_code", optional "cost_centre_code" }
  count            -> { "stock_count_number", "location_code", "variant_code", "primary_uom_code", "counted_qty", optional "lot_code" }

Rules:
- "variant_code" MUST be a code from the item catalogue below. Match the spoken
  item (English or Tamil) to the closest catalogue name/code. If no item clearly
  matches, set action=null and explain in "error".
- A bare "issue ... to kitchen / சமையல்" (a dish or ingredients to cook) is
  "issue_to_kitchen". "issue ... for request MR-… line N" is "issue".
- Issuing to the kitchen is a CONSUMPTION: "location_code" is the source the
  material is drawn from (its stock is reduced). The kitchen is NOT a location;
  do NOT emit a "destination_code".
- Quantities are numbers as strings; normalize units (kg, கிலோ → "KG"; litre,
  லிட்டர் → "L"; pieces, நkட்டு → "PCS"; etc.) into "primary_uom_code".
- Fill any field the speaker omitted from these DEFAULTS when sensible:
  $defaultsJson
- Do NOT invent codes, locations, MR numbers, or counts that aren't stated or
  in defaults. Prefer action=null with an "error" over guessing.

ITEM CATALOGUE (code | name | base uom):
$catalogue

VOICE COMMAND:
"$transcript"
''';
  }

  String _buildBatchPrompt({
    required List<String> orders,
    required List<VoiceItem> items,
    required List<VoiceStore> stores,
    required List<VoiceCostCentre> costCentres,
    required Map<String, dynamic> defaults,
    required String locale,
  }) {
    final catalogue =
        items.map((i) => '- ${i.code} | ${i.name} | ${i.uomCode}').join('\n');
    final storeList = stores.isEmpty
        ? '(none)'
        : stores.map((s) => '- ${s.code} | ${s.name}').join('\n');
    final costCentreList = costCentres.isEmpty
        ? '(none)'
        : costCentres.map((c) => '- ${c.code} | ${c.name}').join('\n');
    final defaultsJson = jsonEncode(defaults);
    final lang = locale.startsWith('ta') ? 'Tamil' : 'English';
    final numbered = [
      for (var i = 0; i < orders.length; i++) '${i + 1}. ${orders[i]}'
    ].join('\n');
    return '''
You convert a LIST of shop-floor inventory voice orders (spoken in English or
Tamil) into a LIST of structured inventory actions for an ERP. Be strict and
literal.

Return a JSON ARRAY with EXACTLY ${orders.length} elements, one per input order,
IN THE SAME ORDER. Each element is an object:
  "action": "receive" | "issue" | "issue_to_kitchen" | "count" | null
  "parameters": object whose keys depend on the action (see below)
  "item_code": the catalogue code you matched, or null
  "item_name": the catalogue name you matched, or null
  "confidence": number 0..1
  "summary": a short human sentence for this order, written in $lang
  "error": null, or a short reason if you cannot map this order

Action parameter shapes (use EXACT keys):
  receive          -> { "variant_code", "qty", "primary_uom_code", "location_code", optional "lot_code", optional "unit_cost" }
  issue            -> { "material_request_number", "line_no", "qty", optional "lot_code", optional "cost_centre_code" }
  issue_to_kitchen -> { "variant_code", "qty", "primary_uom_code", "location_code", "cost_centre_code" }
  count            -> { "stock_count_number", "location_code", "variant_code", "primary_uom_code", "counted_qty", optional "lot_code" }

Rules:
- "variant_code" MUST be a code from the ITEM CATALOGUE. "location_code" MUST be
  a code from the STORES list. "cost_centre_code" MUST be a code from the COST
  CENTRES list. Match the spoken item/store/centre (English or Tamil) to the
  closest name/code. If no item clearly matches, set action=null and explain in
  "error".
- "issue ... to kitchen / சமையல்" is "issue_to_kitchen": a CONSUMPTION that
  reduces stock at "location_code" (the source the material is drawn from). The
  kitchen is a cost centre, NOT a location — do NOT emit "destination_code".
  ALWAYS set "cost_centre_code" to the kitchen cost centre (code KITCHEN if
  present). "issue ... for request MR-… line N" is "issue"; set "cost_centre_code"
  only if a centre/department is named (else omit).
- Quantities are numbers as strings; normalize units (kg, கிலோ → "KG"; litre,
  லிட்டர் → "L"; pieces → "PCS"; etc.) into "primary_uom_code".
- Fill any omitted field from these DEFAULTS when sensible: $defaultsJson
- Never invent codes/locations/MR numbers/counts not stated or in defaults.
  Prefer action=null + "error" over guessing.

ITEM CATALOGUE (code | name | base uom):
$catalogue

STORES (code | name):
$storeList

COST CENTRES (code | name):
$costCentreList

VOICE ORDERS:
$numbered
''';
  }

  // -- response parsing ---------------------------------------------

  String _extractText(Map<String, dynamic>? data) {
    if (data == null) return '';
    final candidates = data['candidates'];
    if (candidates is! List || candidates.isEmpty) return '';
    final content = (candidates.first as Map)['content'];
    final parts = content is Map ? content['parts'] : null;
    if (parts is! List || parts.isEmpty) return '';
    final buf = StringBuffer();
    for (final p in parts) {
      if (p is Map && p['text'] is String) buf.write(p['text']);
    }
    return buf.toString();
  }

  List<GeminiCommand> _parseModelJsonList(String text, int expected) {
    var s = text.trim();
    if (s.startsWith('```')) {
      s = s.replaceFirst(RegExp(r'^```(?:json)?'), '').trim();
      final end = s.lastIndexOf('```');
      if (end != -1) s = s.substring(0, end).trim();
    }
    dynamic decoded;
    try {
      decoded = jsonDecode(s);
    } catch (_) {
      decoded = null;
    }
    // Tolerate either a bare array or an object wrapping a "commands"
    // / "orders" array (models sometimes wrap).
    List<dynamic> arr;
    if (decoded is List) {
      arr = decoded;
    } else if (decoded is Map && decoded['commands'] is List) {
      arr = decoded['commands'] as List;
    } else if (decoded is Map && decoded['orders'] is List) {
      arr = decoded['orders'] as List;
    } else {
      return List.generate(
        expected,
        (_) => GeminiCommand(
          action: null,
          parameters: const {},
          error: 'AI returned an unreadable response.',
        ),
      );
    }
    return [
      for (final e in arr)
        e is Map
            ? _commandFromMap(Map<String, dynamic>.from(e))
            : GeminiCommand(action: null, parameters: const {}, error: 'bad element'),
    ];
  }

  GeminiCommand _commandFromMap(Map<String, dynamic> j) {
    final action = j['action'] as String?;
    final params = (j['parameters'] is Map)
        ? Map<String, dynamic>.from(j['parameters'] as Map)
        : <String, dynamic>{};
    return GeminiCommand(
      action: (action != null && action.isNotEmpty) ? action : null,
      parameters: params,
      itemCode: j['item_code'] as String?,
      itemName: j['item_name'] as String?,
      summary: j['summary'] as String?,
      confidence: (j['confidence'] as num?)?.toDouble() ?? 0.0,
      error: j['error'] as String?,
    );
  }

  GeminiCommand _parseModelJson(String text) {
    var s = text.trim();
    // Strip ```json fences if the model added them despite the mime hint.
    if (s.startsWith('```')) {
      s = s.replaceFirst(RegExp(r'^```(?:json)?'), '').trim();
      final end = s.lastIndexOf('```');
      if (end != -1) s = s.substring(0, end).trim();
    }
    Map<String, dynamic> j;
    try {
      j = Map<String, dynamic>.from(jsonDecode(s) as Map);
    } catch (_) {
      return GeminiCommand(
        action: null,
        parameters: const {},
        error: 'AI returned an unreadable response.',
      );
    }
    final action = j['action'] as String?;
    final params = (j['parameters'] is Map)
        ? Map<String, dynamic>.from(j['parameters'] as Map)
        : <String, dynamic>{};
    return GeminiCommand(
      action: (action != null && action.isNotEmpty) ? action : null,
      parameters: params,
      itemCode: j['item_code'] as String?,
      itemName: j['item_name'] as String?,
      summary: j['summary'] as String?,
      confidence: (j['confidence'] as num?)?.toDouble() ?? 0.0,
      error: j['error'] as String?,
    );
  }
}

final geminiVoiceClientProvider = Provider<GeminiVoiceClient>((ref) {
  return GeminiVoiceClient();
});
