"""Sandbox palette: merchant-triggered perturbations for a live Scenario Lab run (PRD 23).

Each recipe synthesizes 1..N ordinary raw commerce events and feeds them
through the SAME ingestion path the public section 21 endpoints and the
scenario engine use (``EventService.ingest_*``). Injected events are plain
root events: they are stamped on the business clock automatically (the event
service defaults ``occurred_at`` to ``business_now``), they carry full causal
envelopes, and they never invoke the model — the deterministic detector
pipeline gates everything downstream, so the core invariant ("the LLM
proposes; code controls", PRD 33.7) is untouched. Every injected event is
marked with ``source = "sandbox"`` and ``source_context = {"sandbox": true,
...}`` so surfaces can badge merchant-caused activity.

Injection is only allowed while the latest scenario run is ``running`` or
``extended`` (the same run read the dashboard uses); outside a live run the
business clock is frozen or real and a perturbation would tell no story.
An active goal is NOT required to inject — detectors still evaluate and
record their runs — but Margvia only acts on what it finds while a goal is
active, which the catalog reports so the UI can hint at it.

Calibration (anchored on the committed seed and the detector thresholds in
``scenarios/seed_store/data/detector_config.json``; proven per recipe by
``tests/integration/test_sandbox_palette.py`` at medium intensity):

- ``demand_spike`` buys a fraction of the product's available stock in a
  burst of <=5-unit orders (small 25%, medium 60%, large 85%). At medium the
  burst both drains stock and inflates the 7-day velocity, pushing the
  Monte-Carlo stockout probability far past the 0.65 activation threshold
  for every seeded product (e.g. HAIR-OIL-100: 35 of 58 available units ->
  adjusted forecast ~4.9/day vs ~17 sellable units).
- ``inventory_shock`` books one negative adjustment sized against the
  product's trailing 7-business-day sales: small leaves ~1.5 weeks of
  sellable cover (a nudge, normally below threshold), medium leaves at most
  a quarter week — and never more than would keep the lost-sales value under
  ``_IMPACT_FLOOR_USD`` (the $100 materiality gate plus headroom, so cheap
  slow movers still qualify) — large leaves nothing sellable.
- ``checkout_errors`` injects a checkout wave dominated by ``payment_failed``
  abandonments (small 12+2, medium 55+5, large 85+5 abandoned+completed).
  Medium overwhelms the ~11-start seeded 24h window: >=50 starts, completion
  ~50 points under the ~0.67 baseline, ~93% sharing one supported reason.
- ``low_intent_traffic`` injects non-converting sessions (small 40, medium
  110, large 170 — the weekly scenario's own conversion shock is 110).
  Medium pushes the 24h window past 100 sessions with conversion ~4.5%
  against the ~17% seeded baseline (relative drop ~74% >= 25%).
- ``campaign_burn`` posts one metrics sync ON TOP of the campaign's current
  numbers (medium: spend +$200 vs revenue +$30), flipping incremental profit
  negative with the sample gates already met by the seeded active campaign;
  small stays profitable and conversion-neutral by design.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from margvia_domain import InventoryItem, project_inventory
from margvia_domain.business_clock import (
    business_now,
    business_now_from_run,
    latest_scenario_run,
)
from margvia_obs import business_span
from margvia_platform.ports import Platform
from pydantic import BaseModel, ConfigDict, ValidationError

from .event_service import (
    CampaignMetricsIn,
    CheckoutIn,
    EventService,
    InventoryAdjustmentIn,
    OrderIn,
    OrderItemIn,
    SessionIn,
)

PRODUCTS = "products"
INVENTORY = "inventory"
CAMPAIGNS = "campaigns"
ORDERS = "orders"
GOALS = "goals"
EVENTS = "events"

SANDBOX_SOURCE = "sandbox"

#: Run statuses in which the business clock is moving and injection is allowed.
INJECTABLE_RUN_STATUSES = ("running", "extended")

#: Safety net, never binding for the curated recipes (largest is ~170 events).
MAX_EVENTS_PER_INJECTION = 200

#: The one merchant-facing line for "no live run"; the palette shows the same
#: wording when it disables itself, so the two layers never disagree.
NOT_LIVE_DETAIL = "Run the scenario — or continue the week — to poke the business."

GOAL_HINT = (
    "Margvia notices problems even without a goal, but it only acts on them "
    "while a goal is active."
)

#: Lost-sales value the medium inventory shock must put at risk: the $100
#: materiality floor (detector_config.json) plus headroom for snapshot drift.
_IMPACT_FLOOR_USD = 140.0

#: Units per synthesized order in a demand burst (mirrors the scenario bursts).
_UNITS_PER_ORDER = 5

Intensity = Literal["small", "medium", "large"]

INTENSITY_OPTIONS: list[dict[str, str]] = [
    {"intensity": "small", "label": "Light nudge — Margvia may reasonably sit tight"},
    {"intensity": "medium", "label": "Noticeable — Margvia should react"},
    {"intensity": "large", "label": "Severe — an unmistakable problem"},
]


class SandboxError(Exception):
    """Sandbox operation failed; carries the HTTP status to use."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class InjectPerturbationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str | None = None
    intensity: Intensity = "medium"


