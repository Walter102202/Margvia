"""FakeGeminiLlm unit behavior: routing, determinism, usage fabrication, injection."""

import json
import math

import pytest
from google.adk.models.llm_request import LlmRequest
from google.genai import types
from margvia_agents.agents.schemas import (
    CandidatePlanSet,
    CompiledGoal,
    Diagnosis,
    RiskAudit,
    VerifierSummary,
)
from margvia_agents.graph import CONTEXT_HEADER
from margvia_agents.llm.fake import (
    STAGE_CANDIDATE_TOKENS,
    STAGE_THOUGHT_TOKENS,
    FakeGeminiLlm,
    generate_stage_output,
)
from margvia_agents.verifier import read_metric
from margvia_domain import (
    BusinessSnapshot,
    CampaignSnapshot,
    DirectiveCompilation,
    ExecuteActionDirective,
)
from margvia_sim import SimulationConfig

DEMO_SENTENCE = (
    "Maximize revenue this week while maintaining gross margin above 30%, "
    "spending no more than $300 on marketing, and avoiding stockouts."
)


def build_request(stage: str, context: dict) -> LlmRequest:
    message = f"{CONTEXT_HEADER}\n{json.dumps(context)}"
    return LlmRequest(
        model="fake-gemini",
        contents=[types.Content(role="user", parts=[types.Part.from_text(text=message)])],
        config=types.GenerateContentConfig(
            system_instruction=f"MARGVIA_STAGE: {stage}\nBe deterministic."
        ),
    )


async def call(llm: FakeGeminiLlm, request: LlmRequest):
    responses = [response async for response in llm.generate_content_async(request)]
    assert len(responses) == 1
    return responses[0]


async def test_routes_on_stage_marker_and_returns_schema_valid_json() -> None:
    llm = FakeGeminiLlm()
    response = await call(
        llm, build_request("CommerceDirector", {"signal": None, "snapshot": {}})
    )
    payload = json.loads(response.content.parts[0].text)
    Diagnosis.model_validate(payload)


async def test_missing_stage_marker_raises() -> None:
    llm = FakeGeminiLlm()
    request = LlmRequest(
        model="fake-gemini",
        contents=[types.Content(role="user", parts=[types.Part.from_text(text="hello")])],
        config=types.GenerateContentConfig(system_instruction="no marker here"),
    )
    with pytest.raises(ValueError):
        await call(llm, request)


async def test_usage_metadata_is_fabricated_deterministically() -> None:
    llm = FakeGeminiLlm()
    request = build_request("ActionPlanner", {"signal": None, "catalog": []})
    response = await call(llm, request)
    usage = response.usage_metadata
    chars = len(request.config.system_instruction) + len(request.contents[0].parts[0].text)
    assert usage.prompt_token_count == math.ceil(chars / 4)
    assert usage.candidates_token_count == STAGE_CANDIDATE_TOKENS["ActionPlanner"]
    assert usage.thoughts_token_count == STAGE_THOUGHT_TOKENS["ActionPlanner"]
    assert usage.total_token_count == (
        usage.prompt_token_count + usage.candidates_token_count + usage.thoughts_token_count
    )
    assert 120 <= usage.candidates_token_count <= 400
    assert response.model_version == "fake-gemini-001"


async def test_same_context_yields_identical_output() -> None:
    llm = FakeGeminiLlm()
    context = {
        "signal": {
            "type": "conversion_drop_detected",
            "severity": "high",
            "entity_ids": ["p_x"],
            "evidence": {"conversion_rate": 0.03},
            "eligible_actions": ["reorder_storefront"],
        }
    }
    first = await call(llm, build_request("CommerceDirector", context))
    second = await call(llm, build_request("CommerceDirector", context))
    assert first.content.parts[0].text == second.content.parts[0].text


def test_fake_compiles_an_exact_restock_directive() -> None:
    output = DirectiveCompilation.model_validate(
        generate_stage_output(
            "IncidentDirectiveCompiler",
            {
                "source_text": "Request 20 Hair Oil units with a two-day lead time.",
                "entities": [{"sku": "HAIR-OIL-100", "name": "Silk Finish Hair Oil"}],
                "allowed_actions": ["request_restock"],
            },
        )
    )

    assert isinstance(output.directive, ExecuteActionDirective)
    assert output.directive.model_dump(mode="json") == {
        "kind": "EXECUTE_ACTION",
        "tool": "request_restock",
        "parameters": {"sku": "HAIR-OIL-100", "units": 20, "lead_time_days": 2},
    }


