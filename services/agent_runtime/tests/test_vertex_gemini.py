"""Vertex Gemini schema transport compatibility."""

import json
from collections.abc import AsyncGenerator

import pytest
from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from margvia_agents.agents import (
    action_planner,
    commerce_director,
    incident_directive_compiler,
    morning_brief,
    objective_compiler,
    risk_auditor,
    verifier_summary,
)
from margvia_agents.graph import context_message
from margvia_agents.llm import vertex_gemini
from pydantic import BaseModel, Field

_SENTINEL = LlmResponse()
_FORBIDDEN_VERTEX_JSON_SCHEMA_KEYS = {
    "const",
    "discriminator",
    "exclusiveMaximum",
    "exclusiveMinimum",
}
_SUPPORTED_VERTEX_JSON_SCHEMA_KEYS = {
    "$defs",
    "$ref",
    "additionalProperties",
    "anyOf",
    "description",
    "default",
    "enum",
    "example",
    "format",
    "items",
    "maxItems",
    "maxLength",
    "maxProperties",
    "maximum",
    "minItems",
    "minLength",
    "minProperties",
    "minimum",
    "nullable",
    "pattern",
    "properties",
    "propertyOrdering",
    "required",
    "title",
    "type",
}


def _schema_keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for child in value.values() for key in _schema_keys(child)}
    if isinstance(value, list):
        return {key for child in value for key in _schema_keys(child)}
    return set()


def _unsupported_schema_keywords(schema: dict) -> set[str]:
    unsupported = set(schema) - _SUPPORTED_VERTEX_JSON_SCHEMA_KEYS
    for key in ("properties", "$defs"):
        children = schema.get(key)
        if isinstance(children, dict):
            for child in children.values():
                if isinstance(child, dict):
                    unsupported |= _unsupported_schema_keywords(child)
    for key in ("items", "additionalProperties"):
        child = schema.get(key)
        if isinstance(child, dict):
            unsupported |= _unsupported_schema_keywords(child)
    for key in ("anyOf", "oneOf", "prefixItems"):
        children = schema.get(key)
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict):
                    unsupported |= _unsupported_schema_keywords(child)
    return unsupported


def _adapt(schema: type[BaseModel], allowed_tools: tuple[str, ...] | None = None) -> dict:
    adapter = getattr(vertex_gemini, "to_vertex_response_schema", None)
    assert adapter is not None, "Vertex needs an explicit response schema transport adapter"
    try:
        return adapter(schema, allowed_tools=allowed_tools)
    except TypeError:
        return adapter(schema)


@pytest.mark.parametrize(
    "output_schema",
    [
        action_planner.spec().output_schema,
        objective_compiler.spec().output_schema,
        incident_directive_compiler.spec().output_schema,
    ],
)
def test_vertex_transport_removes_only_provider_incompatible_schema_keywords(
    output_schema: type[BaseModel],
) -> None:
    schema = _adapt(output_schema)

    assert not (_schema_keys(schema) & _FORBIDDEN_VERTEX_JSON_SCHEMA_KEYS)
    assert schema["type"] == "object"
    assert schema["properties"]


def test_vertex_transport_preserves_domain_constraints_for_post_validation() -> None:
    schema = _adapt(action_planner.spec().output_schema)
    verification = schema["$defs"]["PlannedVerification"]["properties"]

    assert verification["window_value"]["minimum"] == 0
    assert "exclusiveMinimum" not in verification["window_value"]


def test_vertex_transport_preserves_constraints_supported_by_native_schema() -> None:
    planner = _adapt(action_planner.spec().output_schema)
    objective = _adapt(objective_compiler.spec().output_schema)

    assert planner["$defs"]["PlannedPlan"]["properties"]["key"]["minLength"] == 1
    clarification = objective["$defs"]["ClarificationOption"]["properties"]
    assert clarification["label"]["maxLength"] > 0
    assert clarification["value"]["pattern"]


def test_planner_parameter_schema_uses_a_bounded_json_string_transport() -> None:
    allowed_tools = ("update_product_price", "pause_bundle", "reorder_storefront")
    schema = _adapt(action_planner.spec().output_schema, allowed_tools)
    planned_step = schema["$defs"]["PlannedStep"]
    parameters = schema["$defs"]["PlannedStep"]["properties"]["parameters"]

    assert planned_step["properties"]["tool"]["enum"] == list(allowed_tools)
    assert parameters["type"] == "string"
    assert "JSON-encoded object" in parameters["description"]


def test_planner_transport_stays_bounded_when_context_is_unavailable() -> None:
    schema = _adapt(action_planner.spec().output_schema)
    parameters = schema["$defs"]["PlannedStep"]["properties"]["parameters"]

    assert parameters["type"] == "string"


def test_planner_parameter_schema_forbids_steps_when_no_tools_are_allowed() -> None:
    schema = _adapt(action_planner.spec().output_schema, ())
    parameters = schema["$defs"]["PlannedStep"]["properties"]["parameters"]
    steps = schema["$defs"]["PlannedPlan"]["properties"]["steps"]

    assert parameters["type"] == "string"
    assert steps["maxItems"] == 0


def test_incident_directive_schema_uses_a_bounded_json_string_transport() -> None:
    schema = _adapt(incident_directive_compiler.spec().output_schema)
    directive_variants = schema["properties"]["directive"]["anyOf"]

    assert directive_variants[0]["type"] == "string"
    assert "JSON-encoded directive object" in directive_variants[0]["description"]
    assert directive_variants[1] == {"type": "null"}
    assert "$defs" not in schema


