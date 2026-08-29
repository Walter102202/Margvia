"""Registry of the gateway tools (PRD section 17 action catalog plus two extensions).

Maps each tool name to its parameter model and mutation implementation.
``rollback_action`` has no standalone ``apply`` function: restores need the
original ledger record, so :class:`margvia_tools.executor.ToolGateway` executes
them through :mod:`margvia_tools.tools.rollback_action`.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from margvia_domain.enums import TOOL_NAMES

from . import params as p
from .tools import create_bundle as _create_bundle
from .tools import create_campaign as _create_campaign
from .tools import pause_bundle as _pause_bundle
from .tools import pause_campaign as _pause_campaign
from .tools import reorder_storefront as _reorder_storefront
from .tools import replace_bundle_product as _replace_bundle_product
from .tools import request_restock as _request_restock
from .tools import set_featured_product as _set_featured_product
from .tools import update_checkout_message as _update_checkout_message
from .tools import update_free_shipping_threshold as _update_free_shipping_threshold
from .tools import update_product_discount as _update_product_discount
from .tools import update_product_price as _update_product_price
from .tools import update_product_status as _update_product_status
from .tools.common import ApplyInput, ApplyOutput

ApplyFn = Callable[[ApplyInput], Awaitable[ApplyOutput]]


@dataclass(frozen=True)
class ToolSpec:
    """One catalog entry: parameter model, implementation and reversibility."""

    name: str
    param_model: type[p.ToolParams]
    apply: ApplyFn | None
    reversible: bool = True


TOOL_CATALOG: dict[str, ToolSpec] = {
    "update_product_price": ToolSpec(
        "update_product_price", p.UpdateProductPriceParams, _update_product_price.apply
    ),
    "update_product_discount": ToolSpec(
        "update_product_discount",
        p.UpdateProductDiscountParams,
        _update_product_discount.apply,
    ),
    "create_bundle": ToolSpec("create_bundle", p.CreateBundleParams, _create_bundle.apply),
    "pause_bundle": ToolSpec("pause_bundle", p.PauseBundleParams, _pause_bundle.apply),
    "replace_bundle_product": ToolSpec(
        "replace_bundle_product",
        p.ReplaceBundleProductParams,
        _replace_bundle_product.apply,
    ),
    "reorder_storefront": ToolSpec(
        "reorder_storefront", p.ReorderStorefrontParams, _reorder_storefront.apply
    ),
    "set_featured_product": ToolSpec(
        "set_featured_product", p.SetFeaturedProductParams, _set_featured_product.apply
    ),
    "create_campaign": ToolSpec(
        "create_campaign", p.CreateCampaignParams, _create_campaign.apply
    ),
    "pause_campaign": ToolSpec("pause_campaign", p.PauseCampaignParams, _pause_campaign.apply),
    "update_free_shipping_threshold": ToolSpec(
        "update_free_shipping_threshold",
        p.UpdateFreeShippingThresholdParams,
        _update_free_shipping_threshold.apply,
    ),
    "update_checkout_message": ToolSpec(
        "update_checkout_message",
        p.UpdateCheckoutMessageParams,
        _update_checkout_message.apply,
    ),
    "request_restock": ToolSpec(
        "request_restock", p.RequestRestockParams, _request_restock.apply
    ),
    "update_product_status": ToolSpec(
        "update_product_status",
        p.UpdateProductStatusParams,
        _update_product_status.apply,
    ),
    "rollback_action": ToolSpec(
        "rollback_action", p.RollbackActionParams, None, reversible=False
    ),
}
"""All registered tools; keys match :data:`margvia_domain.enums.TOOL_NAMES` exactly."""

assert set(TOOL_CATALOG) == set(TOOL_NAMES), "catalog must cover exactly the registered tools"


def get_tool(name: str) -> ToolSpec:
    """Return the catalog entry for ``name``.

    Raises:
        ValueError: for a tool name outside the PRD section 17 catalog.
    """
    try:
        return TOOL_CATALOG[name]
    except KeyError as exc:
        raise ValueError(f"unknown tool {name!r}; registered: {sorted(TOOL_CATALOG)}") from exc
