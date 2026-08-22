"""MargviaLiteLlm schema transport (litellm backend design spec).

OpenAI strict structured outputs cannot express Margvia's open-dict fields, so
the subclass must ship each stage schema as a non-strict ``json_schema``
payload — the exact dict shape ADK's ``_to_litellm_response_format`` passes
through to LiteLLM untouched.
"""

from google.adk.models.lite_llm import LiteLlm
from google.adk.models.llm_request import LlmRequest
from google.genai import types
from margvia_agents.agents import (
    action_planner,
    commerce_director,
    objective_compiler,
    risk_auditor,
    verifier_summary,
)
from margvia_agents.agents.schemas import CandidatePlanSet, Diagnosis
from margvia_agents.graph import STAGE_MARKER_PREFIX
from margvia_agents.llm.litellm_openai import (
    STAGE_REASONING_EFFORT,
    MargviaLiteLlm,
    to_response_format,
)


def test_to_response_format_is_nonstrict_json_schema():
    payload = to_response_format(CandidatePlanSet)
    assert payload["type"] == "json_schema"
    assert payload["json_schema"]["name"] == "CandidatePlanSet"
    assert payload["json_schema"]["strict"] is False
    assert payload["json_schema"]["schema"] == CandidatePlanSet.model_json_schema()


def test_to_response_format_preserves_open_dict_fields():
    # strict:true would 400 on these; non-strict must keep them expressible.
    schema = to_response_format(CandidatePlanSet)["json_schema"]["schema"]
    parameters = schema["$defs"]["PlannedStep"]["properties"]["parameters"]
    assert parameters["type"] == "object"
    assert parameters["additionalProperties"] is True
    key_evidence = to_response_format(Diagnosis)["json_schema"]["schema"]
    assert key_evidence["properties"]["key_evidence"]["additionalProperties"] is True


async def test_generate_content_async_rewrites_pydantic_schema(monkeypatch):
    captured: dict = {}

    async def fake_parent(self, llm_request, stream=False):
        captured["response_schema"] = llm_request.config.response_schema
        captured["stream"] = stream
        yield "sentinel"

    monkeypatch.setattr(LiteLlm, "generate_content_async", fake_parent)
    model = MargviaLiteLlm(model="openai/test-model")
    request = LlmRequest(config=types.GenerateContentConfig(response_schema=Diagnosis))

    results = [event async for event in model.generate_content_async(request)]

    assert results == ["sentinel"]
    assert captured["stream"] is False
    assert captured["response_schema"] == to_response_format(Diagnosis)


async def test_generate_content_async_leaves_missing_schema_untouched(monkeypatch):
    captured: dict = {}

    async def fake_parent(self, llm_request, stream=False):
        captured["response_schema"] = llm_request.config.response_schema
        yield "sentinel"

    monkeypatch.setattr(LiteLlm, "generate_content_async", fake_parent)
    model = MargviaLiteLlm(model="openai/test-model")
    request = LlmRequest(config=types.GenerateContentConfig())

    assert [event async for event in model.generate_content_async(request)] == ["sentinel"]
    assert captured["response_schema"] is None


def test_stage_reasoning_effort_covers_every_stage_with_approved_levels():
    """Walter's per-stage config (2026-08-22): planner at the model's top level
    (gpt-5.6-luna supports none|low|medium|high|xhigh — 'max' was rejected live),
    everything else medium."""
    stage_names = {
        module.STAGE_NAME
        for module in (
            action_planner,
            commerce_director,
            objective_compiler,
            risk_auditor,
            verifier_summary,
        )
    }
    assert set(STAGE_REASONING_EFFORT) == stage_names
    assert STAGE_REASONING_EFFORT["ActionPlanner"] == "xhigh"
    assert all(
        effort == "medium"
        for stage, effort in STAGE_REASONING_EFFORT.items()
        if stage != "ActionPlanner"
    )


async def test_planner_requests_route_through_a_max_effort_delegate(monkeypatch):
    captured: dict = {}

    async def fake_parent(self, llm_request, stream=False):
        captured["self"] = self
        captured["response_schema"] = llm_request.config.response_schema
        yield "sentinel"

    monkeypatch.setattr(LiteLlm, "generate_content_async", fake_parent)
    model = MargviaLiteLlm(
        model="openai/test-model", drop_params=True, additional_drop_params=["temperature"]
    )
    request = LlmRequest(
        config=types.GenerateContentConfig(
            system_instruction=f"{STAGE_MARKER_PREFIX}ActionPlanner\nPropose plans.",
            response_schema=CandidatePlanSet,
        )
    )

    assert [event async for event in model.generate_content_async(request)] == ["sentinel"]

    delegate = captured["self"]
    assert delegate is not model
    assert delegate.model == "openai/test-model"
    assert delegate._additional_args.get("reasoning_effort") == "xhigh"
    # The delegate must inherit the parent's provider workarounds.
    assert delegate._additional_args.get("drop_params") is True
    assert delegate._additional_args.get("additional_drop_params") == ["temperature"]
    # The schema rewrite happens before delegation.
    assert captured["response_schema"] == to_response_format(CandidatePlanSet)

    captured.clear()
    assert [event async for event in model.generate_content_async(request)] == ["sentinel"]
    assert captured["self"] is delegate  # cached, not rebuilt per call


async def test_unmarked_requests_keep_the_provider_default_effort(monkeypatch):
    captured: dict = {}

    async def fake_parent(self, llm_request, stream=False):
        captured["self"] = self
        yield "sentinel"

    monkeypatch.setattr(LiteLlm, "generate_content_async", fake_parent)
    model = MargviaLiteLlm(model="openai/test-model")
    request = LlmRequest(config=types.GenerateContentConfig(response_schema=Diagnosis))

    assert [event async for event in model.generate_content_async(request)] == ["sentinel"]
    assert captured["self"] is model
    assert "reasoning_effort" not in model._additional_args
