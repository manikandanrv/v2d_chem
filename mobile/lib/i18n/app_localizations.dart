// Hand-written companion that mirrors the keys in `lib/l10n/app_*.arb`.
//
// Why both? The .arb files are the canonical source — they are what
// designers and translators edit. When the repo is freshly cloned, the
// developer runs `flutter pub get`, which (because pubspec sets
// `flutter.generate: true` and `l10n.yaml` points at this directory)
// regenerates this file from the .arb sources. Until that runs the
// repo would otherwise not compile, so we ship a minimal hand-rolled
// version that produces identical output. After `flutter pub get`,
// the regenerated file overwrites this one in `lib/i18n/`.
//
// To regenerate:
//   cd mobile && flutter pub get
//
// The regenerated class adds string-substitution helpers we don't need
// in v1; the hand-rolled version below is API-equivalent for the keys
// we currently use.
//
// IMPORTANT: when adding a new key, add it to *both* the .arb files
// AND this companion until the codegen step runs in CI.

import 'package:flutter/material.dart';

class AppLocalizations {
  AppLocalizations(this.locale);

  final Locale locale;

  static AppLocalizations of(BuildContext context) =>
      Localizations.of<AppLocalizations>(context, AppLocalizations) ??
      AppLocalizations(const Locale('en'));

  static const LocalizationsDelegate<AppLocalizations> delegate = _Delegate();

  String get appName => _t('appName');
  String get tagline => _t('tagline');
  String get enrollTitle => _t('enrollTitle');
  String get enrollSubtitle => _t('enrollSubtitle');
  String get enrollScan => _t('enrollScan');
  String get enrollSuccess => _t('enrollSuccess');
  String get enrollAgain => _t('enrollAgain');
  String get loginTitle => _t('loginTitle');
  String get loginEmail => _t('loginEmail');
  String get loginPin => _t('loginPin');
  String get loginSubmit => _t('loginSubmit');
  String get loginSubmitting => _t('loginSubmitting');
  String get pickerTitle => _t('pickerTitle');
  String get pickerPlant => _t('pickerPlant');
  String get pickerWorkCenter => _t('pickerWorkCenter');
  String get pickerNoData => _t('pickerNoData');
  String get captureVoice => _t('captureVoice');
  String get captureVoiceTap => _t('captureVoiceTap');
  String get captureVoiceReleased => _t('captureVoiceReleased');
  String get captureQr => _t('captureQr');
  String get captureVision => _t('captureVision');
  String get captureConfirmTitle => _t('captureConfirmTitle');
  String get captureConfirmYes => _t('captureConfirmYes');
  String get captureConfirmNo => _t('captureConfirmNo');
  String get captureSent => _t('captureSent');
  String get captureFailed => _t('captureFailed');
  String get offlineQueued => _t('offlineQueued');
  String get logout => _t('logout');
  String get languagePicker => _t('languagePicker');
  String get errorAuthInvalidCredentials => _t('errorAuthInvalidCredentials');
  String get errorAuthInvalidPin => _t('errorAuthInvalidPin');
  String get errorAuthUserInactive => _t('errorAuthUserInactive');
  String get errorAuthMissingToken => _t('errorAuthMissingToken');
  String get errorAuthInvalidToken => _t('errorAuthInvalidToken');
  String get errorAuthTokenKindMismatch => _t('errorAuthTokenKindMismatch');
  String get errorDeviceNotFound => _t('errorDeviceNotFound');
  String get errorDeviceRevoked => _t('errorDeviceRevoked');
  String get errorDevicePending => _t('errorDevicePending');
  String get errorDeviceEnrollmentExpired => _t('errorDeviceEnrollmentExpired');
  String get errorDeviceEnrollmentInvalid => _t('errorDeviceEnrollmentInvalid');
  String get errorDeviceUuidMismatch => _t('errorDeviceUuidMismatch');
  String get errorDeviceMissingHeader => _t('errorDeviceMissingHeader');
  String get errorUnknown => _t('errorUnknown');

  String _t(String key) {
    final bundle = _bundles[locale.languageCode] ?? _bundles['en']!;
    return bundle[key] ?? _bundles['en']![key] ?? key;
  }
}

class _Delegate extends LocalizationsDelegate<AppLocalizations> {
  const _Delegate();

  @override
  bool isSupported(Locale locale) =>
      const {'en', 'ta', 'hi'}.contains(locale.languageCode);

  @override
  Future<AppLocalizations> load(Locale locale) async =>
      AppLocalizations(locale);

  @override
  bool shouldReload(_Delegate old) => false;
}

