"""Deterministic merchant notices projected over persisted artifacts (PRD 24.10).

A :class:`~margvia_domain.DecisionNotice` is built ONLY from documents the
runtime already holds — the executed plan's steps, the reverted actions'
ledger rows, the verification's metric/outcome — and rendered to plain text
that ends with the Console deep link. No LLM call, no invented number: every
value in a message is a field of a persisted artifact. The commerce API's
five-part story is not imported here (services are separate deployables,
PRD 19.7); this is the smallest honest projection the runtime can make.

:func:`announce_decision` is the single best-effort send path: it never
raises into the decision path and persists the delivery outcome — sent or
failed — on the incident's ``notifications`` list so the trace shows it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from margvia_domain import (
    DecisionNotice,
    DecisionNoticeKind,
    Incident,
    InterventionRequest,
    SignalType,
)
from margvia_domain.business_clock import business_now
from margvia_platform.ports import Platform, VersionConflictError

from .context import OPEN_INCIDENT_STATUSES

logger = logging.getLogger(__name__)

INCIDENTS = "incidents"
EVENTS = "events"
PRODUCTS = "products"
ACTIONS = "actions"
STOCK_EXHAUSTED = "STOCK_EXHAUSTED"

#: The one signal type whose incident can back a sold-out notice (``SignalType``
#: in ``margvia_domain.enums``; emitted by the ``inventory_risk`` detector).
INVENTORY_SIGNAL_TYPE: SignalType = "inventory_plan_at_risk"

#: Merchant-facing subject per signal type. Kept in lockstep with
#: ``SIGNAL_TYPES`` by tests/test_registry_sync.py — deliberately not by an
#: import-time assert: a new detector without a subject falls back to the raw
#: signal type in ``_subject`` (a rawer message), never a service that fails
#: to boot.
SIGNAL_SUBJECTS: dict[str, str] = {
    "inventory_plan_at_risk": "a stockout risk",
    "conversion_drop_detected": "a conversion drop",
    "margin_floor_at_risk": "a margin-floor risk",
    "campaign_underperforming": "an underperforming campaign",
    "bundle_opportunity_detected": "a bundle opportunity",
    "overstock_risk_detected": "an overstock risk",
    "checkout_friction_detected": "checkout friction",
}


def decision_console_url(console_url: str, incident_id: str) -> str:
    """The Console decision page — the incident's story and intervention thread."""
    return f"{console_url.rstrip('/')}/console/decisions/{incident_id}"


def _subject(signal_type: str) -> str:
    return SIGNAL_SUBJECTS.get(signal_type, signal_type)


