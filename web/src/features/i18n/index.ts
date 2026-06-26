/**
 * Phase 3b — i18next setup. Backend never returns translated strings;
 * we ship UI bundles for en/ta/hi and map server `error_code` values
 * to local copy via the `errors.<code>` namespace.
 *
 * Adding a locale: drop another file under `./locales/` and append it
 * to `LOCALES` below. The locale picker pulls from this list.
 */

import i18next from "i18next";
import { initReactI18next } from "react-i18next";

import en from "./locales/en";
import hi from "./locales/hi";
import ta from "./locales/ta";

export const LOCALES = ["en", "ta", "hi"] as const;
export type Locale = (typeof LOCALES)[number];

const STORAGE_KEY = "v2d.locale";

function detect(): Locale {
  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored && (LOCALES as readonly string[]).includes(stored)) return stored as Locale;
  const nav = navigator.language?.slice(0, 2) ?? "en";
  return (LOCALES as readonly string[]).includes(nav) ? (nav as Locale) : "en";
}

void i18next.use(initReactI18next).init({
  resources: {
    en: { translation: en },
    ta: { translation: ta },
    hi: { translation: hi },
  },
  lng: detect(),
  fallbackLng: "en",
  interpolation: { escapeValue: false },
});

export function setLocale(loc: Locale) {
  localStorage.setItem(STORAGE_KEY, loc);
  void i18next.changeLanguage(loc);
}

export default i18next;
