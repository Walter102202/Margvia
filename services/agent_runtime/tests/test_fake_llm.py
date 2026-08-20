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