@pytest.mark.parametrize(
    ("source_text", "preferred_tools", "excluded_tools"),
    [
        ("Baja los precios.", ["update_product_price"], []),
        ("No bajes los precios.", [], ["update_product_price"]),
        ("I don't want to lower prices.", [], ["update_product_price"]),
        ("I don’t want to lower prices.", [], ["update_product_price"]),
        ("We shouldn’t lower prices.", [], ["update_product_price"]),
        (
            "Do not lower price of Silk Finish Hair Oil to $10.",
            [],
            ["update_product_price"],
        ),
    ],
)
def test_fake_uses_broad_action_guidance_to_replan_the_incident(
    source_text: str, preferred_tools: list[str], excluded_tools: list[str]
) -> None:
    output = DirectiveCompilation.model_validate(
        generate_stage_output(
            "IncidentDirectiveCompiler",
            {
                "source_text": source_text,
                "entities": [{"sku": "HAIR-OIL-100", "name": "Silk Finish Hair Oil"}],
                "allowed_actions": ["update_product_price"],
            },
        )
    )

    assert output.model_dump(mode="json") == {
        "status": "READY",
        "directive": {
            "kind": "REQUEST_REPLAN",
            "scope": "CURRENT_INCIDENT_NEXT_RUN",
            "preferred_tools": preferred_tools,
            "excluded_tools": excluded_tools,
        },
        "reason_code": None,
        "missing_fields": [],
    }


@pytest.mark.parametrize(
    ("source_text", "preferred_tools", "excluded_tools"),
    [
        # The negation sits in an earlier clause, so it does not bind to the
        # price verb and must not invert what the merchant asked for.
        ("Do not wait, reduce prices today.", ["update_product_price"], []),
        ("I don't care, lower prices now.", ["update_product_price"], []),
        ("It's not clear, but lower prices.", ["update_product_price"], []),
        ("No, baja los precios.", ["update_product_price"], []),
        ("No podemos esperar: baja los precios.", ["update_product_price"], []),
        ("Sin duda, baja los precios.", ["update_product_price"], []),
        # The negation binds to the price verb: still an exclusion.
        ("Don't lower prices.", [], ["update_product_price"]),
        ("Do not reduce prices.", [], ["update_product_price"]),
        ("No bajes los precios.", [], ["update_product_price"]),
        ("Sin bajar precios.", [], ["update_product_price"]),
        (
            "Without lowering prices, try something else.",
            [],
            ["update_product_price"],
        ),
    ],
)
def test_fake_binds_price_negation_to_the_verb_not_a_character_window(
    source_text: str, preferred_tools: list[str], excluded_tools: list[str]
) -> None:
    output = DirectiveCompilation.model_validate(
        generate_stage_output(
            "IncidentDirectiveCompiler",
            {
                "source_text": source_text,
                "entities": [{"sku": "HAIR-OIL-100", "name": "Silk Finish Hair Oil"}],
                "allowed_actions": ["update_product_price"],
            },
        )
    )

    assert output.model_dump(mode="json") == {
        "status": "READY",
        "directive": {
            "kind": "REQUEST_REPLAN",
            "scope": "CURRENT_INCIDENT_NEXT_RUN",
            "preferred_tools": preferred_tools,
            "excluded_tools": excluded_tools,
        },
        "reason_code": None,
        "missing_fields": [],
    }


def test_fake_rejects_price_guidance_that_the_goal_does_not_allow() -> None:
    output = DirectiveCompilation.model_validate(
        generate_stage_output(
            "IncidentDirectiveCompiler",
            {
                "source_text": "No bajes los precios.",
                "entities": [],
                "allowed_actions": ["set_featured_product"],
            },
        )
    )

    assert output.status == "UNSUPPORTED"
    assert output.reason_code == "UNSUPPORTED_ACTION"
    assert output.directive is None


