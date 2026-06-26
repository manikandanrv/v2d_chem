import 'package:flutter_test/flutter_test.dart';
import 'package:voice2data/config/api_config.dart';

void main() {
  test('decodes web-encoded pairing QR', () {
    const qr =
        'v2dpair:eyJhcGkiOiJodHRwczovL2VycC5leGFtcGxlLmNvbS9hcGkvdjEiLCJwIjoiZXlKcmFXUWlPaUoyTW1RaUxDSjBhV1FpT2lKNEluMC5hYmMtZGVmX3BheWxvYWQ9PSJ9';
    final p = PairingPayload.parse(qr);
    expect(p.apiBase, 'https://erp.example.com/api/v1');
    expect(p.enrollmentPayload, 'eyJraWQiOiJ2MmQiLCJ0aWQiOiJ4In0.abc-def_payload==');
  });
  test('bare payload (legacy QR) still works', () {
    final p = PairingPayload.parse('eyJraWQ.bareToken');
    expect(p.apiBase, isNull);
    expect(p.enrollmentPayload, 'eyJraWQ.bareToken');
  });
  test('malformed wrapper degrades to bare payload', () {
    final p = PairingPayload.parse('v2dpair:%%%notbase64%%%');
    expect(p.apiBase, isNull);
    expect(p.enrollmentPayload, 'v2dpair:%%%notbase64%%%');
  });
  test('normalizeApiBase strips trailing slash and rejects junk', () {
    expect(normalizeApiBase('https://x.com/api/v1/'), 'https://x.com/api/v1');
    expect(normalizeApiBase('not a url'), isNull);
    expect(normalizeApiBase('ftp://x.com'), isNull);
  });
}
