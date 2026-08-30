"""Scenario Lab engine: reset, run, step and pause deterministic scenarios (PRD section 23).

Core rule (PRD 23): scenario playback injects **raw operational events only**,
through the same handlers the public commerce endpoints use — never final
business signals. ``advance_day`` timeline entries emit the
``goal.daily_review_due`` root event, exactly like Cloud Scheduler would.

Scenario definitions live under the scenarios directory (env var
``MARGVIA_SCENARIOS_DIR``, default ``<repo>/scenarios``):

- ``<scenario_id>/scenario.json`` with schema
  ``{scenario_id, title, description, goal_text,
     timeline: [{at_offset_s?, day?, kind: "event"|"advance_day"|"expect",
                 endpoint?, payload?, note?}],
     time_scale, expected}`` (build plan Tasks 3.1 / 4.1);
- ``seed_store/data/*.json`` with the deterministic seed data.

``reset`` clears the in-memory store and reloads the seed; ``run`` plays the
timeline asynchronously honoring the scenario ``time_scale``; ``step`` advances
exactly one entry; ``pause`` stops an automatic run.

Virtual time is anchored at ``business_day_open`` (08:00 UTC of the reset
day, the hour the shop opens): every timeline ``at_offset_s`` counts from that
opening, and the committed scenarios spread each day's events between 08:00
and 02:00 (see ``scenarios/intraday.py``), so the console shows a trading day
that lies inside ONE business day — Lab cards, Console daily sales and the
morning brief all cut days at 08:00 — rather than a burst at whatever hour the
reset ran. The seed history is shifted to ``utc_day_start`` so it ends the day
before with its own hours intact. The ``scenario_runs``
document tracks ``{status, injected_events, current_index, started_at,
virtual_day}`` plus errors and notes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from margvia_domain.business_clock import (
    business_day_open,
    business_now_from_run,
    compute_business_clock,
    utc_day_start,
)
from margvia_domain.ids import new_id
from margvia_events.factory import new_root_event
from margvia_obs import business_span
from margvia_platform.ports import Platform
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .event_service import (
    PRODUCER_SERVICE,
    CampaignMetricsIn,
    CheckoutIn,
    CostChangeIn,
    EventService,
    InventoryAdjustmentIn,
    InventoryInboundIn,
    OrderIn,
    SessionIn,
)

logger = logging.getLogger(__name__)

SCENARIO_RUNS = "scenario_runs"
GOALS = "goals"
ACTIONS = "actions"
CAMPAIGNS = "campaigns"
ORDERS = "orders"
PRODUCTS = "products"
BUNDLES = "bundles"

SCENARIOS_DIR_ENV = "MARGVIA_SCENARIOS_DIR"

_COST_PATH = re.compile(r"^/v1/products/(?P<product_id>[^/]+)/cost$")
_CAMPAIGN_PATH = re.compile(r"^/v1/campaigns/(?P<campaign_id>[^/]+)/metrics$")

CHECKOUT_EVENT_TYPE_BY_FILE_STATUS = {"started", "completed", "abandoned"}

RUN_ACTIVITY_EVENT_TYPES = frozenset(
    {
        "order.created",
        "order.cancelled",
        "session.completed",
        "checkout.started",
        "checkout.completed",
        "checkout.abandoned",
        "inventory.adjusted",
        "inventory.inbound_confirmed",
        "product.cost_changed",
        "campaign.metrics_updated",
        "goal.daily_review_due",
    }
)

# Playing a timeline into a goal-less store "succeeds" while every detector run
# suppresses with GOAL_NOT_AFFECTED, so no scenario can meet its definition of
# done (PRD 13.2, 25). Refuse by default; the override exists only to
# demonstrate suppression itself.
NO_ACTIVE_GOAL_DETAIL = (
    "Prepare this scenario before playback. Margvia needs an active goal to decide "
    "whether and how it may act."
)


class ScenarioError(Exception):
    """Scenario Lab operation failed; carries the HTTP status to use."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def default_scenarios_dir() -> Path:
    """``MARGVIA_SCENARIOS_DIR`` or ``<repo>/scenarios`` next to the services tree."""
    env = os.environ.get(SCENARIOS_DIR_ENV)
    if env:
        return Path(env)
    # .../services/commerce_api/margvia_commerce/domain/scenario_engine.py -> repo root
    return Path(__file__).resolve().parents[4] / "scenarios"


