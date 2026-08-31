"""Plan validity: gateway-typed params at proposal time; FAILED_SCHEMA closes incidents.

Reproduces two failures from a real-model (litellm) weekly_autopilot run:

- The planner returned ONE plan ("pause the campaign") for a
  campaign_underperforming incident; ``CandidatePlanSet`` requires >= 2, the run
  ended FAILED_SCHEMA and the incident stayed in PLANNING forever.
- A bundle_opportunity plan carried ``{"product_id": ..., "sku": ...}`` for
  set_featured_product; nothing validated step params against the gateway's
  ``PARAM_MODELS`` (``extra="forbid"``), so the plan survived simulation, policy
  and ranking and only died at execution with INVALID_PARAMETERS.
"""

import json

import httpx
import pytest
from fastapi import FastAPI
from margvia_agents.agents import action_planner
from margvia_agents.agents.schemas import CandidatePlanSet, PlannedStep
from margvia_platform.ports import Platform
from pydantic import ValidationError

from .conftest import AUTH, signal_trigger_payload

# --- prompt: the minimum-2 / always-NO_ACTION requirement is explicit ------------------------


def test_planner_prompt_v9_requires_two_plans_and_executable_tool_shapes() -> None:
    instruction = action_planner.INSTRUCTION
    assert action_planner.PROMPT_TEMPLATE_VERSION == "v9"
    # v3: the entity-scoped outcome memory (PRD 15.4) is an explicit rule.
    assert "prior_outcomes" in instruction
    assert "opposite" in instruction
    # v4: the post-rollback attribution — "environment" lifts the bar.
    assert "attribution" in instruction
    assert "post_rollback_delta" in instruction
    # The live failure mode: a single (reasonable) plan violating min_length=2.
    assert "minimum of 2 plans" in instruction
    assert "single-plan response" in instruction
    # The structural way out: always one justified NO_ACTION alternative.
    assert "When any action plan is proposed" in instruction
    assert "NO_ACTION plan" in instruction
    assert "PLUS the NO_ACTION plan" in instruction
    # The live INVALID_PARAMETERS mode: extra keys the typed params forbid.
    assert "no extra keys" in instruction
    assert "set_featured_product takes ONLY product_id" in instruction
    assert "update_free_shipping_threshold -> [threshold]" in instruction
    assert "update_checkout_message -> [template_id, message]" in instruction
    assert "request_restock -> [sku," in instruction
    assert "units, lead_time_days]" in instruction
    assert "free_shipping_nudge" in instruction
    # v6: the tool that stops the store taking orders it cannot fill.
    assert "update_product_status -> [sku, active]" in instruction
    assert "never with\n  the value the catalog already shows" in instruction
    assert "currently active and not in locked_entity_ids" in instruction
    assert "Never\n  re-pause an inactive product" in instruction
    # v8: inherited campaigns are an activation decision, and a pause is verified
    # on the margin floor — a paused campaign has no readable profit of its own.
    assert "goal_activated run" in instruction
    assert "incremental_profit" in instruction
    assert "pauses a campaign" in instruction
    assert "never on\n  campaign_incremental_profit" in instruction
    # v8: a real model can build an executable replacement campaign from the
    # safe segment projection; simulation and policy still decide whether it wins.
    assert "campaign_underperforming signal allows both pause_campaign" in instruction
    assert "include BOTH a pause-only intervention and a replacement" in instruction
    assert "product_or_bundle_id" in instruction
    assert "segment_id from segments exactly as shown" in instruction


def _campaign_plan(key: str, steps: list[dict]) -> dict:
    return {
        "key": key,
        "hypothesis": key,
        "steps": steps,
        "verification": {
            "primary_metric": "gross_margin_pct",
            "expected_direction": "increase",
            "success_threshold": 0.30,
            "window_type": "hours",
            "window_value": 4,
        },
    }


