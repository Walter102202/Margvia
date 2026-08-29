"""Provider-flagged error responses are billed, so they must be recorded (PRD 24.5, 26).

ADK sets ``error_code``/``error_message`` on the event for a safety-blocked,
prompt-blocked or no-content response while still carrying the response's
``usage_metadata`` — Gemini bills those tokens. The stage must persist a FAILED
:class:`ModelCallSummary` before failing, otherwise the spend is invisible to the
run summary and the response leaves no audit record.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from decimal import Decimal

import pytest
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.sessions import InMemorySessionService
from google.genai import types
from margvia_agents.agents import action_planner, commerce_director
from margvia_agents.graph import StageError, StageInvoker, output_token_limit
from margvia_agents.recorder import RunRecorder
from margvia_platform.ports import Platform

from .conftest import GOAL_ID, INCIDENT_ID, STORE_ID

ERROR_PROMPT_TOKENS = 1500
ERROR_THOUGHT_TOKENS = 900


def test_reasoning_heavy_planner_has_a_larger_bounded_output_budget() -> None:
    assert output_token_limit(action_planner.STAGE_NAME) == 16384
    assert output_token_limit(commerce_director.STAGE_NAME) == 8192
    # Both bounds must stay well clear of a thinking model's reasoning budget:
    # those tokens are spent from this same allowance before the JSON is
    # emitted, so a bound sized for a non-reasoning model truncates a
    # reasoning one into FAILED_SCHEMA.


class ErrorGeminiLlm(BaseLlm):
    """Yields exactly what ADK builds for a blocked/no-content candidate: an
    error-coded response that still carries usage metadata."""

    model: str = "fake-gemini"

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse]:
        yield LlmResponse(
            error_code="MAX_TOKENS",
            error_message="max tokens reached",
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=ERROR_PROMPT_TOKENS,
                thoughts_token_count=ERROR_THOUGHT_TOKENS,
                total_token_count=ERROR_PROMPT_TOKENS + ERROR_THOUGHT_TOKENS,
            ),
            model_version="fake-gemini-001",
        )


async def test_model_error_response_is_recorded_before_the_stage_fails(
    platform: Platform,
) -> None:
    invoker = StageInvoker(ErrorGeminiLlm(), InMemorySessionService())
    recorder = RunRecorder(
        platform,
        workflow_run_id="run_modelerror01",
        trigger_type="signal",
        trigger_ref="sig_test00000001",
        store_id=STORE_ID,
        model_name="fake-gemini",
        goal_id=GOAL_ID,
        incident_id=INCIDENT_ID,
        adk_session_id="run_modelerror01",
    )
    await invoker.ensure_session("run_modelerror01")

    with pytest.raises(StageError) as excinfo:
        await invoker.invoke(
            commerce_director.spec(), "run_modelerror01", {"probe": 1}, recorder
        )
    assert "MAX_TOKENS" in str(excinfo.value)

    calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", "run_modelerror01")]
    )
    assert len(calls) == 1, "the billed error response must leave an audit record"
    call = calls[0]
    assert call["status"] == "FAILED"
    assert call["agent_stage"] == commerce_director.STAGE_NAME
    assert call["goal_id"] == GOAL_ID and call["incident_id"] == INCIDENT_ID
    # The billed usage is attributed, not discarded.
    assert call["usage"]["prompt_tokens"] == ERROR_PROMPT_TOKENS
    assert call["usage"]["thought_tokens"] == ERROR_THOUGHT_TOKENS
    assert Decimal(call["estimated_cost_usd"]) > 0
    assert call["pricing_catalog_version"]

    # ...and the run summary reflects the real spend.
    assert recorder.summary.model_call_count == 1
    assert recorder.summary.token_totals.prompt_tokens == ERROR_PROMPT_TOKENS
    assert recorder.summary.estimated_model_cost_usd == Decimal(call["estimated_cost_usd"])