class ActionObserver(BaseModel):
    """Resolve a later raw event from a promotion Margvia actually executed."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["promotion_purchase", "campaign_metrics"]
    lookback_hours: float = Field(default=24.0, gt=0, le=24 * 30, allow_inf_nan=False)
    quantity: int = Field(default=1, ge=1, le=5)
    spend_days: float = Field(default=1.0, gt=0, le=31, allow_inf_nan=False)
    recipients: int = Field(default=100, ge=1)


class TimelineEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["event", "advance_day", "expect"]
    at_offset_s: float = Field(default=0.0, ge=0)
    day: int = Field(default=0, ge=0)
    endpoint: str | None = None
    arrival_profile: str | None = None
    action_observer: ActionObserver | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    note: str | None = None

    @property
    def offset_seconds(self) -> float:
        return self.day * 86_400.0 + self.at_offset_s


class ArrivalProfile(BaseModel):
    """One fixed-count conditional-Poisson arrival window."""

    model_config = ConfigDict(extra="forbid")

    day: int = Field(ge=0)
    start_offset_s: int = Field(ge=0)
    end_offset_s: int = Field(gt=0)
    hourly_rates: list[float] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_window(self) -> ArrivalProfile:
        if self.end_offset_s <= self.start_offset_s:
            raise ValueError("arrival profile end must be after start")
        covered_hours = math.ceil((self.end_offset_s - self.start_offset_s) / 3600)
        if len(self.hourly_rates) != covered_hours:
            raise ValueError("arrival profile needs one rate per covered hour")
        if any(not math.isfinite(rate) or rate < 0 for rate in self.hourly_rates):
            raise ValueError("arrival profile rates must be non-negative and finite")
        if sum(self.hourly_rates) <= 0:
            raise ValueError("arrival profile needs at least one positive rate")
        return self


_ARRIVAL_ENDPOINTS = frozenset({"/v1/orders", "/v1/sessions", "/v1/checkouts"})


class ScenarioDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    title: str
    description: str = ""
    goal_text: str = ""
    arrival_profiles: dict[str, ArrivalProfile] = Field(default_factory=dict)
    timeline: list[TimelineEntry] = Field(default_factory=list)
    time_scale: float = Field(default=1.0, gt=0)
    expected: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_arrival_profiles(self) -> ScenarioDefinition:
        for entry in self.timeline:
            if entry.arrival_profile is None:
                continue
            profile = self.arrival_profiles.get(entry.arrival_profile)
            if profile is None:
                raise ValueError(f"unknown arrival profile {entry.arrival_profile!r}")
            if entry.endpoint not in _ARRIVAL_ENDPOINTS:
                raise ValueError("arrival profiles are only valid on orders, sessions and checkouts")
            if entry.day != profile.day:
                raise ValueError(
                    f"arrival profile {entry.arrival_profile!r} belongs to day {profile.day}, "
                    f"not day {entry.day}"
                )
        return self


class SeedLoader:
    """Loads ``scenarios/seed_store/data/*.json`` into the document store.

    Historical orders, sessions and checkouts are persisted both as domain
    documents and as root events in the immutable ``events`` log (seeding is a
    direct store write; nothing is published on the bus).
    """

    def __init__(self, seed_dir: Path) -> None:
        self._dir = seed_dir
        self._time_shift = timedelta(0)
        self._day_shift = 0

    def _read(self, name: str, default: Any) -> Any:
        path = self._dir / name
        if not path.is_file():
            return default
        value = json.loads(path.read_text(encoding="utf-8"))
        return _shift_seed_times(value, self._time_shift, self._day_shift)

    async def load(
        self, platform: Platform, producer_version: str, *, configuration_only: bool = False
    ) -> dict[str, int]:
        """Load the seed store.

        ``configuration_only`` loads what Shopify has no opinion about — the
        storefront layout, segments, detector thresholds and simulation
        constants — and leaves products, inventory, the campaign history and
        the commerce history alone. That is the shape a real store needs: its
        catalog and its stock come from Shopify, but nobody in Shopify ever
        chose Margvia's materiality thresholds or its customer segments. The
        demo campaigns stay out too: their offers target demo product ids that
        no real store lists, and every campaign of the store is projected into
        what the model is shown. For the same reason the storefront keeps its
        threshold and checkout copy but none of its product references
        (``featured_ids``, ``featured_product_id``, ``product_order``): the
        planner is shown the current storefront, and a demo id there would be
        a product the merchant never listed.
        """
        if not self._dir.is_dir():
            raise ScenarioError(
                500,
                f"seed data directory not found: {self._dir}; generate it with "
                "scenarios/seed_store/generate.py or set MARGVIA_SCENARIOS_DIR",
            )
        self._time_shift = timedelta(0)
        self._day_shift = 0
        meta = self._read("seed_meta.json", {})
        seed_anchor = _parse_dt(meta.get("anchor")) if isinstance(meta, dict) else None
        if seed_anchor is not None:
            # Day-aligned: the seed's last day ends at 23:59 the day before the
            # run's day 0, and its 09:00-22:00 order hours stay real hours.
            runtime_anchor = utc_day_start(platform.clock.now())
            self._time_shift = runtime_anchor - seed_anchor
            self._day_shift = (runtime_anchor.date() - seed_anchor.date()).days

        store = platform.store
        store_id = platform.settings.store_id
        counts: dict[str, int] = {}

        if not configuration_only:
            products = self._read("products.json", [])
            for product in products:
                await store.put("products", str(product["product_id"]), dict(product))
            counts["products"] = len(products)

            inventory = self._read("inventory.json", [])
            for item in inventory:
                await store.put("inventory", str(item["sku"]), dict(item))
            counts["inventory"] = len(inventory)

            campaigns = self._read("campaigns_history.json", [])
            for campaign in campaigns:
                await store.put("campaigns", str(campaign["campaign_id"]), dict(campaign))
            counts["campaigns"] = len(campaigns)

        segments = self._read("segments.json", [])
        storefront = self._read("storefront.json", None)
        store_doc: dict[str, Any] = {
            "store_id": store_id,
            "segments": segments,
            "schema_version": 1,
        }
        if storefront is not None:
            if configuration_only:
                # The threshold and the checkout copy are Margvia's own
                # configuration; the featured products and the product order
                # name demo ids no real store lists, and the model is shown
                # the current storefront — so those arrive blank and the
                # catalog sync's products fill them through the agent's own
                # decisions.
                storefront = {
                    **storefront,
                    "featured_ids": [],
                    "featured_product_id": None,
                    "product_order": [],
                }
            store_doc["storefront"] = storefront
        detector_config = self._read("detector_config.json", None)
        if detector_config is not None:
            store_doc["detector_config"] = detector_config
        simulation_config = self._read("simulation_config.json", None)
        if simulation_config is not None:
            store_doc["simulation_config"] = simulation_config
        await store.put("stores", store_id, store_doc)
        counts["segments"] = len(segments)

        if configuration_only:
            return counts

        counts["orders"] = await self._load_history(
            platform,
            producer_version,
            "orders_60d.json",
            collection="orders",
            id_field="order_id",
            event_type="order.created",
        )
        counts["sessions"] = await self._load_history(
            platform,
            producer_version,
            "sessions_60d.json",
            collection="sessions",
            id_field="session_id",
            event_type="session.completed",
        )
        counts["checkouts"] = await self._load_history(
            platform,
            producer_version,
            "checkouts_60d.json",
            collection="checkouts",
            id_field="checkout_id",
            event_type=None,  # per-record, from the checkout status
        )
        return counts

    async def _load_history(
        self,
        platform: Platform,
        producer_version: str,
        filename: str,
        *,
        collection: str,
        id_field: str,
        event_type: str | None,
    ) -> int:
        records = self._read(filename, [])
        store = platform.store
        store_id = platform.settings.store_id
        for record in records:
            doc_id = str(record[id_field])
            await store.put(collection, doc_id, dict(record))
            occurred_at = _parse_dt(
                record.get("occurred_at")
                or record.get("completed_at")
                or record.get("started_at")
            ) or platform.clock.now()
            record_event_type = event_type
            if record_event_type is None:
                status = str(record.get("status", "started"))
                if status not in CHECKOUT_EVENT_TYPE_BY_FILE_STATUS:
                    status = "started"
                record_event_type = f"checkout.{status}"
            event = new_root_event(
                record_event_type,  # type: ignore[arg-type]
                store_id,
                [doc_id],
                {id_field: doc_id, "seed": True},
                source="seed_store",
                producer_service=PRODUCER_SERVICE,
                producer_version=producer_version,
                occurred_at=occurred_at,
            )
            await store.put("events", event.event_id, event.model_dump(mode="json"))
        return len(records)


def _parse_dt(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _shift_seed_times(value: Any, time_shift: timedelta, day_shift: int) -> Any:
    """Move committed seed timestamps to the runtime anchor, preserving all intervals."""
    if time_shift == timedelta(0) and day_shift == 0:
        return value
    if isinstance(value, list):
        return [_shift_seed_times(item, time_shift, day_shift) for item in value]
    if isinstance(value, dict):
        return {
            key: _shift_seed_times(item, time_shift, day_shift)
            for key, item in value.items()
        }
    if not isinstance(value, str):
        return value
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        parsed = datetime.fromisoformat(value)
        return (parsed + timedelta(days=day_shift)).date().isoformat()
    if "T" not in value:
        return value
    parsed = _parse_dt(value)
    return (parsed + time_shift).isoformat() if parsed is not None else value


class ScenarioEngine:
    """Owns scenario definitions, seed reset and timeline playback."""

    def __init__(
        self,
        platform: Platform,
        event_service: EventService,
        producer_version: str,
        base_dir: Path | None = None,
    ) -> None:
        self._platform = platform
        self._store = platform.store
        self._settings = platform.settings
        self._clock = platform.clock
        self._events = event_service
        self._producer_version = producer_version
        self._base_dir = base_dir or default_scenarios_dir()
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def _effective_time_scale(self, definition: ScenarioDefinition) -> float:
        """The one acceleration factor that governs a run.

        Playback pacing and the task queue used to read DIFFERENT numbers: the
        engine divided timeline offsets by the scenario's declared
        ``time_scale`` while both task-queue adapters divide their delays by
        ``settings.time_scale``. When those disagree a verification window
        lands at the wrong VIRTUAL instant, and they cannot be reconciled by
        configuration alone — the seven detector scenarios declare 4000 and
        ``weekly_autopilot`` declares 20000, so no single env value matches
        every scenario.

        So a configured acceleration wins and governs both. ``1.0`` is the
        settings default and means "no acceleration configured", in which case
        the scenario's own declared pace applies; running the Lab at literal
        real time is not a mode anyone wants (a seven-day goal would take seven
        days), so that value is free to mean "unset".
        """
        configured = self._settings.time_scale
        return configured if configured > 1.0 else definition.time_scale

    # -- discovery -----------------------------------------------------------

    def list_scenarios(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        if not self._base_dir.is_dir():
            return results
        for child in sorted(self._base_dir.iterdir()):
            definition_path = child / "scenario.json"
            if not definition_path.is_file():
                continue
            try:
                definition = self._load_definition(definition_path)
            except ScenarioError:
                logger.warning("skipping invalid scenario definition at %s", definition_path)
                continue
            results.append(
                {
                    "scenario_id": definition.scenario_id,
                    "title": definition.title,
                    "description": definition.description,
                    "goal_text": definition.goal_text,
                    # The pace this scenario would actually run at here, not the
                    # value it declares — the Lab shows this number to the operator.
                    "time_scale": self._effective_time_scale(definition),
                    "timeline_entries": len(definition.timeline),
                    "expected": definition.expected,
                }
            )
        return results

    def load_scenario(self, scenario_id: str) -> ScenarioDefinition:
        path = self._base_dir / scenario_id / "scenario.json"
        if not path.is_file():
            raise ScenarioError(404, f"scenario {scenario_id!r} does not exist")
        return self._load_definition(path)

    def _load_definition(self, path: Path) -> ScenarioDefinition:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return ScenarioDefinition.model_validate(raw)
        except (json.JSONDecodeError, ValidationError) as exc:
            raise ScenarioError(500, f"invalid scenario definition {path}: {exc}") from exc

    # -- seed -------------------------------------------------------------------

    async def load_seed(self, *, configuration_only: bool = False) -> dict[str, int]:
        """Load ``<scenarios>/seed_store/data`` from the directory this engine was built with.

        The one seed-loading path for both callers — the Lab's ``reset`` and the
        real-store ``bootstrap-configuration`` route — so a scenarios directory
        chosen at ``create_app`` time governs both, and an environment variable
        exported in the shell cannot point one of them elsewhere.
        """
        seed_dir = self._base_dir / "seed_store" / "data"
        return await SeedLoader(seed_dir).load(
            self._platform, self._producer_version, configuration_only=configuration_only
        )

    # -- controls ---------------------------------------------------------------

    async def reset(self, scenario_id: str) -> dict:
        """Clear the store, reload the seed, and open a fresh scenario run doc.

        Clearing includes any active or paused goal; the response reports it as
        ``wiped_goal`` (``None`` when there was nothing to wipe) so callers can
        tell the merchant their goal is gone and must be re-activated.
        """
        definition = self.load_scenario(scenario_id)
        with business_span("scenario.reset", {"scenario_id": scenario_id}):
            clear = getattr(self._store, "clear", None)
            if clear is None:
                raise ScenarioError(
                    409, "scenario reset requires the in-memory store (local mode)"
                )
            wiped = await self._current_goal()
            wiped_goal = (
                {
                    "goal_id": wiped.get("goal_id"),
                    "status": wiped.get("status"),
                    "source_text": wiped.get("source_text", ""),
                }
                if wiped
                else None
            )
            for task in self._tasks.values():
                task.cancel()
            self._tasks.clear()
            clear()
            counts = await self.load_seed()
            run_id = new_id("scn")
            # Day 0 opens at 08:00 UTC of today, whatever the wall clock reads
            # at reset: offsets count from opening (see module docstring).
            now = business_day_open(self._clock.now())
            offsets = [entry.offset_seconds for entry in definition.timeline]
            last_offset = offsets[-1] if offsets else 0.0
            # The intended day count is the number of advance_day entries: a
            # closing entry seconds past the final day boundary (weekly_autopilot's
            # last report) must not add a phantom day to "Day N of M".
            advance_days = sum(
                1 for entry in definition.timeline if entry.kind == "advance_day"
            )
            total_days = advance_days or max(1, -(-int(last_offset) // 86_400))
            run_doc = {
                "scenario_run_id": run_id,
                "scenario_id": scenario_id,
                "store_id": self._settings.store_id,
                "status": "ready",
                "current_index": 0,
                "total_entries": len(definition.timeline),
                "injected_events": [],
                "notes": [],
                "errors": [],
                "virtual_day": 0,
                "virtual_start": now.isoformat(),
                # Business-clock bookkeeping (margvia_domain.business_clock):
                # the virtual instant we are at, the next entry's instant (the
                # interpolation cap), the timeline's end, and the REAL instant
                # at which virtual_now was current.
                "virtual_now": now.isoformat(),
                "next_virtual_at": (
                    (now + timedelta(seconds=offsets[0])).isoformat() if offsets else None
                ),
                "virtual_end_at": (now + timedelta(seconds=last_offset)).isoformat(),
                "total_virtual_days": total_days,
                "clock_anchor_at": now.isoformat(),
                "started_at": None,
                "completed_at": None,
                # Persisted so the business clock interpolates virtual "now" at
                # exactly the pace playback injects at (margvia_domain.business_clock).
                "time_scale": self._effective_time_scale(definition),
                "seed_counts": counts,
            }
            await self._store.put(SCENARIO_RUNS, run_id, run_doc)
            stored = await self._store.get(SCENARIO_RUNS, run_id) or run_doc
            # Response-only metadata: the persisted run doc stays clean.
            return {**stored, "wiped_goal": wiped_goal}

    async def run(self, scenario_id: str, *, allow_without_goal: bool = False) -> dict:
        """Start (or resume) asynchronous playback of the scenario's timeline."""
        run = await self._latest_run(scenario_id)
        if run is None:
            raise ScenarioError(409, f"scenario {scenario_id!r} has no run; reset it first")
        if run["status"] in ("running", "extended"):
            return run
        if run["status"] == "completed":
            raise ScenarioError(409, "scenario run already completed; reset to replay")
        await self._require_active_goal(allow_without_goal)
        now = self._clock.now()
        await self._store.patch(
            SCENARIO_RUNS,
            str(run["scenario_run_id"]),
            {
                "status": "running",
                "started_at": now.isoformat(),
                "clock_anchor_at": now.isoformat(),
            },
        )
        definition = self.load_scenario(scenario_id)
        run_id = str(run["scenario_run_id"])
        task = asyncio.create_task(
            self._playback(run_id, definition), name=f"margvia-scenario-{run_id}"
        )
        self._tasks[run_id] = task
        task.add_done_callback(lambda _t, rid=run_id: self._tasks.pop(rid, None))
        return await self._store.get(SCENARIO_RUNS, run_id) or run

    async def step(self, scenario_id: str, *, allow_without_goal: bool = False) -> dict:
        """Advance exactly one timeline entry (manual stepping, PRD 23 controls)."""
        run = await self._latest_run(scenario_id)
        if run is None:
            raise ScenarioError(409, f"scenario {scenario_id!r} has no run; reset it first")
        if run["status"] == "running":
            raise ScenarioError(409, "scenario run is playing automatically; pause it first")
        if run["status"] in ("completed", "extended"):
            raise ScenarioError(409, "scenario run already completed; reset to replay")
        await self._require_active_goal(allow_without_goal)
        definition = self.load_scenario(scenario_id)
        run_id = str(run["scenario_run_id"])
        await self._process_entry(run_id, definition)
        return await self._store.get(SCENARIO_RUNS, run_id) or run

    async def pause(self, scenario_id: str) -> dict:
        run = await self._latest_run(scenario_id)
        if run is None:
            raise ScenarioError(409, f"scenario {scenario_id!r} has no run; reset it first")
        run_id = str(run["scenario_run_id"])
        status = run["status"]
        if status in ("running", "ready", "extended"):
            now = self._clock.now()
            # An extension freezes back to "completed" (the play control can
            # continue it again); a timeline in progress freezes to "paused".
            fields: dict[str, Any] = {
                "status": "completed" if status == "extended" else "paused",
                "clock_anchor_at": now.isoformat(),
            }
            if status in ("running", "extended"):
                fields["virtual_now"] = business_now_from_run(run, now).isoformat()
            await self._store.patch(SCENARIO_RUNS, run_id, fields)
        return await self._store.get(SCENARIO_RUNS, run_id) or run

    async def continue_run(self, scenario_id: str) -> dict:
        """Let the business clock keep running past a completed timeline (PRD 23).

        The timeline never replays; extension just resumes the virtual clock so
        post-week activity (ad-hoc injected events) has a coherent "now".
        """
        run = await self._latest_run(scenario_id)
        if run is None:
            raise ScenarioError(409, f"scenario {scenario_id!r} has no run; reset it first")
        run_id = str(run["scenario_run_id"])
        if run["status"] == "extended":
            return await self._store.get(SCENARIO_RUNS, run_id) or run
        if run["status"] != "completed":
            raise ScenarioError(
                409,
                "scenario timeline is still in progress; the clock can only be "
                "continued after the run completes",
            )
        await self._store.patch(
            SCENARIO_RUNS,
            run_id,
            {"status": "extended", "clock_anchor_at": self._clock.now().isoformat()},
        )
        return await self._store.get(SCENARIO_RUNS, run_id) or run

    def with_clock(self, run: dict) -> dict:
        """Attach the computed business clock (response-only, never persisted)."""
        return {**run, "business_clock": compute_business_clock(run, self._clock.now())}

    async def get_run(self, run_id: str) -> dict | None:
        run = await self._store.get(SCENARIO_RUNS, run_id)
        if run is None or run.get("store_id") != self._settings.store_id:
            return None
        return run

    async def get_run_events(self, run_id: str) -> list[dict] | None:
        """Every raw event a run produced, ascending by business ``occurred_at``.

        The run doc tracks only playback-injected event ids; sandbox palette
        injections (PRD 23) never touch the run doc (its playback task patches
        it concurrently), and storefront purchases are independently committed
        shopper facts. This read path merges both kinds inside this run's
        business-time interval without relabeling either source.
        """
        run = await self.get_run(run_id)
        if run is None:
            return None
        events: list[dict] = []
        seen: set[str] = set()
        for event_id in run.get("injected_events") or []:
            event = await self._store.get("events", str(event_id))
            if event is not None and event.get("store_id") == self._settings.store_id:
                events.append(event)
                seen.add(str(event_id))
        start = datetime.fromisoformat(str(run["virtual_start"]))
        if start.tzinfo is None:
            start = start.replace(tzinfo=UTC)
        end = business_now_from_run(run, self._clock.now())

        # Single equality filter (GCP-compat: no composite index); event-type
        # and business-time checks happen in Python. Live API, storefront and
        # sandbox activity are equally part of the run story.
        for event in await self._store.query(
            "events", [("store_id", "==", self._settings.store_id)]
        ):
            event_id = str(event.get("event_id"))
            if event_id in seen:
                continue
            if event.get("event_type") not in RUN_ACTIVITY_EVENT_TYPES:
                continue
            try:
                occurred_at = datetime.fromisoformat(str(event.get("occurred_at")))
            except ValueError:
                continue
            if occurred_at.tzinfo is None:
                occurred_at = occurred_at.replace(tzinfo=UTC)
            if start <= occurred_at <= end:
                events.append(event)
                seen.add(event_id)
        events.sort(key=lambda event: str(event.get("occurred_at") or ""))
        return events

    async def wait(self, run_id: str) -> None:
        """Await background playback (test helper; no-op when nothing is running)."""
        task = self._tasks.get(run_id)
        if task is not None:
            await asyncio.shield(asyncio.gather(task, return_exceptions=True))

    # -- playback ---------------------------------------------------------------

    async def _latest_run(self, scenario_id: str) -> dict | None:
        docs = await self._store.query(
            SCENARIO_RUNS,
            [("scenario_id", "==", scenario_id)],
            order_by="virtual_start",
            descending=True,
            limit=1,
        )
        return docs[0] if docs else None

    async def _current_goal(self) -> dict | None:
        """The store's active goal, else its most recently updated paused one."""
        for status in ("active", "paused"):
            docs = await self._store.query(
                GOALS,
                [("store_id", "==", self._settings.store_id), ("status", "==", status)],
                order_by="_updated_at",
                descending=True,
                limit=1,
            )
            if docs:
                return docs[0]
        return None

    async def _require_active_goal(self, allow_without_goal: bool) -> None:
        if allow_without_goal:
            return
        goal = await self._current_goal()
        if goal is None or goal.get("status") != "active":
            raise ScenarioError(409, NO_ACTIVE_GOAL_DETAIL)

    async def _playback(self, run_id: str, definition: ScenarioDefinition) -> None:
        try:
            while True:
                run = await self._store.get(SCENARIO_RUNS, run_id)
                if run is None or run["status"] != "running":
                    return
                index = int(run["current_index"])
                if index >= len(definition.timeline):
                    await self._store.patch(
                        SCENARIO_RUNS,
                        run_id,
                        {"status": "completed", "completed_at": self._clock.now().isoformat()},
                    )
                    return
                entry = definition.timeline[index]
                # Delay relative to the PREVIOUS entry's offset (stateless so a
                # paused-then-resumed run never re-waits already-elapsed time).
                previous_offset = (
                    definition.timeline[index - 1].offset_seconds if index > 0 else 0.0
                )
                delay = (
                    entry.offset_seconds - previous_offset
                ) / self._effective_time_scale(definition)
                if delay > 0:
                    await asyncio.sleep(delay)
                    refreshed = await self._store.get(SCENARIO_RUNS, run_id)
                    if refreshed is None or refreshed["status"] != "running":
                        return
                await self._process_entry(run_id, definition)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("scenario playback for run %s failed", run_id)
            await self._store.patch(SCENARIO_RUNS, run_id, {"status": "failed"})

    async def _process_entry(self, run_id: str, definition: ScenarioDefinition) -> None:
        run = await self._store.get(SCENARIO_RUNS, run_id)
        if run is None:
            return
        index = int(run["current_index"])
        entries = definition.timeline
        if index >= len(entries):
            await self._store.patch(
                SCENARIO_RUNS,
                run_id,
                {"status": "completed", "completed_at": self._clock.now().isoformat()},
            )
            return
        entry = entries[index]
        virtual_start = _parse_dt(run.get("virtual_start")) or self._clock.now()
        occurred_at = virtual_start + timedelta(seconds=entry.offset_seconds)

        clock_fields: dict[str, Any] = {
            "virtual_now": occurred_at.isoformat(),
            "next_virtual_at": (
                (
                    virtual_start + timedelta(seconds=entries[index + 1].offset_seconds)
                ).isoformat()
                if index + 1 < len(entries)
                else None
            ),
            "clock_anchor_at": self._clock.now().isoformat(),
        }
        # Make the entry instant authoritative before ingestion. Detectors,
        # tools and verification scheduling run synchronously inside the event
        # handler and read the shared business clock; patching only afterward
        # would stamp those artifacts at the previous entry (or at midnight in
        # manual-step mode).
        await self._store.patch(SCENARIO_RUNS, run_id, clock_fields)
        fields: dict[str, Any] = {"current_index": index + 1, **clock_fields}
        with business_span(
            "scenario.entry",
            {"scenario_run_id": run_id, "index": index, "kind": entry.kind},
        ):
            try:
                if entry.kind == "event":
                    result = await self._inject_event(
                        entry,
                        occurred_at,
                        scenario_id=definition.scenario_id,
                        run_id=run_id,
                    )
                    injected = list(run.get("injected_events", []))
                    if result.get("event_id"):
                        injected.append(result["event_id"])
                    fields["injected_events"] = injected
                elif entry.kind == "advance_day":
                    virtual_day = int(run.get("virtual_day", 0)) + 1
                    fields["virtual_day"] = virtual_day
                    event = await self._emit_daily_review(occurred_at, virtual_day)
                    injected = list(run.get("injected_events", []))
                    injected.append(event.event_id)
                    fields["injected_events"] = injected
                else:  # expect
                    notes = list(run.get("notes", []))
                    notes.append({"index": index, "note": entry.note or "", "expect": True})
                    fields["notes"] = notes
            except Exception as exc:
                logger.exception("scenario run %s entry %d failed", run_id, index)
                errors = list(run.get("errors", []))
                errors.append({"index": index, "error": str(exc)})
                fields["errors"] = errors

        if index + 1 >= len(entries):
            fields["status"] = "completed"
            fields["completed_at"] = self._clock.now().isoformat()
        await self._store.patch(SCENARIO_RUNS, run_id, fields)

    async def _inject_event(
        self,
        entry: TimelineEntry,
        occurred_at: datetime,
        *,
        scenario_id: str,
        run_id: str,
    ) -> dict:
        """Play one raw event through the normal ingestion handlers (PRD 23 core rule)."""
        if not entry.endpoint:
            raise ScenarioError(500, "timeline event entry is missing 'endpoint'")
        payload = dict(entry.payload)
        payload.setdefault("occurred_at", occurred_at.isoformat())
        source_context = dict(payload.get("source_context") or {})
        source_context.update(
            {
                "scenario": True,
                "scenario_id": scenario_id,
                "scenario_run_id": run_id,
                "scenario_day": entry.day + 1,
            }
        )
        payload["source_context"] = source_context
        endpoint = entry.endpoint

        if entry.action_observer is not None:
            resolved = await self._resolve_observed_event(
                entry.action_observer,
                endpoint=endpoint,
                payload=payload,
                occurred_at=occurred_at,
            )
            if resolved is None:
                return {"event_id": None, "deduplicated": False, "skipped": True}
            endpoint, payload = resolved

        if endpoint == "/v1/orders":
            return await self._events.ingest_order(OrderIn.model_validate(payload))
        if endpoint == "/v1/inventory/adjustments":
            return await self._events.ingest_inventory_adjustment(
                InventoryAdjustmentIn.model_validate(payload)
            )
        if endpoint == "/v1/inventory/inbound":
            return await self._events.ingest_inventory_inbound(
                InventoryInboundIn.model_validate(payload)
            )
        if endpoint == "/v1/sessions":
            return await self._events.ingest_session(SessionIn.model_validate(payload))
        if endpoint == "/v1/checkouts":
            return await self._events.ingest_checkout(CheckoutIn.model_validate(payload))
        cost_match = _COST_PATH.match(endpoint)
        if cost_match:
            return await self._events.ingest_cost_change(
                cost_match.group("product_id"), CostChangeIn.model_validate(payload)
            )
        campaign_match = _CAMPAIGN_PATH.match(endpoint)
        if campaign_match:
            return await self._events.ingest_campaign_metrics(
                campaign_match.group("campaign_id"),
                CampaignMetricsIn.model_validate(payload),
            )
        raise ScenarioError(500, f"unsupported scenario endpoint {endpoint!r}")

    async def _resolve_observed_event(
        self,
        observer: ActionObserver,
        *,
        endpoint: str,
        payload: dict[str, Any],
        occurred_at: datetime,
    ) -> tuple[str, dict[str, Any]] | None:
        tools = (
            {"create_campaign"}
            if observer.kind == "campaign_metrics"
            else {
                "create_campaign",
                "create_bundle",
                "update_product_discount",
                "update_product_price",
            }
        )
        action = await self._latest_observed_action(
            tools,
            occurred_at=occurred_at,
            lookback_hours=observer.lookback_hours,
        )
        if action is None:
            return None
        if observer.kind == "campaign_metrics":
            return await self._observed_campaign_metrics(
                action,
                endpoint=endpoint,
                payload=payload,
                observer=observer,
            )
        return await self._observed_promotion_purchase(
            action,
            endpoint=endpoint,
            payload=payload,
            observer=observer,
        )

    async def _latest_observed_action(
        self,
        tools: set[str],
        *,
        occurred_at: datetime,
        lookback_hours: float,
    ) -> dict[str, Any] | None:
        goal = await self._current_goal()
        if goal is None or goal.get("status") != "active":
            return None
        rows = await self._store.query(ACTIONS, [("goal_id", "==", goal["goal_id"])])
        earliest = occurred_at - timedelta(hours=lookback_hours)
        priority = {
            "update_product_price": 1,
            "update_product_discount": 2,
            "create_bundle": 3,
            "create_campaign": 4,
        }
        reversed_action_ids = {
            str((row.get("parameters") or {}).get("action_id"))
            for row in rows
            if row.get("tool") == "rollback_action"
            and row.get("status") == "SUCCESS"
            and (
                (_parse_dt(row.get("business_started_at")) or _parse_dt(row.get("started_at")))
                or occurred_at
            )
            <= occurred_at
        }
        candidates: list[tuple[datetime, int, str, dict[str, Any]]] = []
        for row in rows:
            tool = str(row.get("tool") or "")
            if tool not in tools or str(row.get("status") or "") != "SUCCESS":
                continue
            if str(row.get("action_id") or "") in reversed_action_ids:
                continue
            stamp = _parse_dt(row.get("business_started_at")) or _parse_dt(
                row.get("started_at")
            )
            if stamp is None or stamp < earliest or stamp > occurred_at:
                continue
            candidates.append(
                (stamp, priority.get(tool, 0), str(row.get("action_id") or ""), row)
            )
        if not candidates:
            return None
        return max(candidates)[3]

    async def _observed_promotion_purchase(
        self,
        action: dict[str, Any],
        *,
        endpoint: str,
        payload: dict[str, Any],
        observer: ActionObserver,
    ) -> tuple[str, dict[str, Any]] | None:
        if endpoint != "/v1/orders":
            raise ScenarioError(500, "a promotion_purchase observer requires /v1/orders")
        tool = str(action.get("tool") or "")
        parameters = dict(action.get("parameters") or {})
        after_state = dict(action.get("after_state") or {})
        campaign_id: str | None = None
        offer_pct = 0.0
        target = ""
        if tool == "create_campaign":
            campaign_id = str(
                after_state.get("campaign_id") or parameters.get("campaign_id") or ""
            ) or None
            campaign = (
                await self._store.get(CAMPAIGNS, campaign_id) if campaign_id else None
            )
            if campaign is None or campaign.get("status") != "active":
                return None
            offer = dict(campaign.get("offer") or {})
            target = str(offer.get("product_or_bundle_id") or "")
            offer_pct = float(offer.get("offer_pct") or 0.0)
        elif tool == "create_bundle":
            target = str(after_state.get("bundle_id") or parameters.get("bundle_id") or "")
        else:
            target = str(parameters.get("sku") or "")

        items = await self._promotion_order_items(
            target,
            quantity=observer.quantity,
            offer_pct=offer_pct,
            action=action,
        )
        if not items:
            return None
        source_context = dict(payload.get("source_context") or {})
        source_context.update(
            {
                "promotion_action_id": str(action.get("action_id") or ""),
                "promotion_tool": tool,
                "promotion_decision_id": str(
                    action.get("incident_id") or action.get("workflow_run_id") or ""
                ),
            }
        )
        payload.update(
            {
                "campaign_id": campaign_id,
                "items": items,
                "source_context": source_context,
            }
        )
        return endpoint, payload

    async def _promotion_order_items(
        self,
        target: str,
        *,
        quantity: int,
        offer_pct: float,
        action: dict[str, Any],
    ) -> list[dict[str, Any]]:
        bundle = await self._store.get(BUNDLES, target) if target else None
        if bundle is None and action.get("tool") == "create_bundle":
            bundle = dict(action.get("after_state") or {})
        if bundle and bundle.get("status") != "active":
            return []
        if bundle and bundle.get("product_skus"):
            skus = [str(sku) for sku in bundle["product_skus"]]
            items = [{"sku": sku, "quantity": quantity} for sku in skus]
            gross = 0.0
            for sku in skus:
                product = await self._product_by_target(sku)
                if product is None:
                    return []
                gross += (
                    float(product["price"])
                    * (1.0 - float(product.get("discount_pct", 0.0) or 0.0))
                    * quantity
                )
            bundle_price = float(bundle.get("bundle_price") or gross / quantity)
            charged = bundle_price * quantity * (1.0 - offer_pct)
            items[-1]["item_discount"] = round(max(0.0, gross - charged), 2)
            return items

        product = await self._product_by_target(target)
        if product is None or product.get("active") is False:
            return []
        effective = float(product["price"]) * (
            1.0 - float(product.get("discount_pct", 0.0) or 0.0)
        )
        return [
            {
                "sku": str(product["sku"]),
                "quantity": quantity,
                "item_discount": round(effective * quantity * offer_pct, 2),
            }
        ]

    async def _product_by_target(self, target: str) -> dict[str, Any] | None:
        product = await self._store.get(PRODUCTS, target) if target else None
        if product is not None:
            return product
        rows = await self._store.query(
            PRODUCTS,
            [("store_id", "==", self._settings.store_id), ("sku", "==", target)],
            limit=1,
        )
        return rows[0] if rows else None

    async def _observed_campaign_metrics(
        self,
        action: dict[str, Any],
        *,
        endpoint: str,
        payload: dict[str, Any],
        observer: ActionObserver,
    ) -> tuple[str, dict[str, Any]] | None:
        if endpoint != "/v1/campaigns/{observed_campaign_id}/metrics":
            raise ScenarioError(
                500,
                "a campaign_metrics observer requires "
                "/v1/campaigns/{observed_campaign_id}/metrics",
            )
        parameters = dict(action.get("parameters") or {})
        after_state = dict(action.get("after_state") or {})
        campaign_id = str(
            after_state.get("campaign_id") or parameters.get("campaign_id") or ""
        )
        campaign = await self._store.get(CAMPAIGNS, campaign_id) if campaign_id else None
        if campaign is None or campaign.get("status") != "active":
            return None
        orders = await self._store.query(
            ORDERS, [("store_id", "==", self._settings.store_id)]
        )
        attributed = [
            order
            for order in orders
            if order.get("status") != "cancelled" and order.get("campaign_id") == campaign_id
        ]
        revenue = round(
            sum(
                float(item.get("unit_price") or 0.0) * int(item.get("quantity") or 0)
                - float(item.get("item_discount") or 0.0)
                for order in attributed
                for item in order.get("items") or []
            ),
            2,
        )
        offer = dict(campaign.get("offer") or {})
        daily_budget = float(offer.get("daily_budget") or campaign.get("budget") or 0.0)
        payload.update(
            {
                "spend": round(
                    float(campaign.get("spend") or 0.0)
                    + daily_budget * observer.spend_days,
                    2,
                ),
                "attributable_revenue": revenue,
                "recipients": observer.recipients,
                "conversions": len(attributed),
            }
        )
        source_context = dict(payload.get("source_context") or {})
        source_context.update(
            {
                "promotion_action_id": str(action.get("action_id") or ""),
                "promotion_tool": "create_campaign",
            }
        )
        payload["source_context"] = source_context
        return endpoint.replace("{observed_campaign_id}", campaign_id), payload

    async def _emit_daily_review(self, occurred_at: datetime, virtual_day: int):
        """Emit the ``goal.daily_review_due`` root event (scheduler-equivalent).

        Same emission path as the Cloud Scheduler's
        ``POST /internal/reviews/daily-due`` route — one helper on the
        EventService keeps the event shape and causality fields identical.
        """
        event = await self._events.emit_daily_review_due(
            occurred_at=occurred_at, source="scenario_lab", virtual_day=virtual_day
        )
        assert event is not None  # the engine never requires an active goal here
        return event
