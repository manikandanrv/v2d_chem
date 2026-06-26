/**
 * Lightweight modal primitive — full radix-ui dialog is overkill for
 * the v1 master-data flows. Click outside / Esc closes.
 *
 * Footer modes:
 *  - Default (form modal): "Close" + a primary action button.
 *  - ``secondaryLabel`` overrides the dismiss button's text (use
 *    when the dismiss button means something specific to the
 *    operator — e.g. "Don't apply changes" — so it's not
 *    confused with a workflow-level Cancel action that lives
 *    inside the modal body).
 *  - ``hideFooter`` (used by detail drawers where the workflow
 *    actions are rendered inline in the body and the only
 *    remaining "dismiss" is the top-right X close).
 */

import { ReactNode, useEffect } from "react";
import { X } from "lucide-react";

import { Button } from "./button";
import { cn } from "@/lib/utils";

export interface ModalProps {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  primaryLabel?: string;
  primaryDisabled?: boolean;
  onPrimary?: () => void;
  /** Text shown on the dismiss button (defaults to "Close"). */
  secondaryLabel?: string;
  /** Hide the footer entirely (use for detail drawers). */
  hideFooter?: boolean;
  /** Widen the modal (default ``max-w-md``). */
  size?: "md" | "lg" | "xl";
}

export function Modal({
  open,
  title,
  onClose,
  children,
  primaryLabel,
  primaryDisabled,
  onPrimary,
  secondaryLabel,
  hideFooter,
  size = "md",
}: ModalProps) {
  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const widthClass =
    size === "xl" ? "max-w-3xl" : size === "lg" ? "max-w-xl" : "max-w-md";

  return (
    <div
      className={cn("fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40")}
      onClick={onClose}
    >
      <div
        className={cn("w-full rounded-xl bg-white p-6 shadow-xl", widthClass)}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between">
          <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
          <button
            onClick={onClose}
            aria-label="Close"
            className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="mt-4 space-y-3">{children}</div>
        {!hideFooter && (
          <div className="mt-6 flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>
              {secondaryLabel ?? "Close"}
            </Button>
            {onPrimary && (
              <Button onClick={onPrimary} disabled={primaryDisabled}>
                {primaryLabel ?? "Save"}
              </Button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
