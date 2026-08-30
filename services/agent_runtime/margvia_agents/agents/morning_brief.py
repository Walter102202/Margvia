"""MorningBriefWriter stage: the daily review's merchant-facing prose.

Design extension over PRD 9.3. The §9.3 gate decides whether the agent *plans*;
it does not decide whether the merchant gets told how the store is doing. So
every ``daily_review`` trigger — TRIGGERED or SUPPRESSED — ends with one short
model call that turns the day's deterministic facts into two to four paragraphs
a shop owner can read over coffee.

The stage is prose only: it never proposes, ranks or executes anything, its
output gates nothing, and a schema failure leaves the run's decision exactly as
it was (:mod:`margvia_agents.runner`). Its one hard contract is
``mentions ⊆ context``: the deterministic validator bound by :func:`spec`
rejects any product, campaign, bundle or incident id the writer was not shown,
so the brief cannot invent an entity the store does not have.
"""

from collections.abc import Iterable
from typing import Any, Final

from pydantic import BaseModel

from ..graph import STAGE_MARKER_PREFIX, StageSpec, template_hash
from .schemas import MorningBrief

STAGE_NAME: Final[str] = "MorningBriefWriter"
PROMPT_TEMPLATE_ID: Final[str] = "morning_brief"
PROMPT_TEMPLATE_VERSION: Final[str] = "v2"

INSTRUCTION: Final[str] = f"""{STAGE_MARKER_PREFIX}{STAGE_NAME}
You are Margvia writing the merchant's morning brief for one store.
Everything you need is the MARGVIA_CONTEXT_JSON block of the user message; it
was computed deterministically and is the only truth available to you.

Rules:
- Open with a headline stating the pace direction in plain words: say the goal
  is ahead of pace, on pace, or behind pace, using the realized revenue and the
  target pace in the context.
- Then write two to four short paragraphs: what happened yesterday, what
  Margvia did about it and how those changes verified, and what is worth
  watching today.
- Write for a shop owner, not an operator: no internal ids in the prose, no
  tool names, no jargon, no invented numbers.
- The marketing figures in "budget" are this GOAL's, counted from the moment it
  was activated. State them as they are; never add spend from before the goal
  started, and never re-derive a budget from anything else in the context.
- "changes_made" is how many changes Margvia has made toward this goal and
  which one was last. Use that count; do not count the rows of
  "recent_decisions" yourself.
- List in "mentions" the id of every product, campaign, bundle or incident your
  paragraphs are about. Every id MUST appear in the context; never invent one.
- Never propose an action, promise an outcome, or contradict the facts you were
  given.
Respond with ONLY a JSON object matching the MorningBrief schema.
"""

PROMPT_TEMPLATE_HASH: Final[str] = template_hash(INSTRUCTION)

#: Context keys whose values name entities the brief may mention.
_MENTIONABLE_KEYS: Final[tuple[str, ...]] = (
    "sku",
    "product_id",
    "campaign_id",
    "bundle_id",
    "incident_id",
    "action_id",
    "sku_a",
    "sku_b",
)


def _collect(value: Any, out: set[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key in _MENTIONABLE_KEYS and isinstance(item, str) and item:
                out.add(item)
            elif key == "entity_ids" and isinstance(item, list):
                out.update(str(entry) for entry in item if isinstance(entry, str) and entry)
            else:
                _collect(item, out)
    elif isinstance(value, list):
        for item in value:
            _collect(item, out)


def mentionable_ids(context: dict[str, Any]) -> frozenset[str]:
    """Every entity id present in the brief's stage context.

    Deliberately derived from the context that was actually sent, not from the
    store: the contract the validator enforces is "you may only name what you
    were shown", so re-reading the store would let a stale-but-real id through.
    """
    found: set[str] = set()
    _collect(context, found)
    return frozenset(found)


def unknown_mentions(mentions: Iterable[str], allowed: frozenset[str]) -> list[str]:
    """Mentions the context does not contain, in the order the writer listed them."""
    return [mention for mention in mentions if mention not in allowed]


def spec(context: dict[str, Any] | None = None) -> StageSpec:
    """Stage spec; with ``context`` the ``mentions`` membership check is bound in."""
    allowed = mentionable_ids(context or {})

    def _validate(output: BaseModel) -> None:
        assert isinstance(output, MorningBrief)
        unknown = unknown_mentions(output.mentions, allowed)
        if unknown:
            raise ValueError(
                "mentions must name entities present in the context; "
                f"unknown: {unknown}"
            )

    return StageSpec(
        name=STAGE_NAME,
        prompt_template_id=PROMPT_TEMPLATE_ID,
        prompt_template_version=PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=PROMPT_TEMPLATE_HASH,
        instruction=INSTRUCTION,
        output_schema=MorningBrief,
        temperature=0.2,  # PRD 15.3: readable prose, still low variance
        post_validate=_validate,
    )
