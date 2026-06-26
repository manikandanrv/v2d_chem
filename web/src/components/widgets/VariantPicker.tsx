/**
 * Phase C-vp — searchable product-variant picker.
 *
 * Replaces the giant `<select>` dropping the entire tenant catalogue
 * in one list. Provides:
 *  - Live filter against ``code`` and ``name`` (case-insensitive
 *    substring), and against the per-customer ``customer_article``
 *    when ``customerId`` is supplied (so the SO clerk types the
 *    customer's part number and lands on the variant).
 *  - Keyboard navigation: ArrowDown / ArrowUp to walk results,
 *    Enter to commit, Escape to clear.
 *  - Compact display: variant code · name · base UoM.
 *
 * Drop-in replacement for the inline `<Select>` in the existing
 * Phase 3n / 4b / 4c modals.
 */

import { useEffect, useMemo, useRef, useState } from "react";

import { apiFetch } from "@/api/client";
import {
  ProductVariantOut,
  useProductVariants,
} from "@/api/queries";

interface CustomerArticleLink {
  id: string;
  customer_id: string;
  product_variant_id: string;
  customer_article: string;
  notes: string | null;
}

interface Props {
  value: string;
  onChange: (variantId: string, variant?: ProductVariantOut) => void;
  /** When set, search also matches against this customer's
   *  customer_article rows (typed search becomes "their part number"). */
  customerId?: string;
  placeholder?: string;
  disabled?: boolean;
  autoFocus?: boolean;
}

export function VariantPicker({
  value,
  onChange,
  customerId,
  placeholder = "Type to search variants…",
  disabled,
  autoFocus,
}: Props) {
  const variants = useProductVariants();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [highlight, setHighlight] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [articleLinks, setArticleLinks] = useState<CustomerArticleLink[]>([]);

  // Pull customer-article links lazily when a customer is bound.
  useEffect(() => {
    if (!customerId) {
      setArticleLinks([]);
      return;
    }
    let cancelled = false;
    apiFetch<CustomerArticleLink[]>("/master/customer-articles")
      .then((rows) => {
        if (cancelled) return;
        setArticleLinks(rows.filter((r) => r.customer_id === customerId));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [customerId]);

  const variantById = useMemo(() => {
    const m = new Map<string, ProductVariantOut>();
    for (const v of variants.data ?? []) m.set(v.id, v);
    return m;
  }, [variants.data]);

  const articleByVariantId = useMemo(() => {
    const m = new Map<string, string>();
    for (const a of articleLinks) m.set(a.product_variant_id, a.customer_article);
    return m;
  }, [articleLinks]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const all = variants.data ?? [];
    if (!q) return all.slice(0, 30);
    return all
      .filter((v) => {
        if (v.code.toLowerCase().includes(q)) return true;
        if (v.name.toLowerCase().includes(q)) return true;
        const ca = articleByVariantId.get(v.id);
        return ca ? ca.toLowerCase().includes(q) : false;
      })
      .slice(0, 30);
  }, [variants.data, query, articleByVariantId]);

  const selected = value ? variantById.get(value) : undefined;

  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (!inputRef.current?.parentElement?.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", handler);
    return () => window.removeEventListener("mousedown", handler);
  }, [open]);

  function commit(v: ProductVariantOut) {
    onChange(v.id, v);
    setQuery("");
    setOpen(false);
  }

  function clear() {
    onChange("");
    setQuery("");
  }

  return (
    <div className="relative">
      <input
        ref={inputRef}
        type="text"
        autoFocus={autoFocus}
        disabled={disabled}
        placeholder={selected ? `${selected.code} · ${selected.name}` : placeholder}
        value={query}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
          setHighlight(0);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setHighlight((h) => Math.min(h + 1, filtered.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setHighlight((h) => Math.max(h - 1, 0));
          } else if (e.key === "Enter" && filtered[highlight]) {
            e.preventDefault();
            commit(filtered[highlight]);
          } else if (e.key === "Escape") {
            setOpen(false);
            inputRef.current?.blur();
          }
        }}
        className={`block h-9 w-full rounded-md border bg-white px-3 text-sm focus:border-brand-500 focus:outline-none focus:ring-1 focus:ring-brand-500 ${
          selected ? "border-brand-300" : "border-slate-300"
        }`}
      />
      {selected && !query && (
        <button
          type="button"
          onClick={clear}
          className="absolute right-2 top-1/2 -translate-y-1/2 text-xs text-slate-400 hover:text-rose-600"
          aria-label="Clear variant"
        >
          ✕
        </button>
      )}
      {open && filtered.length > 0 && (
        <div
          className="absolute z-50 mt-1 max-h-72 w-full overflow-auto rounded-md border border-slate-200 bg-white shadow-lg"
          role="listbox"
        >
          {filtered.map((v, i) => {
            const article = articleByVariantId.get(v.id);
            return (
              <div
                key={v.id}
                role="option"
                aria-selected={i === highlight}
                onMouseDown={(e) => {
                  e.preventDefault();
                  commit(v);
                }}
                onMouseEnter={() => setHighlight(i)}
                className={`cursor-pointer px-3 py-1.5 text-xs ${
                  i === highlight ? "bg-brand-50" : ""
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono font-medium">{v.code}</span>
                  {article && (
                    <span className="rounded bg-amber-100 px-1.5 text-[10px] text-amber-800">
                      cust · {article}
                    </span>
                  )}
                </div>
                <div className="text-slate-600">{v.name}</div>
              </div>
            );
          })}
        </div>
      )}
      {open && filtered.length === 0 && (
        <div className="absolute z-50 mt-1 w-full rounded-md border border-dashed border-slate-300 bg-white p-3 text-center text-xs text-slate-500">
          No variants match {query.trim() ? `"${query.trim()}"` : "your search"}.
        </div>
      )}
    </div>
  );
}
