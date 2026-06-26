import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Locales the app ships with. Adding a new one is two steps:
///   1. Drop a new `app_<code>.arb` next to the existing files.
///   2. Append the code here.
const supportedLocales = <Locale>[
  Locale('en'),
  Locale('ta'),
  Locale('hi'),
];

class LocaleController extends StateNotifier<Locale> {
  LocaleController() : super(const Locale('en')) {
    _hydrate();
  }

  static const _kStorageKey = 'v2d.locale';

  Future<void> _hydrate() async {
    final prefs = await SharedPreferences.getInstance();
    final stored = prefs.getString(_kStorageKey);
    if (stored != null && supportedLocales.any((l) => l.languageCode == stored)) {
      state = Locale(stored);
    }
  }

  Future<void> setLocale(Locale locale) async {
    state = locale;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_kStorageKey, locale.languageCode);
  }
}

final localeProvider = StateNotifierProvider<LocaleController, Locale>((_) => LocaleController());
