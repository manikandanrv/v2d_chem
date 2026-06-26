import 'package:flutter/material.dart';

import '../theme/v2d_theme.dart';

/// Programmatic Voice2Data logo. Kept as code rather than an SVG asset
/// so designers can iterate the splash colors / sizes without touching
/// vector files. The `assets/branding/splash_logo.png` is the *static*
/// PNG fallback used by `flutter_native_splash` for the OS-level
/// splash screen; this widget renders the in-app marker.
class V2dLogo extends StatelessWidget {
  const V2dLogo({super.key, this.size = 96, this.onDark = false});

  final double size;
  final bool onDark;

  @override
  Widget build(BuildContext context) {
    final fg = onDark ? Colors.white : V2dColors.brand;
    final accent = V2dColors.accent;
    return SizedBox(
      width: size,
      height: size,
      child: Stack(
        alignment: Alignment.center,
        children: [
          // Monogram "V2D" — bold, condensed.
          Text(
            "V2D",
            style: TextStyle(
              fontSize: size * 0.46,
              fontWeight: FontWeight.w800,
              letterSpacing: -1.5,
              color: fg,
            ),
          ),
          // Sound-wave underline. A row of bars with varying heights
          // hints at "voice" without the noise of a full waveform.
          Positioned(
            bottom: size * 0.18,
            child: Row(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                _Bar(h: size * 0.06, color: accent),
                const SizedBox(width: 2),
                _Bar(h: size * 0.12, color: accent),
                const SizedBox(width: 2),
                _Bar(h: size * 0.20, color: accent),
                const SizedBox(width: 2),
                _Bar(h: size * 0.10, color: accent),
                const SizedBox(width: 2),
                _Bar(h: size * 0.06, color: accent),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _Bar extends StatelessWidget {
  const _Bar({required this.h, required this.color});

  final double h;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 3,
      height: h,
      decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(1.5)),
    );
  }
}
