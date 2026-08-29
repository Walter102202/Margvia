"""Deterministic merchant narratives projected from persisted business artifacts.

The operational event/decision trail remains authoritative.  This module is a
read-only presentation adapter: it resolves business names, formats observed
values and explains the selected plan without another model call.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import Any
from urllib.parse import quote

from margvia_domain.business_clock import business_now
from margvia_platform.ports import DocumentStore, Platform

from .trace_service import assemble_incident_trace, assemble_incident_traces

PRODUCTS = "products"
CAMPAIGNS = "campaigns"
BUNDLES = "bundles"

_MERCHANT_STATUS = {
    "OPEN": "Evaluating options",
    "PLANNING": "Evaluating options",
    "EXECUTING": "Taking action",
    "MONITORING": "Measuring results",
    "REPLANNING": "Adjusting strategy",
    "ROLLING_BACK": "Change reversed",
    "ROLLED_BACK": "Change reversed",
    "RESOLVED": "Resolved",
    "POLICY_BLOCKED": "Blocked — needs your review",
    "NO_ACTION": "Reviewed — no action worth taking",
    "FAILED": "Attempt failed — needs you",
    "CLOSED_BY_MERCHANT": "Closed by you",
    "AWAITING_MERCHANT": "Waiting on your review",
}

_STATUS_RANK = {
    "Change reversed": 0,
    "Adjusting strategy": 1,
    "Blocked — needs your review": 2,
    "Attempt failed — needs you": 3,
    "Taking action": 4,
    "Measuring results": 5,
    "Evaluating options": 6,
    "Watching": 7,
    "Reviewed — no action worth taking": 8,
    "Resolved": 9,
    "Closed by you": 10,
    "Waiting on your review": 2,
}

# Merchant-status buckets for the operating sentence. Terminal work is never
# presented as "being handled": closed stories are done, review stories ended
# in a state only the merchant can move forward (PRD section 18 terminal
# states POLICY_BLOCKED and FAILED). Everything else is in flight.
#
# A deliberate NO_ACTION closes with the others: the agent evaluated permitted
# options and judged none worth taking, so nothing is stuck and nothing is the
# merchant's to unblock. Counting it as needing review would flip goal health
# to at_risk on a judgement call and re-file a healthy outcome under an alarm.
_CLOSED_STORY_STATUSES = frozenset(
    {"Resolved", "Change reversed", "Reviewed — no action worth taking", "Closed by you"}
)
_NEEDS_REVIEW_STORY_STATUSES = frozenset(
    {
        "Blocked — needs your review",
        "Attempt failed — needs you",
        "Waiting on your review",
    }
)

_COUNT_WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven"}
_SNAPSHOT_TTL_SECONDS = 3.0
#: Every status except RESOLVED. These load into the inbox ahead of the
#: bounded recent-history capacity (PRD 22.3), so a story the agent closed
#: without acting stays visible for a merchant who wants to disagree with it.
_UNRESOLVED_INCIDENT_STATUSES = (
    "OPEN",
    "PLANNING",
    "POLICY_BLOCKED",
    "NO_ACTION",
    "EXECUTING",
    "MONITORING",
    "REPLANNING",
    "ROLLING_BACK",
    "ROLLED_BACK",
    "FAILED",
)


@dataclass(frozen=True)
class EntityCatalog:
    products_by_sku: dict[str, dict]
    products_by_id: dict[str, dict]
    campaigns_by_id: dict[str, dict]
    bundles_by_id: dict[str, dict]


@dataclass(frozen=True)
class NarrativeSnapshot:
    key: str
    expires_at: float
    stories: list[dict[str, Any]]


def merchant_status(internal_status: str) -> str:
    """Translate an incident lifecycle state into merchant language."""
    return _MERCHANT_STATUS.get(internal_status, "Watching")


async def load_entity_catalog(store: DocumentStore, store_id: str) -> EntityCatalog:
    products = await store.query(PRODUCTS, [("store_id", "==", store_id)])
    campaigns = await store.query(CAMPAIGNS, [("store_id", "==", store_id)])
    bundles = await store.query(BUNDLES, [("store_id", "==", store_id)])
    return EntityCatalog(
        products_by_sku={str(doc["sku"]): doc for doc in products if doc.get("sku")},
        products_by_id={
            str(doc["product_id"]): doc for doc in products if doc.get("product_id")
        },
        campaigns_by_id={
            str(doc["campaign_id"]): doc
            for doc in campaigns
            if doc.get("campaign_id")
        },
        bundles_by_id={
            str(doc["bundle_id"]): doc for doc in bundles if doc.get("bundle_id")
        },
    )


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _money(value: float) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.2f}"


def _percent(value: float) -> str:
    return f"{value * 100:.0f}%"


def _business_moment(doc: dict, field: str) -> Any:
    """Prefer a document's business-clock stamp over the real-clock field.

    Verification and action docs additionally carry ``business_<field>`` keys
    stamped on business time; older documents carry only the real-clock field,
    so the real stamp remains the fallback.
    """
    return doc.get(f"business_{field}") or doc.get(field)


def _format_moment(value: Any) -> str | None:
    try:
        stamp = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    hour = stamp.hour % 12 or 12
    meridiem = "AM" if stamp.hour < 12 else "PM"
    return f"{stamp.strftime('%b')} {stamp.day} at {hour}:{stamp.minute:02d} {meridiem}"


def _product_for_trace(trace: dict, catalog: EntityCatalog) -> dict:
    signal = next(iter(trace["artifacts"].get("signals") or []), {})
    evidence = _mapping(signal.get("evidence"))
    candidates = [
        *[str(value) for value in signal.get("entity_ids") or []],
        str(evidence.get("sku") or ""),
        str(evidence.get("sku_a") or ""),
    ]
    for candidate in candidates:
        if candidate in catalog.products_by_sku:
            return catalog.products_by_sku[candidate]
        if candidate in catalog.products_by_id:
            return catalog.products_by_id[candidate]
    return {}


def _product_name(catalog: EntityCatalog, entity: Any) -> str:
    key = str(entity or "")
    product = catalog.products_by_sku.get(key) or catalog.products_by_id.get(key) or {}
    return str(product.get("name") or "the affected product")


def _campaign_name(catalog: EntityCatalog, campaign_id: Any) -> str:
    campaign = catalog.campaigns_by_id.get(str(campaign_id or "")) or {}
    return str(campaign.get("name") or "The affected campaign")


_TOOL_BUSINESS_TEXT = {
    "update_product_price": "adjust the product price",
    "update_product_discount": "adjust the product discount",
    "create_bundle": "create a product bundle",
    "pause_bundle": "pause the product bundle",
    "replace_bundle_product": "replace a product in the bundle",
    "reorder_storefront": "reorder the storefront",
    "set_featured_product": "change the featured product",
    "create_campaign": "create a campaign",
    "pause_campaign": "pause the campaign",
    "update_free_shipping_threshold": "change the free-shipping threshold",
    "update_checkout_message": "change the checkout guidance",
    "request_restock": "request an inventory restock",
    "update_product_status": "change whether the product is on sale",
    "rollback_action": "reverse the previous change",
}


def _business_text(value: Any, catalog: EntityCatalog) -> str | None:
    """Resolve identifiers embedded in plan hypotheses before merchant display."""
    if value is None:
        return None
    text = str(value)
    replacements: dict[str, str] = {}
    for identifier, product in {
        **catalog.products_by_id,
        **catalog.products_by_sku,
    }.items():
        replacements[identifier] = str(product.get("name") or "the affected product")
    for identifier, campaign in catalog.campaigns_by_id.items():
        replacements[identifier] = str(campaign.get("name") or "the affected campaign")
    for identifier, bundle in catalog.bundles_by_id.items():
        replacements[identifier] = str(bundle.get("name") or "the affected bundle")
    replacements.update(_TOOL_BUSINESS_TEXT)
    for identifier in sorted(replacements, key=len, reverse=True):
        text = text.replace(identifier, replacements[identifier])
    return text


def _selected_plan(trace: dict) -> dict:
    plans = list(trace["artifacts"].get("plans") or [])
    plans_by_id = {str(plan.get("plan_id")): plan for plan in plans}
    # agent_runs are ordered by started_at; after a replan only the latest
    # run's selection is the decision that still stands.
    for run in reversed(trace["artifacts"].get("agent_runs") or []):
        plan = plans_by_id.get(str(run.get("selected_plan_id") or ""))
        if plan is not None:
            return plan
    selected = [plan for plan in plans if plan.get("selected") is True]
    if selected:
        return max(
            selected,
            key=lambda plan: str(plan.get("created_at") or plan.get("_updated_at") or ""),
        )
    return {}


def _price_parameters(trace: dict, selected_plan: dict) -> dict:
    selected_plan_id = str(selected_plan.get("plan_id") or "")
    if selected_plan_id:
        for action in trace["artifacts"].get("actions") or []:
            if (
                action.get("tool") == "update_product_price"
                and str(action.get("plan_id") or "") == selected_plan_id
            ):
                return _mapping(action.get("parameters"))
    for step in selected_plan.get("steps") or []:
        if step.get("tool") == "update_product_price":
            return _mapping(step.get("parameters"))
    return {}


def _price_decision(product_name: str, parameters: dict) -> str | None:
    old_price = _number(parameters.get("old_price"))
    new_price = _number(parameters.get("new_price"))
    if old_price is None or new_price is None or old_price <= 0:
        return None
    change_pct = abs(new_price - old_price) / old_price
    direction = "Increase" if new_price > old_price else "Decrease"
    return (
        f"{direction} {product_name}'s price by {_percent(change_pct)}, "
        f"from {_money(old_price)} to {_money(new_price)}."
    )


def _action_product(action: dict, catalog: EntityCatalog) -> dict:
    parameters = _mapping(action.get("parameters"))
    before = _mapping(action.get("before_state"))
    after = _mapping(action.get("after_state"))
    for candidate in (
        parameters.get("product_id"),
        parameters.get("sku"),
        parameters.get("new_sku"),
        after.get("product_id"),
        after.get("sku"),
        before.get("product_id"),
        before.get("sku"),
    ):
        key = str(candidate or "")
        product = catalog.products_by_id.get(key) or catalog.products_by_sku.get(key)
        if product:
            return product
    return {}


def _action_campaign(action: dict, catalog: EntityCatalog) -> dict:
    parameters = _mapping(action.get("parameters"))
    before = _mapping(action.get("before_state"))
    after = _mapping(action.get("after_state"))
    for candidate in (
        parameters.get("campaign_id"),
        after.get("campaign_id"),
        before.get("campaign_id"),
    ):
        campaign = catalog.campaigns_by_id.get(str(candidate or ""))
        if campaign:
            return campaign
    return {}


def _step_summary(step: dict, catalog: EntityCatalog) -> str:
    tool = str(step.get("tool") or "")
    parameters = _mapping(step.get("parameters"))
    product = _action_product(step, catalog)
    product_name = str(product.get("name") or "the affected product")
    campaign = _action_campaign(step, catalog)
    campaign_name = str(campaign.get("name") or "the affected campaign")
    if tool == "update_product_price":
        return _price_decision(product_name, parameters) or f"Adjust {product_name}'s price."
    if tool == "update_product_discount":
        discount = _number(parameters.get("discount_pct"))
        return (
            f"Set {product_name}'s discount to {_percent(discount)}."
            if discount is not None
            else f"Adjust {product_name}'s discount."
        )
    if tool == "create_bundle":
        return "Create a new product bundle."
    if tool == "pause_bundle":
        return "Pause the affected product bundle."
    if tool == "replace_bundle_product":
        return f"Replace a constrained bundle item with {product_name}."
    if tool == "reorder_storefront":
        return "Reorder products on the storefront."
    if tool == "set_featured_product":
        return f"Make {product_name} the featured product."
    if tool == "create_campaign":
        return "Launch a new marketing campaign."
    if tool == "pause_campaign":
        return f"Pause {campaign_name}."
    if tool == "update_free_shipping_threshold":
        threshold = _number(parameters.get("threshold"))
        return (
            f"Set the free-shipping threshold to {_money(threshold)}."
            if threshold is not None
            else "Adjust the free-shipping threshold."
        )
    if tool == "update_checkout_message":
        return "Update the checkout guidance shown to shoppers."
    if tool == "request_restock":
        units = _number(parameters.get("units"))
        return (
            f"Restock {product_name} with {int(units)} incoming units."
            if units is not None
            else f"Request a restock of {product_name}."
        )
    if tool == "update_product_status":
        return (
            f"Put {product_name} back on sale."
            if parameters.get("active")
            else f"Stop selling {product_name} until stock recovers."
        )
    if tool == "rollback_action":
        return "Reverse the previous business change."
    return "Apply the selected business change."


def _action_change(action: dict, fallback_product_name: str, catalog: EntityCatalog) -> str:
    tool = str(action.get("tool") or "")
    before = _mapping(action.get("before_state"))
    after = _mapping(action.get("after_state"))
    product = _action_product(action, catalog)
    product_name = str(product.get("name") or fallback_product_name)
    campaign = _action_campaign(action, catalog)
    campaign_name = str(campaign.get("name") or "The affected campaign")
    if tool == "update_product_price":
        old_price = _number(before.get("price"))
        new_price = _number(after.get("price"))
        if old_price is not None and new_price is not None:
            return (
                f"{product_name}'s price changed from {_money(old_price)} "
                f"to {_money(new_price)}."
            )
        return f"{product_name}'s price was updated."
    if tool == "update_product_discount":
        old_discount = _number(before.get("discount_pct"))
        new_discount = _number(after.get("discount_pct"))
        if old_discount is not None and new_discount is not None:
            return (
                f"{product_name}'s discount changed from {_percent(old_discount)} "
                f"to {_percent(new_discount)}."
            )
        return f"{product_name}'s discount was updated."
    if tool == "create_bundle":
        return "A new product bundle was created."
    if tool == "pause_bundle":
        return "The affected product bundle was paused."
    if tool == "replace_bundle_product":
        return "A constrained product was replaced inside the bundle."
    if tool == "reorder_storefront":
        return "The storefront product order was updated."
    if tool == "set_featured_product":
        return f"{product_name} became the featured product."
    if tool == "create_campaign":
        return "A new marketing campaign was launched."
    if tool == "pause_campaign":
        return f"{campaign_name} was paused."
    if tool == "update_free_shipping_threshold":
        old_value = _number(_mapping(before.get("storefront")).get("free_shipping_threshold"))
        new_value = _number(_mapping(after.get("storefront")).get("free_shipping_threshold"))
        if old_value is not None and new_value is not None:
            return (
                f"The free-shipping threshold changed from {_money(old_value)} "
                f"to {_money(new_value)}."
            )
        return "The free-shipping threshold was updated."
    if tool == "update_checkout_message":
        return "The checkout guidance shown to shoppers was updated."
    if tool == "request_restock":
        parameters = _mapping(action.get("parameters"))
        units = _number(parameters.get("units"))
        if units is not None:
            return f"A restock of {int(units)} units of {product_name} was confirmed."
        return f"A restock of {product_name} was confirmed."
    if tool == "update_product_status":
        if after.get("active"):
            return f"{product_name} went back on sale."
        return f"{product_name} was taken off sale."
    if tool == "rollback_action":
        return "The previous business change was reversed."
    return "Margvia completed the selected business change."


def _storefront_url(action: dict, catalog: EntityCatalog) -> str | None:
    if action.get("status") != "SUCCESS":
        return None
    tool = str(action.get("tool") or "")
    if tool not in {
        "update_product_price",
        "update_product_discount",
        "set_featured_product",
    }:
        return "/"
    parameters = _mapping(action.get("parameters"))
    before = _mapping(action.get("before_state"))
    after = _mapping(action.get("after_state"))
    candidates = [
        parameters.get("product_id"),
        parameters.get("sku"),
        after.get("product_id"),
        after.get("sku"),
        before.get("product_id"),
        before.get("sku"),
    ]
    for candidate in candidates:
        key = str(candidate or "")
        product = catalog.products_by_id.get(key) or catalog.products_by_sku.get(key)
        if product and product.get("product_id"):
            return f"/product/{quote(str(product['product_id']), safe='')}"
    return "/"


def _action_narratives(
    trace: dict, product_name: str, catalog: EntityCatalog
) -> list[dict[str, Any]]:
    narratives: list[dict[str, Any]] = []
    for action in trace["artifacts"].get("actions") or []:
        status = str(action.get("status") or "")
        if status == "SUCCESS":
            change = _action_change(action, product_name, catalog)
        elif status == "SKIPPED_IDEMPOTENT":
            change = (
                "The requested change was already in place, so no duplicate change was made."
            )
        else:
            change = "Margvia attempted the selected change, but it was not applied."
        narratives.append(
            {
                "status": status,
                "what_changed": change,
                "started_at": _business_moment(action, "started_at"),
                "storefront_url": _storefront_url(action, catalog),
            }
        )
    return narratives


def _unmet_constraint_note(selected_plan: dict, goal: dict | None) -> str | None:
    """Say plainly when the action does NOT bring a bounded metric inside its limit.

    ``why_selected`` is the planner's own ``hypothesis`` — model prose, shown to
    the merchant beside deterministic projections but never checked against
    them. A real run rendered "reducing stockout probability below the 0.1
    constraint" two lines above "projected stockout risk: 59%". Nothing unsafe
    followed, because the gate reads the simulated number and not the claim, but
    the panel contradicted itself in front of the merchant.

    The prose stays — it is the agent's reasoning and worth reading. What
    changes is that the simulation gets the last word: wherever it projects a
    metric the goal bounds and the projection lands outside that bound, the
    decision says so in its own sentence.
    """
    if not goal:
        return None
    simulation = _mapping(selected_plan.get("simulation"))
    notes: list[str] = []

    stockout = _number(simulation.get("stockout_probability"))
    stockout_limit = _number(
        _mapping(goal.get("risk_constraints")).get("maximum_stockout_probability_after_action")
    )
    if stockout is not None and stockout_limit is not None and stockout > stockout_limit:
        notes.append(
            f"This does not bring stockout risk within the goal's "
            f"{_percent(stockout_limit)} limit."
        )

    margin = _number(simulation.get("expected_gross_margin_pct"))
    margin_floor = _number(
        _mapping(goal.get("hard_constraints")).get("minimum_gross_margin_pct")
    )
    if margin is not None and margin_floor is not None and margin < margin_floor:
        notes.append(
            f"Projected gross margin stays under the goal's {_percent(margin_floor)} floor."
        )

    # Each note is a whole sentence: either can fire alone, so neither may
    # depend on the other for its capitalisation or its full stop.
    return " ".join(notes) if notes else None


def _with_unmet_constraints(effect: str | None, selected_plan: dict, goal: dict | None) -> str | None:
    note = _unmet_constraint_note(selected_plan, goal)
    if note is None:
        return effect
    return f"{effect} {note}" if effect else note


def _expected_effect(selected_plan: dict, goal: dict | None = None) -> str | None:
    simulation = _mapping(selected_plan.get("simulation"))
    parts: list[str] = []
    revenue = _number(simulation.get("expected_incremental_revenue"))
    margin = _number(simulation.get("expected_gross_margin_pct"))
    stockout = _number(simulation.get("stockout_probability"))
    spend = _number(simulation.get("expected_marketing_spend"))
    if revenue is not None:
        parts.append(f"Expected incremental revenue: {_money(revenue)}")
    if margin is not None:
        parts.append(f"projected gross margin: {_percent(margin)}")
    if stockout is not None:
        parts.append(f"projected stockout risk: {_percent(stockout)}")
    if spend is not None and spend > 0:
        parts.append(f"expected marketing spend: {_money(spend)}")
    effect = "; ".join(parts) + "." if parts else None
    return _with_unmet_constraints(effect, selected_plan, goal)


def _enrich_decision_story(
    story: dict[str, Any], trace: dict, catalog: EntityCatalog, goal: dict | None = None
) -> dict[str, Any]:
    selected_plan = _selected_plan(trace)
    steps = list(selected_plan.get("steps") or [])
    decision = _mapping(story.get("decision"))
    if not decision.get("selected_action") and steps:
        summaries = [_step_summary(step, catalog) for step in steps]
        alternatives = _alternatives(trace, selected_plan, catalog)
        relevance = _mapping(story.get("goal_relevance"))
        decision = {
            "selected_action": " ".join(summaries),
            "affected_entity": story.get("headline"),
            "before_value": None,
            "after_value": None,
            "duration": None,
            "expected_effect": _expected_effect(selected_plan, goal),
            "why_selected": _business_text(selected_plan.get("hypothesis"), catalog),
            "goal_constraints_protected": [relevance.get("objective_or_constraint")]
            if relevance.get("objective_or_constraint")
            else [],
            "alternatives_considered": alternatives,
            "fallback": alternatives[0]["summary"] if alternatives else None,
        }
        story["decision"] = decision
    if not story.get("actions"):
        story["actions"] = _action_narratives(trace, "the affected product", catalog)
    return story


#: Verification kind of the post-rollback read (PRD 9.5 natural experiment); a
#: document without ``kind`` is an outcome verification.
_POST_ROLLBACK_KIND = "post_rollback"

_ATTRIBUTION_TOKEN_RE = re.compile(r"\[attribution=(pending|action|environment)\]")


def _post_rollback_read(verification: dict, docs: list[dict]) -> dict | None:
    """The post-rollback read that belongs to ``verification``, if one exists."""
    ver_id = verification.get("verification_run_id")
    for doc in docs:
        if doc.get("kind") != _POST_ROLLBACK_KIND:
            continue
        if doc.get("source_verification_id") == ver_id:
            return doc
    return None


def _post_rollback_sentence(verification: dict, docs: list[dict], subject: str) -> str:
    """What the rollback experiment said, in merchant words (numbers from the doc)."""
    read = _post_rollback_read(verification, docs)
    if read is None:
        return ""
    attribution = str(read.get("attribution") or "pending")
    if not read.get("evaluated_at") or attribution == "pending":
        return (
            f" Margvia is now measuring whether {subject} recovers with the change undone,"
            " to learn whether the change itself was the cause."
        )
    if attribution == "action":
        return (
            f" Once it was undone, {subject} recovered, so the change itself was the cause"
            " and Margvia will not repeat it."
        )
    return (
        f" Once it was undone, {subject} did not recover, so the decline came from elsewhere;"
        " the change is not blamed and may be tried again."
    )


def _verification_outcome(trace: dict) -> tuple[str | None, str | None]:
    docs = list(trace["artifacts"].get("verifications") or [])
    # Only outcome verifications carry a PRD 9.5 verdict; a post-rollback read
    # is folded into the sentence of the verdict it explains.
    verifications = [doc for doc in docs if doc.get("kind") != _POST_ROLLBACK_KIND]
    if not verifications:
        return None, None
    verification = max(
        verifications,
        key=lambda item: str(
            _business_moment(item, "evaluated_at") or _business_moment(item, "scheduled_for") or ""
        ),
    )
    baseline = _number(verification.get("baseline_value"))
    observed = _number(verification.get("observed_value"))
    metric = str(verification.get("primary_metric") or "")
    outcome = str(verification.get("outcome") or "")
    if metric == "stockout_probability" and baseline is not None and observed is not None:
        direction = "decreased" if observed < baseline else "increased"
        result = f"Stockout risk {direction} from {_percent(baseline)} to {_percent(observed)}."
        if outcome == "SUCCESS":
            result += " The change met its target."
        elif outcome in {"HARMFUL", "POLICY_BREACH"}:
            result += " The harmful change was reversed."
            result += _post_rollback_sentence(verification, docs, "stockout risk")
        return result, None
    if outcome:
        metric_labels = {
            "conversion_rate": "Conversion",
            "gross_margin_pct": "Gross margin",
            "incremental_profit": "Incremental profit",
            "net_revenue": "Net revenue",
            "checkout_completion_rate": "Checkout completion",
            "completion_rate": "Checkout completion",
            "days_of_supply": "Days of supply",
        }
        label = metric_labels.get(metric, metric.replace("_", " ").capitalize())
        percent_metrics = {
            "conversion_rate",
            "gross_margin_pct",
            "checkout_completion_rate",
            "completion_rate",
        }
        money_metrics = {"incremental_profit", "net_revenue", "marketing_spend"}
        if baseline is not None and observed is not None:
            if metric in percent_metrics:
                before, after = _percent(baseline), _percent(observed)
            elif metric in money_metrics:
                before, after = _money(baseline), _money(observed)
            else:
                before, after = f"{baseline:g}", f"{observed:g}"
            direction = "increased" if observed > baseline else "decreased"
            result = f"{label} {direction} from {before} to {after}."
        else:
            result = f"{label or 'The selected metric'} was evaluated."
        if outcome == "SUCCESS":
            result += " The change met its target."
        elif outcome == "UNDERPERFORMING":
            result += " The result was below target, so Margvia adjusted its strategy."
        elif outcome in {"HARMFUL", "POLICY_BREACH"}:
            result += " The harmful change was reversed."
            result += _post_rollback_sentence(
                verification, docs, (label or "the selected metric").lower()
            )
        elif outcome == "INCONCLUSIVE":
            result += " Margvia extended the observation window for more evidence."
        return result, None
    # ``due_at`` is when the verdict lands; ``scheduled_for`` is when the
    # verification was CREATED, so it can never answer "when will you know?"
    # — reading it here promised the merchant an answer at the very instant
    # the action was taken. Documents written before the due stamp existed
    # fall back to the untimed sentence rather than to that wrong one.
    moment = _format_moment(_business_moment(verification, "due_at"))
    if moment is None:
        return None, "Results will be evaluated after the observation window closes."
    sentence = f"Results will be evaluated {moment}."
    if verification.get("window_shortened"):
        sentence += (
            " Margvia shortened the check so the answer arrives before your goal's"
            " deadline, rather than after it."
        )
    return None, sentence


def _alternatives(
    trace: dict, selected_plan: dict, catalog: EntityCatalog
) -> list[dict[str, Any]]:
    alternatives: list[dict[str, Any]] = []
    seen_summaries: set[str] = set()
    for plan in trace["artifacts"].get("plans") or []:
        if plan is selected_plan or plan.get("selected") is True:
            continue
        policy = _mapping(plan.get("policy"))
        summary = _business_text(plan.get("hypothesis"), catalog) or "Alternative plan"
        if summary in seen_summaries:
            continue
        seen_summaries.add(summary)
        alternatives.append(
            {
                "summary": summary,
                "selected": False,
                "reason_not_selected": _reason_not_selected(plan, policy),
            }
        )
    return alternatives


def _reason_not_selected(plan: dict, policy: dict) -> str:
    if policy.get("allowed") is False:
        return "It did not satisfy the active goal boundaries."
    if plan.get("status") == "REJECTED_AUDIT":
        # The outcome-memory guard's flag is machine-readable (PRD 15.4): the
        # REPEATS_HARMFUL_ACTION prefix plus, when the rollback experiment has
        # a say, an ``[attribution=...]`` token. The wording is deterministic,
        # never the flag's prose.
        memory_flags = [
            str(flag.get("concern") or "")
            for flag in plan.get("audit_flags") or []
            if isinstance(flag, dict)
            and str(flag.get("concern") or "").startswith("REPEATS_HARMFUL_ACTION")
        ]
        if memory_flags:
            base = (
                "The safety review stopped it: it would repeat a change this goal"
                " already verified as harmful and rolled back"
            )
            match = _ATTRIBUTION_TOKEN_RE.search(memory_flags[0])
            attribution = match.group(1) if match else None
            if attribution == "action":
                return f"{base}, and the metric recovered once that change was undone."
            if attribution == "pending":
                return f"{base}; whether the metric recovers without it is still being measured."
            return f"{base}."
        return "The safety review stopped it."
    return "It produced a lower risk-adjusted result than the selected option."


def _project_inventory_story(
    trace: dict,
    goal: dict | None,
    catalog: EntityCatalog,
) -> dict[str, Any]:
    incident = _mapping(trace["artifacts"].get("incident"))
    signal = next(iter(trace["artifacts"].get("signals") or []), {})
    evidence = _mapping(signal.get("evidence"))
    product = _product_for_trace(trace, catalog)
    product_name = str(product.get("name") or "The affected product")
    risk = _number(evidence.get("stockout_probability"))
    impact = _number(_mapping(signal.get("goal_impact")).get("estimated_revenue_at_risk"))
    available = _number(evidence.get("available_inventory"))
    projected_date = evidence.get("projected_stockout_date")
    selected_plan = _selected_plan(trace)
    price_parameters = _price_parameters(trace, selected_plan)
    selected_action = _price_decision(product_name, price_parameters)
    alternatives = _alternatives(trace, selected_plan, catalog)
    outcome, next_check = _verification_outcome(trace)
    relevance = _mapping(signal.get("goal_relevance"))

    if available is not None and projected_date:
        what_happened = (
            f"{product_name} has {available:.0f} units available and is projected "
            f"to sell out on {projected_date}."
        )
    else:
        what_happened = f"Demand is reducing {product_name} availability faster than expected."

    if risk is not None and impact is not None:
        business_impact = (
            f"Stockout risk is {_percent(risk)}, putting an estimated "
            f"{_money(impact)} in revenue at risk."
        )
    elif risk is not None:
        business_impact = f"Stockout risk is {_percent(risk)} before the goal ends."
    else:
        business_impact = "Running out would prevent customers from buying this product."

    actions = _action_narratives(trace, product_name, catalog)
    simulation = _mapping(selected_plan.get("simulation"))
    expected_risk = _number(simulation.get("stockout_probability"))
    expected_margin = _number(simulation.get("expected_gross_margin_pct"))
    expected_effect_parts: list[str] = []
    if expected_risk is not None:
        expected_effect_parts.append(f"Reduce stockout risk to {_percent(expected_risk)}")
    if expected_margin is not None:
        expected_effect_parts.append(f"keep gross margin at {_percent(expected_margin)}")

    return {
        "story_id": incident.get("incident_id"),
        "decision_id": incident.get("incident_id"),
        "headline": f"{product_name} may sell out before the goal ends",
        "status": merchant_status(str(incident.get("status") or "")),
        "category": "Inventory",
        "opened_at": incident.get("opened_at"),
        "goal_relevance": relevance,
        "what_happened": what_happened,
        "business_impact": business_impact,
        "decision": {
            "selected_action": selected_action,
            "affected_entity": product_name,
            "before_value": price_parameters.get("old_price"),
            "after_value": price_parameters.get("new_price"),
            "duration": None,
            "expected_effect": _with_unmet_constraints(
                "; ".join(expected_effect_parts) or None, selected_plan, goal
            ),
            "why_selected": _business_text(selected_plan.get("hypothesis"), catalog),
            "goal_constraints_protected": [relevance.get("objective_or_constraint")]
            if relevance.get("objective_or_constraint")
            else [],
            "alternatives_considered": alternatives,
            "fallback": alternatives[0]["summary"] if alternatives else None,
        },
        "actions": actions,
        "outcome": outcome,
        "next_check": next_check,
        "supporting_metrics": [
            {"label": "Stockout risk", "value": _percent(risk)}
            if risk is not None
            else None,
            {"label": "Revenue at risk", "value": _money(impact)}
            if impact is not None
            else None,
        ],
        "technical_evidence": trace,
    }


def _story_shell(
    trace: dict,
    *,
    headline: str,
    category: str,
    what_happened: str,
    business_impact: str,
) -> dict[str, Any]:
    incident = _mapping(trace["artifacts"].get("incident"))
    signal = next(iter(trace["artifacts"].get("signals") or []), {})
    outcome, next_check = _verification_outcome(trace)
    return {
        "story_id": incident.get("incident_id"),
        "decision_id": incident.get("incident_id"),
        "headline": headline,
        "status": merchant_status(str(incident.get("status") or "")),
        "category": category,
        "opened_at": incident.get("opened_at"),
        "goal_relevance": _mapping(signal.get("goal_relevance")),
        "what_happened": what_happened,
        "business_impact": business_impact,
        "decision": {},
        "actions": [],
        "outcome": outcome,
        "next_check": next_check,
        "supporting_metrics": [],
        "technical_evidence": trace,
    }


def _project_conversion_story(trace: dict) -> dict[str, Any]:
    signal = next(iter(trace["artifacts"].get("signals") or []), {})
    evidence = _mapping(signal.get("evidence"))
    rate = _number(evidence.get("conversion_rate"))
    baseline = _number(evidence.get("baseline_conversion_rate"))
    sessions = _number(evidence.get("sessions"))
    impact = _number(evidence.get("estimated_lost_revenue")) or _number(
        _mapping(signal.get("goal_impact")).get("estimated_revenue_at_risk")
    )
    what_happened = "Store conversion fell below its recent baseline."
    if rate is not None and baseline is not None and sessions is not None:
        what_happened = (
            f"Conversion fell from {_percent(baseline)} to {_percent(rate)} "
            f"across {sessions:.0f} sessions."
        )
    business_impact = (
        f"The conversion decline puts an estimated {_money(impact)} in revenue at risk."
        if impact is not None
        else "The conversion decline puts projected revenue at risk."
    )
    return _story_shell(
        trace,
        headline="Fewer visitors are completing a purchase",
        category="Conversion",
        what_happened=what_happened,
        business_impact=business_impact,
    )


def _project_margin_story(trace: dict) -> dict[str, Any]:
    signal = next(iter(trace["artifacts"].get("signals") or []), {})
    evidence = _mapping(signal.get("evidence"))
    projected = _number(evidence.get("projected_gross_margin_pct"))
    minimum = _number(evidence.get("minimum_gross_margin_pct"))
    shortfall = _number(evidence.get("margin_shortfall_pct"))
    impact = _number(_mapping(signal.get("goal_impact")).get("estimated_revenue_at_risk"))
    what_happened = "Projected gross margin fell below the active goal minimum."
    if projected is not None and minimum is not None:
        what_happened = (
            f"Projected gross margin is {_percent(projected)}, below the "
            f"{_percent(minimum)} minimum."
        )
    impact_parts = ["The margin target is at risk"]
    if shortfall is not None:
        impact_parts.append(f"with a {_percent(shortfall)} projected shortfall")
    if impact is not None:
        impact_parts.append(f"and an estimated {_money(impact)} revenue impact")
    return _story_shell(
        trace,
        headline="Projected margin is below the goal minimum",
        category="Margin",
        what_happened=what_happened,
        business_impact=" ".join(impact_parts) + ".",
    )


def _project_campaign_story(trace: dict, catalog: EntityCatalog) -> dict[str, Any]:
    signal = next(iter(trace["artifacts"].get("signals") or []), {})
    evidence = _mapping(signal.get("evidence"))
    campaign_name = _campaign_name(catalog, evidence.get("campaign_id"))
    spend = _number(evidence.get("spend"))
    revenue = _number(evidence.get("attributable_revenue"))
    profit = _number(evidence.get("incremental_profit"))
    what_happened = f"{campaign_name} is spending more than it earns."
    if spend is not None and revenue is not None:
        what_happened = (
            f"{campaign_name} spent {_money(spend)} and generated "
            f"{_money(revenue)} in attributable revenue."
        )
    business_impact = (
        f"Incremental profit is {_money(profit)}, so continued spend would reduce goal performance."
        if profit is not None
        else "Incremental profit is negative, so continued spend would reduce goal performance."
    )
    return _story_shell(
        trace,
        headline=f"{campaign_name} is losing money",
        category="Marketing",
        what_happened=what_happened,
        business_impact=business_impact,
    )


def _project_bundle_story(trace: dict, catalog: EntityCatalog) -> dict[str, Any]:
    signal = next(iter(trace["artifacts"].get("signals") or []), {})
    evidence = _mapping(signal.get("evidence"))
    product_a = _product_name(catalog, evidence.get("sku_a"))
    product_b = _product_name(catalog, evidence.get("sku_b"))
    lift = _number(evidence.get("lift"))
    impact = _number(_mapping(signal.get("goal_impact")).get("estimated_revenue_at_risk"))
    lift_text = f"{lift:.2f}×" if lift is not None else "a strong"
    return _story_shell(
        trace,
        headline=f"Customers frequently buy {product_a} and {product_b} together",
        category="Merchandising",
        what_happened=(
            f"Recent orders show {lift_text} purchase affinity between "
            f"{product_a} and {product_b}."
        ),
        business_impact=(
            f"The purchase affinity represents an estimated {_money(impact)} revenue opportunity."
            if impact is not None
            else "The purchase affinity creates a material revenue opportunity."
        ),
    )


def _project_overstock_story(trace: dict, catalog: EntityCatalog) -> dict[str, Any]:
    signal = next(iter(trace["artifacts"].get("signals") or []), {})
    evidence = _mapping(signal.get("evidence"))
    product_name = _product_name(catalog, evidence.get("sku"))
    days = _number(evidence.get("days_of_supply"))
    excess = _number(evidence.get("excess_units"))
    capital = _number(evidence.get("capital_at_risk"))
    what_happened = f"{product_name} inventory is expected to remain unsold for too long."
    if days is not None and excess is not None:
        what_happened = (
            f"{product_name} has {days:.0f} days of supply and "
            f"{excess:.0f} units above the expected need."
        )
    return _story_shell(
        trace,
        headline=f"{product_name} may remain unsold for too long",
        category="Inventory",
        what_happened=what_happened,
        business_impact=(
            f"The excess stock has {_money(capital)} in capital tied up."
            if capital is not None
            else "The excess stock has working capital tied up."
        ),
    )


def _project_checkout_story(trace: dict) -> dict[str, Any]:
    signal = next(iter(trace["artifacts"].get("signals") or []), {})
    evidence = _mapping(signal.get("evidence"))
    starts = _number(evidence.get("checkout_starts"))
    rate = _number(evidence.get("completion_rate"))
    baseline = _number(evidence.get("baseline_completion_rate"))
    reason = str(evidence.get("top_abandon_reason") or "checkout friction").replace("_", " ")
    impact = _number(_mapping(signal.get("goal_impact")).get("estimated_revenue_at_risk"))
    what_happened = "Checkout completion fell below its recent baseline."
    if starts is not None and rate is not None and baseline is not None:
        what_happened = (
            f"Checkout completion fell from {_percent(baseline)} to {_percent(rate)} "
            f"across {starts:.0f} checkout starts."
        )
    return _story_shell(
        trace,
        headline="More customers are abandoning checkout",
        category="Checkout",
        what_happened=what_happened,
        business_impact=(
            f"{reason.capitalize()} is the leading cause, with an estimated "
            f"{_money(impact)} in lost revenue."
            if impact is not None
            else f"{reason.capitalize()} is the leading cause of lost revenue."
        ),
    )


def _project_business_story_from_trace(
    trace: dict[str, Any],
    goal: dict | None,
    catalog: EntityCatalog,
) -> dict[str, Any]:
    """Apply the deterministic merchant projection to an already loaded trace."""
    incident = _mapping(trace["artifacts"].get("incident"))
    signal_type = str(incident.get("signal_type") or "")
    if signal_type == "inventory_plan_at_risk":
        story = _project_inventory_story(trace, goal, catalog)
    elif signal_type == "conversion_drop_detected":
        story = _project_conversion_story(trace)
    elif signal_type == "margin_floor_at_risk":
        story = _project_margin_story(trace)
    elif signal_type == "campaign_underperforming":
        story = _project_campaign_story(trace, catalog)
    elif signal_type == "bundle_opportunity_detected":
        story = _project_bundle_story(trace, catalog)
    elif signal_type == "overstock_risk_detected":
        story = _project_overstock_story(trace, catalog)
    elif signal_type == "checkout_friction_detected":
        story = _project_checkout_story(trace)
    else:
        story = {
            "story_id": incident.get("incident_id"),
            "decision_id": incident.get("incident_id"),
            "headline": "Margvia detected a material business change",
            "status": merchant_status(str(incident.get("status") or "")),
            "category": "Business",
            "opened_at": incident.get("opened_at"),
            "goal_relevance": {},
            "what_happened": "Business performance changed enough to require evaluation.",
            "business_impact": "The change may affect the active goal.",
            "decision": {},
            "actions": [],
            "outcome": None,
            "next_check": None,
            "supporting_metrics": [],
            "technical_evidence": trace,
        }
    story = _enrich_decision_story(story, trace, catalog, goal)
    if any(
        request.get("status") in {"OPEN", "PENDING_CONFIRMATION"}
        for request in trace["artifacts"].get("intervention_requests") or []
    ):
        story["status"] = merchant_status("AWAITING_MERCHANT")
    story["supporting_metrics"] = [
        metric for metric in story["supporting_metrics"] if metric is not None
    ]
    return story


async def project_business_story(
    platform: Platform,
    incident_id: str,
    goal: dict | None,
) -> dict[str, Any] | None:
    """Project one store-owned incident into the merchant-facing story contract."""
    incident = await platform.store.get("incidents", incident_id)
    if incident is None or incident.get("store_id") != platform.settings.store_id:
        return None
    trace = await assemble_incident_trace(platform.store, incident_id)
    if trace is None:
        return None
    catalog = await load_entity_catalog(platform.store, platform.settings.store_id)
    return _project_business_story_from_trace(trace, goal, catalog)


def _story_rank(story: dict[str, Any]) -> tuple[int, str]:
    return (
        _STATUS_RANK.get(str(story.get("status") or ""), 99),
        str(story.get("opened_at") or ""),
    )


def _headline_clause(headline: str) -> str:
    """Lower-case a headline's leading word unless it opens a proper name."""
    words = headline.split(" ")
    if len(words) > 1 and words[1][:1].isupper():
        return headline  # "Silk Finish Hair Oil …": keep the product name intact.
    first = words[0]
    if first[1:] != first[1:].lower():
        return headline  # "VIP campaign …": acronyms keep their capitals.
    return headline[:1].lower() + headline[1:]


