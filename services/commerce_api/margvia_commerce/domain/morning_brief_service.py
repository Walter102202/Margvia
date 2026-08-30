"""Morning-brief reads: the daily review's merchant-facing prose (design extension).

One ``daily_briefs`` document per ``(goal_id, business_date)`` is written by
agent_runtime at the end of every ``daily_review`` run — whichever way the
PRD 9.3 gate went, because the gate decides whether Margvia *plans*, not
whether the merchant is told how the store is doing. This module is the read
side: the Console's Goal tab lists every brief of the goal as the audit trail,
and the dashboard shows the current one during its morning window.

The query is a single equality filter and the ordering is done here rather than
in the store, so no composite Firestore index is required (a goal produces one
brief per day — seven for the demo week).
"""

from __future__ import annotations

from typing import Any

from margvia_platform.ports import DocumentStore

DAILY_BRIEFS = "daily_briefs"
GOALS = "goals"


def public_brief(doc: dict[str, Any]) -> dict[str, Any]:
    """Drop store-managed metadata so the API never leaks ``_version``/``_updated_at``."""
    return {key: value for key, value in doc.items() if not key.startswith("_")}


async def list_goal_briefs(store: DocumentStore, goal_id: str) -> list[dict[str, Any]]:
    """Every morning brief of ``goal_id``, newest business date first."""
    docs = await store.query(DAILY_BRIEFS, [("goal_id", "==", goal_id)])
    return sorted(
        (public_brief(doc) for doc in docs),
        key=lambda doc: (str(doc.get("business_date") or ""), str(doc.get("brief_id") or "")),
        reverse=True,
    )


async def get_goal_brief(
    store: DocumentStore, goal_id: str, business_date: str
) -> dict[str, Any] | None:
    """The brief of ``goal_id`` for one business date (``YYYY-MM-DD``), or None."""
    for doc in await list_goal_briefs(store, goal_id):
        if str(doc.get("business_date")) == business_date:
            return doc
    return None


#: What a decision page shows of a brief: the prose plus enough identity to
#: tell the merchant which morning it is, and the status so a brief that failed
#: its schema is reported as failed rather than silently missing.
DECISION_BRIEF_FIELDS: tuple[str, ...] = (
    "brief_id",
    "business_date",
    "day_index",
    "headline",
    "paragraphs",
    "generated_business_at",
    "status",
)


def decision_brief(doc: dict[str, Any]) -> dict[str, Any]:
    """Project one brief onto its decision page."""
    return {field: doc.get(field) for field in DECISION_BRIEF_FIELDS}


async def get_run_brief(store: DocumentStore, workflow_run_id: str) -> dict[str, Any] | None:
    """The brief the ``daily_review`` run with this id wrote, projected, or None.

    One run writes at most one brief (the document's id is derived from
    ``(goal_id, business_date)`` and the run is that date's review), so the
    newest business date breaks a tie only if a redelivery ever produced two.
    """
    docs = await store.query(DAILY_BRIEFS, [("workflow_run_id", "==", workflow_run_id)])
    if not docs:
        return None
    newest = max(docs, key=lambda doc: (str(doc.get("business_date") or ""), str(doc.get("brief_id") or "")))
    return decision_brief(newest)
