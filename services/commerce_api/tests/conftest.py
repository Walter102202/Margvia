"""Fixtures for commerce API tests: in-memory platform, ASGI client, stub agent runtime."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport
from margvia_commerce.app import create_app
from margvia_platform.local.clock import SystemClock
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

STORE_ID = "demo_store"
INTERNAL_TOKEN = "test-internal-token"
SCENARIO_ID = "demo_flow"


class FixedClock:
    """Deterministic clock: a test that derives a date from "now" pins it here."""

    def __init__(self, now: datetime = datetime(2026, 8, 22, 12, 0, tzinfo=UTC)) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


class RecordingBus:
    """EventBus fake that records every publish instead of delivering it."""

    def __init__(self) -> None:
        self.published: list[tuple[str, dict, dict[str, str]]] = []

    async def publish(self, topic: str, payload: dict, attributes: dict[str, str]) -> None:
        self.published.append((topic, payload, dict(attributes)))


class RecordingTaskQueue:
    """TaskQueue fake recording durable work submitted by the commerce API."""

    def __init__(self) -> None:
        self.enqueued: list[dict[str, Any]] = []

    async def enqueue(
        self,
        queue: str,
        target_url: str,
        payload: dict,
        delay_seconds: float,
        headers: dict[str, str],
        task_name: str | None = None,
    ) -> str:
        self.enqueued.append(
            {
                "queue": queue,
                "target_url": target_url,
                "payload": payload,
                "delay_seconds": delay_seconds,
                "headers": headers,
            }
        )
        return f"task_{len(self.enqueued)}"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        # Hermetic: Settings otherwise layers the developer's .env over these
        # pins, so a contributor with real-store credentials configured
        # (MARGVIA_SHOPIFY_ENABLED=true) would see the simulated-purchase and
        # storefront suites fail on an unmodified checkout.
        _env_file=None,
        mode="local",
        store="memory",
        bus="local",
        tasks="local",
        model_backend="litellm",
        telemetry="off",
        # Pinned, not left to the default: Settings also reads the developer's
        # .env, and time_scale now paces Scenario Lab playback as well as the
        # task queues — without this the suite would run at whatever pace the
        # machine happens to be configured for. 1.0 means "no acceleration
        # configured", so scenarios keep their own declared pace.
        time_scale=1.0,
        store_id=STORE_ID,
        internal_token=INTERNAL_TOKEN,
    )


@pytest.fixture
def platform(settings: Settings) -> Platform:
    return Platform(
        settings=settings,
        store=InMemoryDocumentStore(),
        bus=RecordingBus(),
        tasks=RecordingTaskQueue(),
        clock=SystemClock(),
    )


@pytest.fixture
def agent_stub_app() -> FastAPI:
    """Stub agent runtime exposing POST /internal/compile (WF3 addendum item 5)."""
    stub = FastAPI()

    @stub.post("/internal/compile")
    async def compile_endpoint(request: Request) -> JSONResponse:
        if request.headers.get("X-Margvia-Internal") != INTERNAL_TOKEN:
            return JSONResponse(status_code=401, content={"error": "UNAUTHENTICATED"})
        body = await request.json()
        source_text = str(body.get("source_text", ""))
        if body.get("guided") is True:
            return JSONResponse(
                status_code=200,
                content={"status": "clarifying", "request": body},
            )
        if "unsupported" in source_text.lower():
            return JSONResponse(
                status_code=422,
                content={
                    "error": "UNSUPPORTED_GOAL",
                    "explanation": "Only net_revenue maximization goals are supported.",
                },
            )
        contract = make_contract(source_text=source_text, store_id=body.get("store_id"))
        return JSONResponse(status_code=200, content=contract)

    return stub


@pytest.fixture
def app(platform: Platform, agent_stub_app: FastAPI, tmp_path) -> FastAPI:
    def client_factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=ASGITransport(app=agent_stub_app), base_url="http://agent-runtime"
        )

    return create_app(
        platform,
        http_client_factory=client_factory,
        scenarios_dir=tmp_path / "scenarios",
    )


@pytest.fixture
async def client(app: FastAPI):
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://commerce") as c:
        yield c


@pytest.fixture
def internal_headers() -> dict[str, str]:
    return {"X-Margvia-Internal": INTERNAL_TOKEN}


# --- shared builders ------------------------------------------------------------------------------


def make_contract(**overrides: Any) -> dict[str, Any]:
    """Valid PRD 10.2 contract with a dynamic ~7-day horizon starting today."""
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=7)
    contract: dict[str, Any] = {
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
        "horizon": {
            "start_at": start.isoformat(),
            "end_at": end.isoformat(),
            "timezone": "UTC",
        },
        "hard_constraints": {
            "minimum_gross_margin_pct": 0.30,
            "maximum_marketing_spend": 300.0,
        },
        "risk_constraints": {
            "maximum_price_change_pct_per_action": 0.08,
            "maximum_discount_pct": 0.15,
            "maximum_stockout_probability_after_action": 0.10,
            "maximum_expected_downside": 200.0,
            "minimum_plan_confidence": 0.70,
        },
        "allowed_actions": ["update_product_price", "update_product_discount"],
        "autonomy_mode": "autonomous_within_policy",
        "status": "draft",
        "version": 1,
    }
    contract.update(overrides)
    return contract


async def seed_commerce(store: InMemoryDocumentStore) -> None:
    """Two products, their inventory and one campaign (shapes per margvia_tools common)."""
    await store.put(
        "products",
        "p_shampoo",
        {
            "product_id": "p_shampoo",
            "store_id": STORE_ID,
            "sku": "SKU-1",
            "name": "Herbal Shampoo",
            "category": "hair",
            "unit_cost": 8.0,
            "price": 20.0,
            "discount_pct": 0.0,
            "elasticity": -1.4,
            "active": True,
            "schema_version": 1,
        },
    )
    await store.put(
        "products",
        "p_soap",
        {
            "product_id": "p_soap",
            "store_id": STORE_ID,
            "sku": "SKU-2",
            "name": "Charcoal Soap",
            "category": "body",
            "unit_cost": 2.0,
            "price": 6.0,
            "discount_pct": 0.1,
            "elasticity": -1.8,
            "active": True,
            "schema_version": 1,
        },
    )
    await store.put(
        "inventory",
        "SKU-1",
        {
            "sku": "SKU-1",
            "store_id": STORE_ID,
            "on_hand": 50,
            "reserved": 5,
            "safety_stock": 10,
            "inbound": [],
            "stocked_at": None,
            "schema_version": 1,
        },
    )
    await store.put(
        "inventory",
        "SKU-2",
        {
            "sku": "SKU-2",
            "store_id": STORE_ID,
            "on_hand": 80,
            "reserved": 0,
            "safety_stock": 15,
            "inbound": [],
            "stocked_at": None,
            "schema_version": 1,
        },
    )
    await store.put(
        "campaigns",
        "cmp_1",
        {
            "campaign_id": "cmp_1",
            "store_id": STORE_ID,
            "name": "Hair Care Push",
            "segment_id": "seg_loyal",
            "status": "active",
            "budget": 50.0,
            "spend": 10.0,
            "attributable_revenue": 40.0,
            "recipients": 200,
            "conversions": 4,
            "started_at": "2026-08-18T00:00:00+00:00",
            "paused_at": None,
            "offer": {},
            "schema_version": 1,
        },
    )


# --- scenario files -------------------------------------------------------------------------------


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def scenario_files(tmp_path: Path) -> Path:
    """Fixture scenarios dir matching the app fixture's ``tmp_path / 'scenarios'``."""
    base = tmp_path / "scenarios"
    data = base / "seed_store" / "data"
    write_json(
        data / "products.json",
        [
            {
                "product_id": "p_s1",
                "store_id": STORE_ID,
                "sku": "SKU-1",
                "name": "Seed Shampoo",
                "category": "hair",
                "unit_cost": 8.0,
                "price": 20.0,
                "discount_pct": 0.0,
                "elasticity": -1.4,
                "active": True,
                "schema_version": 1,
            }
        ],
    )
    write_json(
        data / "inventory.json",
        [
            {
                "sku": "SKU-1",
                "store_id": STORE_ID,
                "on_hand": 40,
                "reserved": 0,
                "safety_stock": 10,
                "inbound": [],
                "stocked_at": None,
                "schema_version": 1,
            }
        ],
    )
    write_json(
        data / "segments.json",
        [{"segment_id": "seg_loyal", "name": "Loyal", "allowlisted": True, "size": 300}],
    )
    write_json(
        data / "storefront.json",
        {
            "featured_ids": ["p_s1"],
            "product_order": ["p_s1"],
            "featured_product_id": "p_s1",
            "free_shipping_threshold": 50.0,
            "checkout_message": "Welcome",
            "checkout_message_template_id": "default",
        },
    )
    write_json(data / "detector_config.json", {"average_order_value": 42.0})
    write_json(data / "simulation_config.json", {"seed": 20260819})
    write_json(
        data / "orders_60d.json",
        [
            {
                "order_id": "ord_hist_1",
                "store_id": STORE_ID,
                "status": "created",
                "occurred_at": "2026-07-01T10:00:00+00:00",
                "items": [
                    {
                        "sku": "SKU-1",
                        "quantity": 1,
                        "unit_price": 20.0,
                        "unit_cost": 8.0,
                        "item_discount": 0.0,
                    }
                ],
            }
        ],
    )
    write_json(
        data / "sessions_60d.json",
        [
            {
                "session_id": "ses_hist_1",
                "store_id": STORE_ID,
                "started_at": "2026-07-01T09:55:00+00:00",
                "completed_at": "2026-07-01T10:00:00+00:00",
                "converted": True,
            }
        ],
    )
    write_json(
        data / "checkouts_60d.json",
        [
            {
                "checkout_id": "chk_hist_1",
                "store_id": STORE_ID,
                "status": "completed",
                "started_at": "2026-07-01T09:58:00+00:00",
                "cart_value": 20.0,
            }
        ],
    )
    write_json(
        base / SCENARIO_ID / "scenario.json",
        {
            "scenario_id": SCENARIO_ID,
            "title": "Demo Flow",
            "description": "Order burst followed by shrinkage.",
            "goal_text": "Maximize revenue this week.",
            "time_scale": 100000,
            "timeline": [
                {
                    "kind": "event",
                    "at_offset_s": 0,
                    "endpoint": "/v1/orders",
                    "payload": {
                        "order_id": "ord_s1",
                        "items": [{"sku": "SKU-1", "quantity": 2}],
                    },
                },
                {
                    "kind": "event",
                    "at_offset_s": 5,
                    "endpoint": "/v1/inventory/adjustments",
                    "payload": {"sku": "SKU-1", "delta": -10, "reason": "shrinkage"},
                },
                {"kind": "advance_day", "day": 1},
                {"kind": "expect", "day": 1, "note": "inventory signal expected"},
            ],
            "expected": {"signal_type": "inventory_plan_at_risk"},
        },
    )
    _write_campaigns(data)
    return base


def _write_campaigns(data: Path) -> None:
    """One ended demo campaign whose offer targets a product no real store lists."""
    write_json(
        data / "campaigns_history.json",
        [
            {
                "campaign_id": "cmp_hist_demo",
                "store_id": STORE_ID,
                "name": "Spring Glow Skincare Push",
                "segment_id": "seg_loyal",
                "status": "ended",
                "budget": 60.0,
                "spend": 45.0,
                "attributable_revenue": 480.0,
                "recipients": 900,
                "conversions": 41,
                "started_at": "2026-07-10T00:00:00Z",
                "paused_at": "2026-07-17T00:00:00Z",
                "offer": {
                    "product_or_bundle_id": "prod_skin_cream",
                    "offer_pct": 0.1,
                    "daily_budget": 10.0,
                },
                "schema_version": 1,
            }
        ],
    )
