/**
 * Tiny toast system. The web app posts hundreds of mutations a day —
 * surfacing every API error as an inline form note clutters the UI.
 * Toasts are the right channel for transient async feedback (success
 * after a save, FK violation on delete, etc.).
 *
 * Lives outside Radix Toast on purpose: simpler API, no portal
 * acrobatics, and we control the styling end-to-end.
 *
 * Usage:
 *   const toast = useToast();
 *   toast.success(t("devices.created"));
 *   toast.errorFromApi(err);   // pulls error_code, runs through i18n
 */

import { createContext, ReactNode, useCallback, useContext, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "@/api/client";

interface Toast {
  id: number;
  variant: "info" | "success" | "error";
  title?: string;
  message: string;
}

interface ToastApi {
  push: (t: Omit<Toast, "id">) => void;
  success: (message: string) => void;
  info: (message: string) => void;
  error: (message: string, title?: string) => void;
  errorFromApi: (err: unknown) => void;
}

const Ctx = createContext<ToastApi | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const idRef = useRef(0);
  const { t } = useTranslation();

  const remove = useCallback((id: number) => {
    setItems((xs) => xs.filter((x) => x.id !== id));
  }, []);

  const push = useCallback(
    (t: Omit<Toast, "id">) => {
      const id = ++idRef.current;
      setItems((xs) => [...xs, { ...t, id }]);
      // Errors stick around longer because the operator may be reading
      // the message — 6s for errors, 3s for info / success.
      const ttl = t.variant === "error" ? 6000 : 3000;
      setTimeout(() => remove(id), ttl);
    },
    [remove],
  );

  const api = useMemo<ToastApi>(
    () => ({
      push,
      success: (message) => push({ variant: "success", message }),
      info: (message) => push({ variant: "info", message }),
      error: (message, title) => push({ variant: "error", message, title }),
      errorFromApi: (err) => {
        if (err instanceof ApiError) {
          // Map the backend error_code through the i18n bundle. If a
          // tenant-specific copy isn't installed yet, fall back to the
          // English `message` from the envelope rather than rendering
          // the raw error_code.
          const localized = t(`errors.${err.errorCode}`, { defaultValue: err.message });
          push({ variant: "error", message: localized });
        } else {
          push({ variant: "error", message: t("errors.unknown.error") });
        }
      },
    }),
    [push, t],
  );

  return (
    <Ctx.Provider value={api}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[100] flex w-80 flex-col gap-2">
        {items.map((tt) => (
          <div
            key={tt.id}
            className={`pointer-events-auto rounded-lg border p-3 shadow-md ${VARIANT[tt.variant]}`}
            onClick={() => remove(tt.id)}
          >
            {tt.title && <div className="text-sm font-semibold">{tt.title}</div>}
            <div className="text-sm">{tt.message}</div>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

const VARIANT: Record<Toast["variant"], string> = {
  info: "border-slate-200 bg-white text-slate-800",
  success: "border-emerald-200 bg-emerald-50 text-emerald-800",
  error: "border-rose-200 bg-rose-50 text-rose-800",
};

export function useToast(): ToastApi {
  const v = useContext(Ctx);
  if (!v) throw new Error("useToast() outside ToastProvider");
  return v;
}
