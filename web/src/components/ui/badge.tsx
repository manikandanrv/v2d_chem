import { HTMLAttributes } from "react";

import { cn } from "@/lib/utils";

const tone: Record<string, string> = {
  default: "bg-slate-100 text-slate-700",
  active: "bg-emerald-100 text-emerald-700",
  pending: "bg-amber-100 text-amber-800",
  revoked: "bg-rose-100 text-rose-700",
  lost: "bg-rose-100 text-rose-700",
};

export function Badge({
  className,
  variant = "default",
  ...rest
}: HTMLAttributes<HTMLSpanElement> & { variant?: keyof typeof tone }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
        tone[variant] ?? tone.default,
        className,
      )}
      {...rest}
    />
  );
}