#: The curated palette, in display order. ``target_kind`` drives both target
#: validation and the server-composed target list in the catalog.
RECIPES: dict[str, dict[str, Any]] = {
    "demand_spike": {
        "title": "Rush of orders",
        "description": "A sudden burst of customers buys up this product's stock within minutes.",
        "reaction": (
            "Margvia should notice the stock running out within a few business "
            "hours and act to protect availability."
        ),
        "target_kind": "product",
        "expected_signal": "inventory_plan_at_risk",
    },
    "inventory_shock": {
        "title": "Stock miscount",
        "description": (
            "A warehouse recount finds far fewer units on the shelf than the system expected."
        ),
        "reaction": (
            "Margvia should spot that the product can no longer cover the coming "
            "week and adjust before it sells out."
        ),
        "target_kind": "product",
        "expected_signal": "inventory_plan_at_risk",
    },
    "checkout_errors": {
        "title": "Checkout trouble",
        "description": "A wave of shoppers gives up at checkout because their payment fails.",
        "reaction": (
            "Margvia should catch the drop in completed checkouts and address "
            "what is blocking shoppers from paying."
        ),
        "target_kind": None,
        "expected_signal": "checkout_friction_detected",
    },
    "low_intent_traffic": {
        "title": "Window-shopper wave",
        "description": "A crowd of visitors browses the store without buying anything.",
        "reaction": (
            "Margvia should register the falling conversion and rework what the "
            "storefront leads with."
        ),
        "target_kind": None,
        "expected_signal": "conversion_drop_detected",
    },
    "campaign_burn": {
        "title": "Campaign burning budget",
        "description": "This campaign's spend accelerates while sales barely move.",
        "reaction": (
            "Margvia should flag the wasted spend and pause or restructure the "
            "campaign before more budget burns."
        ),
        "target_kind": "campaign",
        "expected_signal": "campaign_underperforming",
    },
}

#: Demand burst as a fraction of the product's available stock.
_SPIKE_FRACTION: dict[str, float] = {"small": 0.25, "medium": 0.60, "large": 0.85}

#: Checkout wave composition: (abandoned payment_failed, completed).
_CHECKOUT_COUNTS: dict[str, tuple[int, int]] = {
    "small": (12, 2),
    "medium": (55, 5),
    "large": (85, 5),
}

#: Non-converting session counts (medium mirrors the weekly scenario's 110).
_SESSION_COUNTS: dict[str, int] = {"small": 40, "medium": 110, "large": 170}