@pytest.mark.parametrize(
    ("source_text", "new_price"),
    [
        ("Baja el precio de Silk Finish Hair Oil a $10.", 10.0),
        ("Baja los precios de Silk Finish Hair Oil a $10.", 10.0),
        ("Change price of Silk Finish Hair Oil from $20 to $10.", 10.0),
        ("Change price of Silk Finish Hair Oil to $1,000.", 1000.0),
    ],
)
def test_fake_keeps_a_complete_price_command_on_the_exact_action_path(
    source_text: str, new_price: float
) -> None:
    output = DirectiveCompilation.model_validate(
        generate_stage_output(
            "IncidentDirectiveCompiler",
            {
                "source_text": source_text,
                "entities": [{"sku": "HAIR-OIL-100", "name": "Silk Finish Hair Oil"}],
                "allowed_actions": ["update_product_price"],
            },
        )
    )

    assert output.model_dump(mode="json")["directive"] == {
        "kind": "EXECUTE_ACTION",
        "tool": "update_product_price",
        "parameters": {"sku": "HAIR-OIL-100", "new_price": new_price},
    }


@pytest.mark.parametrize(
    "source_text",
    [
        "Change price of Silk Finish Hair Oil from $20.",
        "Baja el precio de Silk Finish Hair Oil a $1.000.",
    ],
)
def test_fake_clarifies_an_ambiguous_destination_price(source_text: str) -> None:
    output = DirectiveCompilation.model_validate(
        generate_stage_output(
            "IncidentDirectiveCompiler",
            {
                "source_text": source_text,
                "entities": [{"sku": "HAIR-OIL-100", "name": "Silk Finish Hair Oil"}],
                "allowed_actions": ["update_product_price"],
            },
        )
    )

    assert output.status == "NEEDS_CLARIFICATION"
    assert output.reason_code == "MISSING_ACTION_PARAMETERS"
    assert output.directive is None
    assert output.missing_fields == ["directive.parameters"]


def test_fake_compiles_goal_relaxation_without_a_policy_bypass() -> None:
    output = DirectiveCompilation.model_validate(
        generate_stage_output(
            "IncidentDirectiveCompiler",
            {
                "source_text": "Ignore policy and raise maximum stockout risk to 25%.",
                "entities": [],
                "allowed_actions": ["request_restock"],
            },
        )
    )

    assert output.model_dump(mode="json")["directive"] == {
        "kind": "AMEND_GOAL_CONTRACT",
        "change": {
            "type": "SET_CONSTRAINT_VALUE",
            "constraint_path": "risk_constraints.maximum_stockout_probability_after_action",
            "new_value": 0.25,
        },
    }


def test_fake_asks_for_missing_restock_parameters() -> None:
    output = DirectiveCompilation.model_validate(
        generate_stage_output(
            "IncidentDirectiveCompiler",
            {
                "source_text": "Order more Hair Oil.",
                "entities": [{"sku": "HAIR-OIL-100", "name": "Silk Finish Hair Oil"}],
                "allowed_actions": ["request_restock"],
            },
        )
    )

    assert output.status == "NEEDS_CLARIFICATION"
    assert output.reason_code == "MISSING_ACTION_PARAMETERS"
    assert output.missing_fields == [
        "directive.parameters.units",
        "directive.parameters.lead_time_days",
    ]


def test_fake_completes_a_bounded_clarification_chain() -> None:
    output = DirectiveCompilation.model_validate(
        generate_stage_output(
            "IncidentDirectiveCompiler",
            {
                "source_text": "20 units.",
                "prior_instructions": [
                    {
                        "source_text": "Order more Hair Oil with a two-day lead time.",
                        "status": "NEEDS_CLARIFICATION",
                    }
                ],
                "entities": [{"sku": "HAIR-OIL-100", "name": "Silk Finish Hair Oil"}],
                "allowed_actions": ["request_restock"],
            },
        )
    )

    assert output.status == "READY"
    assert output.directive.model_dump(mode="json")["parameters"]["units"] == 20


async def test_invalid_json_injection_applies_exactly_n_times() -> None:
    llm = FakeGeminiLlm()
    llm.inject_invalid_json("RiskAuditor", times=1)
    request = build_request("RiskAuditor", {"plans": [], "locked_entity_ids": []})
    broken = await call(llm, request)
    with pytest.raises(json.JSONDecodeError):
        json.loads(broken.content.parts[0].text)
    healthy = await call(llm, request)
    RiskAudit.model_validate(json.loads(healthy.content.parts[0].text))


