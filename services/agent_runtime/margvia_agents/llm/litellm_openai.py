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

It also carries the per-stage reasoning effort: OpenAI reasoning models take
``reasoning_effort`` (the established mechanism — a ``LiteLlm`` constructor
kwarg), and ADK 2.7.1 has no thinking translation of its own. The stage is
recognized by the same ``MARGVIA_STAGE:`` marker ``FakeGeminiLlm`` routes on;
requests are served by a per-effort delegate cached on the instance (at most
one per distinct level), each inheriting this model's provider workarounds.
"""

from collections.abc import AsyncGenerator
from typing import Any, Final, override

from google.adk.models.lite_llm import LiteLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from pydantic import BaseModel, PrivateAttr

from ..graph import STAGE_MARKER_PREFIX

#: Reasoning effort per stage (Walter, 2026-08-22): the ActionPlanner is the
#: hard hop — 2-4 candidate plans with steps and verification — so it thinks at
#: the model's top level; every other stage works over pre-structured evidence
#: at ``medium``. gpt-5.6-luna accepts none|low|medium|high|xhigh (live 400
#: named that exact set; ``max`` is not in this model's vocabulary).
STAGE_REASONING_EFFORT: Final[dict[str, str]] = {
    "ObjectiveCompiler": "medium",
    "IncidentDirectiveCompiler": "medium",
    "CommerceDirector": "medium",
    "ActionPlanner": "xhigh",
    "RiskAuditor": "medium",
    "VerifierSummary": "medium",
}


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


def normalize_usage(response: LlmResponse) -> LlmResponse:
    """Restate OpenAI token usage in the genai shape the cost catalog prices.

    ``compute_cost_usd`` bills the genai contract, where ``candidates`` and
    ``thoughts`` are disjoint buckets that sum into the total. OpenAI's are not:
    ``reasoning_tokens`` is an itemization *inside* ``output_tokens``, billed at
    the output rate — and ADK maps ``candidates_token_count`` from
    ``completion_tokens`` while separately mapping ``thoughts_token_count`` from
    ``completion_tokens_details.reasoning_tokens`` (``lite_llm.py``). Priced as
    genai, every reasoning token is charged twice; with the ActionPlanner at
    ``xhigh`` that is most of the output on the most expensive stage.

    Subtracting the overlap here — rather than special-casing the provider in the
    pricing math, which is correct for Gemini and must stay that way — leaves
    ``prompt + candidates + thoughts`` equal to OpenAI's own total.
    """
    usage = response.usage_metadata
    if usage is None:
        return response
    thoughts = usage.thoughts_token_count
    candidates = usage.candidates_token_count
    if thoughts and candidates and candidates >= thoughts:
        usage.candidates_token_count = candidates - thoughts
    return response


def _find_stage(llm_request: LlmRequest) -> str | None:
    """The ``MARGVIA_STAGE:`` marker, if present (same convention as FakeGeminiLlm)."""
    system = llm_request.config.system_instruction if llm_request.config else None
    texts = [system] if isinstance(system, str) else []
    texts.extend(
        part.text
        for content in llm_request.contents
        for part in content.parts or []
        if part.text
    )
    for text in texts:
        for line in text.splitlines():
            if line.startswith(STAGE_MARKER_PREFIX):
                return line[len(STAGE_MARKER_PREFIX) :].strip()
    return None


class MargviaLiteLlm(LiteLlm):
    """LiteLlm shipping non-strict ``json_schema`` plus per-stage reasoning effort."""

    _effort_delegates: dict[str, LiteLlm] = PrivateAttr(default_factory=dict)

    @override
    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse]:
        schema = llm_request.config.response_schema if llm_request.config else None
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            llm_request.config.response_schema = to_response_format(schema)
        effort = STAGE_REASONING_EFFORT.get(_find_stage(llm_request) or "")
        if effort is None:
            # No marker or unmapped stage: the provider's default effort.
            async for response in super().generate_content_async(llm_request, stream):
                yield normalize_usage(response)
            return
        async for response in self._for_effort(effort).generate_content_async(
            llm_request, stream
        ):
            yield normalize_usage(response)

    def _for_effort(self, effort: str) -> LiteLlm:
        delegate = self._effort_delegates.get(effort)
        if delegate is None:
            delegate = LiteLlm(
                model=self.model, **{**self._additional_args, "reasoning_effort": effort}
            )
            self._effort_delegates[effort] = delegate
        return delegate
