"""Vertex Gemini transport used by executable Margvia runtimes.

Vertex's ``response_schema`` accepts only the narrower ``types.Schema``
dialect. Margvia's Pydantic contracts intentionally use full JSON Schema
features (exclusive bounds and discriminated unions), so this adapter sends a
provider-compatible native ``response_schema`` dict while the graph keeps the
Pydantic class as the authoritative post-response validator.
"""

import json
from collections.abc import AsyncGenerator
from copy import deepcopy
from typing import Any, override

from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from pydantic import BaseModel

_SUPPORTED_VERTEX_JSON_SCHEMA_KEYS = frozenset(
    {
        "$defs",
        "$ref",
        "additionalProperties",
        "anyOf",
        "default",
        "description",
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
)
_DROPPED_VERTEX_JSON_SCHEMA_KEYS = frozenset({"discriminator"})
_PLANNER_PARAMETER_TRANSPORT_NOTE = (
    "For Vertex transport only, encode every step.parameters object as a JSON string. "
    "The decoded string must contain exactly the selected tool's parameter fields and "
    "typed values."
)
_INCIDENT_DIRECTIVE_TRANSPORT_NOTE = (
    "For Vertex transport only, encode the directive object as a JSON string. "
    "The decoded string must contain the complete typed directive, including nested "
    "parameters or goal-contract changes."
)


def _adapt_schema_node(schema: dict[str, Any]) -> dict[str, Any]:
    """Translate one JSON Schema node into Vertex's supported dialect."""
    adapted: dict[str, Any] = {}
    exclusive_minimum = schema.get("exclusiveMinimum")
    exclusive_maximum = schema.get("exclusiveMaximum")

    for key, value in schema.items():
        if key in _DROPPED_VERTEX_JSON_SCHEMA_KEYS or key in {
            "exclusiveMaximum",
            "exclusiveMinimum",
        }:
            continue
        if key == "const":
            adapted["enum"] = [deepcopy(value)]
        elif key == "oneOf" and isinstance(value, list):
            variants = [
                _adapt_schema_node(child) if isinstance(child, dict) else deepcopy(child)
                for child in value
            ]
            adapted["anyOf"] = [*adapted.get("anyOf", []), *variants]
        elif key not in _SUPPORTED_VERTEX_JSON_SCHEMA_KEYS:
            raise ValueError(f"unsupported Vertex response schema keyword: {key}")
        elif key in {"properties", "$defs"} and isinstance(value, dict):
            adapted[key] = {
                name: _adapt_schema_node(child) if isinstance(child, dict) else deepcopy(child)
                for name, child in value.items()
            }
        elif key == "anyOf" and isinstance(value, list):
            adapted[key] = [
                _adapt_schema_node(child) if isinstance(child, dict) else deepcopy(child)
                for child in value
            ]
        elif key in {"items", "additionalProperties"} and isinstance(value, dict):
            adapted[key] = _adapt_schema_node(value)
        else:
            adapted[key] = deepcopy(value)

    if exclusive_minimum is not None:
        current = adapted.get("minimum")
        adapted["minimum"] = (
            exclusive_minimum if current is None else max(current, exclusive_minimum)
        )
    if exclusive_maximum is not None:
        current = adapted.get("maximum")
        adapted["maximum"] = (
            exclusive_maximum if current is None else min(current, exclusive_maximum)
        )
    return adapted


def to_vertex_response_schema(
    schema: type[BaseModel], *, allowed_tools: tuple[str, ...] | None = None
) -> dict[str, Any]:
    """Return the transport schema; Pydantic remains the strict validator."""
    adapted = _adapt_schema_node(schema.model_json_schema())
    planned_step = (adapted.get("$defs") or {}).get("PlannedStep")
    if isinstance(planned_step, dict):
        selected_tools = (
            tuple(dict.fromkeys(allowed_tools)) if allowed_tools is not None else None
        )
        tool_schema = (planned_step.get("properties") or {}).get("tool")
        if isinstance(tool_schema, dict) and selected_tools:
            tool_schema["enum"] = list(selected_tools)
        parameters = (planned_step.get("properties") or {}).get("parameters")
        if isinstance(parameters, dict):
            parameters.clear()
            parameters.update(
                {
                    "type": "string",
                    "description": (
                        "A JSON-encoded object containing exactly the selected tool "
                        "parameter fields and typed values."
                    ),
                }
            )
            if selected_tools == ():
                planned_plan = (adapted.get("$defs") or {}).get("PlannedPlan")
                steps = (
                    (planned_plan.get("properties") or {}).get("steps")
                    if isinstance(planned_plan, dict)
                    else None
                )
                if isinstance(steps, dict):
                    steps["maxItems"] = 0
    if schema.__name__ == "DirectiveCompilation":
        adapted.pop("$defs", None)
        directive = (adapted.get("properties") or {}).get("directive")
        if isinstance(directive, dict):
            directive.clear()
            directive["anyOf"] = [
                {
                    "type": "string",
                    "description": (
                        "A JSON-encoded directive object matching exactly one supported "
                        "incident directive variant."
                    ),
                },
                {"type": "null"},
            ]
    return adapted


def _allowed_tools_from_request(llm_request: LlmRequest) -> tuple[str, ...] | None:
    """Read the stable structured context block carried by every stage call."""
    from ..graph import CONTEXT_HEADER

    marker = f"{CONTEXT_HEADER}\n"
    for content in reversed(llm_request.contents):
        for part in reversed(content.parts or []):
            text = part.text or ""
            marker_index = text.rfind(marker)
            if marker_index < 0:
                continue
            try:
                context = json.loads(text[marker_index + len(marker) :].strip())
            except json.JSONDecodeError:
                return None
            if not isinstance(context, dict):
                return None
            tools = context.get("eligible_actions")
            if tools is None:
                tools = context.get("allowed_actions")
            if isinstance(tools, list) and all(isinstance(tool, str) for tool in tools):
                return tuple(tools)
            return None
    return None


def _rehydrate_planner_parameters(response: LlmResponse) -> LlmResponse:
    """Decode the planner's bounded nested-JSON transport before ADK validates it."""
    if response.content is None:
        return response
    for part in response.content.parts or []:
        if not part.text:
            continue
        try:
            payload = json.loads(part.text)
        except json.JSONDecodeError:
            continue
        changed = False
        if isinstance(payload, dict):
            plans = payload.get("plans")
            if not isinstance(plans, list):
                continue
            for plan in plans:
                if not isinstance(plan, dict):
                    continue
                steps = plan.get("steps")
                if not isinstance(steps, list):
                    continue
                for step in steps:
                    if not isinstance(step, dict) or not isinstance(step.get("parameters"), str):
                        continue
                    try:
                        decoded = json.loads(step["parameters"])
                    except json.JSONDecodeError:
                        continue
                    if isinstance(decoded, dict):
                        step["parameters"] = decoded
                        changed = True
        if changed:
            part.text = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    return response


def _rehydrate_incident_directive(response: LlmResponse) -> LlmResponse:
    """Decode the directive union's nested-JSON transport before validation."""
    if response.content is None:
        return response
    for part in response.content.parts or []:
        if not part.text:
            continue
        try:
            payload = json.loads(part.text)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict) or not isinstance(payload.get("directive"), str):
            continue
        try:
            directive = json.loads(payload["directive"])
        except json.JSONDecodeError:
            continue
        if isinstance(directive, dict):
            payload["directive"] = directive
            part.text = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    return response


class MargviaVertexLlm(Gemini):
    """Gemini model with an explicit Vertex project and inference location."""

    @override
    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse]:
        config = llm_request.config
        schema = config.response_schema if config else None
        planner_transport = False
        directive_transport = False
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            planner_transport = schema.__name__ == "CandidatePlanSet"
            directive_transport = schema.__name__ == "DirectiveCompilation"
            config.response_schema = to_vertex_response_schema(
                schema,
                allowed_tools=_allowed_tools_from_request(llm_request),
            )
            config.response_json_schema = None
            if planner_transport and isinstance(config.system_instruction, str):
                config.system_instruction = (
                    f"{config.system_instruction}\n{_PLANNER_PARAMETER_TRANSPORT_NOTE}"
                )
            if directive_transport and isinstance(config.system_instruction, str):
                config.system_instruction = (
                    f"{config.system_instruction}\n{_INCIDENT_DIRECTIVE_TRANSPORT_NOTE}"
                )
        async for response in super().generate_content_async(llm_request, stream):
            if planner_transport:
                response = _rehydrate_planner_parameters(response)
            if directive_transport:
                response = _rehydrate_incident_directive(response)
            yield response
