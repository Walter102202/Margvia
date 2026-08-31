"""Fixtures for agent_runtime tests.

Everything runs in-process: an in-memory platform, the real agent_runtime ASGI
app driven through ``httpx.ASGITransport``, and a stub commerce_api ASGI app
that implements the WF3 addendum item 2 contract (``/internal/plans/execute``,
``/internal/actions/rollback``) using the REAL ``margvia_tools.ToolGateway`` so
tool calls produce genuine action-ledger records for traceability assertions.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from margvia_agents.app import _assemble_app
from margvia_agents.llm.fake import FakeGeminiLlm
from margvia_commerce.domain.goal_amendment_service import (
    GoalAmendmentConflictError,
    GoalAmendmentService,
    ProposeGoalAmendment,
)
from margvia_domain.plan import CandidatePlan
from margvia_platform.local.clock import SystemClock
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings
from margvia_tools.executor import PlanExecutionContext, ToolGateway

STORE_ID = "demo_store"
GOAL_ID = "goal_demo_000001"
SIGNAL_ID = "sig_conv00000001"
INCIDENT_ID = "inc_conv00000001"
CORRELATION_ID = "corr_test0000001"
ROOT_TRIGGER_ID = "evt_root00000001"

AUTH = {"X-Margvia-Internal": "local-dev-token"}


class RecordingBus:
    """EventBus fake recording every publish (the gateway stub publishes events)."""

    def __init__(self) -> None:
        self.published: list[tuple[str, dict, dict[str, str]]] = []

    async def publish(self, topic: str, payload: dict, attributes: dict[str, str]) -> None:
        self.published.append((topic, payload, dict(attributes)))


class RecordingTaskQueue:
    """TaskQueue fake recording every enqueue (no background delivery in tests)."""

    def __init__(self) -> None:
        self.tasks: list[dict[str, Any]] = []
        self.task_names: set[str] = set()

    async def enqueue(
        self,
        queue: str,
        target_url: str,
        payload: dict,
        delay_seconds: float,
        headers: dict[str, str],
        task_name: str | None = None,
    ) -> str:
        if task_name is not None and task_name in self.task_names:
            return task_name
        if task_name is not None:
            self.task_names.add(task_name)
        record = {
            "queue": queue,
            "target_url": target_url,
            "payload": payload,
            "delay_seconds": delay_seconds,
            "headers": dict(headers),
            "task_name": task_name,
        }
        self.tasks.append(record)
        return task_name or f"task_{len(self.tasks)}"


def now() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime) -> str:
    return dt.isoformat()


def seed_documents() -> dict[str, dict[str, dict[str, Any]]]:
    """Deterministic seed: healthy inventory, degraded conversion, one campaign."""
    start = now() - timedelta(days=1)
    end = now() + timedelta(days=6)
    products = {
        "p_shampoo": {
            "product_id": "p_shampoo",
            "store_id": STORE_ID,
            "sku": "SKU-SHAMPOO",
            "name": "Herbal Shampoo",
            "category": "hair",
            "unit_cost": 6.0,
            "price": 15.0,
            "discount_pct": 0.0,
            "elasticity": -1.4,
            "active": True,
            "schema_version": 1,
        },
        "p_conditioner": {
            "product_id": "p_conditioner",
            "store_id": STORE_ID,
            "sku": "SKU-COND",
            "name": "Silk Conditioner",
            "category": "hair",
            "unit_cost": 5.0,
            "price": 14.0,
            "discount_pct": 0.1,
            "elasticity": -1.2,
            "active": True,
            "schema_version": 1,
        },
        "p_soap": {
            "product_id": "p_soap",
            "store_id": STORE_ID,
            "sku": "SKU-SOAP",
            "name": "Charcoal Soap",
            "category": "body",
            "unit_cost": 2.0,
            "price": 6.0,
            "discount_pct": 0.0,
            "elasticity": -1.8,
            "active": True,
            "schema_version": 1,
        },
    }
    inventory = {
        "SKU-SHAMPOO": {
            "sku": "SKU-SHAMPOO",
            "store_id": STORE_ID,
            "on_hand": 100,
            "reserved": 5,
            "safety_stock": 5,
            "inbound": [],
            "stocked_at": None,
            "schema_version": 1,
        },
        "SKU-COND": {
            "sku": "SKU-COND",
            "store_id": STORE_ID,
            "on_hand": 200,
            "reserved": 0,
            "safety_stock": 5,
            "inbound": [],
            "stocked_at": None,
            "schema_version": 1,
        },
        "SKU-SOAP": {
            "sku": "SKU-SOAP",
            "store_id": STORE_ID,
            "on_hand": 500,
            "reserved": 0,
            "safety_stock": 0,
            "inbound": [],
            "stocked_at": None,
            "schema_version": 1,
        },
    }
    bundles = {
        "bnd_hairduo": {
            "bundle_id": "bnd_hairduo",
            "store_id": STORE_ID,
            "name": "Hair Duo",
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
            "bundle_price": 25.0,
            "status": "active",
            "created_at": None,
            "schema_version": 1,
        },
    }
    campaigns = {
        "cmp_loyal": {
            "campaign_id": "cmp_loyal",
            "store_id": STORE_ID,
            "name": "Loyalty push",
            "segment_id": "seg_loyal",
            "status": "active",
            "budget": 50.0,
            "spend": 40.0,
            "attributable_revenue": 30.0,
            "recipients": 150,
            "conversions": 2,
            "started_at": None,
            "paused_at": None,
            "offer": {},
            "schema_version": 1,
        },
    }
    stores = {
        STORE_ID: {
            "store_id": STORE_ID,
            "storefront": {
                "featured_ids": ["p_shampoo"],
                "product_order": ["p_shampoo", "p_conditioner", "p_soap"],
                "featured_product_id": "p_shampoo",
                "free_shipping_threshold": 50.0,
                "checkout_message": "",
                "checkout_message_template_id": None,
            },
            "shipping_threshold_range": {"min": 0.0, "max": 200.0},
            "approved_checkout_templates": ["free_shipping_nudge", "reassurance"],
            "segments": [
                {"segment_id": "seg_loyal", "name": "Loyal", "allowlisted": True, "size": 500},
            ],
            "detector_config": {},
            "simulation_config": {
                "bundles": {
                    "bnd_hairduo": {
                        "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
                        "bundle_price": 25.0,
                        "attach_rate_per_day": 1.5,
                        "active": True,
                    }
                },
                "current_free_shipping_threshold": 50.0,
            },
            "schema_version": 1,
        },
    }
    goals = {
        GOAL_ID: {
            "goal_id": GOAL_ID,
            "store_id": STORE_ID,
            "source_text": (
                "Maximize revenue this week while maintaining gross margin above 30%, "
                "spending no more than $300 on marketing, and avoiding stockouts."
            ),
            "objective": {
                "metric": "net_revenue",
                "direction": "maximize",
                "target_value": None,
                "comparison_baseline": "forecast_no_action",
            },
            "horizon": {"start_at": iso(start), "end_at": iso(end), "timezone": "UTC"},
            "hard_constraints": {
                "minimum_gross_margin_pct": 0.30,
                "maximum_marketing_spend": 300.0,
            },
            "risk_constraints": {
                "maximum_price_change_pct_per_action": 0.08,
                "maximum_discount_pct": 0.14,
                "maximum_stockout_probability_after_action": 0.30,
                "maximum_expected_downside": 200.0,
                "minimum_plan_confidence": 0.60,
            },
            "allowed_actions": [
                "update_product_price",
                "update_product_discount",
                "create_bundle",
                "pause_bundle",
                "replace_bundle_product",
                "reorder_storefront",
                "set_featured_product",
                "create_campaign",
                "pause_campaign",
                "update_free_shipping_threshold",
                "update_checkout_message",
            ],
            "autonomy_mode": "autonomous_within_policy",
            "status": "active",
            "version": 1,
        },
    }
    snapshots = {
        f"current_{STORE_ID}": {
            "snapshot_id": "snap_current0001",
            "store_id": STORE_ID,
            "state_version": 12,
            "as_of": iso(now()),
            "rolling_7d_net_revenue": 2100.0,
            "rolling_7d_cogs": 1200.0,
            "rolling_7d_gross_margin_pct": 0.4286,
            "projected_weekly_revenue": 2100.0,
            "marketing_spend_total": 40.0,
            "sku_velocity": {
                "SKU-SHAMPOO": {"recent_daily_velocity": 2.0, "same_weekday_baseline": 2.0},
                "SKU-COND": {"recent_daily_velocity": 1.5, "same_weekday_baseline": 1.5},
                "SKU-SOAP": {"recent_daily_velocity": 3.0, "same_weekday_baseline": 3.0},
            },
            "stock": {
                "SKU-SHAMPOO": {
                    "on_hand": 100,
                    "reserved": 5,
                    "available": 95,
                    "safety_stock": 5,
                    "inbound": [],
                    "age_days": 10,
                },
                "SKU-COND": {
                    "on_hand": 200,
                    "reserved": 0,
                    "available": 200,
                    "safety_stock": 5,
                    "inbound": [],
                    "age_days": 12,
                },
                "SKU-SOAP": {
                    "on_hand": 500,
                    "reserved": 0,
                    "available": 500,
                    "safety_stock": 0,
                    "inbound": [],
                    "age_days": 30,
                },
            },
            "conversion": {
                "sessions": 400,
                "orders": 12,
                "conversion_rate": 0.03,
                "baseline_conversion_rate": 0.045,
            },
            "checkout": {
                "started": 80,
                "completed": 40,
                "completion_rate": 0.5,
                "baseline_completion_rate": 0.68,
                "abandon_reasons": {"shipping_cost": 20, "other": 5},
            },
            "campaigns": {
                "cmp_loyal": {
                    "campaign_id": "cmp_loyal",
                    "spend": 40.0,
                    "attributable_revenue": 30.0,
                    "recipients": 150,
                    "conversions": 2,
                    "conversion_rate": 0.0133,
                    "baseline_conversion_rate": 0.03,
                    "incremental_profit": -27.1,
                    "hours_active": 6.0,
                }
            },
            "extras": {},
            "schema_version": 1,
        },
    }
    signals = {
        SIGNAL_ID: {
            "signal_id": SIGNAL_ID,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "type": "conversion_drop_detected",
            "severity": "high",
            "entity_ids": ["p_shampoo"],
            "detected_at": iso(now()),
            "detector_run_id": "detector_conv0001",
            "correlation_id": CORRELATION_ID,
            "root_trigger_id": ROOT_TRIGGER_ID,
            "causation_ref": {"artifact_type": "detector_run", "artifact_id": "detector_conv0001"},
            "input_state_version": 12,
            "evidence": {
                "conversion_rate": 0.03,
                "baseline_conversion_rate": 0.045,
                "sessions": 400,
            },
            "goal_impact": {"estimated_revenue_at_risk": 300.0, "constraint_at_risk": False},
            "goal_relevance": {
                "relationship": "indirect",
                "objective_or_constraint": "objective.net_revenue",
                "explanation": "Lower conversion puts projected net revenue at risk.",
                "estimated_goal_impact": 300.0,
                "impact_calculation": {
                    "estimated_revenue_at_risk": 300.0,
                    "constraint_at_risk": False,
                },
                "action_authorized": True,
            },
            "eligible_actions": ["reorder_storefront", "set_featured_product"],
            "materiality_score": 0.8,
            "deduplication_key": "conversion_drop_detected:demo_store",
            "cooldown_until": None,
            "verification_policy": {"window_type": "sessions", "window_value": 100},
            "incident_id": INCIDENT_ID,
            "schema_version": 1,
        },
    }
    incidents = {
        INCIDENT_ID: {
            "incident_id": INCIDENT_ID,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "signal_id": SIGNAL_ID,
            "signal_type": "conversion_drop_detected",
            "severity": "high",
            "status": "OPEN",
            "priority": 4,
            "deduplication_key": "conversion_drop_detected:demo_store",
            "entity_ids": ["p_shampoo"],
            "locked_entity_ids": [],
            "replan_count": 0,
            "workflow_run_ids": [],
            "correlation_id": CORRELATION_ID,
            "root_trigger_id": ROOT_TRIGGER_ID,
            "causation_ref": {"artifact_type": "signal", "artifact_id": SIGNAL_ID},
            "evidence": {"conversion_rate": 0.03},
            "opened_at": iso(now()),
            "resolved_at": None,
            "schema_version": 1,
        },
    }
    return {
        "products": products,
        "inventory": inventory,
        "bundles": bundles,
        "campaigns": campaigns,
        "stores": stores,
        "goals": goals,
        "business_snapshots": snapshots,
        "signals": signals,
        "incidents": incidents,
    }


def build_commerce_stub(platform: Platform) -> FastAPI:
    """Stub commerce_api implementing the WF3 addendum item 2 internal contract."""
    gateway = ToolGateway(platform, "test-commerce-0.1.0")
    amendments = GoalAmendmentService(platform, "test-commerce-0.1.0")
    stub = FastAPI(title="commerce_api stub")

    def _authorized(request: Request) -> bool:
        return (
            request.headers.get("X-Margvia-Internal") == platform.settings.internal_token
        )

    @stub.post("/internal/plans/execute")
    async def execute_plan(request: Request) -> JSONResponse:
        if not _authorized(request):
            return JSONResponse(status_code=401, content={"error": "unauthorized"})
        body = await request.json()
        plan = CandidatePlan.model_validate(body["plan"])
        ctx = PlanExecutionContext(**body["context"])
        result = await gateway.execute_plan(plan, ctx)
        return JSONResponse(status_code=200, content=dataclasses.asdict(result))

    @stub.post("/internal/goals/{goal_id}/amendments")
    async def propose_amendment(goal_id: str, request: Request) -> JSONResponse:
        if not _authorized(request):
            return JSONResponse(status_code=401, content={"error": "unauthorized"})
        try:
            result = await amendments.propose(
                goal_id, ProposeGoalAmendment.model_validate(await request.json())
            )
        except GoalAmendmentConflictError as exc:
            return JSONResponse(
                status_code=409,
                content={"detail": {"code": exc.code, "message": str(exc)}},
            )
        return JSONResponse(status_code=200, content=result)

    @stub.post("/internal/actions/rollback")
    async def rollback(request: Request) -> JSONResponse:
        if not _authorized(request):
            return JSONResponse(status_code=401, content={"error": "unauthorized"})
        body = await request.json()
        result = await gateway.rollback_action(
            body["action_id"],
            requested_by=body["requested_by"],
            workflow_run_id=body.get("workflow_run_id"),
        )
        return JSONResponse(status_code=200, content=dataclasses.asdict(result))

    return stub


class MultiAppTransport(httpx.AsyncBaseTransport):
    """Routes outgoing HTTP by host:port to in-process ASGI apps."""

    def __init__(self) -> None:
        self.routes: dict[str, httpx.ASGITransport] = {}

    def mount(self, base_url: str, app: Any) -> None:
        url = httpx.URL(base_url)
        self.routes[f"{url.host}:{url.port or 80}"] = httpx.ASGITransport(app=app)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.url.host}:{request.url.port or 80}"
        transport = self.routes.get(key)
        if transport is None:
            raise RuntimeError(f"no in-process app mounted for {key}")
        return await transport.handle_async_request(request)

    async def aclose(self) -> None:  # transports are shared; never actually close
        return None


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, store_id=STORE_ID, telemetry="off")


@pytest.fixture
def bus() -> RecordingBus:
    return RecordingBus()


@pytest.fixture
def task_queue() -> RecordingTaskQueue:
    return RecordingTaskQueue()


@pytest.fixture
async def platform(
    settings: Settings, bus: RecordingBus, task_queue: RecordingTaskQueue
) -> Platform:
    store = InMemoryDocumentStore()
    for collection, docs in seed_documents().items():
        for doc_id, doc in docs.items():
            await store.put(collection, doc_id, doc)
    return Platform(
        settings=settings, store=store, bus=bus, tasks=task_queue, clock=SystemClock()
    )


@pytest.fixture
def transport(platform: Platform) -> MultiAppTransport:
    return MultiAppTransport()


@pytest.fixture
def commerce_app(platform: Platform, transport: MultiAppTransport) -> FastAPI:
    stub = build_commerce_stub(platform)
    transport.mount(platform.settings.commerce_api_url, stub)
    return stub


@pytest.fixture
def agent_app(
    platform: Platform, transport: MultiAppTransport, commerce_app: FastAPI
) -> FastAPI:
    def client_factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport)

    app = _assemble_app(
        platform,
        FakeGeminiLlm(),
        http_client_factory=client_factory,
    )
    transport.mount(platform.settings.agent_runtime_url, app)
    return app


@pytest.fixture
async def client(agent_app: FastAPI, platform: Platform) -> httpx.AsyncClient:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=agent_app),
        base_url=platform.settings.agent_runtime_url,
    ) as http_client:
        yield http_client


def signal_trigger_payload() -> dict[str, Any]:
    """WF3 addendum item 1 business-signals payload for the seeded signal."""
    return {
        "trigger_type": "signal",
        "store_id": STORE_ID,
        "goal_id": GOAL_ID,
        "signal_id": SIGNAL_ID,
        "incident_id": INCIDENT_ID,
        "correlation_id": CORRELATION_ID,
        "root_trigger_id": ROOT_TRIGGER_ID,
        "occurred_at": iso(now()),
    }
