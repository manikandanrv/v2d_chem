"""V2D-ERP action catalog.

Every protected operation in the ERP is named by an action of the form
``{service}:{resource}.{verb}``. The action catalog is the single
source of truth for which actions exist; policy validation rejects
references to unknown actions.

Conventions:

- ``service``: lowercase, dot-free, mirrors a Python module
  (``inventory``, ``purchase``, ``finance``, ``admin``, ``platform``).
- ``resource``: lowercase, singular noun (``po``, ``invoice``, ``user``,
  ``stock``, ``policy``).
- ``verb``: lowercase, kebab-style allowed (``assign-role``,
  ``reset-password``); CRUD verbs are ``create``, ``read``, ``update``,
  ``delete``, ``list``, ``export``, ``import``; workflow verbs include
  ``submit``, ``approve``, ``reject``, ``cancel``, ``close``, ``post``,
  ``unpost``, ``release``, ``confirm``, ``issue``, ``receive``,
  ``lock``, ``unlock``.

Wildcards in policies:

- ``{service}:{resource}.*``     — every verb on a resource.
- ``{service}:*``                — every action in a service.
- ``*``                          — every action (platform-only).

The catalog is intentionally exhaustive across the 11 modules we ship
today so policy authors can write coverage from day one. New verbs
land here in lockstep with the business endpoint that needs them.
"""

from __future__ import annotations


# ---------------------------------------------------------------------------
# Catalog vocabulary
# ---------------------------------------------------------------------------
# Map of action_id → metadata. ``description`` is the operator-facing
# tooltip; ``category`` groups for the admin UI; ``mfa_required``
# advertises whether sensitive-action policies should expect this in
# their Condition (engine doesn't enforce — policies do).


def _crud(service: str, resource: str, mfa_destructive: bool = False) -> dict[str, dict]:
    """Helper: emit the standard CRUD+list verbs for a resource."""
    base = {
        f"{service}:{resource}.read":   {"category": "read",   "mfa": False, "description": f"Read a {resource}"},
        f"{service}:{resource}.list":   {"category": "read",   "mfa": False, "description": f"List {resource}s"},
        f"{service}:{resource}.create": {"category": "write",  "mfa": False, "description": f"Create a {resource}"},
        f"{service}:{resource}.update": {"category": "write",  "mfa": False, "description": f"Update a {resource}"},
        f"{service}:{resource}.delete": {"category": "destructive", "mfa": mfa_destructive, "description": f"Delete a {resource}"},
        f"{service}:{resource}.export": {"category": "export", "mfa": False, "description": f"Export {resource} data"},
    }
    return base


_CATALOG: dict[str, dict] = {}


def _extend(more: dict[str, dict]) -> None:
    overlap = set(_CATALOG) & set(more)
    if overlap:
        raise RuntimeError(f"action catalog collision: {sorted(overlap)}")
    _CATALOG.update(more)