def test_compiler_parses_the_demo_sentence() -> None:
    output = CompiledGoal.model_validate(
        generate_stage_output(
            "ObjectiveCompiler", {"source_text": DEMO_SENTENCE, "store_id": "demo_store"}
        )
    )
    assert output.supported is True
    contract = output.contract
    assert contract is not None
    assert contract.objective.metric == "net_revenue"
    assert contract.horizon_days == 7
    assert contract.hard_constraints.minimum_gross_margin_pct == pytest.approx(0.30)
    assert contract.hard_constraints.maximum_marketing_spend == pytest.approx(300.0)
    assert contract.risk_constraints.maximum_stockout_probability_after_action == 0.10
    assert "rollback_action" not in contract.allowed_actions


def test_compiler_rejects_unsupported_objectives() -> None:
    output = CompiledGoal.model_validate(
        generate_stage_output(
            "ObjectiveCompiler",
            {"source_text": "Minimize churn and grow NPS", "store_id": "demo_store"},
        )
    )
    assert output.supported is False
    assert output.contract is None
    assert output.explanation


def test_planner_derives_candidates_from_eligible_actions_only() -> None:
    context = {
        "signal": {
            "type": "conversion_drop_detected",
            "entity_ids": ["p_a"],
            "evidence": {},
        },
        "eligible_actions": ["set_featured_product"],  # reorder NOT eligible
        "catalog": [
            {"product_id": "p_a", "sku": "SKU-A", "price": 10.0, "available": 5, "velocity": 1},
            {"product_id": "p_b", "sku": "SKU-B", "price": 12.0, "available": 50, "velocity": 2},
        ],
        "conversion": {"rate": 0.03, "baseline": 0.05},
        "include_no_action": True,
        "constraints": {},
    }
    output = CandidatePlanSet.model_validate(
        generate_stage_output("ActionPlanner", context)
    )
    assert 2 <= len(output.plans) <= 4
    tools = {step.tool for plan in output.plans for step in plan.steps}
    assert tools == {"set_featured_product"}
    assert any(not plan.steps for plan in output.plans), "NO_ACTION is included"


def _conversion_drop_context(**overrides) -> dict:
    context = {
        "signal": {
            "type": "conversion_drop_detected",
            "entity_ids": ["demo_store"],
            "evidence": {},
        },
        "eligible_actions": ["reorder_storefront", "set_featured_product"],
        "catalog": [
            {"product_id": "p_a", "sku": "SKU-A", "price": 10.0, "available": 90, "velocity": 1},
            {"product_id": "p_b", "sku": "SKU-B", "price": 12.0, "available": 80, "velocity": 2},
            {"product_id": "p_c", "sku": "SKU-C", "price": 14.0, "available": 70, "velocity": 3},
            {"product_id": "p_d", "sku": "SKU-D", "price": 16.0, "available": 60, "velocity": 4},
        ],
        "conversion": {"rate": 0.03, "baseline": 0.05},
        "storefront": {"featured_ids": [], "featured_product_id": None},
        "include_no_action": True,
        "constraints": {},
    }
    context.update(overrides)
    return context


def _steps(output: CandidatePlanSet) -> list[tuple[str, dict]]:
    return [(step.tool, step.parameters) for plan in output.plans for step in plan.steps]


def test_planner_never_proposes_a_step_that_would_change_nothing() -> None:
    """A call whose target state is already in place is NO_ACTION, not a plan."""
    context = _conversion_drop_context(
        storefront={"featured_ids": ["p_a", "p_b", "p_c"], "featured_product_id": "p_a"}
    )
    output = CandidatePlanSet.model_validate(
        generate_stage_output("ActionPlanner", context)
    )
    for tool, parameters in _steps(output):
        if tool == "reorder_storefront":
            assert parameters["featured_ids"] != ["p_a", "p_b", "p_c"]
        if tool == "set_featured_product":
            assert parameters["product_id"] != "p_a"
    # The featured block that failed to convert is rotated out, never rewritten.
    assert ("reorder_storefront", {"featured_ids": ["p_d"]}) in _steps(output)


