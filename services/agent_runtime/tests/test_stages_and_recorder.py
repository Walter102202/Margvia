"""Stage specs (template metadata), seed derivation, and recorder guarantees."""

import hashlib
from decimal import Decimal

import httpx
import pytest
from margvia_agents.agents import (
    action_planner,
    commerce_director,
    incident_directive_compiler,
    objective_compiler,
    risk_auditor,
    verifier_summary,
)
from margvia_agents.agents.schemas import Diagnosis, PlannedPlan, PlannedVerification
from margvia_agents.runner import BoundedRunEngine
from margvia_platform.ports import Platform
from pydantic import ValidationError

from .conftest import AUTH, signal_trigger_payload

ALL_STAGES = [
    objective_compiler,
    commerce_director,
    incident_directive_compiler,
    action_planner,
    risk_auditor,
    verifier_summary,
]


def test_every_stage_embeds_its_marker_line() -> None:
    for module in ALL_STAGES:
        assert module.INSTRUCTION.startswith(f"MARGVIA_STAGE: {module.STAGE_NAME}\n")


def test_template_hash_is_sha256_of_the_instruction() -> None:
    for module in ALL_STAGES:
        expected = hashlib.sha256(module.INSTRUCTION.encode("utf-8")).hexdigest()
        assert module.PROMPT_TEMPLATE_HASH == expected
        spec = module.spec()
        assert spec.prompt_template_hash == expected
        assert spec.prompt_template_id == module.PROMPT_TEMPLATE_ID
        assert spec.prompt_template_version == module.PROMPT_TEMPLATE_VERSION
        assert spec.name == module.STAGE_NAME


def test_stage_names_are_distinct_and_versioned() -> None:
    names = [module.STAGE_NAME for module in ALL_STAGES]
    template_ids = [module.PROMPT_TEMPLATE_ID for module in ALL_STAGES]
    assert len(set(names)) == len(names) == 6
    assert len(set(template_ids)) == len(template_ids) == 6


def test_output_schemas_are_strict() -> None:
    with pytest.raises(ValidationError):
        Diagnosis.model_validate({"summary": "x", "urgency": "high", "extra_field": 1})
    with pytest.raises(ValidationError):
        PlannedPlan.model_validate(
            {
                "key": "too-long",
                "hypothesis": "h",
                "steps": [
                    {"step": index, "tool": "pause_bundle", "parameters": {}}
                    for index in range(1, 5)  # 4 steps > MAX 3
                ],
                "verification": {
                    "primary_metric": "m",
                    "expected_direction": "increase",
                    "success_threshold": 0.0,
                    "window_type": "hours",
                    "window_value": 1,
                },
            }
        )


def test_planned_verification_rejects_unobservable_metric() -> None:
    """PRD 15.3: an unsupported metric must fail validation into the repair retry.

    ``verifier.read_metric`` returns ``None`` for anything else, which becomes
    INCONCLUSIVE twice and terminally FAILS the incident even though the action
    succeeded.
    """
    base = {
        "expected_direction": "increase",
        "success_threshold": 0.0,
        "window_type": "hours",
        "window_value": 1,
    }
    for metric in (
        "conversion_rate",
        "checkout_completion_rate",
        "gross_margin_pct",
        "net_revenue",
        "campaign_incremental_profit",
        "stockout_probability",
        "days_of_supply",
    ):
        assert PlannedVerification.model_validate({**base, "primary_metric": metric})
    for metric in ("attach_rate", "average_order_value", "sell_through", ""):
        with pytest.raises(ValidationError):
            PlannedVerification.model_validate({**base, "primary_metric": metric})


def test_seed_derivation_is_deterministic_per_run_id() -> None:
    assert BoundedRunEngine.derive_seed("run_abc") == BoundedRunEngine.derive_seed("run_abc")
    assert BoundedRunEngine.derive_seed("run_abc") != BoundedRunEngine.derive_seed("run_xyz")


def test_executable_plan_strips_policy_only_price_keys() -> None:
    from margvia_domain import CandidatePlan

    plan = CandidatePlan.model_validate(
        {
            "plan_id": "plan_x",
            "incident_id": "inc_x",
            "hypothesis": "h",
            "steps": [
                {
                    "step": 1,
                    "tool": "update_product_price",
                    "parameters": {"sku": "S", "old_price": 10.0, "new_price": 10.5},
                },
                {"step": 2, "tool": "pause_bundle", "parameters": {"bundle_id": "b"}},
            ],
            "verification": {
                "primary_metric": "net_revenue",
                "expected_direction": "increase",
                "success_threshold": 0.0,
                "window_type": "days",
                "window_value": 1,
            },
        }
    )
    executable = BoundedRunEngine.executable_plan(plan)
    assert executable.steps[0].parameters == {"sku": "S", "new_price": 10.5}
    assert executable.steps[1].parameters == {"bundle_id": "b"}
    # The original (audited) plan keeps the policy-relevant old_price.
    assert plan.steps[0].parameters["old_price"] == 10.0


async def test_run_summary_finalized_even_when_execution_endpoint_fails(
    client: httpx.AsyncClient, platform: Platform, commerce_app, agent_app
) -> None:
    """Structural PRD 15.5: the finally block finalizes the summary on failure."""
    # Break the commerce endpoint: replace the route handler with a 500.
    from fastapi.responses import JSONResponse

    async def broken(request):  # type: ignore[no-untyped-def]
        return JSONResponse(status_code=500, content={"error": "boom"})

    for route in commerce_app.router.routes:
        if getattr(route, "path", "") == "/internal/plans/execute":
            route.endpoint = broken
            route.app = None  # force re-resolution
            from fastapi.routing import request_response

            route.app = request_response(broken)

    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "FAILED"
    assert summary["errors"]
    run_doc = await platform.store.get("agent_runs", summary["workflow_run_id"])
    assert run_doc is not None
    assert run_doc["status"] == "FAILED"
    assert run_doc["completed_at"] is not None
    # Model calls made before the failure are still accounted for.
    assert run_doc["model_call_count"] == 3
    assert Decimal(run_doc["estimated_model_cost_usd"]) > 0


def test_every_stage_bounds_its_output_with_room_for_reasoning():
    """The bound must save provider credit without truncating a thinking model.

    Unbounded, LiteLLM reserves the model's entire output window against
    provider credit on every call. Bounded too tightly, a reasoning model spends
    the allowance thinking and never emits its JSON, which the graph can only
    report as FAILED_SCHEMA — and the backend this product runs on thinks.
    """
    from margvia_agents.graph import output_token_limit

    assert output_token_limit("ActionPlanner") == 16384
    assert output_token_limit("CommerceDirector") == 8192
    assert output_token_limit("a stage that does not exist") == 8192
