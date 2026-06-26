# Voice2Data Mobile

Flutter shop-floor capture app for the Voice2Data Textile ERP.

## Quick start

```bash
cd mobile
flutter pub get
# Android emulator (10.0.2.2 reaches the host machine's FastAPI on :8000):
flutter run --dart-define=V2D_API_BASE=http://10.0.2.2:8000/api/v1
# Physical device on the same LAN — point at the laptop's IP:
flutter run --dart-define=V2D_API_BASE=http://192.168.1.42:8000/api/v1
```

The IDE will report unresolved imports until `flutter pub get` populates
`.dart_tool/`. That's expected on a fresh checkout.

## Branding

Drop the brand assets under `assets/branding/` (see the README in that
directory). Then regenerate the native splash:

```bash
dart run flutter_native_splash:create
```

The in-app `V2dLogo` widget renders the monogram + sound-wave underline
programmatically, so the brand is visible even before the PNG assets land.

## Auth contract (Phase 3a)

Three states the app navigates between:

1. **unenrolled** — first launch. Scan the one-time QR shown in the
   web admin's *Devices* page → POST `/mes/devices/enroll` →
   90-day device JWT lands in secure storage.
2. **enrolled** — device JWT present, no operator session.
   PIN-login → POST `/auth/operator-login` → 8-hour session JWT.
3. **signedIn** — pick a station, capture data. Both tokens travel on
   every `/mes/capture/*` POST.

Revoking the device row in the admin console (or the operator
signing out) drops the matching state and forces re-auth.

## Stack

- Flutter 3.5+ / Dart 3
- Riverpod 2 (state)
- Dio 5 + dio_smart_retry (HTTP)
- go_router 14 (auth-aware redirects)
- flutter_secure_storage (JWTs / device IDs)
- sqflite (offline capture queue)
- mobile_scanner (QR), record (voice), camera (vision)
- intl + flutter_localizations (en / ta / hi)

## i18n

Translation strings live in `lib/l10n/app_<code>.arb`. The repo ships
with a hand-written `lib/i18n/app_localizations.dart` companion mirror
(same key set) so the project compiles without running `gen_l10n`.

To regenerate from the .arb files (e.g. after a translator commits an
update):

1. Set `flutter.generate: true` in `pubspec.yaml`.
2. Run `flutter gen-l10n`.
3. Commit the regenerated `lib/i18n/app_localizations.dart`.
4. Restore `flutter.generate: false` if you want to avoid auto-runs
   on `flutter pub get`.

## Offline queue

Failed `/ai/confirm` POSTs are persisted to a sqflite table and
retried whenever connectivity flips back on. The queue is dumb on
purpose — no exponential back-off, no per-row counter. Shop-floor
networks flap in seconds, not minutes.
