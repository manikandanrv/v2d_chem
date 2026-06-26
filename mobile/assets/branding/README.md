# Voice2Data — branding

Drop the following into this folder before the first `flutter run`:

| File | Purpose | Spec |
| ---- | ------- | ---- |
| `splash_logo.png` | Native splash logo (centered on the brand background `#1f2272`). | 512×512 PNG, transparent background, white-tinted V2D monogram with sound-wave underline. |
| `app_icon.png` | Launcher icon source. | 1024×1024 PNG, opaque background. |
| `logo.svg` | In-app logo for the splash overlay + login screen. | SVG, brand indigo `#1f2272` with accent gold `#f5b94a`. |

The brand palette is locked at:

- Primary: `#1f2272` (V2D indigo)
- Accent: `#f5b94a` (warm gold)
- Surface: `#ffffff`

Splash animation concept (Lottie JSON, optional add-on in
`splash_morph.json`): waveform → barcode → yarn cone, ~1.4s cycle.
Until that asset lands the static `splash_logo.png` is used.

After replacing these files, regenerate the native splash:

```bash
cd mobile
dart run flutter_native_splash:create
```
