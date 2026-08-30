"""Goal-scoped marketing spend and the ledger that audits it (design extension).

PRD 10.2 gives the goal one marketing hard constraint — "spend no more than
``maximum_marketing_spend``" — and the deterministic aggregate the whole system
read for it was ``BusinessSnapshot.marketing_spend_total``: the store's
**lifetime** campaign spend, every campaign document summed, paused and ended
ones included (PRD 13, "budget consumption never disappears"). That aggregate is
correct about the store and wrong about the goal: a merchant who says "spend no
more than $300 on marketing this week" is not consenting to have last month's
campaigns charged to this week's budget, and the Console read "$93.00 used so
far" the second the goal was activated.

This module scopes the figure to the goal without touching the snapshot. At
``goal.activated`` the signal worker freezes ``goals.marketing_spend_baseline``
— ``{campaign_id: spend}`` over **every** campaign document then present, any
status (:func:`campaign_spend_baseline`) — and every reader of the budget
switches to :func:`goal_marketing_spend`: the sum over campaigns of
``max(0, spend_now - spend_at_activation)``. Campaigns that had already ended
contribute nothing; a campaign still running at activation contributes only what
it spends from activation onward; a campaign Margvia opens itself contributes in
full. The clamp is per campaign, so a corrected metrics sync can never credit
budget back to the goal.

A goal activated before the freeze existed simply has no baseline; that case
falls back to the lifetime figure — today's behaviour — and is flagged as
``baseline_missing`` rather than raising.

:func:`build_marketing_ledger` is the audit surface behind the Console's budget
card: one line per campaign saying where the money went, whether the campaign
was inherited or opened by Margvia, and which decision Margvia made about it —
kept at activation, paused, or created — with the ids that lead back to the
run, the action and the incident.

Everything here is pure: no I/O, no clock, no minted ids. The caller supplies
the documents.
"""

from collections.abc import Iterable, Mapping
from typing import Any, Final, Literal

from pydantic import Field

from ._base import DomainModel

#: Goal-document field holding the frozen ``{campaign_id: spend}`` snapshot.
BASELINE_FIELD: Final[str] = "marketing_spend_baseline"

#: Tools whose executed calls attribute a ledger decision to Margvia.
CREATE_TOOL: Final[str] = "create_campaign"
PAUSE_TOOL: Final[str] = "pause_campaign"

LedgerDecisionKind = Literal["kept_at_activation", "paused", "created"]
CampaignOrigin = Literal["inherited", "created_by_margvia"]


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _campaign_id(doc: Mapping[str, Any]) -> str | None:
    campaign_id = doc.get("campaign_id")
    return str(campaign_id) if campaign_id else None


def campaign_spend_baseline(campaigns: Iterable[Mapping[str, Any]]) -> dict[str, float]:
    """``{campaign_id: spend}`` for EVERY campaign document, whatever its status.

    Frozen once, at ``goal.activated``. Ended campaigns are included on purpose:
    their spend is exactly what must NOT be charged to the goal, and only a
    baseline entry can subtract it.
    """
    baseline: dict[str, float] = {}
    for doc in campaigns:
        campaign_id = _campaign_id(doc)
        if campaign_id is None:
            continue
        baseline[campaign_id] = _as_float(doc.get("spend"))
    return baseline


def _baseline_of(goal: Mapping[str, Any] | None) -> dict[str, float] | None:
    """The goal's frozen baseline, or ``None`` when it has none (never raises)."""
    if not isinstance(goal, Mapping):
        return None
    raw = goal.get(BASELINE_FIELD)
    if not isinstance(raw, Mapping):
        return None
    return {str(key): _as_float(value) for key, value in raw.items()}


def goal_marketing_spend(
    goal: Mapping[str, Any] | None, campaigns: Iterable[Mapping[str, Any]]
) -> float:
    """Marketing spend incurred **since the goal was activated**, in dollars.

    ``Σ max(0, spend_now − spend_at_activation)``. A goal with no frozen
    baseline (activated before the freeze existed) falls back to the store's
    lifetime figure so the budget constraint is never silently relaxed.
    """
    baseline = _baseline_of(goal)
    total = 0.0
    for doc in campaigns:
        campaign_id = _campaign_id(doc)
        if campaign_id is None:
            continue
        spend_now = _as_float(doc.get("spend"))
        if baseline is None:
            total += spend_now
        else:
            total += max(0.0, spend_now - baseline.get(campaign_id, 0.0))
    return round(total, 2)


