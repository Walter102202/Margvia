"""MargviaLiteLlm schema transport (litellm backend design spec).

OpenAI strict structured outputs cannot express Margvia's open-dict fields, so
the subclass must ship each stage schema as a non-strict ``json_schema``
payload — the exact dict shape ADK's ``_to_litellm_response_format`` passes
through to LiteLLM untouched.
"""

from datetime import UTC, datetime
from decimal import Decimal

from google.adk.models.lite_llm import LiteLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from margvia_agents.agents import (
    action_planner,
    commerce_director,
    incident_directive_compiler,
    objective_compiler,
    risk_auditor,
    verifier_summary,
)
from margvia_agents.agents.schemas import CandidatePlanSet, Diagnosis
from margvia_agents.graph import STAGE_MARKER_PREFIX
from margvia_agents.llm.litellm_openai import (
    STAGE_REASONING_EFFORT,
    MargviaLiteLlm,
    normalize_usage,
    to_response_format,
)
from margvia_pricing.catalog import PricingCatalog
from margvia_pricing.cost import UsageBreakdown, estimate_cost

#: A response carrying no usage: normalization returns it unchanged, so the
#: transport tests below can assert identity.
_SENTINEL = LlmResponse()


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
        yield _SENTINEL

    monkeypatch.setattr(LiteLlm, "generate_content_async", fake_parent)
    model = MargviaLiteLlm(model="openai/test-model")
    request = LlmRequest(config=types.GenerateContentConfig(response_schema=Diagnosis))

    results = [event async for event in model.generate_content_async(request)]

    assert results == [_SENTINEL]
    assert captured["stream"] is False
    assert captured["response_schema"] == to_response_format(Diagnosis)


async def test_generate_content_async_leaves_missing_schema_untouched(monkeypatch):
    captured: dict = {}

    async def fake_parent(self, llm_request, stream=False):
        captured["response_schema"] = llm_request.config.response_schema
        yield _SENTINEL

    monkeypatch.setattr(LiteLlm, "generate_content_async", fake_parent)
    model = MargviaLiteLlm(model="openai/test-model")
    request = LlmRequest(config=types.GenerateContentConfig())

    assert [event async for event in model.generate_content_async(request)] == [_SENTINEL]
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
            incident_directive_compiler,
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
        yield _SENTINEL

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

    assert [event async for event in model.generate_content_async(request)] == [_SENTINEL]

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
    assert [event async for event in model.generate_content_async(request)] == [_SENTINEL]
    assert captured["self"] is delegate  # cached, not rebuilt per call


async def test_unmarked_requests_keep_the_provider_default_effort(monkeypatch):
    captured: dict = {}

    async def fake_parent(self, llm_request, stream=False):
        captured["self"] = self
        yield _SENTINEL

    monkeypatch.setattr(LiteLlm, "generate_content_async", fake_parent)
    model = MargviaLiteLlm(model="openai/test-model")
    request = LlmRequest(config=types.GenerateContentConfig(response_schema=Diagnosis))

    assert [event async for event in model.generate_content_async(request)] == [_SENTINEL]
    assert captured["self"] is model
    assert "reasoning_effort" not in model._additional_args


# --- usage normalization: OpenAI reasoning tokens are inside the output bucket ----------------


def _usage(
    prompt: int, candidates: int, thoughts: int | None
) -> types.GenerateContentResponseUsageMetadata:
    return types.GenerateContentResponseUsageMetadata(
        prompt_token_count=prompt,
        candidates_token_count=candidates,
        thoughts_token_count=thoughts,
    )


def test_normalize_usage_removes_the_reasoning_overlap():
    # ADK maps candidates from completion_tokens (which INCLUDES reasoning) and
    # thoughts from completion_tokens_details.reasoning_tokens.
    response = LlmResponse(usage_metadata=_usage(100_000, 38_000, 30_000))
    normalize_usage(response)
    assert response.usage_metadata.candidates_token_count == 8_000
    assert response.usage_metadata.thoughts_token_count == 30_000
    # The genai invariant the pricing math assumes now holds: the disjoint
    # buckets sum back to OpenAI's own output total.
    assert (
        response.usage_metadata.candidates_token_count
        + response.usage_metadata.thoughts_token_count
    ) == 38_000


def test_normalize_usage_leaves_non_reasoning_and_missing_usage_alone():
    without_thoughts = LlmResponse(usage_metadata=_usage(10, 20, None))
    normalize_usage(without_thoughts)
    assert without_thoughts.usage_metadata.candidates_token_count == 20
    assert normalize_usage(LlmResponse()).usage_metadata is None
    # Never negative if a provider ever reports thoughts outside the output bucket.
    inverted = LlmResponse(usage_metadata=_usage(10, 5, 9))
    normalize_usage(inverted)
    assert inverted.usage_metadata.candidates_token_count == 5


def test_normalization_stops_billing_reasoning_tokens_twice():
    catalog = PricingCatalog.load_default()
    at = datetime(2026, 8, 23, tzinfo=UTC)
    response = LlmResponse(usage_metadata=_usage(100_000, 38_000, 30_000))

    def priced(usage: types.GenerateContentResponseUsageMetadata) -> Decimal:
        estimate = estimate_cost(
            UsageBreakdown(
                prompt_tokens=usage.prompt_token_count,
                cached_content_tokens=20_000,
                candidate_tokens=usage.candidates_token_count,
                thought_tokens=usage.thoughts_token_count,
            ),
            "openai/gpt-5.6-luna",
            at,
            catalog,
        )
        assert estimate.estimated_cost_usd is not None
        return estimate.estimated_cost_usd

    before = priced(response.usage_metadata)
    normalize_usage(response)
    after = priced(response.usage_metadata)
    assert before == Decimal("0.0980")  # 30k reasoning tokens charged twice
    assert after == Decimal("0.0620")  # what OpenAI actually bills


async def test_generate_content_async_normalizes_usage(monkeypatch):
    async def fake_parent(self, llm_request, stream=False):
        yield LlmResponse(usage_metadata=_usage(100, 38, 30))

    monkeypatch.setattr(LiteLlm, "generate_content_async", fake_parent)
    model = MargviaLiteLlm(model="openai/test-model")
    request = LlmRequest(
        config=types.GenerateContentConfig(
            system_instruction=f"{STAGE_MARKER_PREFIX}ActionPlanner\nPropose plans.",
        )
    )

    responses = [event async for event in model.generate_content_async(request)]

    assert [r.usage_metadata.candidates_token_count for r in responses] == [8]