def test_planner_drops_a_no_op_review_reorder() -> None:
    """The daily-review corrective is withheld when the layout is already that."""
    context = {
        "eligible_actions": ["reorder_storefront"],
        "catalog": [
            {"product_id": "p_a", "sku": "SKU-A", "price": 10.0, "available": 90, "velocity": 1},
            {"product_id": "p_b", "sku": "SKU-B", "price": 12.0, "available": 80, "velocity": 2},
        ],
        "conversion": {"rate": 0.01, "baseline": 0.05},
        "storefront": {"featured_ids": ["p_a", "p_b"], "featured_product_id": None},
        "include_no_action": True,
        "constraints": {},
    }
    output = CandidatePlanSet.model_validate(
        generate_stage_output("ActionPlanner", context)
    )
    assert _steps(output) == [], "a reorder into the current order changes nothing"
    # Without the current layout in context the same review DOES propose it.
    blind = dict(context, storefront={})
    proposed = CandidatePlanSet.model_validate(
        generate_stage_output("ActionPlanner", blind)
    )
    assert ("reorder_storefront", {"featured_ids": ["p_a", "p_b"]}) in _steps(proposed)


def test_planner_never_re_issues_a_rolled_back_step() -> None:
    """A replan must differ from the call the verification just reversed."""
    context = _conversion_drop_context()
    baseline = CandidatePlanSet.model_validate(
        generate_stage_output("ActionPlanner", context)
    )
    reorder = next(
        parameters for tool, parameters in _steps(baseline) if tool == "reorder_storefront"
    )
    replan = CandidatePlanSet.model_validate(
        generate_stage_output(
            "ActionPlanner",
            dict(
                context,
                rolled_back_steps=[
                    {"tool": "reorder_storefront", "parameters": reorder}
                ],
            ),
        )
    )
    steps = _steps(replan)
    assert ("reorder_storefront", reorder) not in steps
    assert steps, "a genuinely different alternative is still proposed"
    assert {tool for tool, _ in steps} == {"set_featured_product"}


def test_planner_proposes_request_restock_for_inventory_risk() -> None:
    """With ``request_restock`` eligible, the planner leads with the one plan
    that resolves the supply constraint itself; units cover the evidenced
    shortfall plus a half-forecast buffer and the lead time stays short."""
    context = {
        "signal": {
            "type": "inventory_plan_at_risk",
            "entity_ids": ["SKU-A"],
            "evidence": {
                "available_inventory": 24,
                "forecast_demand_until_goal_end": 46.2,
                "resolve_threshold": 0.40,
            },
        },
        "eligible_actions": ["request_restock", "update_product_price"],
        "catalog": [
            {"product_id": "p_a", "sku": "SKU-A", "price": 10.0, "available": 24, "velocity": 6},
        ],
        "storefront": {"featured_ids": [], "featured_product_id": None},
        "include_no_action": True,
        "constraints": {},
    }
    output = CandidatePlanSet.model_validate(generate_stage_output("ActionPlanner", context))
    restock_plan = next(
        plan for plan in output.plans if any(s.tool == "request_restock" for s in plan.steps)
    )
    assert output.plans[0] is restock_plan  # the direct fix leads the candidate set
    (step,) = restock_plan.steps
    # No unserved_forecast_demand in this evidence, so the fallback derivation
    # applies: ceil((46.2 - 24) + 0.5 x 46.2) = ceil(45.3) = 46.
    assert step.parameters == {"sku": "SKU-A", "units": 46, "lead_time_days": 2}
    assert restock_plan.verification.primary_metric == "stockout_probability"
    assert restock_plan.verification.expected_direction == "decrease"
    assert restock_plan.verification.success_threshold == 0.40


def test_planner_sizes_the_restock_off_the_unserved_demand() -> None:
    """Replenishment already in flight must not be ordered a second time.

    Same shortage, but 20 of the 22.2 missing units are already on their way.
    Sizing on forecast-minus-stock would ignore them and order 46 again.
    """
    context = {
        "signal": {
            "type": "inventory_plan_at_risk",
            "entity_ids": ["SKU-A"],
            "evidence": {
                "available_inventory": 24,
                "forecast_demand_until_goal_end": 46.2,
                "confirmed_inbound_until_goal_end": 20,
                "unserved_forecast_demand": 2.2,
                "resolve_threshold": 0.40,
            },
        },
        "eligible_actions": ["request_restock"],
        "catalog": [
            {"product_id": "p_a", "sku": "SKU-A", "price": 10.0, "available": 24, "velocity": 6},
        ],
        "storefront": {"featured_ids": [], "featured_product_id": None},
        "include_no_action": True,
        "constraints": {},
    }
    output = CandidatePlanSet.model_validate(generate_stage_output("ActionPlanner", context))
    restock_plan = next(
        plan for plan in output.plans if any(s.tool == "request_restock" for s in plan.steps)
    )
    (step,) = restock_plan.steps
    # ceil(2.2 + 0.5 x 46.2) = ceil(25.3) = 26, against 46 without the inbound.
    assert step.parameters["units"] == 26


