import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'auth/secure_store.dart';
import 'config/api_config.dart';
import 'i18n/app_localizations.dart';
import 'i18n/locale_controller.dart';
import 'routing/v2d_router.dart';
import 'theme/v2d_theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // Hydrate the persisted API base URL before the first frame so the
  // very first request (auth hydration) already targets the right
  // server. The same store instance is shared with the rest of the app
  // via a provider override.
  final store = V2dSecureStore();
  final storedBase = await store.readApiBaseUrl();
  runApp(
    ProviderScope(
      overrides: [
        v2dSecureStoreProvider.overrideWithValue(store),
        if (storedBase != null && storedBase.isNotEmpty)
          apiBaseUrlProvider.overrideWith((ref) => storedBase),
      ],
      child: const V2dApp(),
    ),
  );
}

class V2dApp extends ConsumerWidget {
  const V2dApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final locale = ref.watch(localeProvider);
    final router = buildRouter(ref);
    return MaterialApp.router(
      title: 'Voice2Data',
      debugShowCheckedModeBanner: false,
      theme: buildV2dTheme(),
      locale: locale,
      supportedLocales: supportedLocales,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      routerConfig: router,
    );
  }
}
