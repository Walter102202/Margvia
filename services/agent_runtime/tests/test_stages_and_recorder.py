"""Stage specs (template metadata), seed derivation, and recorder guarantees."""

import hashlib
from copy import deepcopy
from decimal import Decimal

import httpx
import pytest
from google.adk.sessions import InMemorySessionService
from google.genai import _transformers
from google.genai.types import Schema
from margvia_agents.agents import (
    action_planner,
    commerce_director,
    incident_directive_compiler,
    morning_brief,
    objective_compiler,
    risk_auditor,
    verifier_summary,
)
from margvia_agents.agents.schemas import (
    CompiledHardConstraints,
    CompiledRiskConstraints,
    Diagnosis,
    PlannedPlan,
    PlannedVerification,
)
from margvia_agents.graph import StageInvoker
from margvia_agents.llm.fake import FakeGeminiLlm
from margvia_agents.recorder import RunRecorder
from margvia_agents.runner import BoundedRunEngine
from margvia_platform.ports import Platform
from pydantic import BaseModel, ValidationError

from .conftest import AUTH, signal_trigger_payload

ALL_STAGES = [
    objective_compiler,
    commerce_director,
    incident_directive_compiler,
    action_planner,
    risk_auditor,
    verifier_summary,
]

ADK_OUTPUT_SCHEMA_STAGES = [*ALL_STAGES, morning_brief]


def _assert_vertex_any_of_shape(node) -> None:  # noqa: ANN001
    if isinstance(node, list):
        for item in node:
            _assert_vertex_any_of_shape(item)
        return
    if not isinstance(node, dict):
        return
    if "anyOf" in node:
        assert set(node) == {"anyOf"}
    for value in node.values():
        _assert_vertex_any_of_shape(value)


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


@pytest.mark.parametrize(
    "stage_module",
    ADK_OUTPUT_SCHEMA_STAGES,
    ids=lambda module: module.STAGE_NAME,
)
def test_every_adk_output_schema_crosses_google_genai_schema_boundary(stage_module) -> None:
    """Every provider schema must survive google-genai's real conversion boundary."""
    invoker = StageInvoker(FakeGeminiLlm(), InMemorySessionService())
    runner = invoker._build_runner(stage_module.spec())
    provider_schema = runner.agent.output_schema
    if isinstance(provider_schema, type) and issubclass(provider_schema, BaseModel):
        schema = provider_schema.model_json_schema()
    else:
        schema = deepcopy(provider_schema)

    _transformers.process_schema(schema, None)
    Schema.model_validate(schema)
    _assert_vertex_any_of_shape(schema)


def test_action_planner_provider_schema_exposes_typed_tool_parameters() -> None:
    """Vertex must be able to generate the required payload for every tool step."""
    invoker = StageInvoker(FakeGeminiLlm(), InMemorySessionService())
    schema = deepcopy(invoker._build_runner(action_planner.spec()).agent.output_schema)
    _transformers.process_schema(schema, None)

    steps = schema["properties"]["plans"]["items"]["properties"]["steps"]
    assert "maxItems" not in steps
    planned_step = steps["items"]
    assert "parameters" in planned_step["required"]
    parameters = planned_step["properties"]["parameters"]
    assert set(parameters) == {"anyOf"}
    alternatives = parameters["anyOf"]
    assert {alternative["title"] for alternative in alternatives} == {
        "CreateBundleParams",
        "CreateCampaignParams",
        "PauseBundleParams",
        "PauseCampaignParams",
        "ReorderStorefrontParams",
        "ReplaceBundleProductParams",
        "RequestRestockParams",
        "RollbackActionParams",
        "SetFeaturedProductParams",
        "UpdateCheckoutMessageParams",
        "UpdateFreeShippingThresholdParams",
        "UpdateProductDiscountParams",
        "UpdateProductPriceParams",
        "UpdateProductStatusParams",
    }

    by_title = {alternative["title"]: alternative for alternative in alternatives}
    restock = by_title["RequestRestockParams"]
    assert restock["required"] == ["sku", "units", "lead_time_days"]
    assert set(restock["properties"]) == {"sku", "units", "lead_time_days"}

    price = by_title["UpdateProductPriceParams"]
    assert price["required"] == ["sku", "new_price"]
    assert {"old_price", "price_pct_change"} <= set(price["properties"])
    assert {"old_price", "price_pct_change"}.isdisjoint(price["required"])