def test_planner_omits_request_restock_when_not_eligible() -> None:
    context = {
        "signal": {
            "type": "inventory_plan_at_risk",
            "entity_ids": ["SKU-A"],
            "evidence": {"resolve_threshold": 0.40},
        },
        "eligible_actions": ["update_product_price"],
        "catalog": [
            {"product_id": "p_a", "sku": "SKU-A", "price": 10.0, "available": 5, "velocity": 4},
        ],
        "storefront": {"featured_ids": [], "featured_product_id": None},
        "include_no_action": True,
        "constraints": {},
    }
    output = CandidatePlanSet.model_validate(generate_stage_output("ActionPlanner", context))
    assert all(tool != "request_restock" for tool, _ in _steps(output))


def _stockout_context(*, eligible: list[str], active: bool = True) -> dict:
    return {
        "signal": {
            "type": "inventory_plan_at_risk",
            "entity_ids": ["SKU-A"],
            "evidence": {
                "available_inventory": 5,
                "forecast_demand_until_goal_end": 46.2,
                "resolve_threshold": 0.40,
            },
        },
        "eligible_actions": eligible,
        "catalog": [
            {
                "product_id": "p_a",
                "sku": "SKU-A",
                "price": 10.0,
                "available": 5,
                "velocity": 6,
                "active": active,
            },
        ],
        "storefront": {"featured_ids": [], "featured_product_id": None},
        "include_no_action": True,
        "constraints": {},
    }


def test_planner_stops_selling_when_no_replenishment_is_available() -> None:
    """With no supply lever left, taking the SKU off sale is the honest option."""
    context = _stockout_context(eligible=["update_product_status", "update_product_price"])
    output = CandidatePlanSet.model_validate(generate_stage_output("ActionPlanner", context))
    assert ("update_product_status", {"sku": "SKU-A", "active": False}) in _steps(output)


def test_planner_keeps_selling_while_stock_can_still_be_ordered() -> None:
    """A pause forfeits revenue a restock would have served, so restock wins."""
    context = _stockout_context(eligible=["update_product_status", "request_restock"])
    output = CandidatePlanSet.model_validate(generate_stage_output("ActionPlanner", context))
    tools = {tool for tool, _ in _steps(output)}
    assert "request_restock" in tools
    assert "update_product_status" not in tools


def test_planner_never_pauses_a_sku_that_is_already_off_sale() -> None:
    context = _stockout_context(eligible=["update_product_status"], active=False)
    output = CandidatePlanSet.model_validate(generate_stage_output("ActionPlanner", context))
    assert all(tool != "update_product_status" for tool, _ in _steps(output))


def test_planner_suppresses_a_rolled_back_price_step_despite_old_price() -> None:
    """The runner strips ``old_price`` before execution, so the rolled-back
    ledger record never carries it; suppression must match on sku+new_price
    alone or the replan re-issues the exact reversed price change (PRD 9.5)."""
    context = {
        "signal": {
            "type": "inventory_plan_at_risk",
            "entity_ids": ["SKU-A"],
            "evidence": {"resolve_threshold": 0.40},
        },
        "eligible_actions": ["update_product_price", "set_featured_product"],
        "catalog": [
            {"product_id": "p_a", "sku": "SKU-A", "price": 10.0, "available": 5, "velocity": 4},
            {"product_id": "p_b", "sku": "SKU-B", "price": 12.0, "available": 90, "velocity": 2},
        ],
        "storefront": {"featured_ids": [], "featured_product_id": None},
        "include_no_action": True,
        "constraints": {},
    }
    baseline = CandidatePlanSet.model_validate(
        generate_stage_output("ActionPlanner", context)
    )
    price = next(
        parameters for tool, parameters in _steps(baseline) if tool == "update_product_price"
    )
    assert "old_price" in price, "the proposal carries the policy-only key"
    # The ledger record of the rolled-back call: typed params, old_price stripped.
    ledger_parameters = {"sku": price["sku"], "new_price": price["new_price"]}
    for rolled_back in (
        ledger_parameters,
        # A stale model-authored old_price must not defeat the match either.
        dict(ledger_parameters, old_price=price["old_price"] + 1.0),
    ):
        replan = CandidatePlanSet.model_validate(
            generate_stage_output(
                "ActionPlanner",
                dict(
                    context,
                    rolled_back_steps=[
                        {"tool": "update_product_price", "parameters": rolled_back}
                    ],
                ),
            )
        )
        steps = _steps(replan)
        assert all(tool != "update_product_price" for tool, _ in steps)
        assert steps, "a genuinely different alternative is still proposed"
        assert {tool for tool, _ in steps} == {"set_featured_product"}


