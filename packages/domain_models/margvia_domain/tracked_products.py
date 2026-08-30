"""The one definition of "the M products Margvia is tracking" (design extension).

Two merchant-facing surfaces answer the same question and must never disagree
about it: the Console's goal contract hero ("1 of 12 products at risk", from
``dashboard_service._stockout_risk`` behind ``GET /v1/dashboard``) and the
closing summary a goal materializes when it ends, from
``goal_summary_service._financials`` behind ``GET /v1/goals/{id}/summary``.
Both read the same ``stock`` map off the same snapshot, so the rule that decides
which of its SKUs the merchant is actually being told about belongs in exactly
one place.

The unit is the **active product**. A product the merchant has taken off sale
cannot stock out in a way that costs anyone a sale, so counting it inflates the
denominator the merchant reads and can inflate the at-risk numerator with it. A
SKU that carries stock but has no product document is not something the store
sells, and is not counted either.

Pure: no I/O, no clock. The caller hands over the product documents it has
already loaded.
"""

from collections.abc import Iterable, Mapping
from typing import Any


def tracked_skus(products: Iterable[Mapping[str, Any]]) -> set[str]:
    """The M in "N of M products at risk": the SKUs of products still on sale."""
    return {
        str(product["sku"])
        for product in products
        if product.get("active") is True and product.get("sku")
    }