def test_planner_contract_requires_pause_and_replacement_candidates_when_possible() -> None:
    context = {
        "signal": {
            "type": "campaign_underperforming",
            "entity_ids": ["cmp_failing"],
        },
        "eligible_actions": ["pause_campaign", "create_campaign"],
        "segments": [{"segment_id": "seg_vip", "size": 20}],
        "campaigns": [
            {
                "campaign_id": "cmp_failing",
                "status": "active",
                "product_or_bundle_id": "prod_serum",
            }
        ],
    }
    pause = _campaign_plan(
        "pause",
        [{"step": 1, "tool": "pause_campaign", "parameters": {"campaign_id": "cmp_failing"}}],
    )
    no_action = _campaign_plan("hold", [])
    replacement = _campaign_plan(
        "replace",
        [
            {"step": 1, "tool": "pause_campaign", "parameters": {"campaign_id": "cmp_failing"}},
            {
                "step": 2,
                "tool": "create_campaign",
                "parameters": {
                    "segment_id": "seg_vip",
                    "product_or_bundle_id": "prod_serum",
                    "offer_pct": 0.10,
                    "daily_budget": 20.0,
                },
            },
        ],
    )
    validate = action_planner.spec(context).post_validate
    assert validate is not None

    with pytest.raises(ValueError, match="replacement campaign"):
        validate(CandidatePlanSet.model_validate({"plans": [pause, no_action]}))

    reversed_execution = _campaign_plan(
        "reversed",
        [
            {**replacement["steps"][0], "step": 2},
            {**replacement["steps"][1], "step": 1},
        ],
    )
    with pytest.raises(ValueError, match="replacement campaign"):
        validate(
            CandidatePlanSet.model_validate(
                {"plans": [pause, reversed_execution, no_action]}
            )
        )

    validate(CandidatePlanSet.model_validate({"plans": [pause, replacement, no_action]}))


def test_planner_contract_rejects_steps_outside_the_eligible_tool_set() -> None:
    action = _campaign_plan(
        "raise-price",
        [
            {
                "step": 1,
                "tool": "update_product_price",
                "parameters": {"sku": "SKU-1", "new_price": 12.0},
            }
        ],
    )
    no_action = _campaign_plan("hold", [])
    validate = action_planner.spec({"eligible_actions": []}).post_validate
    assert validate is not None

    with pytest.raises(ValueError, match="not eligible"):
        validate(CandidatePlanSet.model_validate({"plans": [action, no_action]}))


def test_inventory_deficit_without_restock_requires_a_stop_selling_candidate() -> None:
    context = {
        "signal": {
            "type": "inventory_plan_at_risk",
            "entity_ids": ["SKU-1"],
            "evidence": {
                "available_inventory": 5,
                "forecast_demand_until_goal_end": 30,
                "unserved_forecast_demand": 25,
            },
        },
        "eligible_actions": ["update_product_price", "update_product_status"],
    }
    price = _campaign_plan(
        "raise-price",
        [
            {
                "step": 1,
                "tool": "update_product_price",
                "parameters": {"sku": "SKU-1", "new_price": 12.0},
            }
        ],
    )
    stop = _campaign_plan(
        "stop-selling",
        [
            {
                "step": 1,
                "tool": "update_product_status",
                "parameters": {"sku": "SKU-1", "active": False},
            }
        ],
    )
    no_action = _campaign_plan("hold", [])
    validate = action_planner.spec(context).post_validate
    assert validate is not None

    with pytest.raises(ValueError, match="stop-selling"):
        validate(CandidatePlanSet.model_validate({"plans": [price, no_action]}))

    validate(CandidatePlanSet.model_validate({"plans": [price, stop, no_action]}))


@pytest.mark.parametrize(
    "context_override",
    [
        {"locked_entity_ids": ["SKU-1"]},
        {"catalog": [{"sku": "SKU-1", "active": False}]},
    ],
)
def test_inventory_deficit_does_not_repause_locked_or_inactive_products(
    context_override: dict,
) -> None:
    context = {
        "signal": {
            "type": "inventory_plan_at_risk",
            "entity_ids": ["SKU-1"],
            "evidence": {"unserved_forecast_demand": 25},
        },
        "eligible_actions": ["update_product_price", "update_product_status"],
        **context_override,
    }
    price = _campaign_plan(
        "raise-price",
        [
            {
                "step": 1,
                "tool": "update_product_price",
                "parameters": {"sku": "SKU-1", "new_price": 12.0},
            }
        ],
    )
    no_action = _campaign_plan("hold", [])
    validate = action_planner.spec(context).post_validate
    assert validate is not None

    validate(CandidatePlanSet.model_validate({"plans": [price, no_action]}))