def test_incident_directive_provider_schema_preserves_typed_object_unions() -> None:
    """Vertex requires anyOf to stand alone while each alternative stays typed."""
    invoker = StageInvoker(FakeGeminiLlm(), InMemorySessionService())
    schema = deepcopy(
        invoker._build_runner(incident_directive_compiler.spec()).agent.output_schema
    )
    _transformers.process_schema(schema, None)

    directive = schema["properties"]["directive"]
    assert "directive" not in schema["required"]
    assert set(directive) == {"anyOf"}
    assert {alternative["title"] for alternative in directive["anyOf"]} == {
        "AcceptAndCloseDirective",
        "AmendGoalContractDirective",
        "ExecuteActionDirective",
        "RequestExplanationDirective",
        "RequestReplanDirective",
    }

    by_title = {alternative["title"]: alternative for alternative in directive["anyOf"]}
    change = by_title["AmendGoalContractDirective"]["properties"]["change"]
    assert set(change) == {"anyOf"}
    assert {alternative["title"] for alternative in change["anyOf"]} == {
        "AddAllowedAction",
        "RemoveAllowedAction",
        "SetConstraintValue",
    }

    execute = by_title["ExecuteActionDirective"]
    assert "parameters" in execute["required"]
    assert "rollback_action" not in execute["properties"]["tool"]["enum"]
    parameters = execute["properties"]["parameters"]
    assert set(parameters) == {"anyOf"}
    assert {alternative["title"] for alternative in parameters["anyOf"]} == {
        "CreateBundleParams",
        "CreateCampaignParams",
        "PauseBundleParams",
        "PauseCampaignParams",
        "ReorderStorefrontParams",
        "ReplaceBundleProductParams",
        "RequestRestockParams",
        "SetFeaturedProductParams",
        "UpdateCheckoutMessageParams",
        "UpdateFreeShippingThresholdParams",
        "UpdateProductDiscountParams",
        "UpdateProductPriceParams",
        "UpdateProductStatusParams",
    }
    price = next(
        alternative
        for alternative in parameters["anyOf"]
        if alternative["title"] == "UpdateProductPriceParams"
    )
    assert set(price["properties"]) == {"sku", "new_price"}


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (
            CompiledHardConstraints,
            {"minimum_gross_margin_pct": 0.0, "maximum_marketing_spend": 0.0},
        ),
        (
            CompiledHardConstraints,
            {"minimum_gross_margin_pct": 1.0, "maximum_marketing_spend": 0.0},
        ),
        (
            CompiledRiskConstraints,
            {
                "maximum_price_change_pct_per_action": 0.0,
                "maximum_discount_pct": 0.1,
                "maximum_stockout_probability_after_action": 0.2,
                "maximum_expected_downside": 100.0,
                "minimum_plan_confidence": 0.6,
            },
        ),
        (
            PlannedVerification,
            {
                "primary_metric": "net_revenue",
                "expected_direction": "increase",
                "success_threshold": 0.0,
                "window_type": "hours",
                "window_value": 0.0,
            },
        ),
    ],
    ids=("zero-margin", "full-margin", "zero-price-change", "zero-window"),
)
def test_provider_schema_adaptation_does_not_relax_pydantic_bounds(model, payload) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(payload)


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


async def test_recorder_resume_reconciles_persisted_actions_without_echoes(
    platform: Platform,
) -> None:
    """A crash after the ledger write must not leave the retry's count stale."""
    run_id = "run_reconcile0001"
    initial = RunRecorder(
        platform,
        workflow_run_id=run_id,
        trigger_type="signal",
        trigger_ref="sig_reconcile",
        store_id="demo_store",
        model_name="fake-gemini",
    )
    await initial.start_or_resume()
    await platform.store.put(
        "model_calls",
        "llm_reconcile_1",
        {
            "model_call_id": "llm_reconcile_1",
            "workflow_run_id": run_id,
            "agent_stage": "ActionPlanner",
            "started_at": "2026-01-01T00:00:00+00:00",
            "usage": {"prompt_tokens": 11, "candidate_tokens": 7, "total_tokens": 18},
            "estimated_cost_usd": "0.0018",
        },
    )
    for action_id, status in (
        ("act_reconcile_1", "SUCCESS"),
        ("act_reconcile_2", "FAILED"),
        ("act_reconcile_echo", "SKIPPED_IDEMPOTENT"),
    ):
        await platform.store.put(
            "actions",
            action_id,
            {"action_id": action_id, "workflow_run_id": run_id, "status": status},
        )

    resumed = RunRecorder(
        platform,
        workflow_run_id=run_id,
        trigger_type="signal",
        trigger_ref="sig_reconcile",
        store_id="demo_store",
        model_name="fake-gemini",
    )
    await resumed.start_or_resume()

    assert resumed.summary.tool_call_count == 2
    assert resumed.summary.model_call_count == 1
    assert resumed.summary.token_totals.total_tokens == 18
    assert resumed.summary.estimated_model_cost_usd == Decimal("0.0018")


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
