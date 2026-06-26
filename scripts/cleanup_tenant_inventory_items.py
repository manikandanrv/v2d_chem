"""DESTRUCTIVE — reset a tenant to a blank item master + empty inventory.

Purpose: wipe a tenant (e.g. prod ``SRI-RAMANA``) so a fresh item
catalogue + opening stock can be re-imported from a seed script.

WHAT IT DELETES ("full fresh slate"): the item master (products,
variants), all BoMs, all inventory stock (movements, balances,
valuation, lots, reservations, counts, adjustments, material requests,
…) AND every transactional document that references an item or a lot —
production orders, purchasing (requisitions / RFQs / POs / GRNs), sales
(orders / shipments / inquiries), planning, costing, quality,
maintenance part-usage, analytics article facts, etc. The exact set is
computed at run time as the transitive closure of everything that
references ``master.product`` / ``master.product_variant`` /
``master.bom`` / ``inventory.lot`` — so it can't miss a child table.

WHAT IT KEEPS: structural + shared masters and ledgers, so the import
has somewhere to land and accounting history is preserved — plants,
warehouses, locations, UoMs, item categories, HSN/SAC, stock groups,
routing templates, suppliers, customers, users/roles, devices, and the
whole ``finance`` ledger (vendor/customer invoices keep their rows; the
item link is ``SET NULL`` automatically on delete).

SAFETY:
  · Tenant-scoped two ways: every DELETE filters ``tenant_id`` AND runs
    under RLS ``app.tenant_id`` — and it refuses to touch any table that
    lacks a ``tenant_id`` column (never a cross-tenant delete).
  · Dry-run by DEFAULT (prints the plan + counts, deletes nothing).
  · ``--execute`` runs the whole wipe in ONE transaction (rolls back on
    any error) and requires re-typing the tenant code to confirm (or
    ``--yes`` for non-interactive runs).

Usage::

    python -m scripts.cleanup_tenant_inventory_items --tenant-code SRI-RAMANA            # dry-run
    python -m scripts.cleanup_tenant_inventory_items --tenant-code SRI-RAMANA --execute  # do it
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.config import get_settings

# Roots: deleting these is the goal; the closure pulls in everything that
# references them (directly or transitively).
ROOTS = [
    "master.product",
    "master.product_variant",
    "master.bom",
    "master.bom_line",
    "inventory.lot",
]

# Schemas we never delete from. Their references to items are either
# absent or ``SET NULL`` (finance) so they don't block, and they hold
# structural masters / ledgers / identity we must preserve.
KEEP_SCHEMAS = {
    "core", "iam", "partner", "finance", "audit", "integration",
    "portal", "workflow", "hr", "mes", "ai", "public",
    "pg_catalog", "information_schema",
}


def _fetch_fk_edges(engine: Engine) -> list[dict]:
    """All FK constraints as
    ``{child, parent, notnull, nullable_col}`` using pg_catalog
    (information_schema hides cross-schema FKs under non-owner roles).

    ``notnull`` is True only when EVERY column of the FK is NOT NULL — a
    hard ordering edge. ``nullable_col`` names a column we can set NULL to
    drop the reference (used to break FK cycles before deleting)."""
    q = text("""
        SELECT con.oid AS oid,
               con.conrelid::regclass::text AS child,
               con.confrelid::regclass::text AS parent,
               a.attname AS col,
               a.attnotnull AS notnull
        FROM pg_constraint con
        JOIN unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord) ON TRUE
        JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.attnum
        WHERE con.contype = 'f'
    """)
    by_oid: dict = {}
    with engine.connect() as c:
        for r in c.execute(q).all():
            e = by_oid.setdefault(r.oid, {"child": r.child, "parent": r.parent, "cols": []})
            e["cols"].append((r.col, r.notnull))
    edges = []
    for e in by_oid.values():
        notnull = all(nn for _, nn in e["cols"])
        nullable_col = next((col for col, nn in e["cols"] if not nn), None)
        edges.append({
            "child": e["child"], "parent": e["parent"],
            "notnull": notnull, "nullable_col": nullable_col,
        })
    return edges


def _tenant_tables(engine: Engine) -> set[str]:
    """Fully-qualified tables that have a ``tenant_id`` column."""
    q = text("""
        SELECT table_schema || '.' || table_name AS tbl
        FROM information_schema.columns
        WHERE column_name = 'tenant_id'
    """)
    with engine.connect() as c:
        return {r.tbl for r in c.execute(q).all()}


def _norm(name: str) -> str:
    """Strip quoting/default-schema so names match pg_catalog output."""
    return name.replace('"', "")


def compute_plan(engine: Engine) -> tuple[list[str], list[tuple[str, str]], list[str]]:
    """Return ``(ordered_delete_tables, null_breaks, skipped_no_tenant_id)``.

    ``null_breaks`` are ``(table, column)`` nullable FK columns set to
    NULL before deleting — this breaks FK cycles (e.g. production_order ↔
    inspection_lot ↔ production_operation) and self-references so the
    topo-sort over the remaining NOT-NULL edges is a DAG."""
    edges = [
        {**e, "child": _norm(e["child"]), "parent": _norm(e["parent"])}
        for e in _fetch_fk_edges(engine)
    ]
    tenant_tables = _tenant_tables(engine)

    referencers: dict[str, list[str]] = defaultdict(list)  # parent -> [children]
    for e in edges:
        referencers[e["parent"]].append(e["child"])

    # Closure: BFS from roots over referencers, skipping kept schemas.
    delete: set[str] = set()
    skipped: set[str] = set()
    frontier = list(ROOTS)
    seen = set(ROOTS)
    while frontier:
        node = frontier.pop()
        if node.split(".")[0] in KEEP_SCHEMAS:
            continue
        if node not in tenant_tables:
            skipped.add(node)          # never delete from a non-tenant-scoped table
            continue
        delete.add(node)
        for child in referencers.get(node, ()):
            if child not in seen:
                seen.add(child)
                frontier.append(child)

    in_set = delete

    # Break cycles + self-refs: NULL every NULLABLE intra-set FK column.
    null_breaks: list[tuple[str, str]] = []
    nulled_edges: set[int] = set()
    for i, e in enumerate(edges):
        if e["child"] in in_set and e["parent"] in in_set and not e["notnull"] and e["nullable_col"]:
            null_breaks.append((e["child"], e["nullable_col"]))
            nulled_edges.add(i)
    # de-dup (table,col)
    null_breaks = sorted(set(null_breaks))

    # Topo order over the remaining (NOT-NULL, not-nulled) intra-set edges.
    parents_of: dict[str, set[str]] = defaultdict(set)
    children_of: dict[str, set[str]] = defaultdict(set)
    for i, e in enumerate(edges):
        if i in nulled_edges:
            continue
        c, p = e["child"], e["parent"]
        if c in in_set and p in in_set and c != p:
            parents_of[c].add(p)
            children_of[p].add(c)

    ordered: list[str] = []
    remaining = {t: set(children_of.get(t, set())) for t in in_set}
    ready = [t for t in in_set if not remaining[t]]
    while ready:
        t = ready.pop()
        ordered.append(t)
        for parent in parents_of.get(t, ()):
            remaining[parent].discard(t)
            if not remaining[parent] and parent not in ordered and parent not in ready:
                ready.append(parent)
    leftover = [t for t in in_set if t not in ordered]
    if leftover:
        raise RuntimeError(
            "Unresolvable FK cycle among NOT-NULL constraints (cannot break "
            f"by nulling): {sorted(leftover)}. A DEFERRABLE constraint or manual "
            "handling is needed."
        )
    return ordered, null_breaks, sorted(skipped)


def _counts(engine: Engine, tenant_id: str, tables: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    with engine.connect() as c:
        c.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": tenant_id})
        for tbl in tables:
            out[tbl] = c.execute(
                text(f"SELECT count(*) FROM {tbl} WHERE tenant_id = :t"), {"t": tenant_id}
            ).scalar_one()
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Reset a tenant's items, BoMs, inventory + item-linked docs.")
    ap.add_argument("--tenant-code", required=True, help="e.g. SRI-RAMANA")
    ap.add_argument("--execute", action="store_true", help="actually delete (default: dry-run)")
    ap.add_argument("--yes", action="store_true", help="skip the interactive confirmation")
    ap.add_argument("--db-url", default=None, help="override the database URL")
    args = ap.parse_args()

    db_url = args.db_url or get_settings().database_url
    safe_url = db_url.split("@")[-1] if "@" in db_url else db_url
    engine = create_engine(db_url, future=True)

    with engine.connect() as c:
        row = c.execute(
            text("SELECT id, name FROM core.tenant WHERE code = :code"),
            {"code": args.tenant_code},
        ).one_or_none()
    if row is None:
        sys.exit(f"ERROR: no tenant with code {args.tenant_code!r}. Aborting (nothing changed).")
    tenant_id, tenant_name = str(row.id), row.name

    ordered, null_breaks, skipped = compute_plan(engine)
    counts = _counts(engine, tenant_id, ordered)
    total = sum(counts.values())

    print("=" * 64)
    print("  TENANT RESET — items + BoMs + inventory + item-linked documents")
    print("=" * 64)
    print(f"  Database : {safe_url}")
    print(f"  Tenant   : {args.tenant_code}  ({tenant_name})  [{tenant_id}]")
    print(f"  Mode     : {'EXECUTE (DESTRUCTIVE)' if args.execute else 'DRY-RUN (no changes)'}")
    print(f"\n  {len(ordered)} tables in the delete set; non-empty for this tenant:")
    print(f"  {'table':<46}{'rows':>10}")
    print("  " + "-" * 56)
    for tbl in ordered:
        if counts[tbl]:
            print(f"  {tbl:<46}{counts[tbl]:>10,}")
    print("  " + "-" * 56)
    print(f"  {'TOTAL':<46}{total:>10,}")
    if skipped:
        print("\n  NOTE: these referencing tables lack a tenant_id and were "
              "left untouched (a delete there could cross tenants):")
        for s in skipped:
            print(f"    - {s}")

    if not args.execute:
        print("\nDry-run only — nothing deleted. Re-run with --execute to perform the reset.")
        return
    if total == 0:
        print("\nNothing to delete. Done.")
        return
    if not args.yes:
        if not sys.stdin.isatty():
            sys.exit("\nRefusing to delete non-interactively without --yes. Aborting.")
        print(f"\n*** This permanently deletes {total:,} rows for tenant {args.tenant_code!r}. ***")
        if input(f"Type the tenant code ({args.tenant_code}) to confirm: ").strip() != args.tenant_code:
            sys.exit("Confirmation did not match. Aborting (nothing changed).")

    print("\nDeleting (single transaction)…")
    deleted_total = 0
    with engine.begin() as c:
        c.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": tenant_id})
        # 1) Break FK cycles / self-refs by nulling nullable intra-set links.
        for tbl, col in null_breaks:
            c.execute(
                text(f"UPDATE {tbl} SET {col} = NULL WHERE tenant_id = :t AND {col} IS NOT NULL"),
                {"t": tenant_id},
            )
        # 2) Delete children → parents.
        for tbl in ordered:
            n = c.execute(text(f"DELETE FROM {tbl} WHERE tenant_id = :t"), {"t": tenant_id}).rowcount or 0
            if n:
                print(f"  deleted {n:>10,} from {tbl}")
                deleted_total += n
    print(f"\nDone. Deleted {deleted_total:,} rows.")

    after = sum(_counts(engine, tenant_id, ordered).values())
    if after:
        print(f"WARNING: {after:,} rows still present — investigate.")
    else:
        print("Verified: items, BoMs and inventory are empty for this tenant.")
    print("\nNext step: run your seed import to load the fresh catalogue + opening stock.")


if __name__ == "__main__":
    main()