@pytest.mark.parametrize(
    "output_schema",
    [
        commerce_director.spec().output_schema,
        action_planner.spec().output_schema,
        risk_auditor.spec().output_schema,
        objective_compiler.spec().output_schema,
        incident_directive_compiler.spec().output_schema,
        verifier_summary.spec().output_schema,
        morning_brief.spec().output_schema,
    ],
)
def test_every_stage_uses_only_the_documented_vertex_response_schema_subset(
    output_schema: type[BaseModel],
) -> None:
    assert _unsupported_schema_keywords(_adapt(output_schema)) == set()


def test_vertex_transport_rejects_an_unknown_schema_keyword() -> None:
    class UnsupportedContract(BaseModel):
        even_number: int = Field(multiple_of=2)

    with pytest.raises(ValueError, match="multipleOf"):
        _adapt(UnsupportedContract)


async def test_vertex_model_sends_a_normalized_native_response_schema(monkeypatch) -> None:
    captured: dict = {}

    async def fake_parent(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse]:
        del self
        captured["response_schema"] = llm_request.config.response_schema
        captured["response_json_schema"] = llm_request.config.response_json_schema
        captured["stream"] = stream
        yield _SENTINEL

    monkeypatch.setattr(Gemini, "generate_content_async", fake_parent)
    model = vertex_gemini.MargviaVertexLlm(model="gemini-3.7-flash")
    request = LlmRequest(
        contents=[
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text=context_message(
                            {"eligible_actions": ["update_product_price", "pause_bundle"]}
                        )
                    )
                ],
            )
        ],
        config=types.GenerateContentConfig(response_schema=action_planner.spec().output_schema),
    )

    responses = [response async for response in model.generate_content_async(request)]

    assert responses == [_SENTINEL]
    assert captured["stream"] is False
    assert captured["response_schema"] == _adapt(
        action_planner.spec().output_schema,
        ("update_product_price", "pause_bundle"),
    )
    assert captured["response_json_schema"] is None


async def test_vertex_model_rehydrates_planner_parameter_strings(monkeypatch) -> None:
    async def fake_parent(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse]:
        del self, llm_request, stream
        yield LlmResponse(
            content=types.Content(
                role="model",
                parts=[
                    types.Part.from_text(
                        text=json.dumps(
                            {
                                "plans": [
                                    {
                                        "steps": [
                                            {
                                                "tool": "update_product_price",
                                                "parameters": '{"sku":"SKU-1","new_price":12.0}',
                                            }
                                        ]
                                    }
                                ]
                            }
                        )
                    )
                ],
            )
        )

    monkeypatch.setattr(Gemini, "generate_content_async", fake_parent)
    model = vertex_gemini.MargviaVertexLlm(model="gemini-3.7-flash")
    request = LlmRequest(
        contents=[
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text=context_message({"eligible_actions": ["update_product_price"]})
                    )
                ],
            )
        ],
        config=types.GenerateContentConfig(response_schema=action_planner.spec().output_schema),
    )

    [response] = [response async for response in model.generate_content_async(request)]
    payload = json.loads(response.content.parts[0].text)

    assert payload["plans"][0]["steps"][0]["parameters"] == {
        "sku": "SKU-1",
        "new_price": 12.0,
    }


@pytest.mark.parametrize(
    "malformed_payload",
    [
        {"plans": 1},
        {"plans": [{"steps": True}]},
    ],
)
async def test_vertex_model_leaves_malformed_planner_shapes_for_stage_repair(
    monkeypatch, malformed_payload: dict
) -> None:
    raw_text = json.dumps(malformed_payload)

    async def fake_parent(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse]:
        del self, llm_request, stream
        yield LlmResponse(
            content=types.Content(
                role="model",
                parts=[types.Part.from_text(text=raw_text)],
            )
        )

    monkeypatch.setattr(Gemini, "generate_content_async", fake_parent)
    model = vertex_gemini.MargviaVertexLlm(model="gemini-3.7-flash")
    request = LlmRequest(
        contents=[
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text=context_message({"eligible_actions": ["update_product_price"]})
                    )
                ],
            )
        ],
        config=types.GenerateContentConfig(response_schema=action_planner.spec().output_schema),
    )

    [response] = [response async for response in model.generate_content_async(request)]

    assert response.content.parts[0].text == raw_text


async def test_vertex_model_rehydrates_incident_directive_strings(monkeypatch) -> None:
    async def fake_parent(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse]:
        del self, llm_request, stream
        yield LlmResponse(
            content=types.Content(
                role="model",
                parts=[
                    types.Part.from_text(
                        text=json.dumps(
                            {
                                "status": "READY",
                                "directive": json.dumps(
                                    {
                                        "kind": "EXECUTE_ACTION",
                                        "tool": "request_restock",
                                        "parameters": {
                                            "sku": "SKU-1",
                                            "units": 10,
                                            "lead_time_days": 2,
                                        },
                                    }
                                ),
                                "reason_code": None,
                            }
                        )
                    )
                ],
            )
        )

    monkeypatch.setattr(Gemini, "generate_content_async", fake_parent)
    model = vertex_gemini.MargviaVertexLlm(model="gemini-3.7-flash")
    request = LlmRequest(
        contents=[
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=context_message({"allowed_tools": []}))],
            )
        ],
        config=types.GenerateContentConfig(
            response_schema=incident_directive_compiler.spec().output_schema
        ),
    )

    [response] = [response async for response in model.generate_content_async(request)]
    payload = json.loads(response.content.parts[0].text)

    assert payload["directive"] == {
        "kind": "EXECUTE_ACTION",
        "tool": "request_restock",
        "parameters": {"sku": "SKU-1", "units": 10, "lead_time_days": 2},
    }