class LedgerDecision(DomainModel):
    """What Margvia decided about one campaign, and where to read the proof."""

    kind: LedgerDecisionKind
    action_id: str | None = None
    workflow_run_id: str | None = None
    incident_id: str | None = None


class MarketingLedgerLine(DomainModel):
    """One campaign's contribution to the goal's marketing budget."""

    campaign_id: str
    name: str
    origin: CampaignOrigin
    status: str
    spend_at_activation: float
    spend_now: float
    spend_since_activation: float
    channel: str | None = None
    simulated: bool = False
    target_id: str | None = None
    target_name: str | None = None
    segment_id: str | None = None
    segment_name: str | None = None
    offer_pct: float | None = None
    decision: LedgerDecision | None = None


class MarketingLedger(DomainModel):
    """Every dollar of the goal's marketing budget, attributed to a campaign."""

    goal_id: str
    goal_version: int = Field(default=1, ge=1)
    #: True when the goal predates the activation freeze: the figures below are
    #: the store's lifetime spend, not the goal's.
    baseline_missing: bool = False
    maximum_marketing_spend: float | None = None
    spent: float = 0.0
    remaining: float | None = None
    lines: list[MarketingLedgerLine] = Field(default_factory=list)


def _action_campaign_id(doc: Mapping[str, Any]) -> str | None:
    """The campaign a campaign tool call names (minted ids land in after_state)."""
    parameters = doc.get("parameters")
    if isinstance(parameters, Mapping) and parameters.get("campaign_id"):
        return str(parameters["campaign_id"])
    after = doc.get("after_state")
    if isinstance(after, Mapping) and after.get("campaign_id"):
        return str(after["campaign_id"])
    return None


def _campaign_actions(
    goal_id: str, actions: Iterable[Mapping[str, Any]]
) -> dict[str, list[Mapping[str, Any]]]:
    """Executed ``create_campaign`` / ``pause_campaign`` calls of this goal, per campaign."""
    by_campaign: dict[str, list[Mapping[str, Any]]] = {}
    for doc in actions:
        if str(doc.get("goal_id") or "") != goal_id:
            continue
        if str(doc.get("tool") or "") not in (CREATE_TOOL, PAUSE_TOOL):
            continue
        if str(doc.get("status") or "SUCCESS") != "SUCCESS":
            continue
        campaign_id = _action_campaign_id(doc)
        if campaign_id is None:
            continue
        by_campaign.setdefault(campaign_id, []).append(doc)
    for rows in by_campaign.values():
        # Latest call wins: a campaign Margvia created and later paused reads as
        # paused. ``action_id`` breaks the tie so the projection is total.
        rows.sort(key=lambda row: (str(row.get("started_at") or ""), str(row.get("action_id") or "")))
    return by_campaign


def _activation_run_id(goal_id: str, agent_runs: Iterable[Mapping[str, Any]]) -> str | None:
    """The successful ``goal_activated`` run of this goal, if it completed."""
    candidates = [
        str(doc.get("workflow_run_id"))
        for doc in agent_runs
        if str(doc.get("goal_id") or "") == goal_id
        and str(doc.get("trigger_type") or "") == "goal_activated"
        and str(doc.get("status") or "") == "SUCCESS"
        and doc.get("workflow_run_id")
    ]
    return sorted(candidates)[0] if candidates else None


def _decision(
    *,
    campaign: Mapping[str, Any],
    campaign_actions: list[Mapping[str, Any]],
    origin: CampaignOrigin,
    activation_run_id: str | None,
) -> LedgerDecision | None:
    if campaign_actions:
        latest = campaign_actions[-1]
        kind: LedgerDecisionKind = (
            "paused" if str(latest.get("tool")) == PAUSE_TOOL else "created"
        )
        return LedgerDecision(
            kind=kind,
            action_id=str(latest["action_id"]) if latest.get("action_id") else None,
            workflow_run_id=(
                str(latest["workflow_run_id"]) if latest.get("workflow_run_id") else None
            ),
            incident_id=str(latest["incident_id"]) if latest.get("incident_id") else None,
        )
    # A campaign that was already running when the goal started and is running
    # still: the activation plan looked at it and chose not to pause it, so the
    # spend it accrues from here is a Margvia decision, not an inherited cost.
    if origin == "inherited" and campaign.get("status") == "active" and activation_run_id:
        return LedgerDecision(kind="kept_at_activation", workflow_run_id=activation_run_id)
    return None


