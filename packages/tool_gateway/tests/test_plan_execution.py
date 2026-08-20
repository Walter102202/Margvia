"""Sequential plan execution: stop on failure, reverse compensation, FAILED_PARTIAL."""

from margvia_domain.plan import CandidatePlan, PlanStep, VerificationPolicy
from margvia_platform.ports import VersionConflictError
from margvia_tools.executor import COMPENSATION_ACTOR, PlanExecutionContext

CTX = PlanExecutionContext(
    goal_id="goal_test0000001",
    workflow_run_id="run_test00000001",
    correlation_id="corr_test0000001",
    root_trigger_id="evt_root00000001",
    signal_id="sig_test00000001",
    expected_effect={"expected_incremental_revenue": 120.0},
)

VERIFICATION = VerificationPolicy(
    primary_metric="net_revenue",
    expected_direction="increase",
    success_threshold=0.05,
    window_type="hours",
    window_value=24,
)


def make_plan(steps: list[PlanStep]) -> CandidatePlan:
    return CandidatePlan(
        plan_id="plan_test0000001",
        incident_id="inc_test00000001",
        hypothesis="reprice and promote",
        steps=steps,
        verification=VERIFICATION,
    )


class FailNthWrite:
    """Store wrapper raising VersionConflictError on the Nth write to one collection.

    Both ``put`` and ``patch`` count: tools apply their mutation with ``put``
    while compensation merges the restore payload back with ``patch``.
    """

    def __init__(self, inner, collection: str, fail_on: int) -> None:
        self._inner = inner
        self._collection = collection
        self._fail_on = fail_on
        self._count = 0

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def _check(self, collection: str, doc_id: str) -> None:
        if collection == self._collection:
            self._count += 1
            if self._count == self._fail_on:
                raise VersionConflictError(f"synthetic conflict on {collection}/{doc_id}")

    async def put(self, collection, doc_id, data, *, expected_version=None):
        self._check(collection, doc_id)
        return await self._inner.put(
            collection, doc_id, data, expected_version=expected_version
        )

    async def patch(self, collection, doc_id, fields, *, expected_version=None):
        self._check(collection, doc_id)
        return await self._inner.patch(
            collection, doc_id, fields, expected_version=expected_version
        )


async def test_three_step_plan_success(gateway, platform):
    plan = make_plan(
        [
            PlanStep(step=1, tool="update_product_price",
                     parameters={"sku": "SKU-SHAMPOO", "new_price": 13.0}),
            PlanStep(step=2, tool="update_product_discount",
                     parameters={"sku": "SKU-COND", "discount_pct": 0.15}),
            PlanStep(step=3, tool="set_featured_product",
                     parameters={"product_id": "p_conditioner"}),
        ]
    )
    result = await gateway.execute_plan(plan, CTX)

    assert result.status == "SUCCESS"
    assert result.failed_step is None
    assert [r.status for r in result.step_results] == ["SUCCESS", "SUCCESS", "SUCCESS"]
    assert result.compensation_results == []
    assert len(result.action_ids) == 3
    for action_id in result.action_ids:
        record = await platform.store.get("actions", action_id)
        assert record["status"] == "SUCCESS"
        assert record["plan_id"] == plan.plan_id
        assert record["expected_effect"] == {"expected_incremental_revenue": 120.0}


async def test_step_two_failure_compensates_step_one(gateway, platform):
    plan = make_plan(
        [
            PlanStep(step=1, tool="update_product_price",
                     parameters={"sku": "SKU-SHAMPOO", "new_price": 13.0}),
            PlanStep(step=2, tool="pause_bundle",
                     parameters={"bundle_id": "bnd_paused"}),  # already paused -> FAILED
            PlanStep(step=3, tool="set_featured_product",
                     parameters={"product_id": "p_conditioner"}),
        ]
    )
    result = await gateway.execute_plan(plan, CTX)

    assert result.status == "FAILED_COMPENSATED"
    assert result.failed_step == 2
    # step 3 never ran
    assert len(result.step_results) == 2
    assert result.step_results[0].status == "SUCCESS"
    assert result.step_results[1].status == "FAILED"

    # step-1 effect was reverted
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0

    # the compensation has its own ledger record (rollback_action, gateway actor)
    assert len(result.compensation_results) == 1
    assert result.compensation_results[0].status == "SUCCESS"
    comp_record = await platform.store.get("actions", result.compensation_action_ids[0])
    assert comp_record["tool"] == "rollback_action"
    assert comp_record["actor"] == COMPENSATION_ACTOR
    assert comp_record["parameters"]["action_id"] == result.action_ids[0]
    assert comp_record["causation_ref"] == {
        "artifact_type": "action",
        "artifact_id": result.action_ids[0],
    }


async def test_compensation_failure_yields_failed_partial(platform, settings, bus):
    from margvia_tools.executor import ToolGateway

    # products writes: 1 = step-1 update (put), 2 = compensation restore (patch)
    platform.store = FailNthWrite(platform.store, "products", 2)
    gateway = ToolGateway(platform, "test-0.1.0")

    plan = make_plan(
        [
            PlanStep(step=1, tool="update_product_price",
                     parameters={"sku": "SKU-SHAMPOO", "new_price": 13.0}),
            PlanStep(step=2, tool="pause_bundle",
                     parameters={"bundle_id": "bnd_paused"}),  # FAILED
        ]
    )
    result = await gateway.execute_plan(plan, CTX)

    assert result.status == "FAILED_PARTIAL"
    assert result.failed_step == 2
    assert len(result.compensation_results) == 1
    comp = result.compensation_results[0]
    assert comp.status == "FAILED"
    assert comp.error_code == "VERSION_CONFLICT"
    # the compensation failure is recorded explicitly in the ledger
    comp_record = await platform.store.get("actions", result.compensation_action_ids[0])
    assert comp_record["status"] == "FAILED"
    assert comp_record["tool"] == "rollback_action"
    # the un-compensated effect is still visible (not silently hidden)
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 13.0


async def test_empty_plan_is_success_noop(gateway):
    plan = make_plan([])
    result = await gateway.execute_plan(plan, CTX)
    assert result.status == "SUCCESS"
    assert result.step_results == []
    assert result.action_ids == []


async def test_replayed_plan_steps_are_idempotent(gateway, platform, bus):
    plan = make_plan(
        [
            PlanStep(step=1, tool="update_product_price",
                     parameters={"sku": "SKU-SHAMPOO", "new_price": 13.0}),
        ]
    )
    first = await gateway.execute_plan(plan, CTX)
    second = await gateway.execute_plan(plan, CTX)

    assert first.step_results[0].status == "SUCCESS"
    assert second.step_results[0].status == "SKIPPED_IDEMPOTENT"
    # single effect on the product and a single ledger record for the step
    product = await platform.store.get("products", "p_shampoo")
    assert product["_version"] == 2
    assert second.action_ids == first.action_ids
