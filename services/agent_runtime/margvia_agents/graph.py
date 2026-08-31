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
from collections.abc import Callable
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
#: emitted (Gemini counts thoughts against ``max_output_tokens`` too), so a
#: bound tight enough to save credit on a non-reasoning model truncates a
#: reasoning one into FAILED_SCHEMA. 8192 is ~8x the largest observed stage
#: output and still an eighth of the reserved window. These are the defaults;
#: the deployment sets them through ``Settings.model_max_output_tokens`` /
#: ``model_planner_max_output_tokens`` (``MARGVIA_MODEL_*`` in the env), which
#: the runner hands to :class:`StageInvoker`.
DEFAULT_MAX_OUTPUT_TOKENS = 8192
#: The ActionPlanner reasons over 2-4 candidate plans before its JSON, so it
#: gets its own, larger bound. Named here rather than imported from the stage
#: module to keep this module free of the agents package (which imports it).
PLANNER_STAGE_NAME = "ActionPlanner"
PLANNER_MAX_OUTPUT_TOKENS = 16384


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
    """Everything needed to build and audit one LLM stage.

    ``post_validate`` is the seam for a contract the output schema cannot state
    on its own because it depends on the run's context — "every entity you name
    must exist in what you were shown". It runs immediately after schema
    validation and inside the same guard, so raising ``ValueError`` there enters
    the single PRD 15.3 repair retry exactly like a malformed field.
    """

    name: str
    prompt_template_id: str
    prompt_template_version: str
    prompt_template_hash: str
    instruction: str
    output_schema: type[BaseModel]
    temperature: float
    post_validate: Callable[[BaseModel], None] | None = None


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
    text) often emit thinking prose before the JSON object. The answer is the
    LAST top-level object in the text, because the reasoning comes first and
    may itself quote a JSON fragment — a draft, a field it is weighing — which
    the first-object rule would return in its place. The schema validation
    downstream stays the only correctness gate — this only finds the object.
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
                candidate, end = decoder.raw_decode(cleaned, start)
            except json.JSONDecodeError:
                candidate, end = None, start + 1
            if isinstance(candidate, dict):
                # Keep scanning past this object: a later one is the answer.
                parsed = candidate
                start = cleaned.find("{", end)
            else:
                start = cleaned.find("{", start + 1)
        if parsed is None:
            raise
    if not isinstance(parsed, dict):
        raise ValueError("stage output is valid JSON but not an object")
    return parsed


def output_token_limit(
    stage_name: str,
    *,
    default: int = DEFAULT_MAX_OUTPUT_TOKENS,
    planner: int = PLANNER_MAX_OUTPUT_TOKENS,
) -> int:
    """Bound provider output while giving the reasoning-heavy planner room."""
    return planner if stage_name == PLANNER_STAGE_NAME else default