def _join_clauses(clauses: list[str]) -> str:
    if len(clauses) == 1:
        return clauses[0]
    return ", ".join(clauses[:-1]) + f", and {clauses[-1]}"


def _count_word(count: int) -> str:
    if count == 1:
        return "one"
    return _COUNT_WORDS.get(count, str(count))


def _needs_review_sentence(stories: list[dict[str, Any]], *, week_over: bool) -> str:
    count = len(stories)
    noun = "situation" if count == 1 else "situations"
    verb = "needs" if count == 1 else "need"
    if week_over:
        verb = f"still {verb}"
    joined = _join_clauses(
        [
            _headline_clause(str(story.get("headline") or "a business situation"))
            for story in stories
        ]
    )
    return f"{_count_word(count).capitalize()} {noun} {verb} your review: {joined}."


def _horizon_passed(goal: dict | None, business_now: datetime | None) -> bool:
    if goal is None or business_now is None:
        return False
    raw = _mapping(goal.get("horizon")).get("end_at")
    try:
        end = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return False
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
    now = business_now if business_now.tzinfo else business_now.replace(tzinfo=UTC)
    return now >= end


def compose_operating_summary(
    goal: dict | None,
    stories: list[dict[str, Any]],
    *,
    generated_at: str,
    business_now: datetime | None = None,
) -> dict[str, Any]:
    """Compose one goal-relative operating sentence from every current story.

    Terminal work is reported honestly instead of being counted as active:
    closed stories are done, review stories wait on the merchant, and once
    business time passes the goal horizon's end the sentence switches to
    week-complete wording.
    """
    ranked = sorted(stories, key=_story_rank)
    settled = _CLOSED_STORY_STATUSES | _NEEDS_REVIEW_STORY_STATUSES
    in_flight = [story for story in ranked if str(story.get("status")) not in settled]
    needs_review = [
        story for story in ranked if str(story.get("status")) in _NEEDS_REVIEW_STORY_STATUSES
    ]
    closed = [story for story in ranked if str(story.get("status")) in _CLOSED_STORY_STATUSES]
    primary = in_flight[0] if in_flight else (needs_review[0] if needs_review else None)
    at_risk = bool(needs_review) or any(
        str(story.get("status")) in {"Adjusting strategy", "Change reversed"} for story in ranked
    )
    if goal is None:
        goal_health = "no_goal"
        sentence = (
            "No goal is active. Margvia is monitoring business activity but will not make "
            "autonomous changes."
        )
        goal_clause = "No goal is active."
        work_clause = "Margvia is monitoring business activity."
    elif _horizon_passed(goal, business_now):
        goal_health = "at_risk" if at_risk else "on_track"
        goal_clause = "Your goal week is complete."
        parts: list[str] = []
        if needs_review:
            parts.append(_needs_review_sentence(needs_review, week_over=True))
        if in_flight:
            count = len(in_flight)
            noun = "open situation" if count == 1 else "open situations"
            parts.append(f"Margvia is still watching {_count_word(count)} {noun}.")
        if not parts:
            parts.append(
                "Every situation Margvia handled is closed."
                if closed
                else "No business situation required action during the week."
            )
        work_clause = " ".join(parts)
        sentence = f"{goal_clause} {work_clause}"
    elif not in_flight and not needs_review:
        goal_health = "on_track"
        sentence = (
            "Your revenue goal is on track and no business situation currently requires action."
        )
        goal_clause = "Your revenue goal is on track."
        work_clause = "No business situation currently requires action."
    else:
        goal_health = "at_risk" if at_risk else "on_track"
        goal_clause = (
            "Your revenue goal is at risk."
            if at_risk
            else "Your revenue goal is on track."
        )
        review_sentence = (
            _needs_review_sentence(needs_review, week_over=False) if needs_review else None
        )
        if not in_flight:
            work_clause = review_sentence
            sentence = f"{goal_clause} {review_sentence}"
        else:
            count = len(in_flight)
            if count == 1:
                lead = str(primary.get("headline") or "One business situation")
                handling = f"Margvia is handling one situation: {lead}."
                sentence = f"{goal_clause[:-1]}; {handling}"
            elif count <= 3:
                joined = _join_clauses(
                    [
                        _headline_clause(str(story.get("headline") or "a business situation"))
                        for story in in_flight
                    ]
                )
                handling = f"Margvia is handling {_count_word(count)} situations: {joined}."
                sentence = f"{goal_clause[:-1]}; {handling}"
            else:
                lead = _headline_clause(
                    str(primary.get("headline") or "the highest-priority issue")
                )
                handling = (
                    f"Margvia is handling {_count_word(count)} situations; "
                    f"the most pressing: {lead}."
                )
                sentence = f"{goal_clause} {handling}"
            work_clause = handling if review_sentence is None else f"{handling} {review_sentence}"
            if review_sentence is not None:
                sentence = f"{sentence} {review_sentence}"
    return {
        "goal_health": goal_health,
        "goal_clause": goal_clause,
        "active_work_clause": work_clause,
        "sentence": sentence,
        "primary_story_id": primary.get("story_id") if primary else None,
        "primary_headline": primary.get("headline") if primary else None,
        "active_story_count": len(in_flight),
        "generated_at": generated_at,
        "evidence_refs": [
            story.get("story_id")
            for story in [*in_flight, *needs_review]
            if story.get("story_id")
        ],
    }


