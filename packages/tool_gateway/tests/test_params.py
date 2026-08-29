"""Parameter model validation for every registered tool."""

import pytest
from margvia_domain.enums import TOOL_NAMES
from margvia_tools.params import (
    PARAM_MODELS,
    CreateBundleParams,
    CreateCampaignParams,
    ReorderStorefrontParams,
    ReplaceBundleProductParams,
    RollbackActionParams,
    UpdateCheckoutMessageParams,
    UpdateFreeShippingThresholdParams,
    UpdateProductDiscountParams,
    UpdateProductPriceParams,
)
from pydantic import ValidationError


def test_param_models_cover_every_registered_tool():
    assert set(PARAM_MODELS) == set(TOOL_NAMES)
    assert len(PARAM_MODELS) == 14


def test_extra_fields_rejected():
    with pytest.raises(ValidationError):
        UpdateProductPriceParams(sku="SKU-1", new_price=10.0, surprise=True)


def test_price_must_be_positive():
    with pytest.raises(ValidationError):
        UpdateProductPriceParams(sku="SKU-1", new_price=0)


def test_discount_pct_bounds():
    assert UpdateProductDiscountParams(sku="SKU-1", discount_pct=0.0).discount_pct == 0.0
    with pytest.raises(ValidationError):
        UpdateProductDiscountParams(sku="SKU-1", discount_pct=1.0)
    with pytest.raises(ValidationError):
        UpdateProductDiscountParams(sku="SKU-1", discount_pct=-0.1)


def test_bundle_requires_two_distinct_skus():
    with pytest.raises(ValidationError):
        CreateBundleParams(product_skus=["A"], bundle_price=10.0, title="Solo")
    with pytest.raises(ValidationError):
        CreateBundleParams(product_skus=["A", "A"], bundle_price=10.0, title="Dup")
    params = CreateBundleParams(product_skus=["A", "B"], bundle_price=10.0, title="Duo")
    assert params.bundle_id is None


def test_replace_bundle_product_requires_different_skus():
    with pytest.raises(ValidationError):
        ReplaceBundleProductParams(bundle_id="bnd_1", old_sku="A", new_sku="A")


def test_reorder_requires_distinct_ids():
    with pytest.raises(ValidationError):
        ReorderStorefrontParams(featured_ids=["p1", "p1"])
    with pytest.raises(ValidationError):
        ReorderStorefrontParams(featured_ids=[])


def test_campaign_budget_and_offer_bounds():
    with pytest.raises(ValidationError):
        CreateCampaignParams(
            segment_id="s", product_or_bundle_id="p", offer_pct=0.1, daily_budget=0
        )
    with pytest.raises(ValidationError):
        CreateCampaignParams(
            segment_id="s", product_or_bundle_id="p", offer_pct=1.0, daily_budget=5
        )


def test_threshold_non_negative():
    with pytest.raises(ValidationError):
        UpdateFreeShippingThresholdParams(threshold=-1)


def test_checkout_message_non_empty():
    with pytest.raises(ValidationError):
        UpdateCheckoutMessageParams(template_id="default", message="")


def test_rollback_params_default_requester():
    params = RollbackActionParams(action_id="act_1")
    assert params.requested_by == "system"
