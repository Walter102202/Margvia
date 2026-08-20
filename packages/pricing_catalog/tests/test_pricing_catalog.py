"""Tests for margvia_pricing.catalog: seeded data, version resolution, errors."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from margvia_pricing.catalog import NoPricingError, PricingCatalog, PricingVersion, UsdPer1M
from pydantic import ValidationError


@pytest.fixture(scope="module")
def catalog() -> PricingCatalog:
    return PricingCatalog.load_default()


class TestLoadDefault:
    def test_two_seeded_versions_with_expected_ids_and_dates(self, catalog: PricingCatalog):
        assert [v.pricing_version_id for v in catalog.versions] == ["pricing_v1", "pricing_v2"]
        assert catalog.versions[0].effective_from == datetime(2026, 8, 1, tzinfo=UTC)
        assert catalog.versions[1].effective_from == datetime(2026, 9, 15, tzinfo=UTC)

    def test_seeded_prices_are_exact_decimals(self, catalog: PricingCatalog):
        v1 = catalog.versions[0].usd_per_1m
        assert v1.prompt == Decimal("0.30")
        assert v1.candidate == Decimal("2.50")
        assert v1.cached_content == Decimal("0.075")
        assert v1.tool_use_prompt == Decimal("0.30")
        assert v1.thought == Decimal("2.50")
        assert all(
            isinstance(p, Decimal)
            for p in (v1.prompt, v1.candidate, v1.cached_content, v1.tool_use_prompt, v1.thought)
        )

    def test_v2_prices_differ_from_v1(self, catalog: PricingCatalog):
        v1, v2 = catalog.versions
        assert v2.usd_per_1m != v1.usd_per_1m
        assert v2.usd_per_1m.prompt == Decimal("0.35")
        assert v2.usd_per_1m.candidate == Decimal("2.75")

    def test_demo_note_is_present(self, catalog: PricingCatalog):
        assert "DEMO" in catalog.note.upper()


class TestResolve:
    def test_resolves_v1_between_effective_dates(self, catalog: PricingCatalog):
        version = catalog.resolve("gemini-3.7-flash", datetime(2026, 8, 19, 12, 0, tzinfo=UTC))
        assert version.pricing_version_id == "pricing_v1"

    def test_resolves_v2_after_second_effective_date(self, catalog: PricingCatalog):
        version = catalog.resolve("gemini-3.7-flash", datetime(2026, 10, 1, tzinfo=UTC))
        assert version.pricing_version_id == "pricing_v2"

    def test_boundary_is_inclusive_on_effective_from(self, catalog: PricingCatalog):
        just_before = catalog.resolve(
            "gemini-3.7-flash", datetime(2026, 9, 14, 23, 59, 59, tzinfo=UTC)
        )
        exactly_at = catalog.resolve("gemini-3.7-flash", datetime(2026, 9, 15, 0, 0, 0, tzinfo=UTC))
        assert just_before.pricing_version_id == "pricing_v1"
        assert exactly_at.pricing_version_id == "pricing_v2"

    def test_fnmatch_pattern_covers_model_suffixes(self, catalog: PricingCatalog):
        version = catalog.resolve("gemini-3.7-flash-001", datetime(2026, 8, 19, tzinfo=UTC))
        assert version.pricing_version_id == "pricing_v1"

    def test_unknown_model_raises(self, catalog: PricingCatalog):
        with pytest.raises(NoPricingError):
            catalog.resolve("gpt-5", datetime(2026, 8, 19, tzinfo=UTC))

    def test_before_all_effective_dates_raises(self, catalog: PricingCatalog):
        with pytest.raises(NoPricingError):
            catalog.resolve("gemini-3.7-flash", datetime(2026, 7, 1, tzinfo=UTC))

    def test_naive_datetime_is_treated_as_utc(self, catalog: PricingCatalog):
        naive = catalog.resolve("gemini-3.7-flash", datetime(2026, 9, 15, 0, 0, 0))
        aware = catalog.resolve("gemini-3.7-flash", datetime(2026, 9, 15, 0, 0, 0, tzinfo=UTC))
        assert naive.pricing_version_id == aware.pricing_version_id == "pricing_v2"


class TestModels:
    def test_pricing_version_rejects_extra_fields(self):
        with pytest.raises(ValidationError):
            PricingVersion(
                pricing_version_id="x",
                model_pattern="m*",
                effective_from=datetime(2026, 1, 1, tzinfo=UTC),
                usd_per_1m=UsdPer1M(
                    prompt="0.1",
                    candidate="0.1",
                    cached_content="0.1",
                    tool_use_prompt="0.1",
                    thought="0.1",
                ),
                surprise="nope",
            )

    def test_negative_price_rejected(self):
        with pytest.raises(ValidationError):
            UsdPer1M(
                prompt="-0.1",
                candidate="0.1",
                cached_content="0.1",
                tool_use_prompt="0.1",
                thought="0.1",
            )

    def test_naive_effective_from_normalized_to_utc(self):
        version = PricingVersion(
            pricing_version_id="x",
            model_pattern="m*",
            effective_from=datetime(2026, 1, 1),
            usd_per_1m=UsdPer1M(
                prompt="0.1",
                candidate="0.1",
                cached_content="0.1",
                tool_use_prompt="0.1",
                thought="0.1",
            ),
        )
        assert version.effective_from.tzinfo is UTC

    def test_versions_are_sorted_ascending_regardless_of_input_order(self):
        prices = UsdPer1M(
            prompt="0.1", candidate="0.1", cached_content="0.1", tool_use_prompt="0.1", thought="0.1"
        )
        newer = PricingVersion(
            pricing_version_id="b",
            model_pattern="m*",
            effective_from=datetime(2026, 5, 1, tzinfo=UTC),
            usd_per_1m=prices,
        )
        older = PricingVersion(
            pricing_version_id="a",
            model_pattern="m*",
            effective_from=datetime(2026, 1, 1, tzinfo=UTC),
            usd_per_1m=prices,
        )
        catalog = PricingCatalog([newer, older])
        assert [v.pricing_version_id for v in catalog.versions] == ["a", "b"]
        assert catalog.resolve("m1", datetime(2026, 6, 1, tzinfo=UTC)).pricing_version_id == "b"
