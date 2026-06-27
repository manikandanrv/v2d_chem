import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../auth/auth_controller.dart';
import '../features/batch_capture/batch_capture_screen.dart';
import '../features/sample_custody/sample_custody_screen.dart';
import '../features/capture/capture_screen.dart';
import '../features/enrollment/enrollment_screen.dart';
import '../features/goods_receipt/goods_receipt_screen.dart';
import '../features/goods_receipt/invoice_receipt_screen.dart';
import '../features/goods_receipt/invoices_screen.dart';
import '../features/about/about_screen.dart';
import '../features/cost_centres/cost_centres_screen.dart';
import '../features/home/home_screen.dart';
import '../features/login/login_screen.dart';
import '../features/picker/station_picker.dart';
import '../features/scan/scan_shell_screen.dart';
import '../features/settings/settings_screen.dart';
import '../features/stock/stock_screen.dart';
import '../features/stock/stock_report_screen.dart';
import '../features/voice/voice_screen.dart';

GoRouter buildRouter(WidgetRef ref) {
  // The auth controller is the single source of truth for which
  // screen the user belongs on. Each route's `redirect` checks the
  // current state so back-navigation can't leak into a screen the
  // user is no longer authorized for.
  //
  // The redirect must read auth *inside* the callback (not capture
  // a snapshot at router-build time) — when the auth controller
  // hydrates async and flips ``unknown`` → ``enrolled`` /
  // ``signedIn``, ``refreshListenable`` re-runs the redirect, and
  // a stale captured value would leave the splash spinning
  // forever.
  return GoRouter(
    refreshListenable: GoRouterRefreshStream(ref),
    initialLocation: '/',
    redirect: (context, state) {
      final auth = ref.read(v2dAuthProvider);
      switch (auth.status) {
        case V2dAuthStatus.unknown:
          return state.matchedLocation == '/' ? null : '/';
        case V2dAuthStatus.unenrolled:
          // Not paired → enrollment is the required first step (a PIN
          // login can't succeed without a device token). Land on /enroll.
          // /settings stays reachable so the server URL can be set before
          // pairing.
          if (state.matchedLocation == '/settings' || state.matchedLocation == '/about') {
            return null;
          }
          return state.matchedLocation == '/enroll' ? null : '/enroll';
        case V2dAuthStatus.enrolled:
          // Paired, no operator session yet → PIN login. /enroll stays
          // reachable for re-pairing and /settings for configuration.
          if (state.matchedLocation == '/enroll' || state.matchedLocation == '/settings'
              || state.matchedLocation == '/about') {
            return null;
          }
          return state.matchedLocation == '/login' ? null : '/login';
        case V2dAuthStatus.signedIn:
          // Phase MMI-VOICE2 — post-login lands on the new /home
          // (Voice + QR cards). The classic /picker (shop-floor
          // work-center capture) is still reachable via the home
          // page topbar for production captures.
          if (state.matchedLocation == '/login' || state.matchedLocation == '/enroll' ||
              state.matchedLocation == '/') {
            return '/home';
          }
          return null;
      }
    },
    routes: [
      GoRoute(path: '/', builder: (_, __) => const _SplashFallback()),
      GoRoute(path: '/enroll', builder: (_, __) => const EnrollmentScreen()),
      GoRoute(path: '/login', builder: (_, __) => const LoginScreen()),
      GoRoute(path: '/settings', builder: (_, __) => const SettingsScreen()),
      GoRoute(path: '/about', builder: (_, __) => const AboutScreen()),
      GoRoute(path: '/cost-centres', builder: (_, __) => const CostCentresScreen()),
      GoRoute(path: '/batch-capture', builder: (_, __) => const BatchCaptureScreen()),
      GoRoute(path: '/sample-custody', builder: (_, __) => const SampleCustodyScreen()),
      // Phase MMI-VOICE2 — new post-login landing.
      GoRoute(path: '/home', builder: (_, __) => const HomeScreen()),
      GoRoute(path: '/voice', builder: (_, __) => const VoiceScreen()),
      GoRoute(path: '/stock', builder: (_, __) => const StockScreen()),
      GoRoute(path: '/stock-report', builder: (_, __) => const StockReportScreen()),
      GoRoute(path: '/picker', builder: (_, __) => const StationPickerScreen()),
      GoRoute(
        path: '/capture',
        builder: (_, st) {
          final wc = st.extra as WorkCenter;
          return CaptureScreen(workCenter: wc);
        },
      ),
      // Phase MMI-MOBILE — scan & voice surface (resolve / receive
      // / issue / count / voice). Reachable from the station picker
      // (no work-center binding required).
      GoRoute(path: '/scan', builder: (_, __) => const ScanShellScreen()),
      // Phase MMI-GRN-OCR — capture supplier docs (invoice / packing
      // list) from the floor; Gemini extraction returns a proposed
      // GRN for desk-side review.
      GoRoute(path: '/goods-receipt', builder: (_, __) => const GoodsReceiptScreen()),
      GoRoute(path: '/scan-invoice', builder: (_, __) => const InvoiceReceiptScreen()),
      GoRoute(path: '/invoices', builder: (_, __) => const InvoicesScreen()),
    ],
  );
}

class _SplashFallback extends StatelessWidget {
  const _SplashFallback();

  @override
  Widget build(BuildContext context) {
    return const Scaffold(body: Center(child: CircularProgressIndicator()));
  }
}

/// Bridges Riverpod state changes to GoRouter's `refreshListenable`
/// so the redirect-based guard re-runs on auth transitions. Uses
/// ``listenManual`` (not ``listen``) — the widget-side ``listen``
/// returns ``void`` in Riverpod 2.x and is intended for use inside
/// ``build``; we need a subscription that lives across rebuilds so
/// the router can close it in ``dispose``.
class GoRouterRefreshStream extends ChangeNotifier {
  GoRouterRefreshStream(WidgetRef ref) {
    _sub = ref.listenManual<V2dAuthState>(
      v2dAuthProvider, (_, __) => notifyListeners(),
    );
  }

  late final ProviderSubscription<V2dAuthState> _sub;

  @override
  void dispose() {
    _sub.close();
    super.dispose();
  }
}