# --- Admin (tenant administration) ------------------------------------------
_extend({
    "admin:user.read":           {"category": "read",        "mfa": False, "description": "Read user records"},
    "admin:user.list":           {"category": "read",        "mfa": False, "description": "List users"},
    "admin:user.create":         {"category": "write",       "mfa": True,  "description": "Create a user"},
    "admin:user.update":         {"category": "write",       "mfa": False, "description": "Update a user"},
    "admin:user.disable":        {"category": "destructive", "mfa": True,  "description": "Disable a user"},
    "admin:user.assign-role":    {"category": "write",       "mfa": True,  "description": "Assign a role to a user"},
    "admin:user.reset-password": {"category": "destructive", "mfa": True,  "description": "Force a password reset"},
    "admin:user.set-pin":        {"category": "destructive", "mfa": True,  "description": "Set a user's mobile login PIN"},
    "admin:user.reset-mfa":      {"category": "destructive", "mfa": True,  "description": "Reset a user's MFA factor"},
    "admin:group.read":          {"category": "read",        "mfa": False, "description": "Read group records"},
    "admin:group.list":          {"category": "read",        "mfa": False, "description": "List groups"},
    "admin:group.create":        {"category": "write",       "mfa": False, "description": "Create a group"},
    "admin:group.update":        {"category": "write",       "mfa": False, "description": "Update a group"},
    "admin:group.delete":        {"category": "destructive", "mfa": True,  "description": "Delete a group"},
    "admin:group.manage-members":{"category": "write",       "mfa": False, "description": "Add or remove members from a group"},
    "admin:role.read":           {"category": "read",        "mfa": False, "description": "Read role records"},
    "admin:role.list":           {"category": "read",        "mfa": False, "description": "List roles"},
    "admin:role.create":         {"category": "write",       "mfa": True,  "description": "Create a custom role"},
    "admin:role.update":         {"category": "write",       "mfa": True,  "description": "Update a role"},
    "admin:role.delete":         {"category": "destructive", "mfa": True,  "description": "Delete a role"},
    "admin:role.assign":         {"category": "write",       "mfa": True,  "description": "Assign a role"},
    "admin:role.set-boundary":   {"category": "write",       "mfa": True,  "description": "Set the permissions boundary on a role"},
    "admin:policy.read":         {"category": "read",        "mfa": False, "description": "Read a policy document"},
    "admin:policy.list":         {"category": "read",        "mfa": False, "description": "List policies"},
    "admin:policy.create":       {"category": "write",       "mfa": True,  "description": "Create a policy"},
    "admin:policy.update":       {"category": "write",       "mfa": True,  "description": "Update a policy"},
    "admin:policy.delete":       {"category": "destructive", "mfa": True,  "description": "Delete a policy"},
    "admin:policy.validate":     {"category": "read",        "mfa": False, "description": "Validate a policy document"},
    "admin:policy.publish":      {"category": "write",       "mfa": True,  "description": "Publish a new policy version"},
    "admin:audit.read":          {"category": "read",        "mfa": False, "description": "Read the admin audit log"},
    "admin:audit.export":        {"category": "export",      "mfa": True,  "description": "Export the audit log"},
    "admin:tenant.configure":    {"category": "write",       "mfa": True,  "description": "Update tenant configuration"},
    "admin:session.impersonate": {"category": "destructive", "mfa": True,  "description": "Start an impersonation session"},
    "admin:device.list":         {"category": "read",        "mfa": False, "description": "List enrolled devices"},
    "admin:device.read":         {"category": "read",        "mfa": False, "description": "Read a device record"},
    "admin:device.enroll":       {"category": "write",       "mfa": True,  "description": "Enroll a new device"},
    "admin:device.revoke":       {"category": "destructive", "mfa": True,  "description": "Revoke a device's token"},
    "admin:service-account.read":   {"category": "read",        "mfa": False, "description": "Read a service account"},
    "admin:service-account.list":   {"category": "read",        "mfa": False, "description": "List service accounts"},
    "admin:service-account.create": {"category": "write",       "mfa": True,  "description": "Create a service account"},
    "admin:service-account.rotate": {"category": "write",       "mfa": True,  "description": "Rotate a service account secret"},
    "admin:service-account.disable":{"category": "destructive", "mfa": True,  "description": "Disable a service account"},
})

# --- Platform (super-admin, cross-tenant) -----------------------------------
_extend({
    "platform:tenant.read":            {"category": "read",        "mfa": False, "description": "Read any tenant record"},
    "platform:tenant.list":            {"category": "read",        "mfa": False, "description": "List every tenant"},
    "platform:tenant.create":          {"category": "write",       "mfa": True,  "description": "Create a tenant"},
    "platform:tenant.update":          {"category": "write",       "mfa": True,  "description": "Update tenant fields"},
    "platform:tenant.disable":         {"category": "destructive", "mfa": True,  "description": "Disable a tenant"},
    "platform:tenant.delete":          {"category": "destructive", "mfa": True,  "description": "Delete a tenant"},
    "platform:tenant.bootstrap-admin": {"category": "write",       "mfa": True,  "description": "Create the first tenant admin user"},
    "platform:licensing.read":         {"category": "read",        "mfa": False, "description": "Read tenant licensing config"},
    "platform:licensing.update":       {"category": "write",       "mfa": True,  "description": "Toggle V2D module licensing"},
    "platform:guardrail.read":         {"category": "read",        "mfa": False, "description": "Read platform guardrail policies"},
    "platform:guardrail.manage":       {"category": "write",       "mfa": True,  "description": "Manage platform guardrails"},
    "platform:audit.read":             {"category": "read",        "mfa": False, "description": "Read the platform-wide audit log"},
    "platform:support.session-start":  {"category": "destructive", "mfa": True,  "description": "Start a support session into a tenant"},
})