# --- schema: step parameters validate against the gateway's typed models ---------------------


def _step(tool: str, parameters: dict) -> PlannedStep:
    return PlannedStep(step=1, tool=tool, parameters=parameters)


def test_step_with_extra_key_fails_like_the_gateway_would() -> None:
    # The exact live payload that reached execution and died INVALID_PARAMETERS.
    with pytest.raises(ValidationError) as err:
        _step(
            "set_featured_product",
            {"product_id": "prod_hair_shampoo", "sku": "HAIR-SHAMPOO-250"},
        )
    assert "set_featured_product" in str(err.value)
    assert "SetFeaturedProductParams" in str(err.value)


def test_step_with_wrong_shape_fails() -> None:
    # The simulator note "reorder_storefront: invalid or empty featured_ids; no
    # effect" came from this exact wrong-shaped payload.
    with pytest.raises(ValidationError):
        _step("reorder_storefront", {"product_id": "p_shampoo", "position": 1})


def test_valid_steps_pass_unchanged() -> None:
    step = _step("set_featured_product", {"product_id": "p_soap"})
    assert step.parameters == {"product_id": "p_soap"}
    step = _step("reorder_storefront", {"featured_ids": ["p_soap", "p_shampoo"]})
    assert step.parameters["featured_ids"] == ["p_soap", "p_shampoo"]


def test_policy_only_price_keys_are_tolerated() -> None:
    # The planner is INSTRUCTED to include old_price (policy gate rule 3a);
    # the runner strips it before execution, so validation must ignore it.
    step = _step(
        "update_product_price",
        {"sku": "SKU-SHAMPOO", "old_price": 15.0, "new_price": 15.75},
    )
    assert "old_price" in step.parameters


def test_unknown_tool_fails_at_proposal_time() -> None:
    # Leaving it to the policy gate never worked: the gate is downstream of
    # _materialize_candidates, whose PlanStep carries the same closed ToolName.
    # That ValidationError is not a SchemaViolationError, so the runner's generic
    # handler re-raises it (HTTP 500) and the incident stays in PLANNING forever.
    # Failing here instead earns the plan the single PRD 15.3 repair retry.
    with pytest.raises(ValidationError) as err:
        _step("not_a_registered_tool", {"anything": 1})
    assert "tool" in str(err.value)


def test_coercible_parameters_are_normalized_to_what_the_gateway_executes() -> None:
    # The gateway's models are lax: "15.75" validates and executes as 15.75.
    # The simulator's effects are strict, so keeping the string scored the step
    # as a no-op and the policy gate rejected an executable plan.
    step = _step("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": "15.75"})
    assert step.parameters["new_price"] == 15.75
    assert isinstance(step.parameters["new_price"], float)


def test_normalization_never_injects_optional_defaults() -> None:
    # A full model_dump() would add bundle_id=None, a parameter the planner never
    # proposed, into what the gateway and the console see.
    step = _step(
        "create_bundle",
        {"product_skus": ["SKU-A", "SKU-B"], "bundle_price": 20.0, "title": "Duo"},
    )
    assert "bundle_id" not in step.parameters


# --- end to end: invalid params enter the single repair retry, never execution ---------------


def _plan_set_with_bad_featured_step() -> str:
    """A well-formed CandidatePlanSet whose only flaw the gateway would reject."""
    verification = {
        "primary_metric": "net_revenue",
        "expected_direction": "increase",
        "success_threshold": 0.0,
        "window_type": "days",
        "window_value": 1,
    }
    return json.dumps(
        {
            "plans": [
                {
                    "key": "feature-anchor",
                    "hypothesis": "Featuring the anchor product raises exposure.",
                    "steps": [
                        {
                            "step": 1,
                            "tool": "set_featured_product",
                            "parameters": {"product_id": "p_soap", "sku": "SKU-SOAP"},
                        }
                    ],
                    "verification": verification,
                    "expected_effect": {},
                },
                {
                    "key": "no-action",
                    "hypothesis": "Not intervening is defensible; keep observing.",
                    "steps": [],
                    "verification": verification,
                    "expected_effect": {},
                },
            ],
            "rationale": "",
        }
    )


