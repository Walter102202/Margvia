"""Recent Shopify facts and the deterministic evaluations they triggered."""

from __future__ import annotations

import asyncio
from typing import Any

from margvia_platform.ports import Platform


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _evaluation(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "detector_name": str(row.get("detector_name") or ""),
        "decision": str(row.get("decision") or ""),
        "reason_code": str(row.get("reason_code") or ""),
        "observed_value": _number(row.get("observed_value")),
        "threshold_value": _number(row.get("threshold_value")),
        "estimated_impact": _number(row.get("estimated_impact")),
    }


#: Firestore's ceiling on the values an ``in`` filter may carry.
_IN_CHUNK = 30


async def _evaluations_by_root(
    platform: Platform, store_id: str, root_ids: list[str]
) -> dict[str, list[dict[str, Any]]]:
    """Detector runs for exactly these triggers, grouped by the trigger they ran on."""
    wanted = [root_id for root_id in root_ids if root_id]
    if not wanted:
        return {}
    chunks = [wanted[i : i + _IN_CHUNK] for i in range(0, len(wanted), _IN_CHUNK)]
    results = await asyncio.gather(
        *(
            platform.store.query(
                "detector_runs",
                [("store_id", "==", store_id), ("root_trigger_id", "in", chunk)],
            )
            for chunk in chunks
        )
    )
    grouped: dict[str, list[dict[str, Any]]] = {}
    for rows in results:
        for row in rows:
            root = str(row.get("root_trigger_id") or "")
            if root:
                grouped.setdefault(root, []).append(row)
    return grouped


async def build_shopify_activity(platform: Platform, *, limit: int) -> dict[str, Any]:
    """Project Shopify events without creating a second source of business truth."""
    settings = platform.settings
    if not settings.shopify_enabled:
        return {"enabled": False, "shop_domain": None, "items": [], "count": 0}

    store_id = settings.store_id
    # Narrow in the store, not in Python: this projection is polled while the Lab
    # is open and `events` grows for the life of a connected shop, so reading the
    # collection to keep twenty rows costs the whole store every couple of
    # seconds. Ordering here is what makes `events_store_source_occurred` a
    # required index on Firestore (infra/terraform/firestore.tf).
    shopify_events = await platform.store.query(
        "events",
        [("store_id", "==", store_id), ("source", "==", "shopify")],
        order_by="occurred_at",
        descending=True,
        limit=limit,
    )
    evaluations_by_root = await _evaluations_by_root(
        platform, store_id, [str(event.get("event_id") or "") for event in shopify_events]
    )

    items: list[dict[str, Any]] = []
    for event in shopify_events:
        event_id = str(event.get("event_id") or "")
        evaluations = sorted(
            evaluations_by_root.get(event_id, []),
            key=lambda row: str(row.get("detector_name") or ""),
        )
        context = event.get("source_context") or {}
        items.append(
            {
                "event_id": event_id,
                "event_type": str(event.get("event_type") or ""),
                "occurred_at": event.get("occurred_at"),
                "entity_ids": list(event.get("entity_ids") or []),
                "topic": str(context.get("topic") or ""),
                "provenance": "SHOPIFY_REAL",
                "payload": dict(event.get("payload") or {}),
                "detector_evaluations": [_evaluation(row) for row in evaluations],
            }
        )
    return {
        "enabled": True,
        "shop_domain": settings.shopify_shop_domain,
        "items": items,
        "count": len(items),
    }