# --- V2D-ANC (Accounting & Controls) ----------------------------------------
_extend({
    **_crud("finance", "gl-account"),
    **_crud("finance", "journal-entry"),
    "finance:journal-entry.post":     {"category": "workflow",    "mfa": False, "description": "Post a journal entry"},
    "finance:journal-entry.reverse":  {"category": "workflow",    "mfa": True,  "description": "Reverse a journal entry"},
    **_crud("finance", "invoice"),
    "finance:invoice.post":           {"category": "workflow",    "mfa": True,  "description": "Post a customer invoice"},
    "finance:invoice.unpost":         {"category": "destructive", "mfa": True,  "description": "Unpost (reverse) a customer invoice"},
    **_crud("finance", "payment"),
    "finance:payment.apply":          {"category": "workflow",    "mfa": False, "description": "Apply a payment to invoices"},
    "finance:payment.post":           {"category": "workflow",    "mfa": False, "description": "Post a payment"},
    **_crud("finance", "vendor-invoice"),
    "finance:vendor-invoice.post":    {"category": "workflow",    "mfa": True,  "description": "Post a vendor invoice"},
    **_crud("finance", "vendor-payment"),
    "finance:vendor-payment.post":    {"category": "workflow",    "mfa": False, "description": "Post a vendor payment"},
    **_crud("finance", "voucher"),
    "finance:voucher.preview-gst":    {"category": "read",        "mfa": False, "description": "Preview GST split for a voucher"},
    **_crud("finance", "voucher-type"),
    **_crud("finance", "cost-category"),
    **_crud("finance", "cost-centre"),
    **_crud("finance", "bank-account"),
    **_crud("finance", "gst-tax-rate"),
    **_crud("finance", "posting-period"),
    "finance:posting-period.soft-close":{"category": "workflow", "mfa": True, "description": "Soft-close a posting period"},
    "finance:posting-period.hard-close":{"category": "workflow", "mfa": True, "description": "Hard-close a posting period"},
    "finance:posting-period.reopen":   {"category": "workflow", "mfa": True, "description": "Reopen a closed period"},
    "finance:trial-balance.read":      {"category": "read",     "mfa": False, "description": "Compute trial balance"},
    "finance:gstr-1.read":             {"category": "read",     "mfa": False, "description": "Read GSTR-1 summary"},
    "finance:gstr-3b.read":            {"category": "read",     "mfa": False, "description": "Read GSTR-3B summary"},
    "finance:bank-statement.parse":    {"category": "write",    "mfa": False, "description": "Parse a bank-statement CSV"},
    **_crud("finance", "allocation-rule"),
    "finance:allocation-rule.run":     {"category": "workflow", "mfa": True,  "description": "Run an allocation rule"},
})

# --- V2D-MMI (Materials, Movement, Inventory) -------------------------------
_extend({
    **_crud("inventory", "location"),
    **_crud("inventory", "location-type"),
    **_crud("inventory", "lot"),
    **_crud("inventory", "handling-unit"),
    **_crud("inventory", "hu-type"),
    **_crud("inventory", "traceability-link"),
    "inventory:movement.create":   {"category": "workflow",    "mfa": False, "description": "Post an inventory movement"},
    "inventory:movement.transfer": {"category": "workflow",    "mfa": False, "description": "Transfer stock between locations"},
    "inventory:movement.adjust":   {"category": "workflow",    "mfa": True,  "description": "Adjust stock to a counted qty"},
    "inventory:movement.issue":    {"category": "workflow",    "mfa": False, "description": "Issue stock from a location"},
    "inventory:movement.receive":  {"category": "workflow",    "mfa": False, "description": "Receive stock at a location"},
    "inventory:balance.read":      {"category": "read",        "mfa": False, "description": "Read inventory balances"},
    "inventory:traceability.read": {"category": "read",        "mfa": False, "description": "Walk the traceability graph"},
    # V2D-MMI · MI-1 — Materials surface (filtered Product view).
    # The Materials page calls master:product.* endpoints; these
    # actions exist so policies can write "manage materials only"
    # without granting access to other product types (e.g. FG / GARMENT).
    "inventory:material.read":   {"category": "read",        "mfa": False, "description": "Read a material master row"},
    "inventory:material.list":   {"category": "read",        "mfa": False, "description": "List materials"},
    "inventory:material.create": {"category": "write",       "mfa": False, "description": "Create a material"},
    "inventory:material.update": {"category": "write",       "mfa": False, "description": "Update a material"},
    "inventory:material.delete": {"category": "destructive", "mfa": True,  "description": "Delete a material"},
    "inventory:material.export": {"category": "export",      "mfa": False, "description": "Export the material master"},
    # Supplier ↔ material M:N link CRUD.
    "inventory:material-supplier.read":   {"category": "read",        "mfa": False, "description": "Read a supplier-material binding"},
    "inventory:material-supplier.list":   {"category": "read",        "mfa": False, "description": "List supplier-material bindings"},
    "inventory:material-supplier.create": {"category": "write",       "mfa": False, "description": "Bind a supplier to a material"},
    "inventory:material-supplier.update": {"category": "write",       "mfa": False, "description": "Update a supplier-material binding (price, lead time, preferred flag)"},
    "inventory:material-supplier.delete": {"category": "destructive", "mfa": False, "description": "Remove a supplier-material binding"},
})

