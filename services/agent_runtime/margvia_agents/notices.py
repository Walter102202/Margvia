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

from margvia_domain import DecisionNotice, DecisionNoticeKind, Incident, InterventionRequest
from margvia_domain.business_clock import business_now
from margvia_platform.ports import Platform, VersionConflictError

logger = logging.getLogger(__name__)

INCIDENTS = "incidents"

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
    platform: Platform, channel: Any, notice: DecisionNotice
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
        entry["channel"] = type(channel).__name__
        entry["error"] = f"{type(exc).__name__}: {exc}"[:300]
        logger.warning("notification.failed", extra={"kind": notice.kind, "error": entry["error"]})
    await _append_notification(platform, notice.incident_id, entry)
    return entry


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
    "DecisionNoticeKind",
    "announce_decision",
    "build_action_notice",
    "build_rollback_notice",
    "business_occurred_at",
    "decision_console_url",
    "describe_step",
    "render_notice",
    "render_request",
]