async def test_invalid_params_trigger_the_repair_retry_then_succeed(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI
) -> None:
    fake = agent_app.state.model
    fake.inject_response_text("ActionPlanner", _plan_set_with_bad_featured_step())

    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "SUCCESS"
    assert summary["schema_repair_count"] == 1
    calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    planner_calls = [call for call in calls if call["agent_stage"] == "ActionPlanner"]
    assert [call["status"] for call in planner_calls] == ["SCHEMA_INVALID", "SUCCESS"]
    # The repair request named the culprit so the model can correct itself.
    planner_requests = [
        request for request in fake.seen_requests if request["stage"] == "ActionPlanner"
    ]
    assert [request["repair"] for request in planner_requests] == [False, True]


async def test_persistent_invalid_params_fail_schema_and_close_the_incident(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI
) -> None:
    fake = agent_app.state.model
    fake.inject_response_text("ActionPlanner", _plan_set_with_bad_featured_step())
    fake.inject_response_text("ActionPlanner", _plan_set_with_bad_featured_step())

    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    summary = response.json()
    assert summary["status"] == "FAILED_SCHEMA"
    assert summary["tool_call_count"] == 0
    assert "set_featured_product" in summary["errors"][0]

    # The invalid plan never reached simulation/policy/selection/execution.
    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert plans == []
    actions = await platform.store.query(
        "actions", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert actions == []

    # And the incident is terminal, not a zombie PLANNING (bug A pattern).
    incident = await platform.store.get("incidents", "inc_conv00000001")
    assert incident is not None
    assert incident["status"] == "FAILED"


# --- the NO_ACTION guarantee: enforced in code, not only in the prompt -----------------------

# The prompt has always demanded it ("ALWAYS include exactly one NO_ACTION plan"), but
# CandidatePlanSet only counts plans (min_length=2), so a real provider could return two
# action plans and nothing would notice. Doing nothing stays *reachable* either way — the
# ranking selects None, meaning NO_ACTION, when no plan scores above zero — but the
# merchant-visible alternative, with the model's own reasoning for not intervening, was
# silently lost from the decision record.

_PRICE_STEP = {
    "step": 1,
    "tool": "update_product_price",
    "parameters": {"sku": "RS-SERUM", "new_price": 25.11},
}


def _inventory_context() -> dict:
    return {
        "signal": {"type": "inventory_plan_at_risk", "entity_ids": ["RS-SERUM"]},
        "eligible_actions": ["update_product_price"],
    }


def test_action_plans_without_a_no_action_alternative_are_rejected() -> None:
    validate = action_planner.spec(_inventory_context()).post_validate
    assert validate is not None
    output = CandidatePlanSet.model_validate(
        {
            "plans": [
                _campaign_plan("raise", [_PRICE_STEP]),
                _campaign_plan("raise-further", [_PRICE_STEP]),
            ]
        }
    )
    with pytest.raises(ValueError, match="NO_ACTION"):
        validate(output)


def test_action_plans_keep_their_no_action_alternative() -> None:
    validate = action_planner.spec(_inventory_context()).post_validate
    assert validate is not None
    output = CandidatePlanSet.model_validate(
        {"plans": [_campaign_plan("raise", [_PRICE_STEP]), _campaign_plan("hold", [])]}
    )
    validate(output)  # does not raise


def test_all_observation_plans_need_no_extra_no_action_plan() -> None:
    """A zero-step-only set is already the honest answer; the rule must not fire on it.

    The prompt asks for exactly this when eligible_actions is empty, or on a low-urgency
    daily review with no material deviation.
    """
    validate = action_planner.spec({"eligible_actions": []}).post_validate
    assert validate is not None
    output = CandidatePlanSet.model_validate(
        {"plans": [_campaign_plan("watch", []), _campaign_plan("hold", [])]}
    )
    validate(output)  # does not raise
