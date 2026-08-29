"""Typed parameter models for the gateway tools (PRD section 17 plus two extensions).

Every tool call arrives with a plain ``parameters`` dict; the gateway validates
it against the tool's model below before touching any state. All models forbid
unknown fields so an LLM-produced payload with extra keys is rejected instead
of silently ignored (PRD section 7.4: the LLM proposes, code controls).
"""

from margvia_domain.enums import ToolName
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ToolParams(BaseModel):
    """Base class for tool parameter models (strict validation)."""

    model_config = ConfigDict(extra="forbid")


class UpdateProductPriceParams(ToolParams):
    """Change a SKU's list price."""

    sku: str = Field(min_length=1)
    new_price: float = Field(gt=0)


class UpdateProductDiscountParams(ToolParams):
    """Add, change or remove a SKU discount (fraction of price, ``0 <= pct < 1``)."""

    sku: str = Field(min_length=1)
    discount_pct: float = Field(ge=0, lt=1)


class CreateBundleParams(ToolParams):
    """Create a product bundle. ``bundle_id`` is optional; the gateway mints one."""

    bundle_id: str | None = None
    product_skus: list[str] = Field(min_length=2)
    bundle_price: float = Field(gt=0)
    title: str = Field(min_length=1)

    @field_validator("product_skus")
    @classmethod
    def _distinct_skus(cls, skus: list[str]) -> list[str]:
        if len(set(skus)) != len(skus):
            raise ValueError("product_skus must be distinct")
        return skus


class PauseBundleParams(ToolParams):
    """Stop selling an active bundle."""

    bundle_id: str = Field(min_length=1)


class ReplaceBundleProductParams(ToolParams):
    """Replace one bundle component SKU with a substitute."""

    bundle_id: str = Field(min_length=1)
    old_sku: str = Field(min_length=1)
    new_sku: str = Field(min_length=1)

    @field_validator("new_sku")
    @classmethod
    def _different_sku(cls, new_sku: str, info) -> str:  # noqa: ANN001
        if "old_sku" in info.data and new_sku == info.data["old_sku"]:
            raise ValueError("new_sku must differ from old_sku")
        return new_sku


class ReorderStorefrontParams(ToolParams):
    """Reorder the storefront: ``featured_ids`` move to the front, in the given order."""

    featured_ids: list[str] = Field(min_length=1)

    @field_validator("featured_ids")
    @classmethod
    def _distinct_ids(cls, ids: list[str]) -> list[str]:
        if len(set(ids)) != len(ids):
            raise ValueError("featured_ids must be distinct")
        return ids


class SetFeaturedProductParams(ToolParams):
    """Change the storefront hero/featured product."""

    product_id: str = Field(min_length=1)


class CreateCampaignParams(ToolParams):
    """Activate a sandbox campaign. ``campaign_id`` is optional; the gateway mints one."""

    campaign_id: str | None = None
    segment_id: str = Field(min_length=1)
    product_or_bundle_id: str = Field(min_length=1)
    offer_pct: float = Field(ge=0, lt=1)
    daily_budget: float = Field(gt=0)


class PauseCampaignParams(ToolParams):
    """Stop an active sandbox campaign."""

    campaign_id: str = Field(min_length=1)


class UpdateFreeShippingThresholdParams(ToolParams):
    """Change the free-shipping threshold (must lie within the store's configured range)."""

    threshold: float = Field(ge=0)


class UpdateCheckoutMessageParams(ToolParams):
    """Change checkout copy; ``template_id`` must belong to the approved template family."""

    template_id: str = Field(min_length=1)
    message: str = Field(min_length=1)


class RequestRestockParams(ToolParams):
    """Request an inventory replenishment: ``units`` arrive after ``lead_time_days``."""

    sku: str = Field(min_length=1)
    units: int = Field(gt=0, le=10_000)
    #: Whole days. A fractional lead time had two different meanings: execution
    #: added it to the business instant and truncated to a date (so the arrival
    #: depended on the time of day), while the simulator rounded it up to the
    #: next whole day. Suppliers quote lead time in days anyway.
    lead_time_days: int = Field(gt=0, le=7)


class UpdateProductStatusParams(ToolParams):
    """Take a SKU off sale (``active=False``) or put it back on sale."""

    sku: str = Field(min_length=1)
    active: bool


class RollbackActionParams(ToolParams):
    """Restore the captured before-state of a previously successful action."""

    action_id: str = Field(min_length=1)
    requested_by: str = "system"


PARAM_MODELS: dict[ToolName, type[ToolParams]] = {
    "update_product_price": UpdateProductPriceParams,
    "update_product_discount": UpdateProductDiscountParams,
    "create_bundle": CreateBundleParams,
    "pause_bundle": PauseBundleParams,
    "replace_bundle_product": ReplaceBundleProductParams,
    "reorder_storefront": ReorderStorefrontParams,
    "set_featured_product": SetFeaturedProductParams,
    "create_campaign": CreateCampaignParams,
    "pause_campaign": PauseCampaignParams,
    "update_free_shipping_threshold": UpdateFreeShippingThresholdParams,
    "update_checkout_message": UpdateCheckoutMessageParams,
    "request_restock": RequestRestockParams,
    "update_product_status": UpdateProductStatusParams,
    "rollback_action": RollbackActionParams,
}
"""Tool name -> parameter model, covering every registered gateway tool."""
