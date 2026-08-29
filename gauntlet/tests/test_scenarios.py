from types import SimpleNamespace

from gauntlet.runner import execute_scenario
from gauntlet.scenarios import _incident_with_signal, restock_loop
from gauntlet.world import CATALOG, build_catalog, wait_for_goal_ready


class FakeApi:
    async def decisions(self):
        return []

    async def incidents(self):
        return [{"incident_id": "inc_inventory"}]

    async def incident_trace(self, incident_id):
        assert incident_id == "inc_inventory"
        return {
            "timeline": [
                {
                    "artifact_type": "event",
                    "artifact_id": "evt_restock",
                    "data": {
                        "event_type": "inventory.inbound_confirmed",
                        "source": "tool_gateway",
                        "payload": {"sku": "RS-SHAMPOO", "quantity": 40},
                    },
                }
            ]
        }

    async def poll(self, predicate, **kwargs):
        return await predicate()


async def test_restock_loop_accepts_executed_restock_evidence() -> None:
    result = await restock_loop(SimpleNamespace(api=FakeApi()))

    assert result["checks"][0][1] is True
    assert result["observations"]["restock_events"] == ["evt_restock"]


class DeduplicatedApi:
    async def incidents(self):
        return []

    async def detector_runs(self, limit=400):
        return [
            {
                "detector_name": "inventory_plan_at_risk",
                "input_state_version": 11,
                "decision": "SUPPRESSED",
                "reason_code": "SEVERITY_NOT_INCREASED",
                "detector_run_id": "det_dedup",
            }
        ]

    async def poll(self, predicate, **kwargs):
        return await predicate()


async def test_rerun_accepts_post_stimulus_severity_deduplication() -> None:
    ctx = SimpleNamespace(api=DeduplicatedApi())

    evidence = await _incident_with_signal(
        ctx, "inventory_plan_at_risk", known_ids=set(), baseline=10
    )

    assert evidence["via"] == "detector_run"
    assert evidence["detector_run_id"] == "det_dedup"


class ExistingCatalogAdmin:
    def __init__(self):
        self.restored = []
        self.restored_rows = []

    async def list_products(self, first=60):
        return [
            {
                "status": "ACTIVE",
                "variants": {
                    "nodes": [
                        {
                            "id": f"variant-{sku}",
                            "sku": sku,
                            "inventoryItem": {"id": f"item-{sku}"},
                        }
                        for sku, *_rest in CATALOG
                    ]
                },
            }
        ]

    async def get_available(self, item_id):
        return 1

    async def restore_variant(self, sku, *, price, cost, active=True):
        # The rebuild returns the whole catalog row, not just its stock; the
        # double records what it was asked to restore so the test can assert
        # the price and cost travelled with the inventory.
        self.restored_rows.append((sku, price, cost, active))
        return {}

    async def set_inventory(self, item_id, quantity):
        self.restored.append((item_id, quantity))


async def test_build_catalog_restores_existing_inventory_to_the_demo_baseline() -> None:
    admin = ExistingCatalogAdmin()

    links = await build_catalog(admin, lambda message: None)

    assert set(links) == {row[0] for row in CATALOG}
    assert admin.restored == [(f"item-{sku}", stock) for sku, *_before, stock, _, _ in CATALOG]
    # Stock alone is not a baseline: the agent moves prices and statuses too, so
    # a rebuild that restored only inventory would start every later run from
    # wherever the previous one left the shelf priced.
    assert admin.restored_rows == [
        (sku, price, cost, True) for sku, _t, _pt, price, cost, *_rest in CATALOG
    ]


class GoalReadinessApi:
    async def goal_costs(self, goal_id):
        assert goal_id == "goal_ready"
        return {
            "by_run": [
                {"trigger_type": "goal_activated", "status": "SUCCESS"},
                {"trigger_type": "verification", "status": "SUCCESS"},
            ]
        }

    async def poll(self, predicate, **kwargs):
        return await predicate()


async def test_goal_readiness_waits_for_terminal_activation_run() -> None:
    ready = await wait_for_goal_ready(GoalReadinessApi(), "goal_ready")

    assert [run["status"] for run in ready["by_run"]] == ["SUCCESS", "SUCCESS"]


async def test_scenario_crash_is_retried_once(monkeypatch) -> None:
    calls = 0

    async def flaky_scenario(ctx):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionError("temporary")
        return {"name": "flaky_scenario", "stimulus": "REAL", "checks": []}

    async def no_sleep(delay):
        return None

    monkeypatch.setattr("gauntlet.runner.asyncio.sleep", no_sleep)
    result = await execute_scenario(flaky_scenario, SimpleNamespace())

    assert calls == 2
    assert result["stimulus"] == "REAL"
