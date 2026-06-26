import { FormEvent, useState } from "react";
import { useNavigate } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { ApiError } from "@/api/client";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Suite } from "@/features/branding";
import { LOCALES, setLocale, type Locale } from "@/features/i18n";

const SUITE_BADGES: Array<keyof typeof Suite> = ["PPQ", "MMI", "ANC", "SNM", "AAI"];

export function LoginPage() {
  const { t, i18n } = useTranslation();
  const { signIn } = useAuth();
  const nav = useNavigate();

  const [tenantCode, setTenantCode] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn({ tenantCode, email, password });
      // Return to the page the user was on when the session expired
      // (requireAuth / the 401 handler stashed it in ?redirect=). Only
      // honour in-app paths; never bounce back to /login.
      const raw = new URLSearchParams(window.location.search).get("redirect");
      let target = "/";
      if (raw) {
        try {
          const path = raw.startsWith("/") ? raw : new URL(raw).pathname + new URL(raw).search;
          if (path.startsWith("/") && !path.startsWith("/login")) target = path;
        } catch {
          target = "/";
        }
      }
      void nav({ to: target as "/" });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(t(`errors.${err.errorCode}`, { defaultValue: err.message }));
      } else {
        setError(t("errors.unknown.error"));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-full items-center justify-center bg-gradient-to-br from-brand-50 to-white">
      <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
        <header className="mb-6 text-center">
          <h1 className="text-2xl font-semibold tracking-tight text-brand-700">{t("app.name")}</h1>
          <p className="mt-1 text-sm text-slate-500">{t("app.tagline")}</p>
          <div className="mt-3 flex flex-wrap items-center justify-center gap-1">
            {SUITE_BADGES.map((code) => (
              <span
                key={code}
                title={`${Suite[code]} · ${t(`suites.${code}.summary`)}`}
                className="rounded bg-brand-50 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-brand-700"
              >
                {Suite[code].replace("V2D-", "")}
              </span>
            ))}
          </div>
        </header>

        <form onSubmit={onSubmit} className="space-y-4">
          <Field label={t("auth.tenantCode")}>
            <Input value={tenantCode} onChange={(e) => setTenantCode(e.target.value)} required />
          </Field>
          <Field label={t("auth.email")}>
            <Input
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </Field>
          <Field label={t("auth.password")}>
            <Input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </Field>

          {error && (
            <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {error}
            </div>
          )}

          <Button type="submit" className="w-full" disabled={busy}>
            {busy ? t("auth.submitting") : t("auth.submit")}
          </Button>
        </form>

        <div className="mt-6 flex items-center justify-center gap-2 text-xs text-slate-500">
          {LOCALES.map((loc) => (
            <button
              key={loc}
              onClick={() => setLocale(loc as Locale)}
              className={`rounded px-2 py-1 ${
                i18n.language === loc ? "bg-brand-100 text-brand-700" : "hover:bg-slate-100"
              }`}
            >
              {loc.toUpperCase()}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}