# --- V2D-MMI · MI-1 — Machine master (core.machine) -------------------------
_extend({
    "core:machine.read":    {"category": "read",        "mfa": False, "description": "Read a machine record"},
    "core:machine.list":    {"category": "read",        "mfa": False, "description": "List machines"},
    "core:machine.create":  {"category": "write",       "mfa": True,  "description": "Create a machine"},
    "core:machine.update":  {"category": "write",       "mfa": False, "description": "Update a machine"},
    "core:machine.delete":  {"category": "destructive", "mfa": True,  "description": "Delete a machine"},
    "core:machine.disable": {"category": "destructive", "mfa": True,  "description": "Mark a machine DECOMMISSIONED"},
})

# --- V2D-MMI / V2D-PPQ · MI-2 vocabulary — Material Request / Return -------
# Defined now so policies + role attachments written today still
# apply when the workflow ships in MI-2.
_extend({
    "production:material-request.read":    {"category": "read",     "mfa": False, "description": "Read a material request"},
    "production:material-request.list":    {"category": "read",     "mfa": False, "description": "List material requests"},
    "production:material-request.create":  {"category": "write",    "mfa": False, "description": "Create a material request (DRAFT)"},
    "production:material-request.update":  {"category": "write",    "mfa": False, "description": "Edit a DRAFT material request"},
    "production:material-request.submit":  {"category": "workflow", "mfa": False, "description": "Submit a material request for approval"},
    "production:material-request.approve": {"category": "workflow", "mfa": True,  "description": "Approve a submitted material request"},
    "production:material-request.reject":  {"category": "workflow", "mfa": True,  "description": "Reject a submitted material request"},
    "production:material-request.issue":   {"category": "workflow", "mfa": False, "description": "Issue materials against an approved request"},
    "production:material-request.cancel":  {"category": "destructive","mfa": True, "description": "Cancel a material request"},
    "production:material-request.close":   {"category": "workflow", "mfa": False, "description": "Close a fulfilled material request"},
    "production:material-return.read":     {"category": "read",     "mfa": False, "description": "Read a material return"},
    "production:material-return.list":     {"category": "read",     "mfa": False, "description": "List material returns"},
    "production:material-return.create":   {"category": "write",    "mfa": False, "description": "Record a material return from the floor"},
})

# --- V2D-MMI · MI-3 vocabulary — PO vision scan ----------------------------
_extend({
    "purchase:po.ocr-scan": {"category": "workflow", "mfa": False, "description": "Upload a paper/PDF PO for Gemini Vision auto-fill"},
})

# --- V2D-MMI · MMI-A — Stores & Inventory expansion -------------------------
_extend({
    **_crud("inventory", "item-category"),
    **_crud("inventory", "reorder-policy"),
    **_crud("inventory", "stock-count"),
    **_crud("inventory", "stock-count-line"),
    # State-transition verbs for the StockCount workflow (handlers
    # ship in MMI-C; actions defined now so policies + role grants
    # written today still apply when the workflow goes live).
    "inventory:stock-count.plan":          {"category": "write",    "mfa": False, "description": "Schedule a stock count"},
    "inventory:stock-count.start":         {"category": "workflow", "mfa": False, "description": "Move a count to IN_COUNT"},
    "inventory:stock-count.freeze":        {"category": "workflow", "mfa": False, "description": "Freeze stock for counting"},
    "inventory:stock-count.review":        {"category": "workflow", "mfa": False, "description": "Move to VARIANCE_REVIEW"},
    "inventory:stock-count.approve":       {"category": "workflow", "mfa": True,  "description": "Approve variances on a count"},
    "inventory:stock-count.post":          {"category": "workflow", "mfa": True,  "description": "Post a count → emit ADJUST txns"},
    "inventory:stock-count.close":         {"category": "workflow", "mfa": False, "description": "Close a posted count"},
    "inventory:stock-count.cancel":        {"category": "destructive","mfa": True,"description": "Cancel a stock count"},
    # MMI-UX1: reopen a posted count to correct a wrong physical reading.
    "inventory:stock-count.reopen":        {"category": "workflow", "mfa": True,  "description": "Reopen a POSTED count (POSTED → VARIANCE_REVIEW); re-post emits only the variance delta"},
    # Deferred docs (full state machines land in MMI-D / MMI-E):
    **_crud("inventory", "stock-adjustment-doc"),
    "inventory:stock-adjustment-doc.approve": {"category": "workflow", "mfa": True, "description": "Approve a stock adjustment doc"},
    "inventory:stock-adjustment-doc.post":    {"category": "workflow", "mfa": True, "description": "Post adjustment → emit txns"},
    **_crud("inventory", "wastage-declaration"),
    **_crud("inventory", "reservation"),
    "inventory:reservation.release":       {"category": "workflow", "mfa": False, "description": "Release a reservation"},
    **_crud("inventory", "bom-explosion-run"),
    "inventory:bom-explosion-run.run":      {"category": "workflow", "mfa": False, "description": "Run a BOM/recipe explosion"},
    **_crud("inventory", "qr-label"),
    "inventory:qr-label.scan":             {"category": "read",     "mfa": False, "description": "Resolve a scanned QR/barcode"},
})

