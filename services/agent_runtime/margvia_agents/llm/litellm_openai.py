"""Non-strict OpenAI schema transport over ADK's LiteLlm (litellm backend spec).

OpenAI strict structured outputs cannot express Margvia's open-dict fields
(``Diagnosis.key_evidence``, ``PlannedStep.parameters``,
``PlannedPlan.expected_effect``): strict mode requires every object closed with
``additionalProperties: false``, and ADK's translator hardcodes ``strict: true``
for Pydantic schemas, so the request would fail with HTTP 400. This subclass
swaps the stage's Pydantic class for a ``strict: false`` json_schema payload —
a dict shape ADK passes to LiteLLM untouched — so the model still receives the
full schema natively while conformance stays where PRD 15.3 puts it: the
graph's ``model_validate`` plus one repair retry, then ``FAILED_SCHEMA``.
"""

from collections.abc import AsyncGenerator
from typing import Any, override

from google.adk.models.lite_llm import LiteLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from pydantic import BaseModel


def to_response_format(schema: type[BaseModel]) -> dict[str, Any]:
    """Non-strict OpenAI ``response_format`` payload for a stage output schema."""
    return {
        "type": "json_schema",
        "json_schema": {
            "name": schema.__name__,
            "strict": False,
            "schema": schema.model_json_schema(),
        },
    }


class MargviaLiteLlm(LiteLlm):
    """LiteLlm that ships each stage schema as non-strict ``json_schema``."""

    @override
    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse]:
        schema = llm_request.config.response_schema if llm_request.config else None
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            llm_request.config.response_schema = to_response_format(schema)
        async for response in super().generate_content_async(llm_request, stream):
            yield response