def google_genai_output_schema(output_schema: type[BaseModel]) -> dict[str, Any]:
    """Return the strict model's schema in the subset Google GenAI accepts.

    ``google-genai`` resolves Pydantic references before validating the schema
    with :class:`google.genai.types.Schema`. The provider does not support
    numeric ``exclusiveMinimum``/``exclusiveMaximum`` keywords or
    discriminated-union ``oneOf``/``discriminator`` metadata, and requires an
    ``anyOf`` node to contain no sibling fields. The closest supported inclusive
    bounds and bare ``anyOf`` alternatives still guide structured generation;
    the original Pydantic model remains the authoritative, strict validator.
    """
    schema = output_schema.model_json_schema()

    definitions = schema.get("$defs")

    def expose_typed_tool_parameters(
        definition_name: str,
        *,
        excluded_tools: frozenset[str] = frozenset(),
        policy_only_keys: dict[str, frozenset[str]] | None = None,
    ) -> None:
        """Replace a provider-only free-form parameter dict with gateway shapes."""
        if not isinstance(definitions, dict):
            return
        target = definitions.get(definition_name)
        properties = target.get("properties") if isinstance(target, dict) else None
        parameters = properties.get("parameters") if isinstance(properties, dict) else None
        if not (
            isinstance(parameters, dict)
            and parameters.get("additionalProperties") is True
        ):
            return

        tool_schema = properties.get("tool")
        tool_enum = tool_schema.get("enum") if isinstance(tool_schema, dict) else None
        if isinstance(tool_enum, list) and excluded_tools:
            tool_schema["enum"] = [tool for tool in tool_enum if tool not in excluded_tools]

        from margvia_tools.params import PARAM_MODELS

        alternatives: list[dict[str, str]] = []
        for tool, model in PARAM_MODELS.items():
            if tool in excluded_tools:
                continue
            definition = model.model_json_schema()
            nested_definitions = definition.pop("$defs", {})
            for name, nested in nested_definitions.items():
                existing = definitions.get(name)
                if existing is not None and existing != nested:
                    raise ValueError(f"conflicting provider schema definition {name!r}")
                definitions[name] = nested

            for key in (policy_only_keys or {}).get(tool, frozenset()):
                definition.setdefault("properties", {}).setdefault(
                    key,
                    {
                        "description": "Proposal-only policy context; not sent to the gateway.",
                        "title": key.replace("_", " ").title(),
                        "type": "number",
                    },
                )

            name = model.__name__
            existing = definitions.get(name)
            if existing is not None and existing != definition:
                raise ValueError(f"conflicting provider schema definition {name!r}")
            definitions[name] = definition
            alternatives.append({"$ref": f"#/$defs/{name}"})

        required = target.setdefault("required", [])
        if "parameters" not in required:
            required.append("parameters")
        properties["parameters"] = {
            "anyOf": alternatives,
        }

    # These runtime models intentionally retain a plain dict: their validators
    # select the gateway model from ``tool`` and preserve the audited payload.
    # A plain dict reaches Vertex with no named fields, so structured decoding
    # can only produce ``parameters={}``. The provider gets the complete typed
    # registry while Pydantic remains the authoritative validator after the call.
    if isinstance(definitions, dict) and "PlannedStep" in definitions:
        # Local import avoids a graph -> agents cycle during module load; this
        # branch exists only in CandidatePlanSet's schema.
        from .agents.schemas import POLICY_ONLY_PARAMETER_KEYS

        expose_typed_tool_parameters(
            "PlannedStep", policy_only_keys=POLICY_ONLY_PARAMETER_KEYS
        )
        # Gemini 3.7 rejects the otherwise valid nested planner schema when the
        # bounded steps array wraps the typed parameter union. Removing this
        # provider-only hint keeps every concrete tool shape while Pydantic and
        # the prompt still enforce the authoritative 0-3 step contract.
        planned_plan = definitions.get("PlannedPlan")
        planned_properties = (
            planned_plan.get("properties") if isinstance(planned_plan, dict) else None
        )
        steps = (
            planned_properties.get("steps")
            if isinstance(planned_properties, dict)
            else None
        )
        if isinstance(steps, dict):
            steps.pop("maxItems", None)
    expose_typed_tool_parameters(
        "ExecuteActionDirective", excluded_tools=frozenset({"rollback_action"})
    )

    def adapt(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                adapt(item)
            return
        if not isinstance(node, dict):
            return

        if "exclusiveMinimum" in node:
            boundary = node.pop("exclusiveMinimum")
            node["minimum"] = max(node.get("minimum", boundary), boundary)
        if "exclusiveMaximum" in node:
            boundary = node.pop("exclusiveMaximum")
            node["maximum"] = min(node.get("maximum", boundary), boundary)
        if "oneOf" in node:
            if "anyOf" in node:
                raise ValueError("provider schema cannot combine oneOf and anyOf")
            node["anyOf"] = node.pop("oneOf")
        node.pop("discriminator", None)

        for value in node.values():
            adapt(value)

        # Pydantic wraps an optional discriminated union as
        # anyOf([{oneOf: model refs}, {type: null}]). google-genai's
        # handle_null_fields flattens the sole non-null item by copying its
        # nested anyOf and then accidentally deleting that same key. Flatten it
        # here instead, preserving all non-null model alternatives. The field's
        # absence represents None because Pydantic did not put it in ``required``.
        any_of = node.get("anyOf")
        if isinstance(any_of, list) and len(any_of) == 2:
            null_items = [
                item
                for item in any_of
                if isinstance(item, dict) and item.get("type") == "null"
            ]
            nested_items = [
                item
                for item in any_of
                if isinstance(item, dict) and isinstance(item.get("anyOf"), list)
            ]
            if len(null_items) == 1 and len(nested_items) == 1:
                nested = nested_items[0]
                node["anyOf"] = nested["anyOf"]

        # Vertex rejects any sibling whatsoever beside anyOf, even fields that
        # google.genai.types.Schema accepts locally (title, default, nullable,
        # type). Every alternative already carries its own concrete type.
        if "anyOf" in node:
            alternatives = node["anyOf"]
            node.clear()
            node["anyOf"] = alternatives

    adapt(schema)
    return schema


class StageInvoker:
    """Runs one LLM stage at a time through the real ADK Runner.

    A single :class:`InMemorySessionService` is shared across stages; each
    workflow run supplies its own ``session_id`` so all of that run's stage
    invocations share one ADK session (PRD 15.1).
    """

    def __init__(
        self,
        model: BaseLlm | str,
        session_service: InMemorySessionService,
        *,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        planner_max_output_tokens: int = PLANNER_MAX_OUTPUT_TOKENS,
    ) -> None:
        self._model = model
        self._session_service = session_service
        self._max_output_tokens = max_output_tokens
        self._planner_max_output_tokens = planner_max_output_tokens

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
            max_output_tokens=output_token_limit(
                spec.name,
                default=self._max_output_tokens,
                planner=self._planner_max_output_tokens,
            ),
        )
        agent = LlmAgent(
            name=spec.name,
            model=self._model,
            instruction=spec.instruction,
            output_schema=google_genai_output_schema(spec.output_schema),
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
                    if spec.post_validate is not None:
                        spec.post_validate(output)
                except (ValueError, ValidationError) as exc:
                    last_error = str(exc)
                    await recorder.record_model_call(spec, call, status="SCHEMA_INVALID")
                    if attempt == 0:
                        await recorder.record_schema_repair()
                    continue
                await recorder.record_model_call(spec, call, status="SUCCESS")
                return output
        raise SchemaViolationError(spec.name, last_error)