# --- V2D-MMI · MMI-B — Material Request workflow ----------------------------
# The doc lives under ``inventory.material_request`` per the
# MMI-architecture spec; ``production:material-request.*`` (defined
# above for MI-2) remain as aliases since they were pre-allocated.
_extend({
    **_crud("inventory", "material-request"),
    "inventory:material-request.submit":   {"category": "workflow",    "mfa": False, "description": "Submit a material request for approval"},
    "inventory:material-request.approve":  {"category": "workflow",    "mfa": True,  "description": "Approve a submitted material request"},
    "inventory:material-request.reject":   {"category": "workflow",    "mfa": True,  "description": "Reject a submitted material request"},
    "inventory:material-request.reserve":  {"category": "workflow",    "mfa": False, "description": "Reserve stock for an approved request"},
    "inventory:material-request.issue":    {"category": "workflow",    "mfa": False, "description": "Issue materials against a request (writes inventory_txn ISSUE)"},
    "inventory:material-request.close":    {"category": "workflow",    "mfa": False, "description": "Close a fully-issued material request"},
    "inventory:material-request.cancel":   {"category": "destructive", "mfa": True,  "description": "Cancel a non-terminal material request"},
})

# --- V2D-MMI · MMI-D — Stock adjustment + Wastage workflow verbs ----------
# CRUD entries + ``.approve`` / ``.post`` for stock-adjustment-doc were
# pre-allocated in MMI-A; this phase adds the rest of the state-machine
# verbs (submit, reject, cancel) plus the wastage-declaration workflow
# surface (wastage docs share the same physical table, so the same
# verbs apply).
_extend({
    "inventory:stock-adjustment-doc.submit": {"category": "workflow",    "mfa": False, "description": "Submit a stock adjustment for approval"},
    "inventory:stock-adjustment-doc.reject": {"category": "workflow",    "mfa": True,  "description": "Reject a submitted stock adjustment"},
    "inventory:stock-adjustment-doc.cancel": {"category": "destructive", "mfa": True,  "description": "Cancel a non-terminal stock adjustment"},
    "inventory:wastage-declaration.submit":  {"category": "workflow",    "mfa": False, "description": "Submit a wastage declaration for approval"},
    "inventory:wastage-declaration.approve": {"category": "workflow",    "mfa": True,  "description": "Approve a submitted wastage declaration"},
    "inventory:wastage-declaration.reject":  {"category": "workflow",    "mfa": True,  "description": "Reject a submitted wastage declaration"},
    "inventory:wastage-declaration.post":    {"category": "workflow",    "mfa": True,  "description": "Post a wastage declaration → emit ADJUST txns"},
    "inventory:wastage-declaration.cancel":  {"category": "destructive", "mfa": True,  "description": "Cancel a non-terminal wastage declaration"},
})

# --- V2D-MMI · MMI-E — Reservation engine + BoM explosion ------------------
# CRUD + release + run pre-allocated in MMI-A; no new verbs needed.

# --- V2D-MMI · MMI-G — Replenishment suggestion engine ---------------------
_extend({
    "inventory:replenishment.read":         {"category": "read",        "mfa": False, "description": "Read a replenishment suggestion"},
    "inventory:replenishment.list":         {"category": "read",        "mfa": False, "description": "List replenishment suggestions"},
    "inventory:replenishment.refresh":      {"category": "workflow",    "mfa": False, "description": "Re-run the replenishment engine (upserts NEW suggestions)"},
    "inventory:replenishment.acknowledge":  {"category": "workflow",    "mfa": False, "description": "Acknowledge a replenishment suggestion"},
    "inventory:replenishment.convert":      {"category": "workflow",    "mfa": False, "description": "Mark a suggestion CONVERTED (PO / MR raised)"},
    "inventory:replenishment.suppress":     {"category": "destructive", "mfa": True,  "description": "Suppress a replenishment suggestion"},
})