#: Campaign metrics deltas applied on top of the campaign's current numbers.
_CAMPAIGN_DELTAS: dict[str, dict[str, float]] = {
    "small": {"spend": 20.0, "attributable_revenue": 25.0, "recipients": 30, "conversions": 5},
    "medium": {"spend": 200.0, "attributable_revenue": 30.0, "recipients": 40, "conversions": 2},
    "large": {"spend": 320.0, "attributable_revenue": 40.0, "recipients": 60, "conversions": 2},
}


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class SandboxService:
    """Owns the perturbation catalog and the injection of recipe events."""

    def __init__(self, platform: Platform, event_service: EventService) -> None:
        self._platform = platform
        self._store = platform.store
        self._settings = platform.settings
        self._clock = platform.clock
        self._events = event_service

    # -- catalog ---------------------------------------------------------------

    async def catalog(self) -> dict:
        run = await latest_scenario_run(self._store, self._settings.store_id)
        run_status = str(run["status"]) if run else None
        goal_active = await self._goal_active()
        product_targets = await self._product_targets()
        campaign_targets = await self._campaign_targets()
        recipes = []
        for recipe_id, spec in RECIPES.items():
            targets: list[dict[str, str]] = []
            if spec["target_kind"] == "product":
                targets = product_targets
            elif spec["target_kind"] == "campaign":
                targets = campaign_targets
            recipes.append(
                {
                    "recipe_id": recipe_id,
                    "title": spec["title"],
                    "description": spec["description"],
                    "reaction": spec["reaction"],
                    "target_kind": spec["target_kind"],
                    "expected_signal": spec["expected_signal"],
                    "targets": targets,
                    "intensities": list(INTENSITY_OPTIONS),
                }
            )
        return {
            "recipes": recipes,
            "run_status": run_status,
            "can_inject": run_status in INJECTABLE_RUN_STATUSES,
            "goal_active": goal_active,
            "goal_required_for_action": True,
            "goal_hint": GOAL_HINT,
        }

    async def _goal_active(self) -> bool:
        docs = await self._store.query(
            GOALS,
            [("store_id", "==", self._settings.store_id), ("status", "==", "active")],
            limit=1,
        )
        return bool(docs)

    async def _product_targets(self) -> list[dict[str, str]]:
        products = await self._store.query(
            PRODUCTS,
            [("store_id", "==", self._settings.store_id)],
            order_by="product_id",
        )
        inventory = {
            str(doc.get("sku")): doc
            for doc in await self._store.query(
                INVENTORY, [("store_id", "==", self._settings.store_id)]
            )
        }
        as_of = await business_now(
            self._store,
            self._settings.store_id,
            self._clock.now(),
        )
        targets = []
        for product in products:
            sku = str(product.get("sku", ""))
            stock = inventory.get(sku, {})
            available = self._available(stock, as_of)
            price = _as_float(product.get("price")) * (
                1.0 - _as_float(product.get("discount_pct"))
            )
            targets.append(
                {
                    "target_id": str(product.get("product_id")),
                    "label": str(product.get("name", sku)),
                    "detail": f"{available} in stock · ${price:.2f}",
                }
            )
        return targets

    def _available(self, stock: dict, as_of: datetime) -> int:
        if not stock:
            return 0
        allowed = InventoryItem.model_fields.keys()
        try:
            item = InventoryItem.model_validate(
                {key: value for key, value in stock.items() if key in allowed}
            )
        except ValidationError:
            return 0
        return project_inventory(
            item,
            as_of,
            authority=("shopify" if self._settings.shopify_enabled else "simulated"),
        ).available

    async def _campaign_targets(self) -> list[dict[str, str]]:
        campaigns = await self._store.query(
            CAMPAIGNS,
            [("store_id", "==", self._settings.store_id), ("status", "==", "active")],
            order_by="campaign_id",
        )
        return [
            {
                "target_id": str(doc.get("campaign_id")),
                "label": str(doc.get("name", doc.get("campaign_id"))),
                "detail": (
                    f"${_as_float(doc.get('spend')):.2f} spent of "
                    f"${_as_float(doc.get('budget')):.2f} budget"
                ),
            }
            for doc in campaigns
        ]

    # -- injection -------------------------------------------------------------

    async def inject(self, recipe_id: str, body: InjectPerturbationIn) -> dict:
        spec = RECIPES.get(recipe_id)
        if spec is None:
            raise SandboxError(404, f"perturbation {recipe_id!r} does not exist")
        run = await latest_scenario_run(self._store, self._settings.store_id)
        if run is None or str(run.get("status")) not in INJECTABLE_RUN_STATUSES:
            raise SandboxError(409, NOT_LIVE_DETAIL)

        with business_span(
            "sandbox.inject",
            {"recipe_id": recipe_id, "intensity": body.intensity},
        ):
            if recipe_id == "demand_spike":
                event_ids, summary = await self._demand_spike(body)
            elif recipe_id == "inventory_shock":
                event_ids, summary = await self._inventory_shock(run, body)
            elif recipe_id == "checkout_errors":
                event_ids, summary = await self._checkout_errors(body)
            elif recipe_id == "low_intent_traffic":
                event_ids, summary = await self._low_intent_traffic(body)
            else:  # campaign_burn
                event_ids, summary = await self._campaign_burn(body)

        return {
            "recipe_id": recipe_id,
            "intensity": body.intensity,
            "target_id": body.target_id,
            "injected_events": len(event_ids),
            "event_ids": event_ids,
            "business_time": await self._first_business_time(event_ids),
            "summary": summary,
        }

    async def _first_business_time(self, event_ids: list[str]) -> str | None:
        """The persisted ``occurred_at`` of the first injected event (business time)."""
        if not event_ids:
            return None
        event = await self._store.get(EVENTS, event_ids[0])
        return str(event["occurred_at"]) if event and event.get("occurred_at") else None

    def _envelope_fields(self, recipe_id: str, intensity: str) -> dict[str, Any]:
        """Shared marker fields: no occurred_at (business clock), no event_id (fresh)."""
        return {
            "source": SANDBOX_SOURCE,
            "source_context": {"sandbox": True, "recipe_id": recipe_id, "intensity": intensity},
        }

    async def _require_product(self, body: InjectPerturbationIn) -> tuple[dict, dict]:
        """Resolve the product target and its inventory doc (target_id = product_id)."""
        if not body.target_id:
            raise SandboxError(422, "Pick a product for this perturbation first.")
        product = await self._store.get(PRODUCTS, body.target_id)
        if product is None or product.get("store_id") != self._settings.store_id:
            raise SandboxError(404, f"product {body.target_id!r} does not exist")
        sku = str(product.get("sku", ""))
        stock = await self._store.get(INVENTORY, sku) or {}
        return product, stock

    async def _demand_spike(self, body: InjectPerturbationIn) -> tuple[list[str], str]:
        product, stock = await self._require_product(body)
        sku = str(product.get("sku"))
        name = str(product.get("name", sku))
        as_of = await business_now(
            self._store,
            self._settings.store_id,
            self._clock.now(),
        )
        available = self._available(stock, as_of)
        if available <= 0:
            raise SandboxError(
                422, f"{name} is already out of stock — restock it or pick another product."
            )
        units = max(1, math.ceil(available * _SPIKE_FRACTION[body.intensity]))
        quantities: list[int] = []
        remaining = units
        while remaining > 0 and len(quantities) < MAX_EVENTS_PER_INJECTION:
            quantities.append(min(_UNITS_PER_ORDER, remaining))
            remaining -= quantities[-1]

        event_ids: list[str] = []
        for quantity in quantities:
            result = await self._events.ingest_order(
                OrderIn(
                    items=[OrderItemIn(sku=sku, quantity=quantity)],
                    **self._envelope_fields("demand_spike", body.intensity),
                )
            )
            if result.get("event_id"):
                event_ids.append(str(result["event_id"]))
        summary = (
            f"Injected {len(quantities)} orders buying {units} units of {name} "
            "in minutes — watch the feed."
        )
        return event_ids, summary

    async def _inventory_shock(
        self, run: dict, body: InjectPerturbationIn
    ) -> tuple[list[str], str]:
        product, stock = await self._require_product(body)
        sku = str(product.get("sku"))
        name = str(product.get("name", sku))
        as_of = business_now_from_run(run, self._clock.now())
        available = self._available(stock, as_of)
        if available <= 0:
            raise SandboxError(
                422, f"{name} is already out of stock — restock it or pick another product."
            )
        safety = _as_int(stock.get("safety_stock"))
        weekly = await self._weekly_units_sold(run, sku)
        price = _as_float(product.get("price")) * (1.0 - _as_float(product.get("discount_pct")))

        if body.intensity == "small":
            target_sellable = math.ceil(1.5 * weekly)
        elif body.intensity == "medium":
            # Leave at most a quarter week of cover, and few enough units that
            # the lost-sales value clears the materiality floor at this price.
            affordable = max(0, math.floor(weekly - _IMPACT_FLOOR_USD / price)) if price > 0 else 0
            target_sellable = min(math.floor(0.25 * weekly), affordable)
        else:  # large
            target_sellable = 0

        delta = -(available - safety - target_sellable)
        if delta >= 0:
            delta = -1  # already at or below the target: still record a token miscount
        delta = -min(-delta, available)

        result = await self._events.ingest_inventory_adjustment(
            InventoryAdjustmentIn(
                sku=sku,
                delta=delta,
                reason="warehouse_recount",
                **self._envelope_fields("inventory_shock", body.intensity),
            )
        )
        event_ids = [str(result["event_id"])] if result.get("event_id") else []
        summary = (
            f"A recount removed {-delta} units of {name} from inventory — watch the feed."
        )
        return event_ids, summary

    async def _weekly_units_sold(self, run: dict, sku: str) -> float:
        """Units of ``sku`` sold in the trailing 7 business days (non-cancelled orders).

        The same trailing window the signal worker's velocity aggregate uses,
        so shock sizes track the demand the detector will actually forecast.
        """
        now = business_now_from_run(run, self._clock.now())
        start = now - timedelta(days=7)
        orders = await self._store.query(ORDERS, [("store_id", "==", self._settings.store_id)])
        units = 0
        for doc in orders:
            if doc.get("status") == "cancelled":
                continue
            occurred = _parse_dt(doc.get("occurred_at"))
            if occurred is None or not (start < occurred <= now):
                continue
            for item in doc.get("items") or []:
                if str(item.get("sku")) == sku:
                    units += _as_int(item.get("quantity"))
        return float(units)

    async def _checkout_errors(self, body: InjectPerturbationIn) -> tuple[list[str], str]:
        abandoned, completed = _CHECKOUT_COUNTS[body.intensity]
        total = abandoned + completed
        # Spread the completions evenly through the wave so the feed reads like
        # degraded traffic, not a switched-off store.
        statuses = ["abandoned"] * total
        if completed > 0:
            step = total // completed
            for position in range(completed):
                statuses[position * step + step - 1] = "completed"
        statuses = statuses[:MAX_EVENTS_PER_INJECTION]

        event_ids: list[str] = []
        for index, status in enumerate(statuses):
            payload = CheckoutIn(
                status=status,  # type: ignore[arg-type]
                cart_value=round(38.0 + (index % 7) * 3.5, 2),
                abandon_reason="payment_failed" if status == "abandoned" else None,
                **self._envelope_fields("checkout_errors", body.intensity),
            )
            result = await self._events.ingest_checkout(payload)
            if result.get("event_id"):
                event_ids.append(str(result["event_id"]))
        summary = (
            f"Injected {len(statuses)} checkouts — most failed at payment. Watch the feed."
        )
        return event_ids, summary

    async def _low_intent_traffic(self, body: InjectPerturbationIn) -> tuple[list[str], str]:
        count = min(_SESSION_COUNTS[body.intensity], MAX_EVENTS_PER_INJECTION)
        products = await self._store.query(
            PRODUCTS,
            [("store_id", "==", self._settings.store_id)],
            order_by="product_id",
        )
        product_ids = [str(doc.get("product_id")) for doc in products] or ["prod_unknown"]
        event_ids: list[str] = []
        for index in range(count):
            viewed = [product_ids[index % len(product_ids)]]
            result = await self._events.ingest_session(
                SessionIn(
                    viewed_product_ids=viewed,
                    cart_updates=0,
                    converted=False,
                    **self._envelope_fields("low_intent_traffic", body.intensity),
                )
            )
            if result.get("event_id"):
                event_ids.append(str(result["event_id"]))
        summary = (
            f"Injected {count} browsing sessions that bought nothing — watch the feed."
        )
        return event_ids, summary

    async def _campaign_burn(self, body: InjectPerturbationIn) -> tuple[list[str], str]:
        if not body.target_id:
            raise SandboxError(422, "Pick a campaign for this perturbation first.")
        campaign = await self._store.get(CAMPAIGNS, body.target_id)
        if (
            campaign is None
            or campaign.get("store_id") != self._settings.store_id
            or campaign.get("status") != "active"
        ):
            raise SandboxError(404, f"active campaign {body.target_id!r} does not exist")
        deltas = _CAMPAIGN_DELTAS[body.intensity]
        result = await self._events.ingest_campaign_metrics(
            body.target_id,
            CampaignMetricsIn(
                spend=round(_as_float(campaign.get("spend")) + deltas["spend"], 2),
                attributable_revenue=round(
                    _as_float(campaign.get("attributable_revenue"))
                    + deltas["attributable_revenue"],
                    2,
                ),
                recipients=_as_int(campaign.get("recipients")) + int(deltas["recipients"]),
                conversions=_as_int(campaign.get("conversions")) + int(deltas["conversions"]),
                **self._envelope_fields("campaign_burn", body.intensity),
            ),
        )
        event_ids = [str(result["event_id"])] if result.get("event_id") else []
        name = str(campaign.get("name", body.target_id))
        summary = (
            f"{name} just reported ${deltas['spend']:.2f} more spend with almost "
            "nothing to show for it — watch the feed."
        )
        return event_ids, summary
