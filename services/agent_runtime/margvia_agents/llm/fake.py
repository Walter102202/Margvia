"""FakeGeminiLlm: deterministic test and evaluation double.

A real :class:`google.adk.models.base_llm.BaseLlm` subclass (``model="fake-gemini"``)
so the entire ADK execution path — LlmAgent, Runner, session, events — is
identical in tests/evals and executable runtimes; only the injected model swaps.

Behavior:

- Routes on the ``MARGVIA_STAGE: <name>`` marker found in the request (system
  instruction or contents).
- Returns deterministic, schema-valid JSON derived ONLY from the structured
  ``MARGVIA_CONTEXT_JSON`` block embedded in the request — evidence is echoed
  or derived, never invented.
- Fabricates deterministic ``usage_metadata``: ``prompt_tokens =
  ceil(request_chars / 4)``, stage-dependent candidate and thought token counts,
  so the whole cost pipeline runs locally (PRD 24.5-24.7).
- Test-only failure injection: :meth:`inject_invalid_json` makes the next N
  responses for a stage syntactically invalid, exercising the schema-repair
  path (PRD 15.3).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import AsyncGenerator, Iterator, Mapping
from typing import Any, Final

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import Field

from ..graph import CONTEXT_HEADER, REPAIR_HEADER, STAGE_MARKER_PREFIX

FAKE_MODEL_NAME: Final[str] = "fake-gemini"
FAKE_MODEL_VERSION: Final[str] = "fake-gemini-001"

#: Deterministic fabricated candidate/thought token counts per stage (120-400 band).
STAGE_CANDIDATE_TOKENS: Final[dict[str, int]] = {
    "ObjectiveCompiler": 220,
    "IncidentDirectiveCompiler": 180,
    "CommerceDirector": 140,
    "ActionPlanner": 400,
    "RiskAuditor": 180,
    "VerifierSummary": 120,
    "MorningBriefWriter": 200,
}
STAGE_THOUGHT_TOKENS: Final[dict[str, int]] = {
    "ObjectiveCompiler": 60,
    "IncidentDirectiveCompiler": 50,
    "CommerceDirector": 40,
    "ActionPlanner": 160,
    "RiskAuditor": 120,
    "VerifierSummary": 20,
    "MorningBriefWriter": 40,
}

#: Compiler defaults for values the demo sentence does not state (demo config).
DEFAULT_MIN_MARGIN: Final[float] = 0.25
DEFAULT_BUDGET: Final[float] = 300.0
DEFAULT_HORIZON_DAYS: Final[int] = 7
DEFAULT_MAX_PRICE_CHANGE: Final[float] = 0.08
DEFAULT_MAX_DISCOUNT: Final[float] = 0.15
DEFAULT_MAX_STOCKOUT: Final[float] = 0.10
RELAXED_MAX_STOCKOUT: Final[float] = 0.20
DEFAULT_MAX_DOWNSIDE: Final[float] = 200.0
DEFAULT_MIN_CONFIDENCE: Final[float] = 0.60

# Single source of truth lives next to the compiler prompt (v2 lists it verbatim).
from ..agents.objective_compiler import COMPILER_ALLOWED_ACTIONS  # noqa: E402
from ..agents.schemas import POLICY_ONLY_PARAMETER_KEYS  # noqa: E402

# The outcome memory the stages are asked to honour (PRD 15.4): the fake reads
# ``prior_outcomes`` with the same deterministic helpers the runner's guard
# uses, so the local path exercises the memory end to end.
from ..memory import concern_text, first_conflict, harmful_index  # noqa: E402


def _request_char_count(llm_request: LlmRequest) -> int:
    total = 0
    system = llm_request.config.system_instruction
    if isinstance(system, str):
        total += len(system)
    elif system is not None:
        total += len(str(system))
    for content in llm_request.contents:
        for part in content.parts or []:
            if part.text:
                total += len(part.text)
    return total


def _request_texts(llm_request: LlmRequest) -> Iterator[str]:
    system = llm_request.config.system_instruction
    if isinstance(system, str):
        yield system
    for content in llm_request.contents:
        for part in content.parts or []:
            if part.text:
                yield part.text


def _find_stage(llm_request: LlmRequest) -> str | None:
    for text in _request_texts(llm_request):
        for line in text.splitlines():
            if line.startswith(STAGE_MARKER_PREFIX):
                return line[len(STAGE_MARKER_PREFIX) :].strip()
    return None


def _find_context(llm_request: LlmRequest) -> dict[str, Any]:
    for text in _request_texts(llm_request):
        index = text.find(CONTEXT_HEADER)
        if index >= 0:
            block = text[index + len(CONTEXT_HEADER) :].strip()
            try:
                parsed = json.loads(block)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
    return {}


def _is_repair(llm_request: LlmRequest) -> bool:
    return any(REPAIR_HEADER in text for text in _request_texts(llm_request))


def _string_values(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _string_values(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _string_values(item)


class FakeGeminiLlm(BaseLlm):
    """Deterministic Gemini stand-in routing on the ``MARGVIA_STAGE`` marker."""

    model: str = FAKE_MODEL_NAME
    #: Test-only hook: stage name -> how many upcoming responses are invalid JSON.
    invalid_json_counts: dict[str, int] = Field(default_factory=dict)
    #: Test-only hook: stage name -> raw response texts served FIFO before the
    #: deterministic generator (exercises semantically invalid but well-formed
    #: JSON, e.g. gateway-rejected step parameters).
    queued_response_texts: dict[str, list[str]] = Field(default_factory=dict)
    #: Observability for tests: every routed request as (stage, context, repair?).
    seen_requests: list[dict[str, Any]] = Field(default_factory=list)


    def inject_invalid_json(self, stage: str, times: int = 1) -> None:
        """Make the next ``times`` responses for ``stage`` syntactically invalid JSON."""
        self.invalid_json_counts[stage] = self.invalid_json_counts.get(stage, 0) + times

    def inject_response_text(self, stage: str, text: str) -> None:
        """Queue ``text`` verbatim as the next response for ``stage`` (test-only)."""
        self.queued_response_texts.setdefault(stage, []).append(text)

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse]:
        stage = _find_stage(llm_request)
        if stage is None:
            raise ValueError("FakeGeminiLlm: no MARGVIA_STAGE marker found in the request")
        context = _find_context(llm_request)
        self.seen_requests.append(
            {"stage": stage, "context": context, "repair": _is_repair(llm_request)}
        )

        if self.invalid_json_counts.get(stage, 0) > 0:
            self.invalid_json_counts[stage] -= 1
            text = "{ this is deliberately not valid JSON"
        elif self.queued_response_texts.get(stage):
            text = self.queued_response_texts[stage].pop(0)
        else:
            payload = generate_stage_output(stage, context)
            text = json.dumps(payload, sort_keys=True)

        prompt_tokens = math.ceil(_request_char_count(llm_request) / 4)
        candidate_tokens = STAGE_CANDIDATE_TOKENS.get(stage, 150)
        thought_tokens = STAGE_THOUGHT_TOKENS.get(stage, 50)
        yield LlmResponse(
            content=types.Content(role="model", parts=[types.Part.from_text(text=text)]),
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=prompt_tokens,
                candidates_token_count=candidate_tokens,
                thoughts_token_count=thought_tokens,
                total_token_count=prompt_tokens + candidate_tokens + thought_tokens,
            ),
            model_version=FAKE_MODEL_VERSION,
        )


# --- stage generators (pure functions of the structured context) ------------------------------


def generate_stage_output(stage: str, context: dict[str, Any]) -> dict[str, Any]:
    """Deterministic schema-valid output for ``stage`` derived only from ``context``."""
    generator = _STAGE_GENERATORS.get(stage)
    if generator is None:
        raise ValueError(f"FakeGeminiLlm: unknown stage {stage!r}")
    return generator(context)


_NUMBER_WORDS: Final[dict[str, int]] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "uno": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
    "seis": 6,
    "siete": 7,
}

_DIRECTIVE_TOOL_PHRASES: Final[dict[str, tuple[str, ...]]] = {
    "request_restock": ("request_restock", "restock", "replenish", "order", "reponer"),
    "update_product_price": (
        "update_product_price",
        "change price",
        "changing price",
        "price change",
        "lower price",
        "reduce price",
        "cambiar precio",
        "baja el precio",
        "bajar el precio",
        "reduce el precio",
    ),
    "update_product_discount": (
        "update_product_discount",
        "discount",
        "descuento",
    ),
    "pause_campaign": ("pause_campaign", "pause campaign", "pausar campaña"),
    "pause_bundle": ("pause_bundle", "pause bundle", "pausar bundle"),
    "reorder_storefront": ("reorder_storefront", "reorder storefront"),
    "set_featured_product": ("set_featured_product", "feature product"),
}

_PRICE_GUIDANCE_POSITIVE: Final[tuple[str, ...]] = (
    "change prices",
    "lower prices",
    "reduce prices",
    "cambiar los precios",
    "baja los precios",
    "bajar los precios",
    "reduce los precios",
)

#: A negation reverses the merchant's price intent only when it binds to the
#: price verb: adjacent, or elsewhere in the same clause. Every gap excludes the
#: clause separators ``.,;:`` so a match can never reach across a clause break --
#: "Do not wait, reduce prices today." asks for lower prices, and reading its
#: leading "do not" as an exclusion would invert the merchant's instruction.
_PRICE_NEGATION_PATTERNS: Final[tuple[str, ...]] = (
    r"\b(?:do not|don't|dont|not|never|without|shouldn't|shouldnt|won't|wont|can't|cant)"
    r"\b[^.,;:]{0,16}"
    r"\b(?:lower\w*|reduc\w*|chang\w*)\b[^.,;:]{0,16}\bprices?\b",
    r"\b(?:no|sin)\b[^.,;:]{0,16}\b(?:baj\w*|reduc\w*|cambi\w*)\b"
    r"[^.,;:]{0,16}\bprecios?\b",
)


def _compile_incident_directive(context: dict[str, Any]) -> dict[str, Any]:
    """Compile common local-demo language without inventing execution authority."""
    source = str(context.get("source_text") or "").strip()
    prior = list(context.get("prior_instructions") or [])
    if prior and prior[-1].get("status") == "NEEDS_CLARIFICATION":
        source = " ".join(
            [str(item.get("source_text") or "") for item in prior[-3:]] + [source]
        ).strip()
    text = source.casefold().replace("’", "'").replace("‘", "'")

    explanation = _fake_explanation_topic(text)
    if explanation is not None:
        return _ready("REQUEST_EXPLANATION", topic=explanation)

    disposition = _fake_close_disposition(text)
    if disposition is not None:
        return _ready("ACCEPT_AND_CLOSE", disposition=disposition)

    amendment = _fake_goal_change(text)
    if amendment is not None:
        return _ready("AMEND_GOAL_CONTRACT", change=amendment)

    price_directive = _compile_price_intent(text, context)
    if price_directive is not None:
        return price_directive

    if _contains_any(
        text,
        ("another approach", "different approach", "try again", "replan", "re-plan", "replante"),
    ):
        preferred: list[str] = []
        excluded: list[str] = []
        if _contains_any(text, _DIRECTIVE_TOOL_PHRASES["request_restock"]):
            preferred.append("request_restock")
        if _contains_any(
            text,
            ("without changing price", "don't change price", "do not change price", "sin cambiar precio"),
        ):
            excluded.append("update_product_price")
        return _ready(
            "REQUEST_REPLAN",
            scope="CURRENT_INCIDENT_NEXT_RUN",
            preferred_tools=preferred,
            excluded_tools=excluded,
        )

    requested_tool = _mentioned_tool(text)
    if requested_tool == "request_restock":
        sku = _resolve_sku(text, list(context.get("entities") or []))
        units = _parse_units(text)
        lead_time_days = _parse_lead_time_days(text)
        missing: list[str] = []
        if sku is None:
            missing.append("directive.parameters.sku")
        if units is None:
            missing.append("directive.parameters.units")
        if lead_time_days is None:
            missing.append("directive.parameters.lead_time_days")
        if missing:
            reason = "UNKNOWN_ENTITY" if sku is None else "MISSING_ACTION_PARAMETERS"
            return {
                "status": "NEEDS_CLARIFICATION",
                "directive": None,
                "reason_code": reason,
                "missing_fields": missing,
            }
        return _ready(
            "EXECUTE_ACTION",
            tool="request_restock",
            parameters={"sku": sku, "units": units, "lead_time_days": lead_time_days},
        )

    if requested_tool is not None:
        parameters = context.get("action_parameters") or context.get("parameters")
        if not isinstance(parameters, dict) or not parameters:
            return {
                "status": "NEEDS_CLARIFICATION",
                "directive": None,
                "reason_code": "MISSING_ACTION_PARAMETERS",
                "missing_fields": ["directive.parameters"],
            }
        return _ready("EXECUTE_ACTION", tool=requested_tool, parameters=parameters)

    if _contains_any(text, ("do it", "continue", "go ahead", "hazlo", "sigue")):
        return {
            "status": "NEEDS_CLARIFICATION",
            "directive": None,
            "reason_code": "AMBIGUOUS_INTENT",
            "missing_fields": ["directive.kind"],
        }
    if "horizon" in text or "goal window" in text:
        return {
            "status": "UNSUPPORTED",
            "directive": None,
            "reason_code": "UNSUPPORTED_GOAL_CHANGE",
            "missing_fields": [],
        }
    return {
        "status": "UNSUPPORTED",
        "directive": None,
        "reason_code": "UNSUPPORTED_ACTION",
        "missing_fields": [],
    }


def _ready(kind: str, **fields: Any) -> dict[str, Any]:
    return {
        "status": "READY",
        "directive": {"kind": kind, **fields},
        "reason_code": None,
        "missing_fields": [],
    }


def _contains_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(phrase in text for phrase in phrases)


def _compile_price_intent(text: str, context: dict[str, Any]) -> dict[str, Any] | None:
    tool = "update_product_price"
    allowed_actions = set(context.get("allowed_actions") or [])
    if any(re.search(pattern, text) for pattern in _PRICE_NEGATION_PATTERNS):
        if "allowed_actions" in context and tool not in allowed_actions:
            return {
                "status": "UNSUPPORTED",
                "directive": None,
                "reason_code": "UNSUPPORTED_ACTION",
                "missing_fields": [],
            }
        return _ready(
            "REQUEST_REPLAN",
            scope="CURRENT_INCIDENT_NEXT_RUN",
            preferred_tools=[],
            excluded_tools=[tool],
        )

    exact_phrases = _DIRECTIVE_TOOL_PHRASES[tool]
    broad = _contains_any(text, _PRICE_GUIDANCE_POSITIVE)
    if not broad and not _contains_any(text, exact_phrases):
        return None

    provided = context.get("action_parameters") or context.get("parameters")
    if isinstance(provided, dict) and provided:
        return _ready("EXECUTE_ACTION", tool=tool, parameters=provided)

    sku = _resolve_sku(text, list(context.get("entities") or []))
    new_price = _parse_new_price(text)
    if sku is not None and new_price is not None:
        return _ready(
            "EXECUTE_ACTION",
            tool=tool,
            parameters={"sku": sku, "new_price": new_price},
        )

    if broad and sku is None and new_price is None:
        if tool not in allowed_actions:
            return {
                "status": "UNSUPPORTED",
                "directive": None,
                "reason_code": "UNSUPPORTED_ACTION",
                "missing_fields": [],
            }
        return _ready(
            "REQUEST_REPLAN",
            scope="CURRENT_INCIDENT_NEXT_RUN",
            preferred_tools=[tool],
            excluded_tools=[],
        )

    missing: list[str] = []
    if sku is None:
        missing.append("directive.parameters.sku")
    if new_price is None:
        missing.append("directive.parameters")
    return {
        "status": "NEEDS_CLARIFICATION",
        "directive": None,
        "reason_code": "UNKNOWN_ENTITY" if sku is None else "MISSING_ACTION_PARAMETERS",
        "missing_fields": missing,
    }


def _mentioned_tool(text: str) -> str | None:
    if "request" in text and _contains_any(text, ("unit", "lead time", "inventory")):
        return "request_restock"
    for tool, phrases in _DIRECTIVE_TOOL_PHRASES.items():
        if _contains_any(text, phrases):
            return tool
    return None


def _resolve_sku(text: str, entities: list[Any]) -> str | None:
    text_tokens = set(re.findall(r"[a-z0-9]+", text))
    matches: list[str] = []
    for raw in entities:
        if not isinstance(raw, Mapping):
            continue
        sku = str(raw.get("sku") or "").strip()
        if not sku:
            continue
        name = str(raw.get("name") or raw.get("title") or "").casefold()
        sku_text = sku.casefold()
        name_tokens = {token for token in re.findall(r"[a-z0-9]+", name) if len(token) > 2}
        named = sku_text in text or (
            bool(name_tokens) and len(name_tokens & text_tokens) >= min(2, len(name_tokens))
        )
        if named:
            matches.append(sku)
    return matches[0] if len(matches) == 1 else None


def _parse_whole_number(value: str) -> int | None:
    if value.isdigit():
        return int(value)
    return _NUMBER_WORDS.get(value.casefold())


def _parse_lead_time_days(text: str) -> int | None:
    numbers = "|".join((*_NUMBER_WORDS, r"\d+"))
    match = re.search(rf"\b({numbers})(?:\s*-\s*|\s+)days?\b", text)
    if match is None:
        match = re.search(rf"\b({numbers})(?:\s*-\s*|\s+)d[ií]as?\b", text)
    return _parse_whole_number(match.group(1)) if match else None


def _parse_units(text: str) -> int | None:
    match = re.search(r"\b(\d+)(?:\s+[a-z]+){0,4}\s+(?:units?|unidades?)\b", text)
    if match:
        return int(match.group(1))
    lead = _parse_lead_time_days(text)
    for match in re.finditer(r"\b(\d+)\b(?!\s*%)", text):
        value = int(match.group(1))
        tail = text[match.end() : match.end() + 12]
        if lead == value and re.match(r"(?:\s*-\s*|\s+)days?", tail):
            continue
        return value
    return None


def _parse_new_price(text: str) -> float | None:
    token = r"[0-9](?:[0-9.,]*[0-9])?"
    destinations = re.findall(
        rf"\b(?:to|a)\s+(?:usd\s*)?\$?\s*({token})",
        text,
    )
    if len(destinations) == 1:
        return _parse_money(destinations[0])
    return None


def _parse_money(token: str) -> float | None:
    if "," in token and "." in token:
        if token.rfind(".") > token.rfind(","):
            normalized = token.replace(",", "")
        else:
            normalized = token.replace(".", "").replace(",", ".")
    elif "," in token:
        groups = token.split(",")
        if len(groups) > 1 and all(len(group) == 3 for group in groups[1:]):
            normalized = "".join(groups)
        else:
            normalized = token.replace(",", ".")
    elif "." in token and len(token.split(".")) == 2 and len(token.split(".")[1]) == 3:
        return None
    else:
        normalized = token
    try:
        value = float(normalized)
    except ValueError:
        return None
    return value if value > 0 else None


def _fake_explanation_topic(text: str) -> str | None:
    if _contains_any(text, ("why blocked", "why was it blocked", "por qué bloque")):
        return "WHY_BLOCKED"
    if _contains_any(text, ("why no action", "why did nothing", "por qué no actu")):
        return "WHY_NO_ACTION"
    if _contains_any(text, ("what was tried", "what did you try", "qué intent")):
        return "WHAT_WAS_TRIED"
    if _contains_any(text, ("what can i do", "what are my options", "qué puedo hacer")):
        return "WHAT_CAN_I_DO"
    if _contains_any(text, ("current status", "what is the status", "estado actual")):
        return "CURRENT_STATUS"
    return None


def _fake_close_disposition(text: str) -> str | None:
    if _contains_any(text, ("handle externally", "i'll handle", "i will handle", "me encargo")):
        return "HANDLE_EXTERNALLY"
    if _contains_any(text, ("accept no action", "close with no action", "acepto no hacer")):
        return "ACCEPT_NO_ACTION"
    if _contains_any(text, ("accept the risk", "accept residual risk", "acepto el riesgo")):
        return "ACCEPT_RESIDUAL_RISK"
    return None


def _fake_goal_change(text: str) -> dict[str, Any] | None:
    persistent = _contains_any(
        text,
        ("never", "from now on", "again", "goal", "constraint", "policy", "nunca", "restricción"),
    )
    tool = _mentioned_tool(text)
    if persistent and tool is not None:
        if _contains_any(text, ("never", "remove", "exclude", "don't allow", "nunca", "quita")):
            return {"type": "REMOVE_ALLOWED_ACTION", "tool": tool}
        if _contains_any(text, ("allow", "add", "permit", "enable", "permite", "agrega")):
            return {"type": "ADD_ALLOWED_ACTION", "tool": tool}

    path: str | None = None
    if _contains_any(text, ("stockout", "stock out", "quiebre", "out of stock")):
        path = "risk_constraints.maximum_stockout_probability_after_action"
    elif "confidence" in text or "confianza" in text:
        path = "risk_constraints.minimum_plan_confidence"
    elif "margin" in text or "margen" in text:
        path = "hard_constraints.minimum_gross_margin_pct"
    elif "discount" in text or "descuento" in text:
        path = "risk_constraints.maximum_discount_pct"
    elif _contains_any(text, ("price change", "changing price", "cambio de precio")):
        path = "risk_constraints.maximum_price_change_pct_per_action"
    elif _contains_any(text, ("marketing spend", "marketing budget", "presupuesto")):
        path = "hard_constraints.maximum_marketing_spend"
    elif "downside" in text or "pérdida" in text:
        path = "risk_constraints.maximum_expected_downside"
    if path is None:
        return None

    percent = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
    plain = re.search(r"(?:to|at|a|en)\s*\$?(\d+(?:\.\d+)?)", text)
    if percent:
        value = float(percent.group(1)) / 100.0
    elif plain:
        value = float(plain.group(1))
    else:
        return None
    return {"type": "SET_CONSTRAINT_VALUE", "constraint_path": path, "new_value": value}


def _compile_goal(context: dict[str, Any]) -> dict[str, Any]:
    """Parse the PRD section 1 demo sentence pattern into a section 10.2 contract draft."""
    source_text = str(context.get("source_text", ""))
    messages = context.get("messages")
    user_messages = [
        str(message.get("content", ""))
        for message in messages
        if isinstance(message, Mapping) and message.get("role") == "user"
    ] if isinstance(messages, list) else []
    conversation_text = " ".join([source_text, *user_messages])
    text = conversation_text.lower()
    latest_text = (user_messages[-1] if user_messages else source_text).lower()
    guided = context.get("guided") is True

    revenue_patterns = (
        r"\b(?:maximi[sz]e|grow|increase|boost|raise)\s+(?:net\s+)?revenue\b",
        r"\b(?:grow|increase|boost)\s+sales\b",
        r"\bsell(?:ing)?\s+more\b",
        r"\bmore\s+revenue\b",
        r"\b(?:maximizar|aumentar)\s+(?:los\s+)?ingresos\b",
        r"\bvender\s+m[aá]s\b",
    )
    latest_confirms_objective = any(re.search(pattern, latest_text) for pattern in revenue_patterns)
    conversation_confirms_objective = any(
        re.search(pattern, text) for pattern in revenue_patterns
    )
    latest_is_incompatible = bool(
        re.search(
            r"\b(?:minimi[sz]e|reduce|lower|decrease)\s+(?:net\s+)?(?:revenue|sales)\b",
            latest_text,
        )
        or re.search(
            r"\b(?:maximi[sz]e|grow|increase|improve|reduce|minimi[sz]e)\s+"
            r"(?:customer\s+)?(?:churn|nps|profit|gross\s+margin)\b",
            latest_text,
        )
    )
    if latest_is_incompatible and not latest_confirms_objective:
        return {
            "supported": False,
            "explanation": (
                "Only 'maximize net_revenue' objectives are supported in the MVP; "
                "the stated objective is outside that scope."
            ),
            "contract": None,
            "status": "unsupported",
            "assistant_message": (
                "I can help you maximize store revenue. Would you like to work toward that goal?"
            ),
            "confirmed_fields": [],
            "question": {
                "field": "objective",
                "prompt": "Would you like to maximize net revenue?",
                "options": [
                    {
                        "label": "Yes, maximize revenue",
                        "value": "Maximize net revenue",
                        "recommended": True,
                    }
                ],
            },
        }
    objective_confirmed = latest_confirms_objective or conversation_confirms_objective
    if not objective_confirmed and not guided:
        return {
            "supported": False,
            "explanation": "The objective does not identify supported net-revenue maximization.",
            "contract": None,
            "status": "unsupported",
            "assistant_message": (
                "I can help you maximize store revenue. Would you like to work toward that goal?"
            ),
            "confirmed_fields": [],
            "question": {
                "field": "objective",
                "prompt": "Would you like to maximize net revenue?",
                "options": [
                    {
                        "label": "Yes, maximize revenue",
                        "value": "Maximize net revenue",
                        "recommended": True,
                    }
                ],
            },
        }

    margin_match = re.search(
        r"margin\s+(?:above|over|at\s+least|of\s+at\s+least)\s+(\d+(?:\.\d+)?)\s*%", text
    )
    minimum_margin = float(margin_match.group(1)) / 100.0 if margin_match else DEFAULT_MIN_MARGIN

    budget_match = re.search(
        r"(?:no\s+more\s+than|at\s+most|under|up\s+to|less\s+than|spending)\D{0,30}?"
        r"\$\s*(\d+(?:\.\d+)?)",
        text,
    )
    budget = float(budget_match.group(1)) if budget_match else DEFAULT_BUDGET

    horizon_days = DEFAULT_HORIZON_DAYS
    days_match = re.search(r"(\d+)\s*(?:days?|días?)", text)
    if "this week" in text or "one week" in text or "esta semana" in text:
        horizon_days = 7
    elif days_match:
        horizon_days = int(days_match.group(1))

    stockout_averse = "stockout" in text
    has_horizon = bool(days_match) or any(
        marker in text for marker in ("this week", "one week", "esta semana")
    )
    uses_recommended_guardrails = any(
        marker in text
        for marker in (
            "recommended guardrails",
            "recommended limits",
            "keep current safeguards",
            "use the defaults",
            "límites recomendados",
            "limites recomendados",
            "usa los límites",
            "usa los limites",
        )
    )
    has_explicit_guardrails = margin_match is not None and budget_match is not None
    confirmed_fields: list[str] = []
    if objective_confirmed:
        confirmed_fields.append("objective")
    if objective_confirmed and has_horizon:
        confirmed_fields.append("horizon")
    if objective_confirmed and has_horizon and (
        has_explicit_guardrails or uses_recommended_guardrails
    ):
        confirmed_fields.append("guardrails")
    if not guided:
        confirmed_fields = ["objective", "horizon", "guardrails"]

    status = "ready"
    question: dict[str, Any] | None = None
    assistant_message = "Parsed a supported maximize net_revenue objective."
    if guided and not objective_confirmed:
        status = "clarifying"
        assistant_message = "Let’s turn that into a clear operating goal."
        question = {
            "field": "objective",
            "prompt": "Would you like to focus on maximizing net revenue?",
            "options": [
                {
                    "label": "Yes, maximize revenue",
                    "value": "Maximize net revenue",
                    "recommended": True,
                }
            ],
        }
    elif guided and not has_horizon:
        status = "clarifying"
        assistant_message = "Got it: you want to grow sales. How long should we work toward this goal?"
        question = {
            "field": "horizon",
            "prompt": "Which horizon do you prefer?",
            "options": [
                {
                    "label": "7 days · recommended",
                    "value": "7 days",
                    "recommended": True,
                },
                {
                    "label": "14 days",
                    "value": "14 days",
                    "recommended": False,
                },
            ],
        }
    elif guided and not (has_explicit_guardrails or uses_recommended_guardrails):
        status = "clarifying"
        assistant_message = (
            "Great. For safe operation I can use a 25% minimum margin and a $300 maximum budget."
        )
        question = {
            "field": "guardrails",
            "prompt": "Should we use these recommended limits, or would you like to adjust them?",
            "options": [
                {
                    "label": "Use recommended limits",
                    "value": "Use the recommended guardrails",
                    "recommended": True,
                }
            ],
        }
    elif guided:
        assistant_message = "Your goal is complete and ready for contract review before activation."

    return {
        "supported": True,
        "explanation": "Parsed a supported maximize net_revenue objective.",
        "status": status,
        "assistant_message": assistant_message,
        "confirmed_fields": confirmed_fields,
        "question": question,
        "contract": {
            "source_text": source_text,
            "objective": {
                "metric": "net_revenue",
                "direction": "maximize",
                "target_value": None,
                "comparison_baseline": "forecast_no_action",
            },
            "horizon_days": horizon_days,
            "hard_constraints": {
                "minimum_gross_margin_pct": minimum_margin,
                "maximum_marketing_spend": budget,
            },
            "risk_constraints": {
                "maximum_price_change_pct_per_action": DEFAULT_MAX_PRICE_CHANGE,
                "maximum_discount_pct": min(
                    DEFAULT_MAX_DISCOUNT, round(minimum_margin / 2, 4)
                ),
                "maximum_stockout_probability_after_action": (
                    DEFAULT_MAX_STOCKOUT if stockout_averse else RELAXED_MAX_STOCKOUT
                ),
                "maximum_expected_downside": DEFAULT_MAX_DOWNSIDE,
                "minimum_plan_confidence": DEFAULT_MIN_CONFIDENCE,
            },
            "allowed_actions": list(COMPILER_ALLOWED_ACTIONS),
        },
    }


def _diagnose(context: dict[str, Any]) -> dict[str, Any]:
    signal = context.get("signal")
    snapshot = context.get("snapshot") or {}
    if signal:
        severity = str(signal.get("severity", "medium"))
        urgency = severity if severity in ("low", "medium", "high", "critical") else "medium"
        entities = ", ".join(signal.get("entity_ids") or []) or "the store"
        return {
            "summary": (
                f"{signal.get('type')} detected on {entities}; evidence indicates the active "
                "goal is affected and a bounded response is warranted."
            ),
            "urgency": urgency,
            "signal_type": signal.get("type"),
            "key_evidence": dict(signal.get("evidence") or {}),
            "risks": sorted(str(key) for key in (signal.get("evidence") or {})),
            "recommended_focus": "Mitigate the signal within goal constraints.",
        }
    conversion = snapshot.get("conversion_rate")
    baseline = snapshot.get("baseline_conversion_rate")
    off_track = (
        isinstance(conversion, (int, float))
        and isinstance(baseline, (int, float))
        and baseline > 0
        and conversion < 0.9 * baseline
    )
    trigger_type = context.get("trigger_type", "daily_review")
    return {
        "summary": (
            f"{trigger_type} review: "
            + (
                "conversion is trailing its baseline; consider corrective merchandising."
                if off_track
                else "trajectory is on track; no material deviation observed."
            )
        ),
        "urgency": "medium" if off_track else "low",
        "signal_type": None,
        "key_evidence": {
            "conversion_rate": conversion,
            "baseline_conversion_rate": baseline,
            "rolling_7d_gross_margin_pct": snapshot.get("rolling_7d_gross_margin_pct"),
        },
        "risks": ["conversion_below_baseline"] if off_track else [],
        "recommended_focus": "corrective_merchandising" if off_track else "hold",
    }


# --- planner helpers --------------------------------------------------------------------------


def _catalog(context: dict[str, Any]) -> list[dict[str, Any]]:
    return list(context.get("catalog") or [])


def _by_sku(context: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(item.get("sku")): item for item in _catalog(context)}


def _top_by(context: dict[str, Any], field: str, *, exclude_skus: set[str] | None = None) -> list[dict[str, Any]]:
    exclude = exclude_skus or set()
    rows = [item for item in _catalog(context) if str(item.get("sku")) not in exclude]
    return sorted(rows, key=lambda item: (-(item.get(field) or 0.0), str(item.get("sku"))))


def _storefront(context: dict[str, Any]) -> dict[str, Any]:
    return dict(context.get("storefront") or {})


def _step_fingerprint(tool: Any, parameters: Any) -> str:
    """Identity of one tool call.

    Unset optional parameters are dropped so a proposal matches the ledger
    record of the same call, where the typed parameter model has filled its
    optional fields with ``None``. Policy-only keys are dropped for the same
    reason: a price proposal carries a model-authored ``old_price`` that the
    runner strips before execution, so keeping it would make the proposal's
    fingerprint unmatchable against the rolled-back ledger record (PRD 9.5).
    """
    policy_only = POLICY_ONLY_PARAMETER_KEYS.get(str(tool), frozenset())
    if isinstance(parameters, Mapping):
        parameters = {
            key: value
            for key, value in parameters.items()
            if value is not None and key not in policy_only
        }
    return f"{tool}:{json.dumps(parameters, sort_keys=True, default=str)}"


def _rolled_back_fingerprints(context: dict[str, Any]) -> set[str]:
    """Fingerprints of the tool calls a verification already reversed."""
    return {
        _step_fingerprint(step.get("tool"), step.get("parameters"))
        for step in context.get("rolled_back_steps") or []
    }


def _changes_nothing(step: dict[str, Any], context: dict[str, Any]) -> bool:
    """True when the step's target state already equals the current state.

    A tool call that writes back exactly what the store already holds produces
    a ledger record, an event and a verification while changing no business
    state at all — PRD 25 point 14 asks for a REAL sandbox change, so such a
    candidate must never be proposed (NO_ACTION is the honest alternative).
    Unknown current state is never treated as "no change".
    """
    tool = step.get("tool")
    params = dict(step.get("parameters") or {})
    storefront = _storefront(context)
    if tool == "reorder_storefront":
        current = storefront.get("featured_ids")
        return current is not None and list(params.get("featured_ids") or []) == list(current)
    if tool == "set_featured_product":
        current = storefront.get("featured_product_id")
        return current is not None and params.get("product_id") == current
    if tool == "update_free_shipping_threshold":
        current = storefront.get("free_shipping_threshold")
        return isinstance(current, (int, float)) and float(
            params.get("threshold", -1.0)
        ) == float(current)
    item = _by_sku(context).get(str(params.get("sku")))
    if tool == "update_product_price" and item is not None and item.get("price") is not None:
        return float(params.get("new_price", -1.0)) == float(item["price"])
    if tool == "update_product_discount" and item is not None:
        return float(params.get("discount_pct", -1.0)) == float(item.get("discount_pct") or 0.0)
    if tool == "update_product_status" and item is not None and item.get("active") is not None:
        return bool(params.get("active")) == bool(item["active"])
    if tool == "pause_campaign":
        for campaign in context.get("campaigns") or []:
            if str(campaign.get("campaign_id")) == str(params.get("campaign_id")):
                return campaign.get("status") != "active"
    if tool == "pause_bundle":
        for bundle in context.get("bundles") or []:
            if str(bundle.get("bundle_id")) == str(params.get("bundle_id")):
                return not bundle.get("active")
    return False


def _is_material(plan: dict[str, Any], context: dict[str, Any], rolled_back: set[str]) -> bool:
    """Keep only proposals that would change something and are not a re-issue."""
    steps = plan.get("steps") or []
    if not steps:  # explicit NO_ACTION / hold plans
        return True
    for step in steps:
        if _step_fingerprint(step.get("tool"), step.get("parameters")) in rolled_back:
            return False
    return any(not _changes_nothing(step, context) for step in steps)


def _entity_sku(context: dict[str, Any]) -> str | None:
    signal = context.get("signal") or {}
    catalog = _by_sku(context)
    for entity in signal.get("entity_ids") or []:
        if entity in catalog:
            return str(entity)
    for item in _catalog(context):  # entity may be a product_id
        if item.get("product_id") in (signal.get("entity_ids") or []):
            return str(item.get("sku"))
    return None


def _verification(
    metric: str, direction: str, threshold: float, window_type: str, window_value: float
) -> dict[str, Any]:
    return {
        "primary_metric": metric,
        "expected_direction": direction,
        "success_threshold": threshold,
        "window_type": window_type,
        "window_value": window_value,
    }


def _no_action_plan() -> dict[str, Any]:
    return {
        "key": "no-action",
        "hypothesis": "No action: acting is not clearly beneficial; hold and keep observing.",
        "steps": [],
        "verification": _verification("net_revenue", "increase", 0.0, "days", 1),
        "expected_effect": {},
    }


def _hold_plan() -> dict[str, Any]:
    return {
        "key": "hold-and-observe",
        "hypothesis": "Hold the current strategy and observe the next review window.",
        "steps": [],
        "verification": _verification("net_revenue", "increase", 0.0, "days", 1),
        "expected_effect": {},
    }


def _plan(key: str, hypothesis: str, steps: list[dict[str, Any]], verification: dict[str, Any],
          expected_effect: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "key": key,
        "hypothesis": hypothesis,
        "steps": [
            {"step": index + 1, "tool": step["tool"], "parameters": step["parameters"]}
            for index, step in enumerate(steps)
        ],
        "verification": verification,
        "expected_effect": expected_effect or {},
    }


def _signal_plans(context: dict[str, Any]) -> list[dict[str, Any]]:  # noqa: B006
    signal = context.get("signal") or {}
    signal_type = signal.get("type")
    eligible = set(context.get("eligible_actions") or [])
    constraints = context.get("constraints") or {}
    max_price_pct = float(constraints.get("maximum_price_change_pct_per_action") or 0.05)
    max_discount = float(constraints.get("maximum_discount_pct") or 0.10)
    catalog_by_sku = _by_sku(context)
    plans: list[dict[str, Any]] = []

    def price_step(sku: str, pct: float) -> dict[str, Any] | None:
        item = catalog_by_sku.get(sku)
        if item is None or not item.get("price"):
            return None
        old_price = float(item["price"])
        return {
            "tool": "update_product_price",
            "parameters": {
                "sku": sku,
                "old_price": old_price,
                "new_price": round(old_price * (1 + pct), 2),
            },
        }

    if signal_type == "inventory_plan_at_risk":
        sku = _entity_sku(context)
        evidence = signal.get("evidence") or {}
        threshold = float(evidence.get("resolve_threshold") or 0.40)
        # The mitigation protects the REMAINING horizon: verify late enough that
        # the residual demand-at-risk is measurable against the resolve threshold
        # (stockout probability is always read over the remaining goal horizon).
        verification = _verification("stockout_probability", "decrease", threshold, "days", 4)
        if sku and "request_restock" in eligible:
            # Cover the evidenced shortfall plus half the horizon forecast as a
            # safety-and-noise buffer (the evidence does not carry the safety
            # stock, and Poisson demand needs headroom for the post-action
            # stockout cap). A short lead time keeps the pre-arrival exposure
            # window — which the Monte-Carlo still prices — small.
            forecast = float(evidence.get("forecast_demand_until_goal_end") or 0.0)
            available = float(evidence.get("available_inventory") or 0.0)
            # Prefer the evidence's own shortfall: it nets off replenishment
            # already in flight, where forecast-minus-stock re-orders what is
            # already on its way. Fall back to that older derivation only when
            # the key is absent — never to zero, which would silently under-order.
            reported = evidence.get("unserved_forecast_demand")
            shortfall = (
                float(reported) if reported is not None else max(forecast - available, 0.0)
            )
            units = min(10_000, max(1, math.ceil(shortfall + 0.5 * forecast)))
            plans.append(
                _plan(
                    "request-restock",
                    f"Restocking {units} units of {sku} resolves the supply "
                    "constraint itself: the confirmed inbound covers the "
                    "forecast demand the current stock cannot serve.",
                    [
                        {
                            "tool": "request_restock",
                            "parameters": {
                                "sku": sku,
                                "units": units,
                                "lead_time_days": 2,
                            },
                        }
                    ],
                    verification,
                    {"stockout_probability": threshold},
                )
            )
        if (
            sku
            and "update_product_status" in eligible
            # Only where no supply lever is on the table: while the stock can
            # still be ordered, taking the product off sale forfeits revenue
            # the store could have served. Proposed ahead of the demand-
            # dampening plans below so the truncation to three candidates
            # cannot drop the one honest answer left when nothing can be
            # ordered — the store stops accepting orders it cannot fill.
            and "request_restock" not in eligible
            and catalog_by_sku.get(sku, {}).get("active")
        ):
            plans.append(
                _plan(
                    "stop-selling",
                    f"Taking {sku} off sale stops the store accepting orders it "
                    "cannot fill: no replenishment is available, so every further "
                    "sale past the remaining stock becomes a refund.",
                    [
                        {
                            "tool": "update_product_status",
                            "parameters": {"sku": sku, "active": False},
                        }
                    ],
                    verification,
                    {"stockout_probability": threshold},
                )
            )
        if sku and "update_product_price" in eligible:
            step = price_step(sku, min(0.05, max_price_pct))
            if step:
                plans.append(
                    _plan(
                        "raise-price",
                        f"Raising the price of {sku} within the allowed limit slows demand "
                        "and removes the stockout risk.",
                        [step],
                        verification,
                        {"stockout_probability": threshold},
                    )
                )
        bundle = next(
            (
                b
                for b in sorted(
                    context.get("bundles") or [], key=lambda b: str(b.get("bundle_id"))
                )
                if b.get("active") and sku in (b.get("product_skus") or [])
            ),
            None,
        )
        if bundle and "pause_bundle" in eligible:
            plans.append(
                _plan(
                    "pause-bundle",
                    f"Pausing bundle {bundle['bundle_id']} removes the extra inventory draw "
                    f"on {sku} while preserving standalone demand.",
                    [{"tool": "pause_bundle", "parameters": {"bundle_id": bundle["bundle_id"]}}],
                    verification,
                    {"stockout_probability": threshold},
                )
            )
        elif "set_featured_product" in eligible:
            substitute = next(
                (item for item in _top_by(context, "available", exclude_skus={sku} if sku else set())
                 if item.get("product_id")),
                None,
            )
            if substitute:
                plans.append(
                    _plan(
                        "promote-substitute",
                        f"Featuring {substitute['sku']} shifts demand toward a well-stocked "
                        "substitute.",
                        [
                            {
                                "tool": "set_featured_product",
                                "parameters": {"product_id": substitute["product_id"]},
                            }
                        ],
                        verification,
                    )
                )
        if "reorder_storefront" in eligible:
            # PRD 14.1 "Reduce storefront exposure / promote a substitute with
            # sufficient stock": reorder the storefront around well-stocked
            # substitutes so demand shifts away from the constrained SKU.
            substitutes = [
                item
                for item in _top_by(
                    context, "available", exclude_skus={sku} if sku else set()
                )
                if item.get("product_id")
            ]
            if substitutes:
                plans.append(
                    _plan(
                        "reduce-exposure",
                        "Reordering the storefront around well-stocked substitutes "
                        f"reduces exposure of {sku or 'the constrained SKU'} and shifts "
                        "demand to items that can absorb it.",
                        [
                            {
                                "tool": "reorder_storefront",
                                "parameters": {
                                    "featured_ids": [
                                        item["product_id"] for item in substitutes[:3]
                                    ]
                                },
                            }
                        ],
                        verification,
                        {"stockout_probability": threshold},
                    )
                )

    elif signal_type == "conversion_drop_detected":
        conversion = context.get("conversion") or {}
        current = conversion.get("rate")
        threshold = (
            round(float(current) * 1.10, 4)
            if isinstance(current, (int, float)) and current
            else 0.05
        )
        # A full-day window so the read covers traffic AFTER the merchandising
        # fix instead of re-reading the burst that triggered the signal.
        verification = _verification("conversion_rate", "increase", threshold, "days", 1)
        top = [item for item in _top_by(context, "available") if item.get("product_id")]
        # PRD 14.2 "Remove an underperforming featured offer": the block that was
        # on display through the drop is the one that failed to convert, so the
        # reorder rotates it out for the best-stocked products shoppers have not
        # just been shown (and stays a real change instead of a rewrite of the
        # ordering already in place).
        featured_now = set(_storefront(context).get("featured_ids") or [])
        fresh = [item for item in top if item["product_id"] not in featured_now] or top
        if "reorder_storefront" in eligible and fresh:
            plans.append(
                _plan(
                    "reorder-storefront",
                    "Rotating the featured block out for well-stocked movers that "
                    "shoppers have not just been shown restores conversion after "
                    "the drop.",
                    [
                        {
                            "tool": "reorder_storefront",
                            "parameters": {
                                "featured_ids": [item["product_id"] for item in fresh[:3]]
                            },
                        }
                    ],
                    verification,
                )
            )
        if "set_featured_product" in eligible and top:
            plans.append(
                _plan(
                    "swap-featured",
                    f"Featuring {top[0]['sku']} replaces an underperforming hero placement.",
                    [
                        {
                            "tool": "set_featured_product",
                            "parameters": {"product_id": top[0]["product_id"]},
                        }
                    ],
                    verification,
                )
            )

    elif signal_type == "margin_floor_at_risk":
        minimum_margin = float(constraints.get("minimum_gross_margin_pct") or 0.30)
        # Success = margin back above the floor with the detector's hysteresis
        # buffer cleared (PRD 13.4), so the incident cannot immediately re-open.
        verification = _verification(
            "gross_margin_pct", "increase", round(minimum_margin + 0.02, 4), "hours", 6
        )
        # PRD 14.3 principal mitigation "pause a campaign tied to a
        # margin-destructive offer": an active campaign converting below the
        # store baseline feeds inefficient discounted demand; pausing it stops
        # the margin bleed while recipients revert to organic behavior.
        def _conversion_ratio(campaign: dict[str, Any]) -> float | None:
            conversion = campaign.get("conversion_rate")
            baseline = campaign.get("baseline_conversion_rate")
            if (
                isinstance(conversion, (int, float))
                and isinstance(baseline, (int, float))
                and conversion > 0
                and baseline > 0
            ):
                return float(conversion) / float(baseline)
            return None

        dilutive = sorted(
            (
                (ratio, str(campaign["campaign_id"]))
                for campaign in context.get("campaigns") or []
                if campaign.get("status") == "active"
                and (ratio := _conversion_ratio(campaign)) is not None
                and ratio < 1.0
            ),
        )
        if "pause_campaign" in eligible and dilutive:
            _, dilutive_id = dilutive[0]
            plans.append(
                _plan(
                    "pause-dilutive-campaign",
                    f"Pausing campaign {dilutive_id}, whose recipients convert below "
                    "the store baseline, stops the discounted demand that is "
                    "diluting gross margin.",
                    [
                        {
                            "tool": "pause_campaign",
                            "parameters": {"campaign_id": dilutive_id},
                        }
                    ],
                    verification,
                )
            )
        discounted = sorted(
            (item for item in _catalog(context) if (item.get("discount_pct") or 0) > 0),
            key=lambda item: (-(item.get("discount_pct") or 0.0), str(item.get("sku"))),
        )
        if "update_product_discount" in eligible and discounted:
            sku = str(discounted[0]["sku"])
            plans.append(
                _plan(
                    "cut-discount",
                    f"Removing the discount on {sku} restores the projected margin above "
                    "the floor.",
                    [
                        {
                            "tool": "update_product_discount",
                            "parameters": {"sku": sku, "discount_pct": 0.0},
                        }
                    ],
                    verification,
                )
            )
        if "update_product_price" in eligible:
            top = _top_by(context, "velocity")
            if top:
                step = price_step(str(top[0]["sku"]), min(0.03, max_price_pct))
                if step:
                    plans.append(
                        _plan(
                            "raise-mover-price",
                            f"A small price increase on {top[0]['sku']} lifts blended margin "
                            "with limited demand impact.",
                            [step],
                            verification,
                        )
                    )

    elif signal_type == "campaign_underperforming":
        campaign_ids = [
            entity
            for entity in (signal.get("entity_ids") or [])
            if any(str(c.get("campaign_id")) == entity for c in context.get("campaigns") or [])
        ]
        campaign_id = campaign_ids[0] if campaign_ids else None
        if campaign_id is None:
            active = sorted(
                (c for c in context.get("campaigns") or [] if c.get("status") == "active"),
                key=lambda c: str(c.get("campaign_id")),
            )
            campaign_id = str(active[0]["campaign_id"]) if active else None
        # PRD 14.4 verification for a pause: no additional spend may burn and the
        # blended margin must hold above the goal floor. A paused campaign has no
        # readable incremental profit anymore, so the margin floor is the
        # deterministic post-pause health read.
        minimum_margin = float(constraints.get("minimum_gross_margin_pct") or 0.30)
        verification = _verification(
            "gross_margin_pct", "increase", minimum_margin, "hours", 4
        )
        if campaign_id and "pause_campaign" in eligible:
            plans.append(
                _plan(
                    "pause-campaign",
                    f"Pausing campaign {campaign_id} stops spend that is not creating "
                    "commercial value.",
                    [{"tool": "pause_campaign", "parameters": {"campaign_id": campaign_id}}],
                    verification,
                )
            )

    elif signal_type == "bundle_opportunity_detected":
        evidence = signal.get("evidence") or {}
        sku_a = evidence.get("sku_a")
        sku_b = evidence.get("sku_b")
        if not (sku_a in catalog_by_sku and sku_b in catalog_by_sku):
            movers = _top_by(context, "velocity")
            if len(movers) >= 2:
                sku_a, sku_b = str(movers[0]["sku"]), str(movers[1]["sku"])
        verification = _verification("net_revenue", "increase", 0.0, "days", 2)
        if sku_a and sku_b and sku_a != sku_b and "create_bundle" in eligible:
            price_a = float(catalog_by_sku[sku_a].get("price") or 0)
            price_b = float(catalog_by_sku[sku_b].get("price") or 0)
            plans.append(
                _plan(
                    "create-bundle",
                    f"Bundling {sku_a} with {sku_b} captures observed purchase affinity.",
                    [
                        {
                            "tool": "create_bundle",
                            "parameters": {
                                "product_skus": [sku_a, sku_b],
                                "bundle_price": round(0.9 * (price_a + price_b), 2),
                                "title": f"Better Together: {sku_a} + {sku_b}",
                            },
                        }
                    ],
                    verification,
                )
            )
        if sku_a and "set_featured_product" in eligible:
            product_id = catalog_by_sku.get(sku_a, {}).get("product_id")
            if product_id:
                plans.append(
                    _plan(
                        "feature-anchor",
                        f"Featuring {sku_a} raises exposure of the affinity anchor product.",
                        [
                            {
                                "tool": "set_featured_product",
                                "parameters": {"product_id": product_id},
                            }
                        ],
                        verification,
                    )
                )

    elif signal_type == "overstock_risk_detected":
        sku = _entity_sku(context)
        observed_supply = (signal.get("evidence") or {}).get("days_of_supply")
        # Success = sell-through cut the detected days-of-supply by >= 25%
        # within the window (echoed from the detector evidence, never invented).
        supply_threshold = (
            round(0.75 * float(observed_supply), 2)
            if isinstance(observed_supply, (int, float)) and observed_supply > 0
            else 45.0
        )
        verification = _verification("days_of_supply", "decrease", supply_threshold, "days", 2)
        if sku and "update_product_discount" in eligible:
            plans.append(
                _plan(
                    "bounded-discount",
                    f"A bounded discount on {sku} accelerates sell-through of excess stock.",
                    [
                        {
                            "tool": "update_product_discount",
                            "parameters": {"sku": sku, "discount_pct": min(0.10, max_discount)},
                        }
                    ],
                    verification,
                )
            )
        if sku and "set_featured_product" in eligible:
            product_id = catalog_by_sku.get(sku, {}).get("product_id")
            if product_id:
                plans.append(
                    _plan(
                        "feature-overstock",
                        f"Featuring {sku} improves sell-through without a margin hit.",
                        [
                            {
                                "tool": "set_featured_product",
                                "parameters": {"product_id": product_id},
                            }
                        ],
                        verification,
                    )
                )

    elif signal_type == "checkout_friction_detected":
        checkout = context.get("checkout") or {}
        current = checkout.get("rate")
        threshold = (
            round(min(0.99, float(current) + 0.05), 4)
            if isinstance(current, (int, float))
            else 0.60
        )
        verification = _verification(
            "checkout_completion_rate", "increase", threshold, "orders", 50
        )
        storefront = context.get("storefront") or {}
        current_threshold = storefront.get("free_shipping_threshold")
        if "update_free_shipping_threshold" in eligible and isinstance(
            current_threshold, (int, float)
        ):
            new_threshold = max(0.0, float(current_threshold) - 10.0)
            plans.append(
                _plan(
                    "lower-shipping-threshold",
                    f"Lowering the free-shipping threshold to {new_threshold} removes the "
                    "dominant abandonment reason.",
                    [
                        {
                            "tool": "update_free_shipping_threshold",
                            "parameters": {"threshold": new_threshold},
                        }
                    ],
                    verification,
                )
            )
        if "update_checkout_message" in eligible:
            plans.append(
                _plan(
                    "checkout-nudge",
                    "A free-shipping nudge in checkout reduces cost-driven abandonment.",
                    [
                        {
                            "tool": "update_checkout_message",
                            "parameters": {
                                "template_id": "free_shipping_nudge",
                                "message": "You are close to free shipping — add one more item.",
                            },
                        }
                    ],
                    verification,
                )
            )

    return plans


def _inherited_campaign_plan(context: dict[str, Any]) -> dict[str, Any] | None:
    """Activation decision on campaigns that were already running (marketing_ledger).

    A campaign running when the goal is activated spends the goal's budget from
    that moment on, so inheriting it is a decision. Deterministic rule: pause
    every active campaign whose measured incremental profit is negative, keep
    the rest (no step). Unknown profit is not evidence of loss and is kept.

    Verification follows the same PRD 14.4 rule as the ``campaign_underperforming``
    pause above: a paused campaign leaves ``BusinessSnapshot.campaigns`` (only
    ACTIVE campaigns are projected), so its ``campaign_incremental_profit`` is
    unreadable the instant the pause executes. The margin floor is the
    deterministic post-pause health read.
    """
    if "pause_campaign" not in set(context.get("eligible_actions") or []):
        return None
    losing = sorted(
        str(campaign["campaign_id"])
        for campaign in context.get("campaigns") or []
        if campaign.get("status") == "active"
        and campaign.get("campaign_id")
        and isinstance(campaign.get("incremental_profit"), (int, float))
        and float(campaign["incremental_profit"]) < 0
    )
    if not losing:
        return None
    kept = sorted(
        str(campaign["campaign_id"])
        for campaign in context.get("campaigns") or []
        if campaign.get("status") == "active"
        and campaign.get("campaign_id")
        and str(campaign["campaign_id"]) not in set(losing)
    )
    hypothesis = (
        "Campaigns already running charge the goal's marketing budget from activation "
        f"onward: {', '.join(losing[:3])} lose money per dollar spent, so pausing them "
        "protects the budget without touching demand that pays for itself."
    )
    if kept:
        hypothesis += f" Keeping {', '.join(kept)}: measured incremental profit is not negative."
    constraints = context.get("constraints") or {}
    minimum_margin = float(constraints.get("minimum_gross_margin_pct") or 0.30)
    return _plan(
        "activation-inherited-campaigns",
        hypothesis,
        [
            {"tool": "pause_campaign", "parameters": {"campaign_id": campaign_id}}
            for campaign_id in losing[:3]
        ],
        _verification("gross_margin_pct", "increase", minimum_margin, "hours", 6),
    )


def _review_plans(context: dict[str, Any]) -> list[dict[str, Any]]:
    """Daily-review / goal-activation proposals: act only on observed underperformance."""
    eligible = set(context.get("eligible_actions") or [])
    conversion = context.get("conversion") or {}
    rate = conversion.get("rate")
    baseline = conversion.get("baseline")
    off_track = (
        isinstance(rate, (int, float))
        and isinstance(baseline, (int, float))
        and baseline > 0
        # A material (>15%) conversion gap; ordinary seed noise around the
        # baseline is not a reason for the strategic loop to churn actions.
        and rate < 0.85 * baseline
    )
    plans: list[dict[str, Any]] = []
    if context.get("trigger_type") == "goal_activated":
        inherited = _inherited_campaign_plan(context)
        if inherited is not None:
            plans.append(inherited)
    if off_track and "reorder_storefront" in eligible:
        top = [item for item in _top_by(context, "available") if item.get("product_id")]
        if top:
            plans.append(
                _plan(
                    "review-reorder",
                    "Conversion trails baseline; reordering the storefront around stocked "
                    "movers is the lowest-risk corrective.",
                    [
                        {
                            "tool": "reorder_storefront",
                            "parameters": {
                                "featured_ids": [item["product_id"] for item in top[:3]]
                            },
                        }
                    ],
                    _verification(
                        "conversion_rate",
                        "increase",
                        round(float(rate) * 1.10, 4) if rate else 0.05,
                        "sessions",
                        100,
                    ),
                )
            )
    return plans


def _plan_candidates(context: dict[str, Any]) -> dict[str, Any]:
    if context.get("signal"):
        plans = _signal_plans(context)
    else:
        plans = _review_plans(context)
    rolled_back = _rolled_back_fingerprints(context)
    plans = [plan for plan in plans if _is_material(plan, context, rolled_back)]
    # Outcome memory (PRD 15.4): a candidate repeating a call the goal already
    # verified HARMFUL (or rolled back) on the same entity in the same
    # direction is not proposed, and the planner says so. Empty memory leaves
    # every output byte-identical.
    remembered: list[str] = []
    barred = harmful_index(context.get("prior_outcomes") or [])
    if barred:
        kept: list[dict[str, Any]] = []
        for plan in plans:
            conflict = first_conflict(
                plan["steps"], barred, catalog=_catalog(context), storefront=_storefront(context)
            )
            if conflict is None:
                kept.append(plan)
            else:
                remembered.append(_memory_note(*conflict))
        plans = kept
    plans = plans[:3]
    include_no_action = bool(context.get("include_no_action", True))
    if include_no_action:
        plans.append(_no_action_plan())
    if len(plans) < 2:
        plans.append(_hold_plan() if include_no_action else _no_action_plan())
    rationale = "Candidates derived from eligible actions and observed evidence."
    if remembered:
        note = " Memory: " + "; ".join(remembered) + "."
        rationale += note
        # The rationale is not persisted; the hold plan's hypothesis is, so
        # the memory reaches the Console's decision record.
        for plan in plans:
            if not plan["steps"]:
                plan["hypothesis"] += note
                break
    return {"plans": plans[:4], "rationale": rationale}


def _memory_note(tool: str, entity: str, row: Mapping[str, Any]) -> str:
    if row.get("verification_outcome") == "HARMFUL":
        note = f"not re-proposing {tool} on {entity}: verified HARMFUL on {row.get('verified_at')}"
        note = f"{note}, rolled back" if row.get("rolled_back") else note
    else:
        note = f"not re-proposing {tool} on {entity}: rolled back on {row.get('rolled_back_at')}"
    # The post-rollback experiment's verdict, when the row carries one (rows
    # projected before it existed do not, and keep the wording above).
    attribution = row.get("attribution")
    if attribution == "action":
        return f"{note}; the metric recovered once it was undone"
    if attribution == "pending":
        return f"{note}; recovery not yet measured"
    return note


def _audit(context: dict[str, Any]) -> dict[str, Any]:
    locked = set(context.get("locked_entity_ids") or [])
    barred = harmful_index(context.get("prior_outcomes") or [])
    flags: list[dict[str, Any]] = []
    approved: list[str] = []
    for plan in context.get("plans") or []:
        plan_id = str(plan.get("plan_id"))
        blocked = False
        # Outcome memory (PRD 15.4): a plan that slipped past the planner and
        # repeats a HARMFUL / rolled-back call on the same entity is blocked.
        conflict = first_conflict(plan.get("steps") or [], barred, catalog=None, storefront=None)
        if conflict is not None:
            flags.append(
                {"plan_id": plan_id, "concern": concern_text(*conflict), "severity": "block"}
            )
            blocked = True
        seen_steps: set[str] = set()
        for step in plan.get("steps") or []:
            touched = [
                value for value in _string_values(step.get("parameters")) if value in locked
            ]
            if touched:
                flags.append(
                    {
                        "plan_id": plan_id,
                        "concern": f"step touches locked entities: {sorted(set(touched))}",
                        "severity": "block",
                    }
                )
                blocked = True
            fingerprint = f"{step.get('tool')}:{json.dumps(step.get('parameters'), sort_keys=True)}"
            if fingerprint in seen_steps:
                flags.append(
                    {
                        "plan_id": plan_id,
                        "concern": "duplicate step: identical tool call repeated in one plan",
                        "severity": "block",
                    }
                )
                blocked = True
            seen_steps.add(fingerprint)
        if not blocked:
            approved.append(plan_id)
    return {"flags": flags, "approved_plan_ids": approved, "notes": ""}


def _summarize_verification(context: dict[str, Any]) -> dict[str, Any]:
    outcome = str(context.get("outcome", "INCONCLUSIVE"))
    metric = context.get("primary_metric", "metric")
    observed = context.get("observed_value")
    baseline = context.get("baseline_value")
    threshold = context.get("success_threshold")
    return {
        "outcome": outcome,
        "summary": (
            f"Verification of {metric} observed {observed} against baseline {baseline} "
            f"(threshold {threshold}), so the outcome is {outcome}."
        ),
        "recommend_replan": outcome in ("UNDERPERFORMING", "HARMFUL"),
    }


# --- MorningBriefWriter -----------------------------------------------------------------------

#: Paragraph ceiling of the MorningBrief schema; the fake clamps to it rather
#: than emitting a body the strict schema would reject (a local FAILED_SCHEMA
#: would be an artifact of the stand-in, never of the contract under test).
_BRIEF_PARAGRAPH_LIMIT: Final[int] = 320
_BRIEF_HEADLINE_LIMIT: Final[int] = 120


def _clamp(text: str, limit: int) -> str:
    collapsed = " ".join(text.split())
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1].rstrip() + "…"


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _money(value: Any) -> str:
    number = _finite_number(value)
    return "unknown" if number is None else f"${number:,.0f}"


def _pace_direction(pace: Mapping[str, Any]) -> str:
    """Ahead / on / behind, decided by the same numbers the §9.3 gate recorded."""
    if pace.get("underperforming") is True:
        return "behind pace"
    realized = _finite_number(pace.get("realized_revenue"))
    target = _finite_number(pace.get("target_pace"))
    if realized is not None and target is not None and realized > target:
        return "ahead of pace"
    return "on pace"


def _write_morning_brief(context: dict[str, Any]) -> dict[str, Any]:
    """Deterministic merchant brief derived only from the structured context."""
    pace = dict(context.get("pace") or {})
    snapshot = dict(context.get("snapshot") or {})
    budget = dict(context.get("budget") or {})
    changes = dict(context.get("changes_made") or {})
    decisions = list(context.get("recent_decisions") or [])
    incidents = list(context.get("open_incidents") or [])
    risks = list(context.get("stockout_risks") or [])
    opportunities = list(context.get("opportunities") or [])

    day_index = context.get("day_index")
    day_label = f"Day {int(day_index)}" if isinstance(day_index, int) else "Today"
    direction = _pace_direction(pace)
    headline = _clamp(
        f"{day_label}: revenue is {direction} — {_money(pace.get('realized_revenue'))} "
        f"against {_money(pace.get('target_pace'))} expected.",
        _BRIEF_HEADLINE_LIMIT,
    )

    margin = _finite_number(snapshot.get("rolling_7d_gross_margin_pct"))
    margin_text = "not yet measurable" if margin is None else f"{margin * 100:.1f}%"
    # The budget sentence is the goal's ledger figure, never the store's
    # lifetime spend: the merchant reads it beside the Console's budget card.
    remaining_budget = budget.get("remaining", pace.get("remaining_budget"))
    first = (
        f"Yesterday the store took {_money(pace.get('realized_revenue'))} toward "
        f"{_money(pace.get('target_pace'))} of expected pace, and the running gross margin is "
        f"{margin_text}. {_money(budget.get('spent_since_activation'))} of the marketing "
        f"budget has gone since the goal started and {_money(remaining_budget)} is still "
        f"available."
    )

    # "N changes" counts executed PLANS, decided by the shared
    # margvia_domain.latest_change helper the Console's operating summary uses.
    # Counting ledger rows here would make the brief say "three changes" for
    # the one decision the merchant sees listed.
    change_count = changes.get("count")
    if not isinstance(change_count, int) or isinstance(change_count, bool):
        change_count = len(decisions)
    if decisions and change_count:
        latest = decisions[-1]
        outcome = latest.get("verification_outcome")
        outcome_text = (
            "still being measured"
            if not outcome
            else f"verified {str(outcome).replace('_', ' ').lower()}"
        )
        rolled_back = sum(1 for row in decisions if row.get("rolled_back"))
        second = (
            f"Margvia has made {change_count} change"
            f"{'' if change_count == 1 else 's'} toward this goal; the most recent one is "
            f"{outcome_text}."
            + (f" {rolled_back} of them were undone after measurement." if rolled_back else "")
        )
    else:
        second = (
            "Margvia has made no changes toward this goal yet — nothing in the store crossed "
            "the threshold that would justify one."
        )

    watch: list[str] = []
    if risks:
        watch.append(
            f"{len(risks)} product{'' if len(risks) == 1 else 's'} may run out before the "
            f"goal ends, soonest in {risks[0].get('days_of_supply')} days"
        )
    if incidents:
        watch.append(
            f"{len(incidents)} situation{'' if len(incidents) == 1 else 's'} is still open"
        )
    if opportunities:
        watch.append(
            f"{len(opportunities)} opportunit{'y' if len(opportunities) == 1 else 'ies'} "
            f"is available to act on"
        )
    third = (
        ("Watching today: " + "; ".join(watch) + ".")
        if watch
        else "Nothing needs watching today: no product is at risk and no situation is open."
    )

    mentions: list[str] = []
    for sku in (row.get("sku") for row in risks):
        if isinstance(sku, str) and sku not in mentions:
            mentions.append(sku)
    for incident_id in (row.get("incident_id") for row in incidents):
        if isinstance(incident_id, str) and incident_id not in mentions:
            mentions.append(incident_id)
    if decisions:
        for entity in decisions[-1].get("entity_ids") or []:
            if isinstance(entity, str) and entity not in mentions:
                mentions.append(entity)

    return {
        "headline": headline,
        "paragraphs": [
            _clamp(first, _BRIEF_PARAGRAPH_LIMIT),
            _clamp(second, _BRIEF_PARAGRAPH_LIMIT),
            _clamp(third, _BRIEF_PARAGRAPH_LIMIT),
        ],
        "mentions": mentions[:12],
    }


_STAGE_GENERATORS = {
    "ObjectiveCompiler": _compile_goal,
    "IncidentDirectiveCompiler": _compile_incident_directive,
    "CommerceDirector": _diagnose,
    "ActionPlanner": _plan_candidates,
    "RiskAuditor": _audit,
    "VerifierSummary": _summarize_verification,
    "MorningBriefWriter": _write_morning_brief,
}
