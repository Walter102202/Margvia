"""The goal's marketing ledger: where every budgeted dollar went (design extension).

The Console's budget card shows one number — "$42.00 used so far". This is the
audit surface behind it: one line per campaign, saying whether the campaign was
already running when the goal started or was opened by Margvia, what it had
spent at activation, what it has spent since, and which decision Margvia made
about it, with the ids that lead back to the run, the action and the incident.

Pure projection over persisted documents (:mod:`margvia_domain.marketing_ledger`
does the arithmetic): no model call, no invented value (PRD 24.10).
"""

from __future__ import annotations

from typing import Any

from margvia_domain.marketing_ledger import build_marketing_ledger
from margvia_obs import business_span
from margvia_platform.ports import Platform

GOALS = "goals"
CAMPAIGNS = "campaigns"
ACTIONS = "actions"
AGENT_RUNS = "agent_runs"


async def build_goal_marketing_ledger(
    platform: Platform, goal_id: str
) -> dict[str, Any] | None:
    """Project the marketing ledger for ``goal_id`` (``None`` when it does not exist)."""
    store = platform.store
    store_id = platform.settings.store_id
    goal = await store.get(GOALS, goal_id)
    if goal is None:
        return None

    with business_span("marketing_ledger.build", {"store_id": store_id, "goal_id": goal_id}):
        campaigns = await store.query(CAMPAIGNS, [("store_id", "==", store_id)])
        by_goal = [("goal_id", "==", goal_id)]
        actions = await store.query(ACTIONS, by_goal)
        agent_runs = await store.query(AGENT_RUNS, by_goal)
        ledger = build_marketing_ledger(goal, campaigns, actions, agent_runs)
    return ledger.model_dump(mode="json")
