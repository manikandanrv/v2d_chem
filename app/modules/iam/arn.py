"""V2D-ERP resource identifier (ARN) parsing + matching.

Canonical resource format::

    v2d:{service}:{region}:{tenantId}:{resourceType}/{resourceId}

Examples::

    v2d:inventory:in-south-1:tenant-42:warehouse/wh-12
    v2d:purchase:in-south-1:tenant-42:po/po-2026-00452
    v2d:finance:in-south-1:tenant-42:invoice/inv-8821
    v2d:admin:global:tenant-42:user/usr-101
    v2d:tenant:global:tenant-42:tenant/root

Wildcard rules (per ``docs/iam/v2d-erp-iam-specification.md``):

- Exact match.
- Trailing wildcard segments (``po/*`` matches every PO).
- Wildcards must NOT span the tenant segment — a wildcard in the
  tenant position can only match the literal tenant the principal
  belongs to (or be a platform-scoped resource).
- The leading ``v2d:`` literal is required.

Region semantics: today we default to ``in-south-1`` (the only
deployment). The parser keeps the field generic so future multi-
region rollouts don't break stored policies.

The parser is pure — no DB access — so it can be reused in the
client-side simulator UI and in offline policy linters.
"""

from __future__ import annotations

from dataclasses import dataclass


_PREFIX = "v2d"
_PARTS = 5  # v2d : service : region : tenantId : resourceTypePath
_WILDCARD = "*"


class ArnError(ValueError):
    """Raised when a string isn't a valid V2D resource identifier."""


@dataclass(frozen=True)
class Arn:
    """A parsed V2D resource identifier.

    ``segments`` is the ordered tuple after the ``v2d:`` prefix:
    (service, region, tenant_id, resource_type, resource_id).
    Any of these may be the literal ``"*"`` wildcard in a policy ARN
    (but never in a request ARN — those must be fully qualified).
    """

    raw: str
    service: str
    region: str
    tenant_id: str
    resource_type: str
    resource_id: str

    @property
    def has_wildcard(self) -> bool:
        return _WILDCARD in (
            self.service, self.region, self.tenant_id,
            self.resource_type, self.resource_id,
        )

    @property
    def is_platform_scoped(self) -> bool:
        """A resource is platform-scoped when the tenant segment is the
        literal ``platform`` or empty. Platform-scoped resources can be
        matched by platform principals through guardrailed actions."""
        return self.tenant_id in ("platform", "")


def parse(raw: str) -> Arn:
    """Parse a raw ARN string. Raises ``ArnError`` on malformed input."""
    if not isinstance(raw, str) or not raw:
        raise ArnError("ARN must be a non-empty string")
    if raw == _WILDCARD:
        # ``*`` is a meta-ARN — only valid in platform guardrails and
        # super-admin boundaries. Callers that don't want it should
        # check ``Arn.has_wildcard`` and reject upstream.
        return Arn(raw=raw, service="*", region="*", tenant_id="*",
                   resource_type="*", resource_id="*")

    parts = raw.split(":", maxsplit=4)
    if len(parts) != _PARTS:
        raise ArnError(
            f"ARN must have 5 ':'-separated parts (got {len(parts)}): {raw!r}"
        )
    prefix, service, region, tenant_id, rest = parts
    if prefix != _PREFIX:
        raise ArnError(f"ARN must start with '{_PREFIX}:', got {prefix!r}")
    if "/" in rest:
        resource_type, resource_id = rest.split("/", maxsplit=1)
    else:
        resource_type, resource_id = rest, ""
    if not service or not region or not tenant_id or not resource_type:
        raise ArnError(f"ARN segments must be non-empty: {raw!r}")
    return Arn(
        raw=raw, service=service, region=region, tenant_id=tenant_id,
        resource_type=resource_type, resource_id=resource_id,
    )


def matches(policy_arn: str, request_arn: str, *, principal_tenant_id: str | None = None) -> bool:
    """Whether ``policy_arn`` covers ``request_arn``.

    ``policy_arn`` may contain wildcards in any segment; ``request_arn``
    must be fully qualified. The tenant-isolation rule is enforced
    here: a wildcard in the policy's tenant segment matches only the
    principal's tenant — never another tenant. Pass
    ``principal_tenant_id`` to enable that check; passing ``None``
    treats the wildcard as the literal value of the request ARN's
    tenant (legacy mode for tests / platform principals).
    """
    if policy_arn == _WILDCARD:
        return True
    try:
        pol = parse(policy_arn)
        req = parse(request_arn)
    except ArnError:
        return False

    if not _segment_match(pol.service, req.service):
        return False
    if not _segment_match(pol.region, req.region):
        return False
    if not _tenant_match(pol.tenant_id, req.tenant_id, principal_tenant_id):
        return False
    if not _segment_match(pol.resource_type, req.resource_type):
        return False
    if not _path_match(pol.resource_id, req.resource_id):
        return False
    return True


def _segment_match(pol: str, req: str) -> bool:
    if pol == _WILDCARD:
        return True
    return pol == req


def _tenant_match(pol_tenant: str, req_tenant: str, principal_tenant: str | None) -> bool:
    """Tenant segment is special: a wildcard in the policy is allowed
    only if the principal's tenant equals the request's tenant. This
    prevents a stolen tenant-scoped policy from matching cross-tenant.
    """
    if pol_tenant == _WILDCARD:
        if principal_tenant is None:
            return True  # legacy / platform path
        return principal_tenant == req_tenant
    return pol_tenant == req_tenant


def _path_match(pol_path: str, req_path: str) -> bool:
    """Glob-style match for the resource path portion. ``*`` matches any
    suffix; literal ``/`` is a path separator but we treat the whole
    remainder as a single string for simplicity in v1."""
    if pol_path == _WILDCARD or pol_path == "":
        return True
    if pol_path.endswith("/*"):
        prefix = pol_path[:-2]
        return req_path == prefix or req_path.startswith(prefix + "/")
    if pol_path.endswith("*"):
        return req_path.startswith(pol_path[:-1])
    return pol_path == req_path


def build(
    *,
    service: str,
    tenant_id: str,
    resource_type: str,
    resource_id: str = "*",
    region: str = "in-south-1",
) -> str:
    """Construct a canonical V2D ARN string. Convenience for callers
    that don't want to string-format. Doesn't validate beyond
    non-emptiness."""
    if not service or not tenant_id or not resource_type:
        raise ArnError("build() requires service, tenant_id, resource_type")
    return f"{_PREFIX}:{service}:{region}:{tenant_id}:{resource_type}/{resource_id}"
