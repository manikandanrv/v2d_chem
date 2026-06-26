"""Policy document parser, validator, and matcher.

A policy document is JSON shaped like AWS IAM::

    {
      "Version": "2026-01-01",
      "Statement": [
        {
          "Sid":       "...",
          "Effect":    "Allow" | "Deny",
          "Action":    "service:resource.verb" | [...],
          "Resource":  "v2d:..." | [...],
          "Condition": {operator: {key: value | [value]}}
        }
      ]
    }

This module:

- Parses the document into a typed dataclass tree (``Policy`` →
  ``Statement``).
- Validates structure + cross-tenant references + supported operators
  + known actions (wildcard tolerant).
- Provides ``statement_matches(stmt, action, arn, context)`` for the
  evaluator.

Conditions: a minimal but useful operator set is supported initially
(StringEquals/NotEquals/Like/NotLike, Bool, NumericEquals/Less/Greater,
DateGreaterThan/Less, IpAddress/NotIpAddress, ForAnyValue:StringEquals,
ForAllValues:StringEquals). The condition evaluator is pure — it
takes a flat ``context`` dict where keys mirror the AWS-style namespace
``v2d:user.department``, ``v2d:request.mfa``, etc.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from app.modules.iam import action_catalog, arn as arnmod


SUPPORTED_VERSIONS = frozenset({"2026-01-01"})


SUPPORTED_OPERATORS: frozenset[str] = frozenset({
    "StringEquals", "StringNotEquals", "StringLike", "StringNotLike",
    "Bool",
    "NumericEquals", "NumericLessThan", "NumericGreaterThan",
    "DateGreaterThan", "DateLessThan",
    "IpAddress", "NotIpAddress",
    "ForAnyValue:StringEquals", "ForAllValues:StringEquals",
})


class PolicyError(ValueError):
    """Raised when a policy document fails parse or validation."""


# ---------------------------------------------------------------------------
# Typed AST
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Statement:
    sid: str | None
    effect: str  # Allow | Deny
    actions: tuple[str, ...]
    resources: tuple[str, ...]
    condition: dict  # operator → {key: value or list}


@dataclass(frozen=True)
class Policy:
    version: str
    statements: tuple[Statement, ...]
    name: str | None = None  # populated when loaded from DB row
    policy_id: str | None = None


# ---------------------------------------------------------------------------
# Parsing + validation
# ---------------------------------------------------------------------------


def parse(document: dict, *, tenant_id: str | None = None, name: str | None = None,
          policy_id: str | None = None, is_platform: bool = False) -> Policy:
    """Parse and validate a raw policy document. Raises ``PolicyError``
    with a human-readable reason on the first failure.

    ``tenant_id`` (string) — when set, all resource ARNs in the
    document must either be tenant-scoped to this id or carry a
    wildcard tenant segment (cross-tenant references blocked).
    ``is_platform=True`` skips the tenant check (for system / platform
    policies)."""
    if not isinstance(document, dict):
        raise PolicyError("policy document must be a JSON object")
    version = document.get("Version")
    if version not in SUPPORTED_VERSIONS:
        raise PolicyError(
            f"unsupported policy Version {version!r}; "
            f"supported: {sorted(SUPPORTED_VERSIONS)}"
        )
    raw_stmts = document.get("Statement")
    if not isinstance(raw_stmts, list) or not raw_stmts:
        raise PolicyError("policy must contain a non-empty Statement array")

    sids: set[str] = set()
    parsed: list[Statement] = []
    for i, raw in enumerate(raw_stmts):
        stmt = _parse_statement(raw, index=i, tenant_id=tenant_id, is_platform=is_platform)
        if stmt.sid:
            if stmt.sid in sids:
                raise PolicyError(f"duplicate Sid {stmt.sid!r}")
            sids.add(stmt.sid)
        parsed.append(stmt)

    return Policy(version=version, statements=tuple(parsed),
                  name=name, policy_id=policy_id)


def _parse_statement(raw: Any, *, index: int, tenant_id: str | None,
                     is_platform: bool) -> Statement:
    if not isinstance(raw, dict):
        raise PolicyError(f"Statement[{index}] must be an object")
    sid = raw.get("Sid")
    if sid is not None and not isinstance(sid, str):
        raise PolicyError(f"Statement[{index}].Sid must be a string")
    effect = raw.get("Effect")
    if effect not in ("Allow", "Deny"):
        raise PolicyError(f"Statement[{index}].Effect must be 'Allow' or 'Deny'")

    actions = _as_string_tuple(raw.get("Action"), field=f"Statement[{index}].Action")
    if not actions:
        raise PolicyError(f"Statement[{index}].Action must list ≥ 1 action")
    for a in actions:
        if not is_valid_action(a):
            raise PolicyError(
                f"Statement[{index}].Action contains unknown action {a!r}"
            )

    resources = _as_string_tuple(raw.get("Resource"), field=f"Statement[{index}].Resource")
    if not resources:
        raise PolicyError(f"Statement[{index}].Resource must list ≥ 1 ARN")
    for r in resources:
        _validate_resource(r, statement_index=index,
                           tenant_id=tenant_id, is_platform=is_platform)

    condition = raw.get("Condition") or {}
    if not isinstance(condition, dict):
        raise PolicyError(f"Statement[{index}].Condition must be an object")
    for op in condition:
        if op not in SUPPORTED_OPERATORS:
            raise PolicyError(
                f"Statement[{index}].Condition operator {op!r} not supported"
            )
        if not isinstance(condition[op], dict):
            raise PolicyError(
                f"Statement[{index}].Condition[{op!r}] must be an object"
            )

    return Statement(
        sid=sid, effect=effect,
        actions=actions, resources=resources, condition=condition,
    )


def _as_string_tuple(value: Any, *, field: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        for v in value:
            if not isinstance(v, str):
                raise PolicyError(f"{field} must be a string or array of strings")
        return tuple(value)
    raise PolicyError(f"{field} must be a string or array of strings")


def _validate_resource(raw: str, *, statement_index: int,
                       tenant_id: str | None, is_platform: bool) -> None:
    if raw == "*":
        if not is_platform:
            raise PolicyError(
                f"Statement[{statement_index}].Resource '*' is reserved for "
                "platform-managed policies and boundaries"
            )
        return
    try:
        parsed = arnmod.parse(raw)
    except arnmod.ArnError as e:
        raise PolicyError(
            f"Statement[{statement_index}].Resource invalid ARN {raw!r}: {e}"
        ) from e
    if is_platform:
        return
    if tenant_id is None:
        return
    if parsed.tenant_id == "*":
        # Wildcard tenant — engine restricts to principal tenant at
        # evaluation time. Allowed in tenant-scoped policies (it just
        # means "any of my tenant's resources").
        return
    if parsed.tenant_id != tenant_id:
        raise PolicyError(
            f"Statement[{statement_index}].Resource references foreign "
            f"tenant {parsed.tenant_id!r}; this policy is scoped to {tenant_id!r}"
        )


def is_valid_action(action: str) -> bool:
    """Whether an action string is acceptable in a policy.

    Accepts:
    - the literal ``*`` (platform-only — the parser doesn't enforce
      that scope here; ``parse`` does at the policy level).
    - exact match in the catalog (``inventory:item.read``).
    - service wildcard (``inventory:*``).
    - resource wildcard (``inventory:item.*``).
    """
    if not isinstance(action, str) or not action:
        return False
    if action == "*":
        return True
    if action_catalog.is_known_action(action):
        return True
    if action.endswith(":*") and len(action) > 2:
        # service:* — accept if there's at least one action in that service
        service = action[:-2]
        return any(a.startswith(f"{service}:") for a in action_catalog.all_actions())
    if action.endswith(".*"):
        # service:resource.* — accept if there's at least one matching action
        prefix = action[:-1]  # strip the trailing *, keep the dot
        return any(a.startswith(prefix) for a in action_catalog.all_actions())
    return False


# ---------------------------------------------------------------------------
# Matching at evaluation time
# ---------------------------------------------------------------------------


def action_matches(pattern: str, action: str) -> bool:
    """Whether the ``pattern`` covers ``action``."""
    if pattern == "*" or pattern == action:
        return True
    if pattern.endswith(":*"):
        return action.startswith(pattern[:-1])  # keeps the colon
    if pattern.endswith(".*"):
        return action.startswith(pattern[:-1])  # keeps the dot
    return False


def resource_matches(pattern: str, request_arn: str,
                     *, principal_tenant_id: str | None) -> bool:
    return arnmod.matches(pattern, request_arn,
                          principal_tenant_id=principal_tenant_id)


def statement_matches(
    stmt: Statement,
    *,
    action: str,
    resource_arn: str,
    context: dict,
    principal_tenant_id: str | None,
) -> tuple[bool, list[str]]:
    """Whether ``stmt`` matches the (action, resource, context) tuple.

    Returns ``(matched, failed_condition_keys)``. ``failed_condition_keys``
    is empty on a clean match; populated when the action+resource match
    but a condition operator fails — useful for the simulator's
    "this almost matched" trace.
    """
    if not any(action_matches(p, action) for p in stmt.actions):
        return False, []
    if not any(resource_matches(p, resource_arn, principal_tenant_id=principal_tenant_id) for p in stmt.resources):
        return False, []
    failed: list[str] = []
    for op, key_map in stmt.condition.items():
        for key, expected in key_map.items():
            if not _evaluate_condition(op, key, expected, context):
                failed.append(f"{op}:{key}")
    return (len(failed) == 0), failed


# ---------------------------------------------------------------------------
# Condition operators
# ---------------------------------------------------------------------------


def _evaluate_condition(op: str, key: str, expected: Any, context: dict) -> bool:
    """Return True if the operator evaluates true for the (key, expected)
    pair against ``context``. Missing keys evaluate false (no null-safe
    semantics in v1)."""
    actual = context.get(key) if context else None
    if op in ("ForAnyValue:StringEquals", "ForAllValues:StringEquals"):
        # actual is expected to be a list when the principal/resource
        # attribute is multi-valued (e.g. ``v2d:user.plants``).
        if actual is None:
            return False
        expected_set = _as_list(expected)
        actual_list = actual if isinstance(actual, (list, tuple)) else [actual]
        if op.startswith("ForAnyValue:"):
            return any(a in expected_set for a in actual_list)
        return all(a in expected_set for a in actual_list)

    if actual is None:
        return False

    if op == "StringEquals":
        return any(_stringify(actual) == _stringify(v) for v in _as_list(expected))
    if op == "StringNotEquals":
        return all(_stringify(actual) != _stringify(v) for v in _as_list(expected))
    if op == "StringLike":
        return any(fnmatch.fnmatchcase(_stringify(actual), _stringify(v)) for v in _as_list(expected))
    if op == "StringNotLike":
        return all(not fnmatch.fnmatchcase(_stringify(actual), _stringify(v)) for v in _as_list(expected))
    if op == "Bool":
        as_bool = _as_bool(actual)
        return any(as_bool == _as_bool(v) for v in _as_list(expected))
    if op in ("NumericEquals", "NumericLessThan", "NumericGreaterThan"):
        try:
            actual_n = Decimal(_stringify(actual))
        except (InvalidOperation, ValueError):
            return False
        for v in _as_list(expected):
            try:
                target = Decimal(_stringify(v))
            except (InvalidOperation, ValueError):
                continue
            if op == "NumericEquals" and actual_n == target:
                return True
            if op == "NumericLessThan" and actual_n < target:
                return True
            if op == "NumericGreaterThan" and actual_n > target:
                return True
        return False
    if op in ("DateGreaterThan", "DateLessThan"):
        actual_dt = _as_datetime(actual)
        if actual_dt is None:
            return False
        for v in _as_list(expected):
            target = _as_datetime(v)
            if target is None:
                continue
            if op == "DateGreaterThan" and actual_dt > target:
                return True
            if op == "DateLessThan" and actual_dt < target:
                return True
        return False
    if op in ("IpAddress", "NotIpAddress"):
        try:
            actual_ip = ipaddress.ip_address(_stringify(actual))
        except ValueError:
            return False
        for v in _as_list(expected):
            try:
                network = ipaddress.ip_network(_stringify(v), strict=False)
            except ValueError:
                continue
            in_range = actual_ip in network
            if op == "IpAddress" and in_range:
                return True
            if op == "NotIpAddress" and in_range:
                return False
        return op == "NotIpAddress"  # nothing matched → true for NotIpAddress
    raise PolicyError(f"unsupported condition operator {op!r}")


def _as_list(v: Any) -> list:
    if isinstance(v, (list, tuple)):
        return list(v)
    return [v]


def _stringify(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _as_bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.lower() == "true"
    return bool(v)


_ISO_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")


def _as_datetime(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, str):
        try:
            if _ISO_TS_RE.match(v):
                dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            return None
        except ValueError:
            return None
    return None