def _snapshot_lock(platform: Platform) -> asyncio.Lock:
    lock = getattr(platform, "_merchant_narrative_lock", None)
    if lock is None:
        lock = asyncio.Lock()
        platform._merchant_narrative_lock = lock
    return lock


def _snapshot_key(goal: dict | None, incidents: list[dict], limit: int) -> str:
    return json.dumps(
        {"goal": goal, "incidents": incidents, "limit": limit},
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )


async def _full_story_snapshot(
    platform: Platform,
    goal: dict | None,
    *,
    limit: int,
) -> list[dict[str, Any]]:
    async with _snapshot_lock(platform):
        unresolved, recent = await asyncio.gather(
            platform.store.query(
                "incidents",
                [
                    ("store_id", "==", platform.settings.store_id),
                    ("status", "in", list(_UNRESOLVED_INCIDENT_STATUSES)),
                ],
            ),
            platform.store.query(
                "incidents",
                [("store_id", "==", platform.settings.store_id)],
                order_by="opened_at",
                descending=True,
                limit=limit,
            ),
        )
        unresolved.sort(
            key=lambda incident: str(incident.get("opened_at") or ""),
            reverse=True,
        )
        unresolved_ids = {
            str(incident.get("incident_id") or "") for incident in unresolved
        }
        remaining = max(0, limit - len(unresolved))
        resolved_recent = [
            incident
            for incident in recent
            if str(incident.get("incident_id") or "") not in unresolved_ids
        ][:remaining]
        # Active work is never hidden by the recent-history limit. If there are
        # more active situations than the requested limit, return all of them.
        incidents = unresolved + resolved_recent
        key = _snapshot_key(goal, incidents, limit)
        cached = getattr(platform, "_merchant_narrative_snapshot", None)
        if (
            isinstance(cached, NarrativeSnapshot)
            and cached.key == key
            and cached.expires_at > monotonic()
        ):
            return copy.deepcopy(cached.stories)

        catalog, traces = await asyncio.gather(
            load_entity_catalog(platform.store, platform.settings.store_id),
            assemble_incident_traces(platform.store, incidents),
        )
        stories = [
            _project_business_story_from_trace(traces[incident_id], goal, catalog)
            for incident in incidents
            if (incident_id := str(incident.get("incident_id") or "")) in traces
        ]
        stories.sort(key=_story_rank)
        snapshot = NarrativeSnapshot(
            key=key,
            expires_at=monotonic() + _SNAPSHOT_TTL_SECONDS,
            stories=copy.deepcopy(stories),
        )
        platform._merchant_narrative_snapshot = snapshot
        return stories


async def build_decision_list(
    platform: Platform,
    goal: dict | None,
    *,
    limit: int = 25,
    include_technical: bool = False,
) -> list[dict[str, Any]]:
    """Build a bounded list; technical traces are reserved for detail reads."""
    stories = await _full_story_snapshot(platform, goal, limit=limit)
    if include_technical:
        return stories
    for story in stories:
        story.pop("technical_evidence", None)
    return stories


async def build_operating_summary(platform: Platform, goal: dict | None) -> dict[str, Any]:
    stories = await build_decision_list(platform, goal, limit=25)
    now = await business_now(platform.store, platform.settings.store_id, platform.clock.now())
    return compose_operating_summary(
        goal,
        stories,
        generated_at=platform.clock.now().isoformat(),
        business_now=now,
    )
