"""MargviaLiteLlm schema transport (litellm backend design spec).

OpenAI strict structured outputs cannot express Margvia's open-dict fields, so
the subclass must ship each stage schema as a non-strict ``json_schema``
payload — the exact dict shape ADK's ``_to_litellm_response_format`` passes
through to LiteLLM untouched.
"""

from google.adk.models.lite_llm import LiteLlm
from google.adk.models.llm_request import LlmRequest
from google.genai import types
from margvia_agents.agents.schemas import CandidatePlanSet, Diagnosis
from margvia_agents.llm.litellm_openai import MargviaLiteLlm, to_response_format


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