def build_marketing_ledger(
    goal: Mapping[str, Any],
    campaigns: Iterable[Mapping[str, Any]],
    actions: Iterable[Mapping[str, Any]],
    agent_runs: Iterable[Mapping[str, Any]],
    *,
    target_names: Mapping[str, str] | None = None,
    segment_names: Mapping[str, str] | None = None,
) -> MarketingLedger:
    """Project every campaign into one auditable line of the goal's budget.

    ``actions`` are the goal's action-ledger records (only executed
    ``create_campaign`` / ``pause_campaign`` calls are read); ``agent_runs`` are
    the goal's bounded runs (only the successful ``goal_activated`` one is
    read). Both may be the store's full collections — this filters.
    """
    goal_id = str(goal.get("goal_id") or "")
    baseline = _baseline_of(goal)
    hard = goal.get("hard_constraints")
    max_spend_raw = hard.get("maximum_marketing_spend") if isinstance(hard, Mapping) else None
    max_spend = float(max_spend_raw) if max_spend_raw is not None else None

    by_campaign = _campaign_actions(goal_id, actions)
    activation_run_id = _activation_run_id(goal_id, agent_runs)
    target_names = target_names or {}
    segment_names = segment_names or {}

    lines: list[MarketingLedgerLine] = []
    for doc in campaigns:
        campaign_id = _campaign_id(doc)
        if campaign_id is None:
            continue
        campaign_actions = by_campaign.get(campaign_id, [])
        created_by_margvia = any(
            str(row.get("tool")) == CREATE_TOOL for row in campaign_actions
        )
        if baseline is None:
            # No freeze to compare against: only an explicit create action can
            # prove Margvia opened the campaign.
            origin: CampaignOrigin = "created_by_margvia" if created_by_margvia else "inherited"
            spend_at_activation = 0.0
        else:
            inherited = campaign_id in baseline and not created_by_margvia
            origin = "inherited" if inherited else "created_by_margvia"
            spend_at_activation = baseline.get(campaign_id, 0.0)
        spend_now = _as_float(doc.get("spend"))
        offer = doc.get("offer")
        offer = offer if isinstance(offer, Mapping) else {}
        target_id = str(offer.get("product_or_bundle_id") or "") or None
        segment_id = str(doc.get("segment_id") or "") or None
        offer_pct_raw = offer.get("offer_pct")
        try:
            offer_pct = float(offer_pct_raw) if offer_pct_raw is not None else None
        except (TypeError, ValueError):
            offer_pct = None
        lines.append(
            MarketingLedgerLine(
                campaign_id=campaign_id,
                name=str(doc.get("name") or campaign_id),
                origin=origin,
                status=str(doc.get("status") or "unknown"),
                spend_at_activation=round(spend_at_activation, 2),
                spend_now=round(spend_now, 2),
                spend_since_activation=round(max(0.0, spend_now - spend_at_activation), 2),
                channel=str(offer.get("channel") or "") or None,
                simulated=bool(offer.get("simulated", False)),
                target_id=target_id,
                target_name=target_names.get(target_id) if target_id else None,
                segment_id=segment_id,
                segment_name=segment_names.get(segment_id) if segment_id else None,
                offer_pct=offer_pct,
                decision=_decision(
                    campaign=doc,
                    campaign_actions=campaign_actions,
                    origin=origin,
                    activation_run_id=activation_run_id,
                ),
            )
        )
    lines.sort(key=lambda line: (-line.spend_since_activation, line.campaign_id))

    spent = round(sum(line.spend_since_activation for line in lines), 2)
    return MarketingLedger(
        goal_id=goal_id,
        goal_version=int(goal.get("version") or 1),
        baseline_missing=baseline is None,
        maximum_marketing_spend=max_spend,
        spent=spent,
        remaining=round(max_spend - spent, 2) if max_spend is not None else None,
        lines=lines,
    )