# --- V2D-MMI · MMI-H — QR scan + voice ------------------------------------
# qr-label CRUD + scan verb pre-allocated in MMI-A. Adds the
# generate-batch helper + the three scan-action verbs + voice.
_extend({
    "inventory:qr-label.generate":       {"category": "write",    "mfa": False, "description": "Bulk-generate QR codes for a batch of entities"},
    "inventory:scan.receive":            {"category": "write",    "mfa": False, "description": "Scan-driven goods receipt"},
    "inventory:scan.issue":              {"category": "write",    "mfa": False, "description": "Scan-driven issue against a material request"},
    "inventory:scan.count":              {"category": "write",    "mfa": False, "description": "Scan-driven stock-count line update"},
    "inventory:scan.batch":              {"category": "write",    "mfa": False, "description": "Batch scan-actions drain (mobile offline queue)"},
    "inventory:voice.parse":             {"category": "read",     "mfa": False, "description": "Parse a transcript into a proposed scan action"},
    "inventory:voice.execute":           {"category": "write",    "mfa": False, "description": "Execute a confirmed voice-proposed action"},
})


# --- V2D-SNM (Sales & Merchandising) ----------------------------------------
_extend({
    **_crud("sales", "inquiry"),
    **_crud("sales", "quote"),
    **_crud("sales", "order"),
    "sales:order.confirm":  {"category": "workflow",    "mfa": False, "description": "Confirm a sales order"},
    "sales:order.close":    {"category": "workflow",    "mfa": False, "description": "Close a sales order"},
    "sales:order.cancel":   {"category": "destructive", "mfa": True,  "description": "Cancel a sales order"},
    **_crud("sales", "order-line"),
    **_crud("sales", "release"),
    **_crud("sales", "shipment"),
    "sales:shipment.ship":  {"category": "workflow",    "mfa": False, "description": "Ship a confirmed shipment"},
    **_crud("sales", "shipment-line"),
    **_crud("sales", "invoice-stub"),
    **_crud("sales", "claim"),
    **_crud("sales", "customer-schedule"),
    **_crud("sales", "customer-schedule-bucket"),
    **_crud("sales", "price-list"),
    **_crud("sales", "price-list-entry"),
    "sales:pricing.resolve":{"category": "read",        "mfa": False, "description": "Resolve the best price for (customer, variant, qty)"},
    "sales:credit.read":    {"category": "read",        "mfa": False, "description": "Read customer credit exposure"},
})

# --- V2D-MMI · Master (products, BOMs, routings, styles) --------------------
_extend({
    **_crud("master", "product"),
    **_crud("master", "product-variant"),
    **_crud("master", "product-attribute"),
    **_crud("master", "product-attribute-value"),
    **_crud("master", "routing"),
    **_crud("master", "routing-operation"),
    **_crud("master", "routing-template"),
    **_crud("master", "routing-template-step"),
    **_crud("master", "bom"),
    **_crud("master", "bom-line"),
    **_crud("master", "style"),
    **_crud("master", "style-axis"),
    **_crud("master", "style-axis-value"),
    **_crud("master", "style-sku"),
    **_crud("master", "spec-sheet"),
    **_crud("master", "spec-version"),
    **_crud("master", "recipe"),
    **_crud("master", "recipe-step"),
    **_crud("master", "consumption-rule"),
    **_crud("master", "customer-article-link"),
    **_crud("master", "stock-group"),
    **_crud("master", "hsn-sac-code"),
    "master:bom.explode":   {"category": "read", "mfa": False, "description": "Explode a multi-level BOM"},
    "master:bom.where-used":{"category": "read", "mfa": False, "description": "Where-used reverse BOM"},
})

# --- V2D-PPQ (Production Planning & Quality) --------------------------------
_extend({
    # Planning
    **_crud("planning", "forecast"),
    **_crud("planning", "demand-bucket"),
    **_crud("planning", "material-plan"),
    **_crud("planning", "capacity-plan"),
    **_crud("planning", "pcm-capacity"),
    **_crud("planning", "psm-scenario"),
    **_crud("planning", "psm-machine"),
    **_crud("planning", "psm-changeover-rule"),
    **_crud("planning", "psm-job"),
    **_crud("planning", "psm-assignment"),
    **_crud("planning", "replan-request"),
    "planning:psm.solve":   {"category": "workflow", "mfa": False, "description": "Solve the PSM scenario"},
    "planning:pcm.recompute":{"category": "workflow", "mfa": False, "description": "Recompute PCM capacity heatmap"},
    # Production
    **_crud("production", "production-order"),
    "production:order.release": {"category": "workflow",    "mfa": False, "description": "Release a production order"},
    "production:order.close":   {"category": "workflow",    "mfa": False, "description": "Close a production order"},
    "production:order.cancel":  {"category": "destructive", "mfa": True,  "description": "Cancel a production order"},
    "production:order.request-materials": {"category": "workflow", "mfa": False, "description": "Auto-generate a DRAFT MR by exploding the order's BoM"},
})