const Map<String, Map<String, String>> _bundles = {
  'en': _en,
  'ta': _ta,
  'hi': _hi,
};

const Map<String, String> _en = {
  'appName': 'Voice2Data',
  'tagline': 'Shop-floor capture for textile mills',
  'enrollTitle': 'Pair this device',
  'enrollSubtitle': 'Scan the QR code from the admin console.',
  'enrollScan': 'Scan QR',
  'enrollSuccess': 'Device paired',
  'enrollAgain': 'Try again',
  'loginTitle': 'Sign in',
  'loginEmail': 'Email',
  'loginPin': 'PIN',
  'loginSubmit': 'Sign in',
  'loginSubmitting': 'Signing in…',
  'pickerTitle': 'Pick a station',
  'pickerPlant': 'Plant',
  'pickerWorkCenter': 'Work center',
  'pickerNoData': 'No work centers available.',
  'captureVoice': 'Voice',
  'captureVoiceTap': 'Hold to record',
  'captureVoiceReleased': 'Release to send',
  'captureQr': 'Scan',
  'captureVision': 'Photo',
  'captureConfirmTitle': 'Confirm action',
  'captureConfirmYes': 'Confirm',
  'captureConfirmNo': 'Cancel',
  'captureSent': 'Sent for confirmation',
  'captureFailed': 'Could not send',
  'offlineQueued': 'Saved offline; will retry when online.',
  'logout': 'Sign out',
  'languagePicker': 'Language',
  'errorAuthInvalidCredentials': 'Email or password did not match.',
  'errorAuthInvalidPin': 'PIN did not match.',
  'errorAuthUserInactive': 'User account is not active.',
  'errorAuthMissingToken': 'Sign in is required.',
  'errorAuthInvalidToken': 'Session expired. Please sign in again.',
  'errorAuthTokenKindMismatch': 'Operator and device tokens do not match.',
  'errorDeviceNotFound': 'Device not registered for this tenant.',
  'errorDeviceRevoked': 'Device is revoked or lost.',
  'errorDevicePending': 'Device must complete enrollment first.',
  'errorDeviceEnrollmentExpired':
      'Pairing QR has expired. Ask admin to regenerate.',
  'errorDeviceEnrollmentInvalid': 'Pairing QR could not be verified.',
  'errorDeviceUuidMismatch': 'Hardware ID does not match the paired device.',
  'errorDeviceMissingHeader': 'Device token is missing.',
  'errorUnknown': 'Something went wrong. Please retry.',
};

const Map<String, String> _ta = {
  'appName': 'வாய்ஸ்2டேட்டா',
  'tagline': 'தொழிற்சாலைகளுக்கான தரவு பதிவு',
  'enrollTitle': 'இந்த சாதனத்தை இணைக்கவும்',
  'enrollSubtitle': 'நிர்வாக கன்சோலில் இருந்து QR ஐ ஸ்கேன் செய்யவும்.',
  'enrollScan': 'QR ஸ்கேன்',
  'enrollSuccess': 'சாதனம் இணைக்கப்பட்டது',
  'enrollAgain': 'மீண்டும் முயற்சிக்கவும்',
  'loginTitle': 'உள்நுழைய',
  'loginEmail': 'மின்னஞ்சல்',
  'loginPin': 'PIN',
  'loginSubmit': 'உள்நுழைய',
  'loginSubmitting': 'உள்நுழைகிறது…',
  'pickerTitle': 'நிலையத்தைத் தேர்ந்தெடுக்கவும்',
  'pickerPlant': 'தொழிற்சாலை',
  'pickerWorkCenter': 'வேலை மையம்',
  'pickerNoData': 'வேலை மையங்கள் இல்லை.',
  'captureVoice': 'குரல்',
  'captureVoiceTap': 'பேசவும்',
  'captureVoiceReleased': 'அனுப்ப விடுவிக்கவும்',
  'captureQr': 'ஸ்கேன்',
  'captureVision': 'படம்',
  'captureConfirmTitle': 'செயலை உறுதிப்படுத்தவும்',
  'captureConfirmYes': 'உறுதிசெய்',
  'captureConfirmNo': 'ரத்து',
  'captureSent': 'உறுதிப்படுத்த அனுப்பப்பட்டது',
  'captureFailed': 'அனுப்ப முடியவில்லை',
  'offlineQueued': 'ஆஃப்லைனாக சேமிக்கப்பட்டது; ஆன்லைன் ஆனதும் அனுப்பப்படும்.',
  'logout': 'வெளியேறு',
  'languagePicker': 'மொழி',
  'errorAuthInvalidCredentials': 'மின்னஞ்சல் அல்லது கடவுச்சொல் சரியாக இல்லை.',
  'errorAuthInvalidPin': 'PIN சரியில்லை.',
  'errorAuthUserInactive': 'பயனர் கணக்கு செயலில் இல்லை.',
  'errorAuthMissingToken': 'முதலில் உள்நுழையவும்.',
  'errorAuthInvalidToken': 'அமர்வு காலாவதி. மீண்டும் உள்நுழையவும்.',
  'errorAuthTokenKindMismatch': 'டோக்கன்கள் பொருந்தவில்லை.',
  'errorDeviceNotFound': 'இந்த வாடகைதாரருக்கு சாதனம் பதிவு செய்யப்படவில்லை.',
  'errorDeviceRevoked': 'சாதனம் ரத்து செய்யப்பட்டது.',
  'errorDevicePending': 'சாதனத்தின் பதிவை முதலில் முடிக்கவும்.',
  'errorDeviceEnrollmentExpired':
      'QR காலாவதி. நிர்வாகியை மீண்டும் உருவாக்கச் சொல்லவும்.',
  'errorDeviceEnrollmentInvalid': 'QR சரிபார்க்க முடியவில்லை.',
  'errorDeviceUuidMismatch': 'சாதன ID பொருந்தவில்லை.',
  'errorDeviceMissingHeader': 'சாதன டோக்கன் தேவை.',
  'errorUnknown': 'ஏதோ பிழை. மீண்டும் முயற்சிக்கவும்.',
};