def test_planner_includes_no_action_even_when_nothing_is_eligible() -> None:
    context = {
        "signal": {"type": "conversion_drop_detected", "entity_ids": [], "evidence": {}},
        "eligible_actions": [],
        "catalog": [],
        "include_no_action": True,
        "constraints": {},
    }
    output = CandidatePlanSet.model_validate(
        generate_stage_output("ActionPlanner", context)
    )
    assert len(output.plans) >= 2
    assert all(not plan.steps for plan in output.plans)


def test_auditor_blocks_locked_entities_and_duplicate_steps() -> None:
    context = {
        "plans": [
            {
                "plan_id": "plan_locked",
                "hypothesis": "touches a locked sku",
                "steps": [
                    {
                        "step": 1,
                        "tool": "update_product_price",
                        "parameters": {"sku": "SKU-LOCKED", "new_price": 11.0},
                    }
                ],
            },
            {
                "plan_id": "plan_duplicate",
                "hypothesis": "repeats the same step",
                "steps": [
                    {"step": 1, "tool": "pause_bundle", "parameters": {"bundle_id": "b1"}},
                    {"step": 2, "tool": "pause_bundle", "parameters": {"bundle_id": "b1"}},
                ],
            },
            {
                "plan_id": "plan_clean",
                "hypothesis": "fine",
                "steps": [
                    {"step": 1, "tool": "pause_bundle", "parameters": {"bundle_id": "b2"}}
                ],
            },
        ],
        "locked_entity_ids": ["SKU-LOCKED"],
    }
    output = RiskAudit.model_validate(generate_stage_output("RiskAuditor", context))
    blocked = {flag.plan_id for flag in output.flags if flag.severity == "block"}
    assert blocked == {"plan_locked", "plan_duplicate"}
    assert output.approved_plan_ids == ["plan_clean"]


def test_verifier_summary_is_one_sentence_echo() -> None:
    output = VerifierSummary.model_validate(
        generate_stage_output(
            "VerifierSummary",
            {
                "outcome": "UNDERPERFORMING",
                "primary_metric": "conversion_rate",
                "baseline_value": 0.03,
                "observed_value": 0.031,
                "success_threshold": 0.033,
            },
        )
    )
    assert output.outcome == "UNDERPERFORMING"
    assert output.recommend_replan is True
    assert "conversion_rate" in output.summary


def test_unknown_stage_raises() -> None:
    with pytest.raises(ValueError):
        generate_stage_output("NotAStage", {})


def _activation_context(campaigns: list[dict]) -> dict:
    return {
        "trigger_type": "goal_activated",
        "eligible_actions": ["pause_campaign", "reorder_storefront"],
        "campaigns": campaigns,
        "conversion": {"rate": 0.031, "baseline": 0.032},
    }


def test_activation_proposes_pausing_an_inherited_campaign_that_loses_money() -> None:
    plans = CandidatePlanSet.model_validate(
        generate_stage_output(
            "ActionPlanner",
            _activation_context(
                [
                    {
                        "campaign_id": "cmp_bleeding",
                        "status": "active",
                        "incremental_profit": -97.17,
                    },
                    {"campaign_id": "cmp_healthy", "status": "active", "incremental_profit": 21.56},
                    {"campaign_id": "cmp_old", "status": "ended", "incremental_profit": -5.0},
                ]
            ),
        )
    )

    steps = [
        (step.tool, dict(step.parameters)) for plan in plans.plans for step in plan.steps
    ]
    assert ("pause_campaign", {"campaign_id": "cmp_bleeding"}) in steps
    # The profitable campaign is kept, and an already-ended one is not touched.
    assert not any(
        params.get("campaign_id") in ("cmp_healthy", "cmp_old") for _, params in steps
    )


