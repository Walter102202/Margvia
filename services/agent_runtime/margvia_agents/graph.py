"""ADK wiring: stage specs and the per-stage invoker (PRD 15.1).

Each LLM stage is its own :class:`google.adk.agents.llm_agent.LlmAgent` with a
strict output schema and a static, versioned instruction template embedding the
``MARGVIA_STAGE: <name>`` marker. Stages are invoked individually through the
real ADK :class:`~google.adk.runners.Runner` against a shared ADK session per
workflow run (``workflow_run_id`` maps to the native ``session_id``); the
deterministic stages between them are plain Python in :mod:`margvia_agents.runner`.

Structured per-run context travels in the user message under the
``MARGVIA_CONTEXT_JSON:`` header, keeping the instruction template constant so
``prompt_template_hash`` is stable across runs (PRD 24.8: template id/version/
hash are persisted, prompt bodies are not).

Schema policy (PRD 15.3): on invalid output the invoker performs exactly one
repair retry; a second failure raises :class:`SchemaViolationError`, which the
workflow runner maps to ``FAILED_SCHEMA`` with zero tool calls.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from google.adk.agents.llm_agent import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from margvia_obs import business_span
from pydantic import BaseModel, ValidationError

if TYPE_CHECKING:
    from .recorder import RunRecorder

APP_NAME = "margvia_agents"
USER_ID = "agent"

STAGE_MARKER_PREFIX = "MARGVIA_STAGE: "
CONTEXT_HEADER = "MARGVIA_CONTEXT_JSON:"
REPAIR_HEADER = "MARGVIA_SCHEMA_REPAIR:"
#: Bounded output per stage. The bound exists because LiteLLM reserves the
#: model's ENTIRE output window (65536 tokens on the models we reach through
#: OpenRouter) against provider credit on every call, which exhausts a balance
#: in a handful of runs. It must stay generous enough for a thinking model:
#: reasoning tokens are drawn from this same budget before the answer is
#: emitted, so a bound tight enough to save credit on a non-reasoning model
#: truncates a reasoning one into FAILED_SCHEMA. 8192 is ~8x the largest
#: observed stage output and still an eighth of the reserved window.
DEFAULT_MAX_OUTPUT_TOKENS = 8192
STAGE_MAX_OUTPUT_TOKENS = {"ActionPlanner": 16384}


class StageError(Exception):
    """A model stage failed for a non-schema reason (provider error, empty output)."""


class SchemaViolationError(Exception):
    """A stage output failed schema validation twice (initial + one repair retry)."""

    def __init__(self, stage: str, detail: str) -> None:
        # The pydantic detail goes into str(exc): anything that logs the exception
        # generically (the eval runner, tracebacks) must name the culprit field,
        # not just the stage.
        summary = " ".join(detail.split())[:300] or "no validation detail"
        super().__init__(
            f"stage {stage} failed schema validation after one repair retry: {summary}"
        )
        self.stage = stage
        self.detail = detail


@dataclass(frozen=True)
class StageSpec:
    """Everything needed to build and audit one LLM stage."""

    name: str
    prompt_template_id: str
    prompt_template_version: str
    prompt_template_hash: str
    instruction: str
    output_schema: type[BaseModel]
    temperature: float


@dataclass
class StageCall:
    """Raw result of one model call through the ADK Runner."""

    text: str
    usage_metadata: Any
    model_version: str | None
    adk_invocation_id: str | None
    adk_event_id: str | None
    latency_ms: int
    #: ``"<error_code>: <error_message>"`` when the provider flagged the response as
    #: an error (safety/prompt block, no-content finish). Such a response is still
    #: billed and still carries usage metadata, so it must be recorded before the
    #: stage fails (PRD 24.5, 26 Observability).
    error: str | None = None


def template_hash(instruction: str) -> str:
    """SHA-256 of the static instruction template (PRD 24.5 ``prompt_template_hash``)."""
    return hashlib.sha256(instruction.encode("utf-8")).hexdigest()


def context_message(context: dict[str, Any]) -> str:
    """Serialize the structured stage context as the user message body."""
    return f"{CONTEXT_HEADER}\n{json.dumps(context, sort_keys=True, default=str)}"


def repair_message(context: dict[str, Any], error: str) -> str:
    """Repair-retry message: the validation error plus the original context block."""
    return (
        f"{REPAIR_HEADER} Your previous output failed schema validation: {error[:500]}\n"
        "Return ONLY a valid JSON object matching the output schema.\n"
        f"{context_message(context)}"
    )


def extract_json_payload(text: str) -> dict[str, Any]:
    """Parse the stage output text as a JSON object.

    Tolerates fenced blocks and leading/trailing prose: reasoning models
    reached through LiteLLM (OpenRouter merges the reasoning stream into the
    text) often emit thinking prose before the JSON object. The schema
    validation downstream stays the only correctness gate — this only finds
    the object.
    """
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:]
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        parsed = None
        start = cleaned.find("{")
        while start != -1:
            try:
                candidate, _end = decoder.raw_decode(cleaned, start)
            except json.JSONDecodeError:
                candidate = None
            if isinstance(candidate, dict):
                parsed = candidate
                break
            start = cleaned.find("{", start + 1)
        if parsed is None:
            raise
    if not isinstance(parsed, dict):
        raise ValueError("stage output is valid JSON but not an object")
    return parsed


def output_token_limit(stage_name: str) -> int:
    """Bound provider output while giving the reasoning-heavy planner room."""
    return STAGE_MAX_OUTPUT_TOKENS.get(stage_name, DEFAULT_MAX_OUTPUT_TOKENS)


class StageInvoker:
    """Runs one LLM stage at a time through the real ADK Runner.

    A single :class:`InMemorySessionService` is shared across stages; each
    workflow run supplies its own ``session_id`` so all of that run's stage
    invocations share one ADK session (PRD 15.1).
    """

    def __init__(self, model: BaseLlm | str, session_service: InMemorySessionService) -> None:
        self._model = model
        self._session_service = session_service

    async def ensure_session(self, session_id: str) -> str:
        """Create the shared ADK session for a workflow run (idempotent)."""
        existing = await self._session_service.get_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=session_id
        )
        if existing is None:
            await self._session_service.create_session(
                app_name=APP_NAME, user_id=USER_ID, session_id=session_id
            )
        return session_id

    def _build_runner(self, spec: StageSpec) -> Runner:
        config = types.GenerateContentConfig(
            temperature=spec.temperature,
            # Bounded output: every stage answers a fixed schema, never long
            # prose. Without this, litellm reserves the model's full output
            # window (e.g. 65536 tokens) against provider credit per call. The
            # planner gets a larger bound because reasoning tokens consume this
            # same budget before its 2-4 plan JSON is emitted.
            max_output_tokens=output_token_limit(spec.name),
        )
        agent = LlmAgent(
            name=spec.name,
            model=self._model,
            instruction=spec.instruction,
            output_schema=spec.output_schema,
            include_contents="none",
            generate_content_config=config,
        )
        return Runner(app_name=APP_NAME, agent=agent, session_service=self._session_service)

    async def call_once(self, spec: StageSpec, session_id: str, message: str) -> StageCall:
        """One model turn for ``spec`` inside the shared session; returns the raw call.

        A provider-flagged error response is returned (with its usage metadata) via
        :attr:`StageCall.error` rather than raised, so the caller can persist the
        billed call before failing the stage.
        """
        runner = self._build_runner(spec)
        started = time.monotonic()
        final_text = ""
        usage = None
        model_version: str | None = None
        invocation_id: str | None = None
        event_id: str | None = None
        error: str | None = None
        async for event in runner.run_async(
            user_id=USER_ID,
            session_id=session_id,
            new_message=types.Content(role="user", parts=[types.Part.from_text(text=message)]),
        ):
            invocation_id = event.invocation_id or invocation_id
            event_id = event.id or event_id
            if event.usage_metadata is not None:
                usage = event.usage_metadata
            if event.model_version:
                model_version = event.model_version
            if event.error_code or event.error_message:
                error = f"{event.error_code}: {event.error_message}"
            if event.content and event.content.parts:
                texts = [part.text for part in event.content.parts if part.text]
                if texts:
                    final_text = "".join(texts)
        latency_ms = int((time.monotonic() - started) * 1000)
        return StageCall(
            text=final_text,
            usage_metadata=usage,
            model_version=model_version,
            adk_invocation_id=invocation_id,
            adk_event_id=event_id,
            latency_ms=latency_ms,
            error=error,
        )

    async def invoke(
        self,
        spec: StageSpec,
        session_id: str,
        context: dict[str, Any],
        recorder: RunRecorder,
    ) -> BaseModel:
        """Invoke one stage with schema validation and the single repair retry.

        Every model response — valid or not — is recorded as a ModelCallSummary
        (PRD 24.5). A second schema failure raises :class:`SchemaViolationError`.
        """
        last_error = ""
        for attempt in (0, 1):
            message = (
                context_message(context) if attempt == 0 else repair_message(context, last_error)
            )
            with business_span(
                "llm.stage", {"stage": spec.name, "adk_session_id": session_id}
            ):
                call = await self.call_once(spec, session_id, message)
                if call.error is not None:
                    # The provider billed this response (usage metadata is in hand),
                    # so it gets a FAILED ModelCallSummary before the stage fails —
                    # otherwise the spend is invisible to the run (PRD 24.5, 26).
                    await recorder.record_model_call(spec, call, status="FAILED")
                    raise StageError(f"stage {spec.name} model error: {call.error}")
                try:
                    payload = extract_json_payload(call.text)
                    output = spec.output_schema.model_validate(payload)
                except (ValueError, ValidationError) as exc:
                    last_error = str(exc)
                    await recorder.record_model_call(spec, call, status="SCHEMA_INVALID")
                    if attempt == 0:
                        recorder.record_schema_repair()
                    continue
                await recorder.record_model_call(spec, call, status="SUCCESS")
                return output
        raise SchemaViolationError(spec.name, last_error)