const Map<String, String> _hi = {
  'appName': 'वॉइस2डेटा',
  'tagline': 'मिलों के लिए शॉप-फ्लोर डेटा कैप्चर',
  'enrollTitle': 'यह डिवाइस पंजीकृत करें',
  'enrollSubtitle': 'एडमिन कंसोल से QR स्कैन करें.',
  'enrollScan': 'QR स्कैन',
  'enrollSuccess': 'डिवाइस जोड़ा गया',
  'enrollAgain': 'फिर कोशिश करें',
  'loginTitle': 'साइन इन',
  'loginEmail': 'ईमेल',
  'loginPin': 'PIN',
  'loginSubmit': 'साइन इन',
  'loginSubmitting': 'साइन इन हो रहा है…',
  'pickerTitle': 'स्टेशन चुनें',
  'pickerPlant': 'प्लांट',
  'pickerWorkCenter': 'वर्क सेंटर',
  'pickerNoData': 'कोई वर्क सेंटर उपलब्ध नहीं है.',
  'captureVoice': 'आवाज़',
  'captureVoiceTap': 'बोलें',
  'captureVoiceReleased': 'भेजने के लिए छोड़ें',
  'captureQr': 'स्कैन',
  'captureVision': 'फोटो',
  'captureConfirmTitle': 'क्रिया की पुष्टि करें',
  'captureConfirmYes': 'पुष्टि करें',
  'captureConfirmNo': 'रद्द करें',
  'captureSent': 'पुष्टि के लिए भेजा गया',
  'captureFailed': 'भेज नहीं सका',
  'offlineQueued': 'ऑफलाइन सहेजा गया; ऑनलाइन होने पर भेजा जाएगा.',
  'logout': 'साइन आउट',
  'languagePicker': 'भाषा',
  'errorAuthInvalidCredentials': 'ईमेल या पासवर्ड मेल नहीं खाता.',
  'errorAuthInvalidPin': 'PIN मेल नहीं खाता.',
  'errorAuthUserInactive': 'उपयोगकर्ता खाता सक्रिय नहीं है.',
  'errorAuthMissingToken': 'साइन इन आवश्यक है.',
  'errorAuthInvalidToken': 'सत्र समाप्त हो गया. फिर से साइन इन करें.',
  'errorAuthTokenKindMismatch': 'टोकन मेल नहीं खाते.',
  'errorDeviceNotFound': 'इस टेनेंट के लिए डिवाइस पंजीकृत नहीं है.',
  'errorDeviceRevoked': 'डिवाइस रद्द किया गया है.',
  'errorDevicePending': 'डिवाइस पहले पंजीकरण पूरा करें.',
  'errorDeviceEnrollmentExpired': 'QR समाप्त हो गया. एडमिन से दुबारा बनवाएं.',
  'errorDeviceEnrollmentInvalid': 'QR सत्यापित नहीं हो सका.',
  'errorDeviceUuidMismatch': 'डिवाइस हार्डवेयर ID मेल नहीं खाता.',
  'errorDeviceMissingHeader': 'डिवाइस टोकन आवश्यक है.',
  'errorUnknown': 'कुछ गलत हो गया. फिर से कोशिश करें.',
};