def _compact(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        text = f"{value:.4f}".rstrip("0").rstrip(".")
        return text or "0"
    if isinstance(value, list | tuple):
        return ", ".join(_compact(item) for item in value)
    if isinstance(value, Mapping):
        return ", ".join(f"{key}={_compact(item)}" for key, item in value.items())
    return str(value)


def describe_step(tool: str, parameters: Mapping[str, Any]) -> str:
    """``tool · key value · key value`` — the typed step, nothing else."""
    parts = [tool]
    parts.extend(f"{key} {_compact(value)}" for key, value in parameters.items())
    return " · ".join(parts)


def _verification_line(verification: Mapping[str, Any] | None) -> str | None:
    if not verification:
        return None
    metric = verification.get("primary_metric")
    direction = verification.get("expected_direction")
    threshold = verification.get("success_threshold")
    due = verification.get("business_due_at")
    if not metric:
        return None
    line = f"Verification: {metric} expected to {direction}"
    if threshold is not None:
        line += f" past {_compact(threshold)}"
    if due:
        line += f"; verdict due {due}"
    return line


def build_action_notice(
    *,
    incident: Incident,
    steps: list[Mapping[str, Any]],
    verification: Mapping[str, Any] | None,
    console_url: str,
    occurred_at: datetime,
) -> DecisionNotice:
    """``ACTION_EXECUTED``: one line per executed step plus the verification plan."""
    lines = [
        describe_step(str(step.get("tool")), dict(step.get("parameters") or {}))
        for step in steps
    ]
    verification_line = _verification_line(verification)
    if verification_line:
        lines.append(verification_line)
    return DecisionNotice(
        incident_id=incident.incident_id,
        goal_id=str(incident.goal_id or ""),
        kind="ACTION_EXECUTED",
        headline=f"Margvia acted on {_subject(incident.signal_type)}",
        detail="\n".join(lines),
        console_url=decision_console_url(console_url, incident.incident_id),
        correlation_id=incident.correlation_id,
        occurred_at=occurred_at,
    )


def build_rollback_notice(
    *,
    incident: Incident,
    reverted_actions: list[Mapping[str, Any]],
    outcome: str,
    metric: str | None,
    observed: float | None,
    baseline: float | None,
    rollback_ok: bool,
    console_url: str,
    occurred_at: datetime,
) -> DecisionNotice:
    """``ROLLED_BACK``: the verdict that caused it and each reverted action."""
    lines = []
    verdict = f"Verification {outcome}"
    if metric:
        verdict += f": {metric}"
        if observed is not None:
            verdict += f" observed {_compact(observed)}"
        if baseline is not None:
            verdict += f" vs baseline {_compact(baseline)}"
    lines.append(verdict)
    for action in reverted_actions:
        lines.append(
            "Reverted "
            + describe_step(str(action.get("tool")), dict(action.get("parameters") or {}))
        )
    if not rollback_ok:
        lines.append("Rollback status: FAILED (at least one action could not be reverted)")
    return DecisionNotice(
        incident_id=incident.incident_id,
        goal_id=str(incident.goal_id or ""),
        kind="ROLLED_BACK",
        headline=f"Margvia rolled back its action on {_subject(incident.signal_type)}",
        detail="\n".join(lines),
        console_url=decision_console_url(console_url, incident.incident_id),
        correlation_id=incident.correlation_id,
        occurred_at=occurred_at,
    )


def build_stock_exhausted_notice(
    *,
    incident: Incident,
    product_name: str,
    order_id: str,
    restock: Mapping[str, Any] | None,
    console_url: str,
    correlation_id: str | None,
    occurred_at: datetime,
) -> DecisionNotice:
    """``STOCK_EXHAUSTED``: the sold-out fact, the incident handling it, the restock.

    ``restock`` is ``{"units": int, "eta": str | None}`` read off the SUCCESS
    ``request_restock`` ledger row, or ``None`` when the agent has not
    requested one — the line is then simply absent, never guessed.
    """
    status = str(getattr(incident.status, "value", incident.status))
    lines = [
        f"0 units left after order {order_id}.",
        (
            f"Margvia flagged the stockout risk at {incident.opened_at.isoformat()} "
            f"and is handling it ({status})."
        ),
    ]
    if restock is not None:
        line = f"A restock of {_compact(restock.get('units'))} units is already requested"
        if restock.get("eta"):
            line += f", arriving {restock['eta']}"
        lines.append(line + ".")
    return DecisionNotice(
        incident_id=incident.incident_id,
        goal_id=str(incident.goal_id or ""),
        kind=STOCK_EXHAUSTED,
        headline=f"{product_name} is sold out",
        detail="\n".join(lines),
        console_url=decision_console_url(console_url, incident.incident_id),
        correlation_id=correlation_id or incident.correlation_id,
        occurred_at=occurred_at,
    )


def render_notice(notice: DecisionNotice) -> str:
    """Plain text; the last line is always the deep link."""
    return f"{notice.headline}\n\n{notice.detail}\n\n{notice.console_url}"


def render_request(request: InterventionRequest, *, console_url: str) -> str:
    """Plain text for an intervention request; the last line is the deep link."""
    lines = [
        "Margvia needs your decision",
        "",
        f"Blocked: {request.reason}",
    ]
    if request.reason_codes:
        lines.append("Rules: " + ", ".join(request.reason_codes))
    for code, value in request.evaluated_values.items():
        if isinstance(value, Mapping) and "observed" in value:
            lines.append(
                f"{code}: observed {_compact(value.get('observed'))}"
                + (f", limit {_compact(value['limit'])}" if "limit" in value else "")
            )
    lines.extend(
        [
            "",
            "Reply in the Console thread:",
            decision_console_url(console_url, request.incident_id),
        ]
    )
    return "\n".join(lines)


async def business_occurred_at(platform: Platform, store_id: str) -> datetime:
    """Business-facing stamp for a notice (PRD 22.3 display timeline)."""
    return await business_now(platform.store, store_id, platform.clock.now())


async def announce_decision(
    platform: Platform,
    channel: Any,
    notice: DecisionNotice,
    *,
    audit_fields: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Send ``notice`` best-effort and persist the outcome on the incident.

    Never raises: the decision is already taken and persisted (PRD principle
    12). Returns the persisted ``notifications`` entry.
    """
    entry: dict[str, Any] = {
        "channel": None,
        "status": "FAILED",
        "external_ref": None,
        "kind": notice.kind,
        "at": notice.occurred_at.isoformat(),
    }
    if audit_fields:
        entry.update(audit_fields)
    try:
        delivery = await channel.announce(notice)
        entry.update(
            {
                "channel": delivery.channel,
                "status": delivery.status,
                "external_ref": delivery.external_ref,
            }
        )
        logger.info("notification.sent", extra={"kind": notice.kind, "channel": delivery.channel})
    except Exception as exc:
        entry["channel"] = getattr(channel, "channel_name", type(channel).__name__)
        entry["error"] = f"{type(exc).__name__}: {exc}"[:300]
        logger.warning("notification.failed", extra={"kind": notice.kind, "error": entry["error"]})
    await _append_notification(platform, notice.incident_id, entry)
    return entry


def _exhausted_purchase(event_doc: Mapping[str, Any] | None) -> tuple[str, str] | None:
    """``(sku, order_id)`` of a storefront purchase that read 0 available, else ``None``."""
    if not event_doc or event_doc.get("event_type") != "order.created":
        return None
    payload = event_doc.get("payload") or {}
    if payload.get("inventory_available_after") != 0:
        return None
    items = payload.get("items")
    if not isinstance(items, list) or not items or not isinstance(items[0], Mapping):
        return None
    sku = items[0].get("sku")
    if not isinstance(sku, str) or not sku:
        return None
    return sku, str(payload.get("order_id") or "")


def _parse_incident(doc: Mapping[str, Any]) -> Incident:
    return Incident.model_validate({k: v for k, v in doc.items() if not k.startswith("_")})


async def _open_incident_for_sku(platform: Platform, store_id: str, sku: str) -> Incident | None:
    """Most recently opened non-terminal INVENTORY incident naming ``sku``.

    Inventory incidents carry the SKU itself in ``entity_ids``
    (``inventory_risk.py``, ``pipeline.apply_signal``) — but so do others
    (``overstock.py``, ``bundle_opportunity.py``), and the notice says
    "Margvia flagged the stockout risk … and is handling it": only an
    ``inventory_plan_at_risk`` incident makes that sentence true, and only it
    is the right document to hang the notice on. Both filters run in Python
    so the store query keeps the shape ``context.py`` already issues (no new
    Firestore composite index).
    """
    docs = await platform.store.query(
        INCIDENTS,
        [("store_id", "==", store_id), ("status", "in", list(OPEN_INCIDENT_STATUSES))],
    )
    matches = [
        doc
        for doc in docs
        if doc.get("signal_type") == INVENTORY_SIGNAL_TYPE
        and sku in (doc.get("entity_ids") or [])
    ]
    if not matches:
        return None
    matches.sort(key=lambda doc: str(doc.get("opened_at") or ""), reverse=True)
    return _parse_incident(matches[0])


async def _requested_restock(
    platform: Platform, incident_id: str, sku: str
) -> dict[str, Any] | None:
    """``{"units", "eta"}`` from the incident's latest SUCCESS ``request_restock`` row."""
    rows = await platform.store.query(
        ACTIONS, [("incident_id", "==", incident_id), ("tool", "==", "request_restock")]
    )
    rows = [
        row
        for row in rows
        if row.get("status") == "SUCCESS"
        and (row.get("parameters") or {}).get("sku") in (None, sku)
    ]
    if not rows:
        return None
    rows.sort(key=lambda row: str(row.get("started_at") or ""))
    row = rows[-1]
    units = (row.get("parameters") or {}).get("units")
    if units is None:
        return None
    inbound = (row.get("after_state") or {}).get("inbound")
    eta = None
    if isinstance(inbound, list) and inbound and isinstance(inbound[-1], Mapping):
        eta = inbound[-1].get("eta")
    return {"units": units, "eta": str(eta) if eta else None}


async def announce_stock_exhausted(
    platform: Platform, channel: Any, trigger: Any, console_url: str
) -> dict[str, Any] | None:
    """Tell the owner a SKU sold out — a projection over persisted documents.

    Reads the exhausting ``order.created`` event (``trigger.root_trigger_id``),
    the open inventory incident for its SKU and that incident's
    ``request_restock`` ledger row; sends exactly one ``STOCK_EXHAUSTED``
    notice per incident (the persisted ``notifications`` entry is the dedupe)
    through :func:`announce_decision`. Returns the persisted entry, or
    ``None`` when nothing was sent. Never raises: nothing here is a decision.
    """
    store_id = str(trigger.store_id)
    try:
        event_doc = await platform.store.get(EVENTS, str(trigger.root_trigger_id or ""))
        purchase = _exhausted_purchase(event_doc)
        if purchase is None:
            logger.info("stock_exhausted.not_a_purchase_to_zero")
            return None
        sku, order_id = purchase
        incident = await _open_incident_for_sku(platform, store_id, sku)
        if incident is None:
            # Accepted subset: without an incident there is no document to
            # hang the notice on (no store-level notification store yet).
            logger.info("stock_exhausted.no_incident", extra={"sku": sku})
            return None
        if any(
            (item or {}).get("kind") == STOCK_EXHAUSTED for item in incident.notifications
        ):
            logger.info("stock_exhausted.already_announced")
            return None
        products = await platform.store.query(
            PRODUCTS, [("store_id", "==", store_id), ("sku", "==", sku)]
        )
        product_name = str((products[0].get("name") if products else None) or sku)
        notice = build_stock_exhausted_notice(
            incident=incident,
            product_name=product_name,
            order_id=order_id,
            restock=await _requested_restock(platform, incident.incident_id, sku),
            console_url=console_url,
            correlation_id=trigger.correlation_id,
            occurred_at=await business_occurred_at(platform, store_id),
        )
    except Exception:  # pragma: no cover - defensive: an owner notice never fails a service
        logger.exception("could not build the STOCK_EXHAUSTED notice")
        return None
    return await announce_decision(platform, channel, notice)


async def _append_notification(
    platform: Platform, incident_id: str, entry: dict[str, Any]
) -> None:
    for _attempt in range(3):
        try:
            doc = await platform.store.get(INCIDENTS, incident_id)
            if doc is None:
                return
            notifications = list(doc.get("notifications") or [])
            notifications.append(entry)
            await platform.store.patch(
                INCIDENTS,
                incident_id,
                {"notifications": notifications},
                expected_version=int(doc.get("_version") or 0),
            )
            return
        except VersionConflictError:
            continue
        except Exception:  # pragma: no cover - defensive: never fail the run
            logger.exception("failed to persist notification on %s", incident_id)
            return


__all__ = [
    "SIGNAL_SUBJECTS",
    "STOCK_EXHAUSTED",
    "DecisionNoticeKind",
    "announce_decision",
    "announce_stock_exhausted",
    "build_action_notice",
    "build_rollback_notice",
    "build_stock_exhausted_notice",
    "business_occurred_at",
    "decision_console_url",
    "describe_step",
    "render_notice",
    "render_request",
]
