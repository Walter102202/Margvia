"""Deterministic model-cost estimation from response usage metadata (PRD §24.5, §24.7).

Cost is computed from billable usage categories and the pricing version active at
call time — Decimal end-to-end, no float, no extra model call. Historical recompute
with a different point-in-time price happens only via the explicit ``recompute_at``
parameter; otherwise the price version effective at execution time is preserved.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from margvia_pricing.catalog import NoPricingError, PricingCatalog, PricingVersion

_ONE_MILLION = Decimal(1_000_000)

CostStatus = Literal["OK", "USAGE_UNAVAILABLE", "NO_PRICING"]


class UsageBreakdown(BaseModel):
    """Token usage mirroring the PRD §24.5 usage keys from response ``usage_metadata``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_tokens: int | None = Field(default=None, ge=0)
    candidate_tokens: int | None = Field(default=None, ge=0)
    cached_content_tokens: int | None = Field(default=None, ge=0)
    tool_use_prompt_tokens: int | None = Field(default=None, ge=0)
    thought_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)

    def has_billable_usage(self) -> bool:
        """True when at least one billable category was reported.

        ``total_tokens`` alone is not billable: cost is calculated from usage
        categories (PRD §24.7), so a bare total cannot be attributed to prices.
        """
        return any(
            tokens is not None
            for tokens in (
                self.prompt_tokens,
                self.candidate_tokens,
                self.cached_content_tokens,
                self.tool_use_prompt_tokens,
                self.thought_tokens,
            )
        )


class CostEstimate(BaseModel):
    """Result of a cost estimation for one model call."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    estimated_cost_usd: Decimal | None
    pricing_catalog_version: str | None
    status: CostStatus


def _category_cost(tokens: int | None, usd_per_1m: Decimal) -> Decimal:
    """Cost of one usage category; an unreported (None) category bills as zero."""
    if tokens is None:
        return Decimal(0)
    return Decimal(tokens) * usd_per_1m / _ONE_MILLION


def compute_cost_usd(usage: UsageBreakdown, version: PricingVersion) -> Decimal:
    """Exact Decimal cost of the billable categories under one pricing version.

    ``cached_content_tokens`` is NOT an additive bucket: the genai contract is that
    ``prompt_token_count`` already *includes* the cached-content tokens when
    ``cached_content`` is set (``google.genai.types``: "When ``cached_content`` is
    set, this also includes the number of tokens in the cached content", and
    total = prompt + candidates + tool_use_prompt + thoughts). Billing the raw
    ``prompt_tokens`` at the prompt rate *and* the cached tokens at the cached rate
    would charge every cache hit twice, so only the non-cached remainder of the
    prompt is billed at the prompt rate. Do not "restore" the plain sum here.
    """
    prices = version.usd_per_1m
    cached = usage.cached_content_tokens or 0
    billable_prompt = (
        None if usage.prompt_tokens is None else max(0, usage.prompt_tokens - cached)
    )
    return (
        _category_cost(billable_prompt, prices.prompt)
        + _category_cost(usage.candidate_tokens, prices.candidate)
        + _category_cost(usage.cached_content_tokens, prices.cached_content)
        + _category_cost(usage.tool_use_prompt_tokens, prices.tool_use_prompt)
        + _category_cost(usage.thought_tokens, prices.thought)
    )


def estimate_cost(
    usage: UsageBreakdown | None,
    model: str,
    at: datetime,
    catalog: PricingCatalog,
    *,
    recompute_at: datetime | None = None,
) -> CostEstimate:
    """Estimate the USD cost of one model call from its usage metadata.

    Args:
        usage: Token usage from the response ``usage_metadata``. ``None`` or a
            breakdown with no billable category reported yields
            ``USAGE_UNAVAILABLE`` (cost and version are ``None``).
        model: Model string as reported by the response (e.g. ``gemini-3.7-flash``).
        at: Time the model call executed. The pricing version effective at this
            moment is used, preserving execution-time pricing (PRD §24.7).
        catalog: Pricing catalog to resolve against.
        recompute_at: Explicit historical-recompute switch. When provided, the
            usage is re-priced with the version effective at this moment instead
            of ``at``. Never applied implicitly.

    Returns:
        ``CostEstimate`` with status ``OK`` (cost and version set),
        ``USAGE_UNAVAILABLE`` (no billable usage reported) or ``NO_PRICING``
        (no catalog version covers the model at the effective moment). This
        function never raises for unknown models — cost accounting must not
        break the run; use ``catalog.resolve`` directly for a raising lookup.
    """
    if usage is None or not usage.has_billable_usage():
        return CostEstimate(
            estimated_cost_usd=None,
            pricing_catalog_version=None,
            status="USAGE_UNAVAILABLE",
        )
    effective_at = at if recompute_at is None else recompute_at
    try:
        version = catalog.resolve(model, effective_at)
    except NoPricingError:
        return CostEstimate(
            estimated_cost_usd=None,
            pricing_catalog_version=None,
            status="NO_PRICING",
        )
    return CostEstimate(
        estimated_cost_usd=compute_cost_usd(usage, version),
        pricing_catalog_version=version.pricing_version_id,
        status="OK",
    )
