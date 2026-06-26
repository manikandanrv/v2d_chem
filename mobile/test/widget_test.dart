// Smoke test: pump V2dApp inside ProviderScope and confirm the
// router lands on the splash fallback (auth status starts at
// V2dAuthStatus.unknown until the controller resolves what's in
// secure storage, so the splash is the deterministic first frame).
//
// This is a smoke test, not a behaviour test — there's no real
// device-side assertion to make here without mocking
// flutter_secure_storage, which is plenty of plumbing for what
// would still be a smoke. The check that matters is "the widget
// tree builds without throwing", which is exactly what
// pumpWidget enforces.

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:voice2data/main.dart';

void main() {
  testWidgets('V2dApp boots into the router without throwing',
      (WidgetTester tester) async {
    await tester.pumpWidget(const ProviderScope(child: V2dApp()));

    // First frame should mount MaterialApp.router (i.e. the
    // top-level Navigator widget is present somewhere in the tree).
    expect(find.byType(MaterialApp), findsOneWidget);
  });
}