# --- V2D-MMI · MMI-GRN — Gate Entry + per-line GRN QA approve --------------
_extend({
    **_crud("purchasing", "gate-entry"),
    "purchasing:gate-entry.acknowledge": {"category": "workflow",    "mfa": False, "description": "Acknowledge a gate entry (NEW → ACKNOWLEDGED)"},
    "purchasing:gate-entry.close":       {"category": "workflow",    "mfa": False, "description": "Close a gate entry"},
    "purchasing:gate-entry.cancel":      {"category": "destructive", "mfa": True,  "description": "Cancel a gate entry"},
    "purchasing:gate-entry.create-grn":  {"category": "workflow",    "mfa": False, "description": "Derive a DRAFT GRN from this gate entry"},
    "purchasing:grn.qa-approve":         {"category": "workflow",    "mfa": False, "description": "QA approve / reject a GRN line and materialise inventory"},
    # Phase MMI-GRN-OCR — document upload + Gemini-Vision extraction.
    **_crud("purchasing", "grn-document"),
    "purchasing:grn-document.ocr-scan":  {"category": "workflow",    "mfa": False, "description": "Run Gemini Vision against an uploaded GRN document"},
    "purchasing:grn.ocr-scan":           {"category": "workflow",    "mfa": False, "description": "Upload an invoice/packing list and OCR it"},
    "purchasing:grn.from-ocr":           {"category": "workflow",    "mfa": False, "description": "Persist a Gemini-proposed GRN body as DRAFT"},
})

# --- V2D-PPM (continued) ----------------------------------------------------
_extend({
    **_crud("production", "production-operation"),
    **_crud("production", "production-demand"),
    **_crud("production", "prod-material-issue"),
    **_crud("production", "prod-output"),
    **_crud("production", "prod-op-log"),
    **_crud("production", "subcontract-job"),
    "production:subcontract.close":{"category": "workflow", "mfa": False, "description": "Close a subcontract job"},
    **_crud("production", "subcontract-rate-card"),
    **_crud("production", "subcontract-deviation"),
    # Quality
    **_crud("quality", "qc-plan"),
    **_crud("quality", "qc-parameter"),
    **_crud("quality", "inspection-lot"),
    **_crud("quality", "inspection-result"),
    "quality:inspection.start":  {"category": "workflow", "mfa": False, "description": "Start a loom-state inspection"},
    "quality:inspection.finish": {"category": "workflow", "mfa": False, "description": "Finalise an inspection"},
    **_crud("quality", "non-conformance"),
    **_crud("quality", "capa"),
    **_crud("quality", "certificate"),
    **_crud("quality", "defect-catalog"),
    **_crud("quality", "qc-checkpoint-chain"),
    **_crud("quality", "qc-checkpoint-chain-step"),
    # Costing
    **_crud("costing", "cost-version"),
    **_crud("costing", "std-cost-component"),
    **_crud("costing", "actual-cost-component"),
    **_crud("costing", "cost-variance"),
})

# --- V2D-MMI · Cutting room -------------------------------------------------
_extend({
    **_crud("cutting", "marker"),
    **_crud("cutting", "marker-size"),
    **_crud("cutting", "cut-order"),
    "cutting:cut-order.lay":    {"category": "workflow",    "mfa": False, "description": "Lay fabric for a cut order"},
    "cutting:cut-order.cut":    {"category": "workflow",    "mfa": False, "description": "Cut + bundle"},
    "cutting:cut-order.close":  {"category": "workflow",    "mfa": False, "description": "Close a cut order"},
    "cutting:cut-order.cancel": {"category": "destructive", "mfa": True,  "description": "Cancel a cut order"},
    **_crud("cutting", "bundle"),
    **_crud("cutting", "recut-request"),
})

# --- V2D-HRM (Human Resource Management) ------------------------------------
_extend({
    **_crud("hr", "employee"),
    "hr:employee.disable":         {"category": "destructive", "mfa": True,  "description": "Disable an employee"},
    "hr:employee.export-sensitive":{"category": "export",      "mfa": True,  "description": "Export PII fields"},
    **_crud("hr", "skill"),
    **_crud("hr", "qualification"),
    **_crud("hr", "shift-assignment"),
    **_crud("hr", "labor-booking"),
})

