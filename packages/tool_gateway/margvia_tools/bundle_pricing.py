"""How deep a bundle's saving is, in the one number Shopify can express.

Shopify expresses a Margvia bundle as an automatic buy-X-get-Y discount over the
member products (``margvia_domain.shopify_map``, ``bundles.bundle_id``), whose
only lever is a percentage. ``create_bundle`` and ``replace_bundle_product``
both derive that percentage here, and so does the rollback projection
(:mod:`margvia_tools.shopify.reversal`), so a bundle keeps the same depth
whether it was just created, just had a member swapped, or just had that swap
undone.
"""

from collections.abc import Iterable, Mapping
from typing import Any, Final

#: Deepest percentage the store can be asked to take off a member. Shopify's
#: buy-X-get-Y percentage is rounded to four places, and a full 100% would give
#: the member away — which no bundle price above zero can mean.
MAX_DISCOUNT_PCT: Final[float] = 0.9999


def bundle_depth(members: Iterable[Mapping[str, Any]], bundle_price: float) -> float:
    """The saving ``bundle_price`` implies against the members bought separately.

    Each member counts at what a shopper pays for it on its own — Margvia keeps
    the markdown beside the list price, and the store charges the two combined.
    Deriving the depth from list prices would take each member's markdown off a
    second time. A bundle priced at or above that total implies no saving at
    all and returns 0.0; the result is rounded to four places and clamped to
    :data:`MAX_DISCOUNT_PCT`.
    """
    total = sum(
        float(member["price"]) * (1.0 - float(member.get("discount_pct", 0.0) or 0.0))
        for member in members
    )
    if total <= 0:
        return 0.0
    depth = 1.0 - float(bundle_price) / total
    return round(min(max(depth, 0.0), MAX_DISCOUNT_PCT), 4)