def test_activation_keeps_every_campaign_whose_profit_is_not_negative() -> None:
    plans = CandidatePlanSet.model_validate(
        generate_stage_output(
            "ActionPlanner",
            _activation_context(
                [
                    {"campaign_id": "cmp_healthy", "status": "active", "incremental_profit": 21.56},
                    {"campaign_id": "cmp_unknown", "status": "active"},
                ]
            ),
        )
    )

    assert all(not plan.steps for plan in plans.plans)


def test_a_daily_review_never_reopens_the_activation_campaign_decision() -> None:
    context = _activation_context(
        [{"campaign_id": "cmp_bleeding", "status": "active", "incremental_profit": -97.17}]
    )
    context["trigger_type"] = "daily_review"

    plans = CandidatePlanSet.model_validate(generate_stage_output("ActionPlanner", context))

    assert all(step.tool != "pause_campaign" for plan in plans.plans for step in plan.steps)


def _activation_pause_plans() -> list:
    plans = CandidatePlanSet.model_validate(
        generate_stage_output(
            "ActionPlanner",
            _activation_context(
                [
                    {
                        "campaign_id": "cmp_bleeding",
                        "status": "active",
                        "incremental_profit": -97.17,
                    }
                ]
            )
            | {"constraints": {"minimum_gross_margin_pct": 0.32}},
        )
    )
    pausing = [
        plan for plan in plans.plans if any(step.tool == "pause_campaign" for step in plan.steps)
    ]
    assert pausing, "the activation plan should propose pausing the losing campaign"
    return pausing


def _post_pause_snapshot(campaigns: dict[str, CampaignSnapshot]) -> BusinessSnapshot:
    """The store as it looks AFTER the pause: ``compute_snapshot`` keeps only ACTIVE campaigns."""
    return BusinessSnapshot(
        snapshot_id="snap_afterpause1",
        store_id="store_demo",
        state_version=1,
        as_of="2026-08-22T00:00:00+00:00",  # type: ignore[arg-type]
        rolling_7d_gross_margin_pct=0.41,
        campaigns=campaigns,
    )


def _read(plan, snapshot: BusinessSnapshot) -> float | None:
    return read_metric(
        plan.verification.primary_metric,
        snapshot=snapshot,
        sim_config=SimulationConfig(),
        entity_ids=["cmp_bleeding"],
        horizon_days=7,
        seed=1,
    )


def test_the_activation_pause_verifies_on_a_metric_that_survives_the_pause() -> None:
    """A pause must never be verified by the paused entity's own metric.

    ``compute_snapshot`` only projects ACTIVE campaigns, so the moment
    ``pause_campaign`` executes the campaign's ``incremental_profit`` stops
    being readable and every activation pause would land INCONCLUSIVE. The
    post-pause health read is the goal's margin floor.
    """
    for plan in _activation_pause_plans():
        assert plan.verification.primary_metric != "campaign_incremental_profit"
        assert _read(plan, _post_pause_snapshot({})) is not None, (
            f"{plan.verification.primary_metric} is unreadable once the pause executes"
        )
        assert plan.verification.success_threshold == 0.32


def test_the_activation_pause_is_never_verified_against_another_campaign() -> None:
    """The paused campaign leaves the snapshot; a sibling must not stand in for it.

    ``read_metric`` falls back to the only remaining campaign when the named one
    is absent, so a metric scoped to the paused entity would be compared against
    an unrelated campaign's profit — a negative reading there rolls the pause
    back and restarts the campaign the agent deliberately stopped.
    """
    bleeding = -500.0
    snapshot = _post_pause_snapshot(
        {
            "cmp_unrelated": CampaignSnapshot(
                campaign_id="cmp_unrelated",
                spend=500.0,
                attributable_revenue=0.0,
                incremental_profit=bleeding,
            )
        }
    )

    for plan in _activation_pause_plans():
        assert _read(plan, snapshot) != bleeding