# --- V2D-PPQ · Maintenance --------------------------------------------------
_extend({
    **_crud("maintenance", "asset"),
    **_crud("maintenance", "maintenance-plan"),
    **_crud("maintenance", "breakdown-event"),
    **_crud("maintenance", "work-order"),
    "maintenance:work-order.complete":{"category": "workflow", "mfa": False, "description": "Complete a maintenance work order"},
    **_crud("maintenance", "part-usage"),
})

# --- V2D-AAI (Analytics & AI) -----------------------------------------------
_extend({
    "analytics:dashboard.read":   {"category": "read",   "mfa": False, "description": "Read a dashboard"},
    "analytics:dashboard.export": {"category": "export", "mfa": False, "description": "Export a dashboard"},
    "analytics:fact.read":        {"category": "read",   "mfa": False, "description": "Read fact-table rows"},
    "analytics:etl.refresh":      {"category": "workflow", "mfa": True, "description": "Refresh analytics ETL"},
})

# --- V2D-AID (AI Defect Management — fabric grading workflow) ---------------
_extend({
    "aid:loom-state.start":    {"category": "workflow", "mfa": False, "description": "Start a loom-state inspection"},
    "aid:loom-state.add-defects":{"category": "workflow", "mfa": False, "description": "Add defects to an in-progress inspection"},
    "aid:loom-state.finalize": {"category": "workflow", "mfa": False, "description": "Finalise inspection + compute grade"},
})

# --- MES (shop-floor capture + workflow) -----------------------------------
_extend({
    **_crud("mes", "device"),
    "mes:device.enroll": {"category": "workflow",    "mfa": True,  "description": "Enroll a device with a one-time secret"},
    "mes:device.revoke": {"category": "destructive", "mfa": True,  "description": "Revoke a device JWT"},
    **_crud("mes", "device-session"),
    "mes:capture.intent":{"category": "workflow", "mfa": False, "description": "Submit a capture intent from a device"},
    "mes:capture.event": {"category": "workflow", "mfa": False, "description": "Submit a capture event from a device"},
})

# --- Workflow engine -------------------------------------------------------
_extend({
    **_crud("workflow", "workflow-def"),
    **_crud("workflow", "workflow-step"),
    **_crud("workflow", "workflow-instance"),
    **_crud("workflow", "workflow-task"),
    "workflow:task.complete":{"category": "workflow", "mfa": False, "description": "Complete a workflow task"},
})

# --- Purchase (B2B procurement) --------------------------------------------
_extend({
    **_crud("purchase", "requisition"),
    "purchase:requisition.submit": {"category": "workflow", "mfa": False, "description": "Submit a purchase requisition"},
    "purchase:requisition.approve":{"category": "workflow", "mfa": True,  "description": "Approve a purchase requisition"},
    **_crud("purchase", "requisition-line"),
    **_crud("purchase", "rfq"),
    **_crud("purchase", "rfq-line"),
    **_crud("purchase", "po"),
    "purchase:po.submit":  {"category": "workflow",    "mfa": False, "description": "Submit a purchase order"},
    "purchase:po.approve": {"category": "workflow",    "mfa": True,  "description": "Approve a purchase order"},
    "purchase:po.cancel":  {"category": "destructive", "mfa": True,  "description": "Cancel a purchase order"},
    "purchase:po.close":   {"category": "workflow",    "mfa": False, "description": "Close a purchase order"},
    **_crud("purchase", "po-line"),
    **_crud("purchase", "grn"),
    **_crud("purchase", "grn-line"),
    **_crud("purchase", "ap-invoice-stub"),
})

# --- AI assistants ---------------------------------------------------------
_extend({
    "ai:voice.transcribe":  {"category": "workflow", "mfa": False, "description": "Transcribe an audio capture"},
    "ai:voice.intent":      {"category": "workflow", "mfa": False, "description": "Resolve a voice intent"},
    "ai:document.read":     {"category": "read",     "mfa": False, "description": "Read an indexed document"},
    "ai:document.index":    {"category": "workflow", "mfa": True,  "description": "Re-index a document source"},
})


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def all_actions() -> dict[str, dict]:
    """Return the full action catalog as a fresh dict (defensive copy)."""
    return dict(_CATALOG)


def is_known_action(action: str) -> bool:
    """Whether ``action`` is registered. Wildcards are NOT pre-validated
    here — see ``policy.is_valid_action`` for wildcard-aware checks."""
    return action in _CATALOG


def services() -> set[str]:
    return {a.split(":", 1)[0] for a in _CATALOG}


def actions_for(service: str) -> list[str]:
    prefix = f"{service}:"
    return sorted(a for a in _CATALOG if a.startswith(prefix))
