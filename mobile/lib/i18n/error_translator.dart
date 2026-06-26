import 'package:flutter/widgets.dart';

import 'app_localizations.dart';

/// Maps the stable `error_code` strings the backend returns
/// (`auth.invalid_pin`, `device.revoked`, …) to localized copy from
/// the .arb bundles. Keep in sync with `app/core/errors.py`.
String Function(String) errorTranslator(BuildContext context) {
  final l = AppLocalizations.of(context);
  return (String code) {
    switch (code) {
      case 'auth.invalid_credentials':
        return l.errorAuthInvalidCredentials;
      case 'auth.invalid_pin':
        return l.errorAuthInvalidPin;
      case 'auth.user_inactive':
        return l.errorAuthUserInactive;
      case 'auth.missing_token':
        return l.errorAuthMissingToken;
      case 'auth.invalid_token':
        return l.errorAuthInvalidToken;
      case 'auth.token_kind_mismatch':
        return l.errorAuthTokenKindMismatch;
      case 'device.not_found':
        return l.errorDeviceNotFound;
      case 'device.revoked':
        return l.errorDeviceRevoked;
      case 'device.pending':
        return l.errorDevicePending;
      case 'device.enrollment_expired':
        return l.errorDeviceEnrollmentExpired;
      case 'device.enrollment_invalid':
        return l.errorDeviceEnrollmentInvalid;
      case 'device.uuid_mismatch':
        return l.errorDeviceUuidMismatch;
      case 'device.missing_header':
        return l.errorDeviceMissingHeader;
      default:
        return l.errorUnknown;
    }
  };
}
