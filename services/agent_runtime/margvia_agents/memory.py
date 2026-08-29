"""Entity-scoped outcome memory (PRD 15.4 "previous action outcomes related to the same entity").

The model is stateless by design: every bounded run is a fresh ADK session
and the stages see only the structured context (``include_contents="none"``).
The action ledger is the memory. This module is the deterministic half of it:

- :func:`project_prior_outcomes` joins the goal's ``actions`` with their
  ``verifications`` and ``rollback_action`` records into compact, typed rows
  (entity ids, a tool-specific parameter summary, the verification verdict
  and the observed delta) — the block the three LLM stages read;
- :func:`repeated_harmful_flags` is the code-controlled guard: a plan whose
  step repeats a ``(tool, entity, direction)`` that already verified HARMFUL
  (or was rolled back) within the goal is removed with a ``block`` audit flag
  whose concern starts with :data:`REPEATS_HARMFUL_ACTION`. It runs after the
  policy gate, merges into the RiskAuditor's verdict and — like the auditor —
  can only remove, never resurrect.
- The rollback is a natural experiment (PRD 9.5 + 15.4): a HARMFUL verdict is
  a before/after comparison with no counterfactual, so every rollback
  schedules one ``kind: "post_rollback"`` verification that re-reads the same
  metric once the change is undone. Its ``attribution`` reaches the row —
  ``action`` (the metric recovered: the change was the cause), ``environment``
  (it did not: the decline outlived the change) or ``pending`` (not measured
  yet) — and only ``environment`` lifts the bar: pending stays conservative.
  The model sees every row either way; the planner may still choose not to
  repeat a call the environment took the blame for.

Every string that enters a row passes the identifier-token projection of
:mod:`margvia_agents.context` (PRD 26 / PRD 31): the rows reach a prompt.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final

from .agents.schemas import RiskAudit, RiskAuditFlag
from .context import _numeric_or_none, _token_or_none, project_entity_ids

#: Concern-token prefix of the memory guard's audit flag (machine-readable).
REPEATS_HARMFUL_ACTION: Final[str] = "REPEATS_HARMFUL_ACTION"

#: The most recent rows of the goal handed to the agents (bounded prompt).
PRIOR_OUTCOME_LIMIT: Final[int] = 25

#: Parameter keys naming the entity (or entities) a tool call acts on.
ENTITY_PARAMETER_KEYS: Final[dict[str, tuple[str, ...]]] = {
    "update_product_price": ("sku",),
    "update_product_discount": ("sku",),
    "create_bundle": ("product_skus",),
    "pause_bundle": ("bundle_id",),
    "replace_bundle_product": ("bundle_id", "old_sku", "new_sku"),
    "reorder_storefront": ("featured_ids",),
    "set_featured_product": ("product_id",),
    "create_campaign": ("segment_id", "product_or_bundle_id"),
    "pause_campaign": ("campaign_id",),
    "update_free_shipping_threshold": (),
    "update_checkout_message": (),
    "request_restock": ("sku",),
    "update_product_status": ("sku",),
}

#: Store-level tools act on one fixed pseudo-entity.
STORE_LEVEL_ENTITY: Final[dict[str, str]] = {
    "update_free_shipping_threshold": "storefront",
    "update_checkout_message": "checkout",
}

#: Parameter keys copied into ``params_summary`` (typed: numbers, tokens or
#: token lists — never free text such as a checkout message or bundle title).
SUMMARY_PARAMETER_KEYS: Final[dict[str, tuple[str, ...]]] = {
    "update_product_price": ("sku", "new_price"),
    "update_product_discount": ("sku", "discount_pct"),
    "create_bundle": ("product_skus", "bundle_price"),
    "pause_bundle": ("bundle_id",),
    "replace_bundle_product": ("bundle_id", "old_sku", "new_sku"),
    "reorder_storefront": ("featured_ids",),
    "set_featured_product": ("product_id",),
    "create_campaign": ("segment_id", "product_or_bundle_id", "offer_pct", "daily_budget"),
    "pause_campaign": ("campaign_id",),
    "update_free_shipping_threshold": ("threshold",),
    "update_checkout_message": ("template_id",),
    "request_restock": ("sku", "units", "lead_time_days"),
    "update_product_status": ("sku", "active"),
}

#: Tools whose call has a direction: the parameter that moves, and where the
#: value it moves FROM lives — in the ledger's ``before_state`` (a whole
#: document) and in the planner context (catalog row / storefront block).
DIRECTIONAL_TOOLS: Final[dict[str, str]] = {
    "update_product_price": "new_price",
    "update_product_discount": "discount_pct",
    "update_free_shipping_threshold": "threshold",
    "update_product_status": "active",
}

#: For the SKU-scoped directional tools, the catalog-row field holding the
#: value the call moves FROM (the planner context's own reading of the store).
_CATALOG_FIELD: Final[dict[str, str]] = {
    "update_product_price": "price",
    "update_product_discount": "discount_pct",
    "update_product_status": "active",
}

ROLLBACK_TOOL: Final[str] = "rollback_action"

#: Verification kind of the post-rollback read (documents without ``kind`` are
#: outcome verifications — the field is newer than the collection).
POST_ROLLBACK_KIND: Final[str] = "post_rollback"

#: Concern-token suffix carrying the attribution machine-readably
#: (``[attribution=action]``); consumers must not parse the prose before it.
ATTRIBUTION_TOKEN: Final[str] = "attribution"

#: ``(tool, entity, direction)`` — the identity of a call for memory purposes.
Fingerprint = tuple[str, str, str | None]


# --- primitives ----------------------------------------------------------------------------


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _directional_value(value: Any) -> float | None:
    """The comparable magnitude of a directional parameter, flags included.

    ``_number`` refuses booleans deliberately — a price is never ``True`` — but
    one directional parameter IS a flag (``update_product_status.active``).
    Without a number for it, taking a SKU off sale and putting it back would
    share the undirected fingerprint ``(tool, sku, None)``, and the guard below
    treats an unknown direction as the same call: a pause that verified HARMFUL
    would then bar the very step that undoes it.
    """
    if isinstance(value, bool):
        return float(value)
    return _number(value)


def change_direction(tool: str, parameters: Mapping[str, Any], previous: float | None) -> str | None:
    """``increase`` / ``decrease`` for a directional tool; ``None`` when unknown or n/a."""
    key = DIRECTIONAL_TOOLS.get(tool)
    if key is None or previous is None:
        return None
    target = _directional_value(parameters.get(key))
    if target is None or target == previous:
        return None
    return "increase" if target > previous else "decrease"


def previous_value_from_ledger(tool: str, action_doc: Mapping[str, Any]) -> float | None:
    """The value a directional ledger action moved from, read off its ``before_state``."""
    before = action_doc.get("before_state")
    if not isinstance(before, Mapping):
        return None
    if tool == "update_product_price":
        return _number(before.get("price"))
    if tool == "update_product_discount":
        return _number(before.get("discount_pct"))
    if tool == "update_product_status":
        return _directional_value(before.get("active"))
    if tool == "update_free_shipping_threshold":
        storefront = before.get("storefront")
        if isinstance(storefront, Mapping):
            return _number(storefront.get("free_shipping_threshold"))
    return None


def previous_value_from_context(
    tool: str,
    parameters: Mapping[str, Any],
    catalog: Iterable[Mapping[str, Any]] | None,
    storefront: Mapping[str, Any] | None,
) -> float | None:
    """The value a PROPOSED directional step would move from (store state first)."""
    field = _CATALOG_FIELD.get(tool)
    if field is not None:
        sku = parameters.get("sku")
        for row in catalog or []:
            if row.get("sku") == sku:
                current = _directional_value(row.get(field))
                if current is not None:
                    return current
        if tool == "update_product_price":
            # The planner's policy-only old_price: the only reading the
            # RiskAuditor context (no catalog) can make.
            return _number(parameters.get("old_price"))
        return None
    if tool == "update_free_shipping_threshold" and storefront:
        return _number(storefront.get("free_shipping_threshold"))
    return None


def step_entity_ids(tool: str, parameters: Mapping[str, Any]) -> list[str]:
    """Raw entity ids a tool call names, in parameter order (unprojected)."""
    if tool in STORE_LEVEL_ENTITY:
        return [STORE_LEVEL_ENTITY[tool]]
    ids: list[str] = []
    for key in ENTITY_PARAMETER_KEYS.get(tool, ()):
        value = parameters.get(key)
        if isinstance(value, list | tuple):
            ids.extend(str(item) for item in value)
        elif value is not None:
            ids.append(str(value))
    return ids


def step_fingerprints(
    tool: str,
    parameters: Mapping[str, Any],
    *,
    catalog: Iterable[Mapping[str, Any]] | None,
    storefront: Mapping[str, Any] | None,
) -> set[Fingerprint]:
    """Memory identities of a proposed step: one per entity it names."""
    previous = previous_value_from_context(tool, parameters, catalog, storefront)
    direction = change_direction(tool, parameters, previous)
    return {(tool, entity, direction) for entity in project_entity_ids(step_entity_ids(tool, parameters))}


def outcome_fingerprints(row: Mapping[str, Any]) -> set[Fingerprint]:
    """Memory identities of a projected prior-outcome row."""
    tool = str(row.get("tool"))
    direction = row.get("direction")
    return {(tool, str(entity), direction) for entity in row.get("entity_ids") or []}


def _directions_conflict(prior: str | None, proposal: str | None) -> bool:
    """Same call unless BOTH directions are known and differ (conservative)."""
    return prior is None or proposal is None or prior == proposal


# --- projection ----------------------------------------------------------------------------


def _summarize_parameters(tool: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    entity_keys = set(ENTITY_PARAMETER_KEYS.get(tool, ()))
    summary: dict[str, Any] = {}
    for key in SUMMARY_PARAMETER_KEYS.get(tool, ()):
        if key not in parameters:
            continue
        value = parameters[key]
        if key in entity_keys:
            if isinstance(value, list | tuple):
                summary[key] = project_entity_ids(value)
            else:
                summary[key] = project_entity_ids([value])[0]
        elif isinstance(value, str):
            summary[key] = _token_or_none(value)
        else:
            summary[key] = _numeric_or_none(value)
    return summary


def _stamp(*candidates: Any) -> str | None:
    """First identifier-shaped ISO stamp among ``candidates`` (business time first)."""
    for candidate in candidates:
        token = _token_or_none(candidate) if isinstance(candidate, str) else None
        if token is not None:
            return token
    return None


def _is_post_rollback(doc: Mapping[str, Any]) -> bool:
    return doc.get("kind") == POST_ROLLBACK_KIND


def _verification_for(
    action_id: str, plan_id: str, verifications: Iterable[Mapping[str, Any]]
) -> Mapping[str, Any] | None:
    """The verdict of ``action_id``: by action first, by plan otherwise; latest decided wins.

    Outcome verifications only: a post-rollback read carries no verdict.
    """
    verifications = [doc for doc in verifications if not _is_post_rollback(doc)]
    by_action = [doc for doc in verifications if action_id in (doc.get("action_ids") or [])]
    candidates = by_action or [
        doc
        for doc in verifications
        if plan_id and doc.get("plan_id") == plan_id and not doc.get("action_ids")
    ]
    if not candidates:
        return None
    decided = [doc for doc in candidates if doc.get("outcome")]
    pool = decided or candidates
    return max(
        pool,
        key=lambda doc: (str(doc.get("evaluated_at") or ""), str(doc.get("verification_run_id"))),
    )


def _post_rollback_for(
    action_id: str, verifications: Iterable[Mapping[str, Any]]
) -> Mapping[str, Any] | None:
    """The post-rollback read of ``action_id``; the latest evaluated one wins."""
    candidates = [
        doc
        for doc in verifications
        if _is_post_rollback(doc) and action_id in (doc.get("action_ids") or [])
    ]
    if not candidates:
        return None
    evaluated = [doc for doc in candidates if doc.get("evaluated_at")]
    pool = evaluated or candidates
    return max(
        pool,
        key=lambda doc: (str(doc.get("evaluated_at") or ""), str(doc.get("verification_run_id"))),
    )


def _attribution(
    rolled_back: bool, post_rollback: Mapping[str, Any] | None
) -> tuple[str | None, dict[str, Any] | None]:
    """``(attribution, post_rollback_delta)`` of a row.

    ``None`` when the action was never rolled back (nothing to attribute);
    ``pending`` when it was but the read is missing or unevaluated; the read's
    own ``action`` / ``environment`` otherwise. The delta is reported once the
    read landed, so the model sees the numbers behind the label.
    """
    if not rolled_back:
        return None, None
    if post_rollback is None or not post_rollback.get("evaluated_at"):
        return "pending", None
    delta = {
        "metric": _token_or_none(post_rollback.get("primary_metric")),
        "baseline": _numeric_or_none(post_rollback.get("baseline_value")),
        "observed": _numeric_or_none(post_rollback.get("observed_value")),
    }
    attribution = post_rollback.get("attribution")
    if attribution not in ("action", "environment"):
        return "pending", delta
    return str(attribution), delta


def project_prior_outcomes(
    action_docs: Iterable[Mapping[str, Any]],
    verification_docs: Iterable[Mapping[str, Any]],
    *,
    limit: int = PRIOR_OUTCOME_LIMIT,
) -> list[dict[str, Any]]:
    """Join ledger actions with their verification and rollback into typed rows.

    ``rollback_action`` records are folded into ``rolled_back`` /
    ``rolled_back_at`` of the action they reversed and never listed themselves;
    a ``post_rollback`` verification is folded into ``attribution`` /
    ``post_rollback_delta`` the same way. Rows are sorted by ``at`` then
    ``action_id`` and bounded to the most recent ``limit`` (the prompt stays
    bounded however long the goal runs).
    """
    actions = list(action_docs)
    verifications = list(verification_docs)
    rolled_back_at: dict[str, str | None] = {}
    for doc in actions:
        if doc.get("tool") != ROLLBACK_TOOL or doc.get("status") != "SUCCESS":
            continue
        target = str((doc.get("parameters") or {}).get("action_id") or "")
        if target:
            rolled_back_at[target] = _stamp(doc.get("business_started_at"), doc.get("started_at"))

    rows: list[dict[str, Any]] = []
    for doc in actions:
        tool = str(doc.get("tool") or "")
        if tool == ROLLBACK_TOOL or tool not in ENTITY_PARAMETER_KEYS:
            continue
        action_id = str(doc.get("action_id") or "")
        parameters = dict(doc.get("parameters") or {})
        verdict = _verification_for(action_id, str(doc.get("plan_id") or ""), verifications)
        outcome = verdict.get("outcome") if verdict is not None else None
        observed_delta = None
        if verdict is not None and outcome:
            observed_delta = {
                "metric": _token_or_none(verdict.get("primary_metric")),
                "baseline": _numeric_or_none(verdict.get("baseline_value")),
                "observed": _numeric_or_none(verdict.get("observed_value")),
                "expected_direction": _token_or_none(verdict.get("expected_direction")),
            }
        previous = previous_value_from_ledger(tool, doc)
        summary = _summarize_parameters(tool, parameters)
        if tool == "update_product_price" and previous:
            target = _number(parameters.get("new_price"))
            if target is not None:
                summary["pct_change"] = round((target - previous) / previous, 4)
        rolled_back = action_id in rolled_back_at
        attribution, post_rollback_delta = _attribution(
            rolled_back, _post_rollback_for(action_id, verifications)
        )
        rows.append(
            {
                "action_id": action_id,
                "tool": tool,
                "entity_ids": project_entity_ids(step_entity_ids(tool, parameters)),
                "params_summary": summary,
                "direction": change_direction(tool, parameters, previous),
                "status": _token_or_none(doc.get("status")),
                "verification_outcome": _token_or_none(outcome) if outcome else None,
                "observed_delta": observed_delta,
                "rolled_back": rolled_back,
                "rolled_back_at": rolled_back_at.get(action_id),
                "attribution": attribution,
                "post_rollback_delta": post_rollback_delta,
                "at": _stamp(doc.get("business_started_at"), doc.get("started_at")) or "",
                "verified_at": (
                    _stamp(verdict.get("business_evaluated_at"), verdict.get("evaluated_at"))
                    if verdict is not None and outcome
                    else None
                ),
            }
        )
    rows.sort(key=lambda row: (row["at"], row["action_id"]))
    return rows[-limit:] if limit else rows


# --- the guard -----------------------------------------------------------------------------


def bars_repeat(row: Mapping[str, Any]) -> bool:
    """Whether a prior-outcome row bars repeating its call.

    HARMFUL or rolled back — unless the post-rollback read attributed the harm
    to the environment (the metric did not recover once the change was undone,
    so the change was not the cause). ``pending`` stays a bar: until the
    experiment reads, the conservative answer holds.
    """
    if row.get("verification_outcome") != "HARMFUL" and not row.get("rolled_back"):
        return False
    return row.get("attribution") != "environment"


def harmful_index(
    prior_outcomes: Iterable[Mapping[str, Any]],
) -> dict[tuple[str, str], list[tuple[str | None, Mapping[str, Any]]]]:
    """``(tool, entity) -> [(direction, row)]`` over the rows that bar a repeat."""
    index: dict[tuple[str, str], list[tuple[str | None, Mapping[str, Any]]]] = {}
    for row in prior_outcomes:
        if not bars_repeat(row):
            continue
        for tool, entity, direction in sorted(outcome_fingerprints(row), key=str):
            index.setdefault((tool, entity), []).append((direction, row))
    return index


def concern_text(tool: str, entity: str, row: Mapping[str, Any]) -> str:
    """Deterministic, token-only concern of the guard's flag.

    Rows projected before the post-rollback experiment existed carry no
    ``attribution`` and keep the original wording; rows that do append the
    attribution as a machine-readable ``[attribution=...]`` suffix.
    """
    harmful = row.get("verification_outcome") == "HARMFUL"
    attribution = row.get("attribution")
    if attribution == "action" and harmful:
        body = (
            f"{tool} on {entity} verified HARMFUL on {row.get('verified_at')}; "
            "the metric recovered once it was undone"
        )
    elif attribution == "action":
        body = (
            f"{tool} on {entity} rolled back on {row.get('rolled_back_at')}; "
            "the metric recovered once it was undone"
        )
    elif attribution == "pending" and harmful:
        body = (
            f"{tool} on {entity} verified HARMFUL on {row.get('verified_at')}; "
            "rolled back, recovery not yet measured"
        )
    elif attribution == "pending":
        body = f"{tool} on {entity} rolled back on {row.get('rolled_back_at')}; recovery not yet measured"
    elif harmful:
        body = f"{tool} on {entity} verified HARMFUL on {row.get('verified_at')}"
    else:
        body = f"{tool} on {entity} rolled back on {row.get('rolled_back_at')}"
    suffix = f" [{ATTRIBUTION_TOKEN}={attribution}]" if attribution else ""
    return f"{REPEATS_HARMFUL_ACTION}: {body}{suffix}"


def concern_attribution(concern: str) -> str | None:
    """The ``[attribution=...]`` token of a guard concern, if it carries one."""
    marker = f"[{ATTRIBUTION_TOKEN}="
    start = concern.rfind(marker)
    if start < 0:
        return None
    end = concern.find("]", start)
    if end < 0:
        return None
    value = concern[start + len(marker) : end]
    return value if value in ("pending", "action", "environment") else None


def first_conflict(
    steps: Iterable[Mapping[str, Any]],
    index: Mapping[tuple[str, str], list[tuple[str | None, Mapping[str, Any]]]],
    *,
    catalog: Iterable[Mapping[str, Any]] | None,
    storefront: Mapping[str, Any] | None,
) -> tuple[str, str, Mapping[str, Any]] | None:
    """``(tool, entity, row)`` of the first step repeating a barred call, else ``None``."""
    if not index:
        return None
    catalog_rows = list(catalog or [])
    for step in steps:
        tool = str(step.get("tool") or "")
        parameters = dict(step.get("parameters") or {})
        fingerprints = step_fingerprints(tool, parameters, catalog=catalog_rows, storefront=storefront)
        for fp_tool, entity, direction in sorted(fingerprints, key=str):
            for prior_direction, row in index.get((fp_tool, entity), []):
                if _directions_conflict(prior_direction, direction):
                    return fp_tool, entity, row
    return None


def repeated_harmful_flags(
    plans: Iterable[Mapping[str, Any]],
    prior_outcomes: Iterable[Mapping[str, Any]],
    *,
    catalog: Iterable[Mapping[str, Any]] | None,
    storefront: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """One ``block`` flag per plan that repeats a HARMFUL / rolled-back call.

    ``plans`` are ``{"plan_id", "steps": [{"tool", "parameters"}]}`` mappings —
    the RiskAuditor context shape, shared by the runner, the eval mirror and
    the fake auditor.
    """
    index = harmful_index(prior_outcomes)
    if not index:
        return []
    flags: list[dict[str, Any]] = []
    for plan in plans:
        conflict = first_conflict(
            plan.get("steps") or [], index, catalog=catalog, storefront=storefront
        )
        if conflict is None:
            continue
        tool, entity, row = conflict
        flags.append(
            {
                "plan_id": str(plan.get("plan_id")),
                "concern": concern_text(tool, entity, row),
                "severity": "block",
            }
        )
    return flags


def merge_memory_flags(
    audit: RiskAudit | None, audit_blocked: set[str], flags: list[dict[str, Any]]
) -> tuple[RiskAudit | None, set[str]]:
    """Append the guard's flags to the auditor's verdict; only ever removes plans."""
    if not flags:
        return audit, audit_blocked
    blocked = {str(flag["plan_id"]) for flag in flags}
    merged = RiskAudit(
        flags=[*(audit.flags if audit else []), *(RiskAuditFlag(**flag) for flag in flags)],
        approved_plan_ids=[
            plan_id for plan_id in (audit.approved_plan_ids if audit else []) if plan_id not in blocked
        ],
        notes=audit.notes if audit else "",
    )
    return merged, set(audit_blocked) | blocked
