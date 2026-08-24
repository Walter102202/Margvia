"""Tests for margvia_pricing.cost: Decimal math, statuses, historical recompute."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from margvia_pricing.catalog import PricingCatalog
from margvia_pricing.cost import CostEstimate, UsageBreakdown, estimate_cost
from pydantic import ValidationError

MODEL = "gemini-3.7-flash"
AT_V1 = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)  # pricing_v1 window
AT_V2 = datetime(2027, 2, 1, 12, 0, tzinfo=UTC)  # pricing_v2 window

FULL_USAGE = UsageBreakdown(
    prompt_tokens=1_000_000,
    candidate_tokens=200_000,
    cached_content_tokens=400_000,
    tool_use_prompt_tokens=100_000,
    thought_tokens=40_000,
    total_tokens=1_340_000,  # genai total = prompt + candidates + tool_use + thoughts
)

# Hand-computed against the seeded list prices. ``prompt_tokens`` already contains
# the 0.4M cached tokens (genai contract), so only the 0.6M non-cached remainder is
# billed at the prompt rate; the cached tokens are billed once, at the cached rate.
# v1: 0.6M*0.75 + 0.2M*3.75 + 0.4M*0.075 + 0.1M*0.75 + 0.04M*3.75 (all per 1M)
#   = 0.45 + 0.75 + 0.03 + 0.075 + 0.15 = 1.455
# v2: 0.90 + 1.50 + 0.06 + 0.15 + 0.30 = 2.91
EXPECTED_V1 = Decimal("1.455")
EXPECTED_V2 = Decimal("2.91")


@pytest.fixture(scope="module")
def catalog() -> PricingCatalog:
    return PricingCatalog.load_default()


class TestOkPath:
    def test_full_usage_v1_hand_computed(self, catalog: PricingCatalog):
        result = estimate_cost(FULL_USAGE, MODEL, AT_V1, catalog)
        assert result.status == "OK"
        assert result.pricing_catalog_version == "pricing_v1"
        assert isinstance(result.estimated_cost_usd, Decimal)
        assert result.estimated_cost_usd == EXPECTED_V1

    def test_full_usage_v2_hand_computed(self, catalog: PricingCatalog):
        result = estimate_cost(FULL_USAGE, MODEL, AT_V2, catalog)
        assert result.status == "OK"
        assert result.pricing_catalog_version == "pricing_v2"
        assert result.estimated_cost_usd == EXPECTED_V2

    def test_partial_usage_none_categories_bill_as_zero(self, catalog: PricingCatalog):
        usage = UsageBreakdown(prompt_tokens=1234, candidate_tokens=567)
        result = estimate_cost(usage, MODEL, AT_V1, catalog)
        # 1234*0.75/1M = 0.0009255 ; 567*3.75/1M = 0.00212625 ; sum = 0.00305175
        assert result.status == "OK"
        assert result.estimated_cost_usd == Decimal("0.00305175")

    def test_tiny_cached_usage_keeps_full_precision(self, catalog: PricingCatalog):
        usage = UsageBreakdown(cached_content_tokens=1)
        result = estimate_cost(usage, MODEL, AT_V1, catalog)
        # 1 * 0.075 / 1M = 0.000000075 — nine decimal places, exact.
        assert result.estimated_cost_usd == Decimal("0.000000075")

    def test_cached_tokens_are_not_billed_twice(self, catalog: PricingCatalog):
        """PRD §24.7: cached tokens are inside prompt_tokens, so bill the remainder.

        A naive additive formula would charge 1.0M*0.75 + 0.4M*0.075 = 0.78.
        """
        usage = UsageBreakdown(prompt_tokens=1_000_000, cached_content_tokens=400_000)
        result = estimate_cost(usage, MODEL, AT_V1, catalog)
        # (1.0M - 0.4M)*0.75/1M + 0.4M*0.075/1M = 0.45 + 0.03 = 0.48
        assert result.status == "OK"
        assert result.estimated_cost_usd == Decimal("0.48")

    def test_cached_exceeding_prompt_clamps_billable_prompt_to_zero(
        self, catalog: PricingCatalog
    ):
        """A provider inconsistency must never produce a negative prompt charge."""
        usage = UsageBreakdown(prompt_tokens=100_000, cached_content_tokens=400_000)
        result = estimate_cost(usage, MODEL, AT_V1, catalog)
        # billable prompt clamps to 0; only 0.4M*0.075/1M = 0.03 is charged.
        assert result.status == "OK"
        assert result.estimated_cost_usd == Decimal("0.03")

    def test_zero_tokens_is_available_usage_with_zero_cost(self, catalog: PricingCatalog):
        usage = UsageBreakdown(
            prompt_tokens=0,
            candidate_tokens=0,
            cached_content_tokens=0,
            tool_use_prompt_tokens=0,
            thought_tokens=0,
            total_tokens=0,
        )
        result = estimate_cost(usage, MODEL, AT_V1, catalog)
        assert result.status == "OK"
        assert result.estimated_cost_usd == Decimal(0)
        assert result.pricing_catalog_version == "pricing_v1"

    def test_deterministic_across_repeated_calls(self, catalog: PricingCatalog):
        first = estimate_cost(FULL_USAGE, MODEL, AT_V1, catalog)
        second = estimate_cost(FULL_USAGE, MODEL, AT_V1, catalog)
        assert first == second
        assert first.model_dump() == second.model_dump()


class TestLunaPricing:
    """openai/gpt-5.6-luna via LiteLLM — catalog pricing_v3, OpenAI list prices."""

    def test_hand_computed_cost_with_thought_tokens(self, catalog: PricingCatalog):
        usage = UsageBreakdown(
            prompt_tokens=100_000,  # includes the 20k cached tokens (provider contract)
            candidate_tokens=8_000,
            cached_content_tokens=20_000,
            thought_tokens=30_000,
            total_tokens=138_000,
        )
        result = estimate_cost(usage, "openai/gpt-5.6-luna", AT_V1, catalog)
        # 80k*0.20/1M + 8k*1.20/1M + 20k*0.02/1M + 30k*1.20/1M
        #   = 0.016 + 0.0096 + 0.0004 + 0.036 = 0.062
        assert result.status == "OK"
        assert result.pricing_catalog_version == "pricing_v3"
        assert result.estimated_cost_usd == Decimal("0.062")

    def test_thought_tokens_bill_at_the_output_rate(self, catalog: PricingCatalog):
        """OpenAI bills reasoning tokens as output tokens (see the catalog note)."""
        thought_only = estimate_cost(
            UsageBreakdown(thought_tokens=1_000_000), "openai/gpt-5.6-luna", AT_V1, catalog
        )
        output_only = estimate_cost(
            UsageBreakdown(candidate_tokens=1_000_000), "openai/gpt-5.6-luna", AT_V1, catalog
        )
        assert thought_only.estimated_cost_usd == output_only.estimated_cost_usd
        assert thought_only.estimated_cost_usd == Decimal("1.20")


class TestUsageUnavailable:
    def test_none_usage(self, catalog: PricingCatalog):
        result = estimate_cost(None, MODEL, AT_V1, catalog)
        assert result == CostEstimate(
            estimated_cost_usd=None, pricing_catalog_version=None, status="USAGE_UNAVAILABLE"
        )

    def test_all_categories_none(self, catalog: PricingCatalog):
        result = estimate_cost(UsageBreakdown(), MODEL, AT_V1, catalog)
        assert result.status == "USAGE_UNAVAILABLE"
        assert result.estimated_cost_usd is None
        assert result.pricing_catalog_version is None

    def test_total_tokens_alone_is_not_billable(self, catalog: PricingCatalog):
        result = estimate_cost(UsageBreakdown(total_tokens=5000), MODEL, AT_V1, catalog)
        assert result.status == "USAGE_UNAVAILABLE"
        assert result.estimated_cost_usd is None


class TestNoPricing:
    def test_unknown_model_returns_no_pricing_without_raising(self, catalog: PricingCatalog):
        result = estimate_cost(FULL_USAGE, "gpt-5", AT_V1, catalog)
        assert result == CostEstimate(
            estimated_cost_usd=None, pricing_catalog_version=None, status="NO_PRICING"
        )

    def test_call_before_any_effective_date_returns_no_pricing(self, catalog: PricingCatalog):
        result = estimate_cost(FULL_USAGE, MODEL, datetime(2026, 7, 1, tzinfo=UTC), catalog)
        assert result.status == "NO_PRICING"


class TestHistoricalRecompute:
    def test_default_preserves_execution_time_pricing(self, catalog: PricingCatalog):
        """PRD §24.7: without explicit request, the price version at call time is preserved."""
        result = estimate_cost(FULL_USAGE, MODEL, AT_V1, catalog)
        assert result.pricing_catalog_version == "pricing_v1"
        assert result.estimated_cost_usd == EXPECTED_V1

    def test_explicit_recompute_at_reprices_with_other_version(self, catalog: PricingCatalog):
        result = estimate_cost(FULL_USAGE, MODEL, AT_V1, catalog, recompute_at=AT_V2)
        assert result.pricing_catalog_version == "pricing_v2"
        assert result.estimated_cost_usd == EXPECTED_V2

    def test_recompute_can_also_target_the_original_window(self, catalog: PricingCatalog):
        result = estimate_cost(FULL_USAGE, MODEL, AT_V2, catalog, recompute_at=AT_V1)
        assert result.pricing_catalog_version == "pricing_v1"
        assert result.estimated_cost_usd == EXPECTED_V1


class TestUsageBreakdownModel:
    def test_mirrors_prd_24_5_usage_keys_exactly(self):
        fields = set(UsageBreakdown.model_fields)
        assert fields == {
            "prompt_tokens",
            "candidate_tokens",
            "cached_content_tokens",
            "tool_use_prompt_tokens",
            "thought_tokens",
            "total_tokens",
        }

    def test_extra_keys_rejected(self):
        with pytest.raises(ValidationError):
            UsageBreakdown(prompt_token_count=10)

    def test_negative_tokens_rejected(self):
        with pytest.raises(ValidationError):
            UsageBreakdown(prompt_tokens=-1)
