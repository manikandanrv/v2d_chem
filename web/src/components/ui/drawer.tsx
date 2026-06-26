/**
 * Right-side drawer primitive. Reused by Quality's parameter editor
 * and measurement-entry surfaces — the modal is too cramped for
 * row-by-row editing of a parameter list, but a full page route is
 * heavy when the drilldown is genuinely "this plan's parameters,
 * right now."
 *
 * Esc / click-outside close. Width capped at ~640px so a ~1280px
 * monitor still shows the underlying list for context.
 */

import { ReactNode, useEffect } from "react";

import { Button } from "./button";

export interface DrawerProps {
  open: boolean;
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: ReactNode;
  /** Optional sticky footer button on the bottom-right. */
  footer?: ReactNode;
  widthPx?: number;
}

export function Drawer({ open, title, subtitle, onClose, children, footer, widthPx = 640 }: DrawerProps) {
  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex" onClick={onClose}>
      <div className="flex-1 bg-slate-900/30" />
      <div
        className="flex h-full flex-col border-l border-slate-200 bg-white shadow-xl"
        style={{ width: widthPx }}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-start justify-between border-b border-slate-200 px-5 py-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">{title}</h2>
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
          <Button size="sm" variant="ghost" onClick={onClose}>
            ✕
          </Button>
        </header>
        <div className="flex-1 overflow-auto px-5 py-4">{children}</div>
        {footer && <div className="border-t border-slate-200 px-5 py-3">{footer}</div>}
      </div>
    </div>
  );
}
