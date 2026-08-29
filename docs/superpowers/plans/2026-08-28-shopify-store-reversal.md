# Shopify Store Reversal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every gateway tool that writes the Shopify store reverses that write on rollback, by projecting the restored document through the field map at rollback time; `replace_bundle_product` writes through; `request_restock` is reversible; the two discount creates cannot duplicate.

**Architecture:** A pure projection module (`margvia_tools/shopify/reversal.py`) turns "the document after the restore" into the closed set of writer calls the store needs; the executor's rollback becomes two-phase (plan the local restore → write the store → commit the local restore), with a version conflict compensated by re-projecting the current document. Two new atomic operations (`update_bxgy_discount`, `delete_inventory_transfer`) and lookup-before-create in the writer close the remaining outbound gaps.

**Tech Stack:** Python 3.13, pydantic, httpx, pytest (`asyncio_mode = auto`, `--import-mode=importlib`), ruff (py313, line length 100), Shopify Admin GraphQL API `2026-07`.

**Spec:** `docs/superpowers/specs/2026-08-28-shopify-store-reversal-design.md` — read it first; every task below argues from it.

## Global Constraints

- Work only on the lane branch/worktree you are given (never on `main`; never `git push`).
- `margvia_tools` must never import `margvia_platform.shopify` (guarded by `packages/platform/tests/test_no_shopify_imports.py`); the transport is known only as the `ShopifyGraphQL` protocol.
- Flag-off is byte-identical: no projection, no receipt, no `shopify` key on a ledger row when `ApplyInput.shopify is None`.
- Every store call a rollback can make is a method name in `margvia_tools.compensation.INVERTIBLE_IN_STORE` and a coroutine on `ShopifyWriter`.
- Tests are hermetic: fixtures pass `_env_file=None`; no test talks to Shopify.
- Every step is TDD: failing test → minimal implementation → green → commit. Run only your own tests plus `uv run ruff check <your files>`; the full `scripts/check.py` runs at integration (Task 8).
- Line length 100 (E501 ignored, but keep it); docstrings in the voice of the surrounding modules (they explain *why*, in the merchant's vocabulary).
- Commit messages: `type(scope): imperative summary`, trailer `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.

## Lanes and waves (how the tasks run in parallel)

Each lane is its own branch and worktree cut from `fix/shopify-store-reversal`; file ownership is disjoint, so merges are clean.

| Wave | Lane | Tasks | Files owned |
| --- | --- | --- | --- |
| 1 | `lane/ac` | 1, 2 | `margvia_tools/shopify/reversal.py` (new), `margvia_tools/bundle_pricing.py` (new), `margvia_tools/shopify/operations.py`, `margvia_tools/shopify/writer.py`, `margvia_tools/compensation.py`, `margvia_domain/shopify_map.py`, `packages/tool_gateway/tests/conftest.py`, `packages/tool_gateway/tests/test_reversal.py` (new), `packages/tool_gateway/tests/test_shopify_writer.py` (new), `tests/test_shopify_map.py` |
| 1 | `lane/client` | 3 | `packages/platform/margvia_platform/shopify/client.py`, `packages/platform/tests/test_shopify_client.py` |
| 1 | `lane/docs` | 4 | `docs/shopify-tools.md`, `Margvia_PRD_v3.0.md`, `docs/prd-index.md`, `docs/reference.md`, `README.md`, `CLAUDE.md` |
| 2 | `lane/b` | 5 | `margvia_tools/tools/rollback_action.py`, `margvia_tools/executor.py`, `packages/tool_gateway/tests/conftest.py`, `packages/tool_gateway/tests/test_store_reversal.py` (new), `packages/tool_gateway/tests/test_executor.py` |
| 2 | `lane/d` | 6 | `margvia_tools/tools/create_bundle.py`, `margvia_tools/tools/pause_bundle.py`, `margvia_tools/tools/replace_bundle_product.py`, `packages/tool_gateway/tests/test_tools_bundles.py` |
| 2 | `lane/e` | 7 | the other nine tool modules under `margvia_tools/tools/` and `packages/tool_gateway/tests/test_update_product_status.py` |
| 3 | integration | 8 | everything, on `fix/shopify-store-reversal` |
| 4 | live (Walter's machine) | 9 | `gauntlet/`, `docs/shopify-tools.md` (probe findings), `gauntlet/evidence/` |

Paths below are relative to the repo root of your worktree. `margvia_tools/...` means
`packages/tool_gateway/margvia_tools/...`; `margvia_domain/...` means
`packages/domain_models/margvia_domain/...`.

---

### Task 1: The projection module and its registry (lane/ac)

**Files:**
- Create: `margvia_tools/shopify/reversal.py`
- Create: `margvia_tools/bundle_pricing.py`
- Modify: `margvia_tools/compensation.py` (`INVERTIBLE_IN_STORE`, `build_rollback_payload` docstring)
- Create: `packages/tool_gateway/tests/test_reversal.py`
- Modify: `tests/test_shopify_map.py`

**Interfaces:**
- Consumes: `margvia_tools.compensation.INVERTIBLE_IN_STORE`; the writer method names
  `set_price`, `set_product_active`, `set_discount_active`, `update_bundle_discount`,
  `reorder_featured`, `set_free_shipping_threshold`, `set_shop_metafield`, `upsert_campaign`,
  `delete_transfer` (the last two new ones are implemented in Task 2, same lane).
- Produces (Task 5 and Task 6 rely on these exact names):

```python
# margvia_tools/bundle_pricing.py
MAX_DISCOUNT_PCT: Final[float] = 0.9999

def bundle_depth(members: Iterable[Mapping[str, Any]], bundle_price: float) -> float:
    """The saving a bundle price implies against the members bought separately.

    Each member counts at its effective price, ``price * (1 - discount_pct)``,
    because that is what Shopify charges for it. A bundle priced at or above
    the members' total implies no saving and returns 0.0; the result is rounded
    to four places and clamped to MAX_DISCOUNT_PCT (Shopify's percentage
    precision, and a full 100% would give the member away).
    """

# margvia_tools/shopify/reversal.py
Family = Literal["products", "bundles", "storefront", "campaigns", "inventory"]

@dataclass(frozen=True)
class StoreCall:
    method: str                 # a name in INVERTIBLE_IN_STORE
    kwargs: dict[str, Any]
    def as_dict(self) -> dict[str, Any]: ...

@dataclass(frozen=True)
class ReversalSpec:
    family: Family
    fields: tuple[str, ...]     # the document fields the tool changes

STORE_REVERSALS: Final[dict[str, ReversalSpec]]   # one entry per reversible tool (13)
NO_STORE_REVERSAL: Final[frozenset[str]] = frozenset()   # must stay empty

@dataclass(frozen=True)
class Projection:
    calls: list[StoreCall]
    skipped: list[str]          # one sentence per call the projection could not build

def project_store_state(
    tool: str,
    restored: Mapping[str, Mapping[str, Any]],   # "{collection}/{doc_id}" -> doc after restore
    current: Mapping[str, Mapping[str, Any]],    # the same keys, the docs as they are now
    external_ids: Mapping[str, str],             # ledger row's constraint_evaluation.shopify.external_ids
    catalog: Mapping[str, Mapping[str, Any]],    # product_id -> product doc
    now_iso: str,                                # starts_at for the free-shipping discount
) -> Projection: ...
```

- [ ] **Step 1: Write the failing tests for `bundle_depth`**

`packages/tool_gateway/tests/test_reversal.py`:

```python
"""project_store_state: the store call a rollback makes is a projection of the restored document."""

import pytest
from margvia_tools.bundle_pricing import MAX_DISCOUNT_PCT, bundle_depth
from margvia_tools.compensation import INVERTIBLE_IN_STORE
from margvia_tools.shopify.reversal import (
    NO_STORE_REVERSAL,
    STORE_REVERSALS,
    Projection,
    StoreCall,
    project_store_state,
)

SHAMPOO = {"product_id": "p_shampoo", "sku": "SKU-SHAMPOO", "price": 15.0, "discount_pct": 0.0, "active": True}
COND = {"product_id": "p_conditioner", "sku": "SKU-COND", "price": 14.0, "discount_pct": 0.10, "active": True}
SOAP = {"product_id": "p_soap", "sku": "SKU-SOAP", "price": 6.0, "discount_pct": 0.0, "active": True}
CATALOG = {p["product_id"]: p for p in (SHAMPOO, COND, SOAP)}
NOW = "2026-08-28T12:00:00Z"


def test_bundle_depth_is_the_saving_against_effective_member_prices():
    # 15.00 + 14.00 * 0.9 = 27.60; a 24.00 bundle is 13.04% off that
    assert bundle_depth([SHAMPOO, COND], 24.0) == 0.1304


def test_bundle_depth_is_zero_when_the_bundle_saves_nothing():
    assert bundle_depth([SHAMPOO, COND], 30.0) == 0.0
    assert bundle_depth([], 10.0) == 0.0


def test_bundle_depth_never_gives_a_member_away():
    assert bundle_depth([SHAMPOO, COND], 0.001) == MAX_DISCOUNT_PCT
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest packages/tool_gateway/tests/test_reversal.py -q -p no:cacheprovider`
Expected: FAIL — `ModuleNotFoundError: margvia_tools.bundle_pricing`

- [ ] **Step 3: Implement `margvia_tools/bundle_pricing.py`**

```python
"""How deep a bundle's saving is, in the one number Shopify can express.

Shopify expresses a Margvia bundle as an automatic buy-X-get-Y discount over the
member products (``margvia_domain.shopify_map``, ``bundles.bundle_id``), whose
only lever is a percentage. ``create_bundle`` and ``replace_bundle_product``
both derive that percentage here, so a bundle keeps the same depth whether it
was just created or just had a member swapped.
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
    A bundle priced at or above that total implies no saving at all.
    """
    total = sum(
        float(member["price"]) * (1.0 - float(member.get("discount_pct", 0.0) or 0.0))
        for member in members
    )
    if total <= 0:
        return 0.0
    depth = 1.0 - float(bundle_price) / total
    return round(min(max(depth, 0.0), MAX_DISCOUNT_PCT), 4)
```

- [ ] **Step 4: Run the three tests — PASS. Commit.**

```bash
git add margvia_tools/bundle_pricing.py packages/tool_gateway/tests/test_reversal.py
git commit -m "feat(tools): bundle_depth — one number for how deep a bundle's saving is"
```

- [ ] **Step 5: Write the failing registry and projection tests** (append to `test_reversal.py`)

```python
# --- the registry -------------------------------------------------------------------------------


def test_registry_covers_the_thirteen_reversible_tools():
    assert set(STORE_REVERSALS) == {
        "update_product_price", "update_product_discount", "update_product_status",
        "create_bundle", "pause_bundle", "replace_bundle_product",
        "reorder_storefront", "set_featured_product", "update_free_shipping_threshold",
        "update_checkout_message", "create_campaign", "pause_campaign", "request_restock",
    }
    assert NO_STORE_REVERSAL == frozenset()


def test_unknown_tool_raises():
    with pytest.raises(KeyError):
        project_store_state("rollback_action", {}, {}, {}, CATALOG, NOW)


# --- products -----------------------------------------------------------------------------------


def restored_product(**changes):
    doc = {**SHAMPOO, "store_id": "demo_store", **changes}
    return {"products/p_shampoo": doc}


def test_price_rollback_writes_the_pair_from_the_restored_document():
    # The restored document carries a discount set by a LATER action; the
    # projection must send THAT discount, not the one frozen at execution time.
    projection = project_store_state(
        "update_product_price",
        restored_product(price=15.0, discount_pct=0.2),
        restored_product(price=18.0, discount_pct=0.2),
        {}, CATALOG, NOW,
    )
    assert projection == Projection(
        calls=[StoreCall("set_price", {"sku": "SKU-SHAMPOO", "list_price": 15.0, "discount_pct": 0.2})],
        skipped=[],
    )


def test_discount_rollback_writes_the_same_pair():
    projection = project_store_state(
        "update_product_discount", restored_product(discount_pct=0.0), restored_product(discount_pct=0.3), {}, CATALOG, NOW,
    )
    assert projection.calls == [StoreCall("set_price", {"sku": "SKU-SHAMPOO", "list_price": 15.0, "discount_pct": 0.0})]


def test_status_rollback_writes_only_the_status():
    projection = project_store_state(
        "update_product_status", restored_product(active=True), restored_product(active=False), {}, CATALOG, NOW,
    )
    assert projection.calls == [StoreCall("set_product_active", {"sku": "SKU-SHAMPOO", "active": True})]


# --- bundles ------------------------------------------------------------------------------------


def bundle(**changes):
    return {
        "bundles/bnd_hairduo": {
            "bundle_id": "bnd_hairduo", "store_id": "demo_store", "name": "Hair Duo",
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"], "bundle_price": 24.0, "status": "active",
            "external_discount_id": "gid://shopify/DiscountAutomaticNode/1", **changes,
        }
    }


def test_bundle_status_rollback_toggles_the_discount():
    projection = project_store_state("pause_bundle", bundle(status="active"), bundle(status="paused"), {}, CATALOG, NOW)
    assert projection.calls == [
        StoreCall("set_discount_active", {"discount_gid": "gid://shopify/DiscountAutomaticNode/1", "active": True})
    ]


def test_created_bundle_rollback_deactivates_the_discount_from_the_ledger_id():
    doc = bundle(status="paused")
    del doc["bundles/bnd_hairduo"]["external_discount_id"]
    projection = project_store_state(
        "create_bundle", doc, bundle(status="active"), {"discount": "gid://shopify/DiscountAutomaticNode/9"}, CATALOG, NOW,
    )
    assert projection.calls == [
        StoreCall("set_discount_active", {"discount_gid": "gid://shopify/DiscountAutomaticNode/9", "active": False})
    ]


def test_bundle_without_a_discount_skips_with_a_reason():
    doc = bundle(status="active")
    del doc["bundles/bnd_hairduo"]["external_discount_id"]
    projection = project_store_state("pause_bundle", doc, bundle(status="paused"), {}, CATALOG, NOW)
    assert projection.calls == []
    assert projection.skipped == ["bundle bnd_hairduo carries no store discount; nothing to reverse in the store"]


def test_member_swap_rollback_updates_both_sides_with_the_restored_depth():
    projection = project_store_state(
        "replace_bundle_product",
        bundle(product_skus=["SKU-SHAMPOO", "SKU-COND"]),
        bundle(product_skus=["SKU-SHAMPOO", "SKU-SOAP"]),
        {}, CATALOG, NOW,
    )
    assert projection.calls == [
        StoreCall(
            "update_bundle_discount",
            {
                "discount_gid": "gid://shopify/DiscountAutomaticNode/1",
                "skus_before": ["SKU-SHAMPOO", "SKU-SOAP"],
                "skus_after": ["SKU-SHAMPOO", "SKU-COND"],
                "discount_pct": bundle_depth([SHAMPOO, COND], 24.0),
            },
        )
    ]


# --- storefront ---------------------------------------------------------------------------------


def storefront(**changes):
    return {
        "stores/demo_store": {
            "store_id": "demo_store",
            "storefront": {
                "featured_ids": ["p_shampoo"], "product_order": ["p_shampoo", "p_conditioner", "p_soap"],
                "featured_product_id": "p_shampoo", "free_shipping_threshold": 50.0,
                "checkout_message": "", "checkout_message_template_id": None, **changes,
            },
        }
    }


def test_reorder_rollback_leads_with_the_restored_featured_skus():
    projection = project_store_state(
        "reorder_storefront", storefront(featured_ids=["p_conditioner", "p_shampoo"]), storefront(), {}, CATALOG, NOW,
    )
    assert projection.calls == [StoreCall("reorder_featured", {"skus": ["SKU-COND", "SKU-SHAMPOO"]})]


def test_reorder_rollback_ignores_ids_the_catalog_no_longer_carries():
    projection = project_store_state(
        "reorder_storefront", storefront(featured_ids=["p_gone", "p_soap"]), storefront(), {}, CATALOG, NOW,
    )
    assert projection.calls == [StoreCall("reorder_featured", {"skus": ["SKU-SOAP"]})]


def test_hero_rollback_to_none_emits_nothing():
    projection = project_store_state(
        "set_featured_product", storefront(featured_product_id=None), storefront(), {}, CATALOG, NOW,
    )
    assert projection.calls == []
    assert projection.skipped == ["the restored storefront names no hero; the collection keeps its order"]


def test_hero_rollback_leads_with_the_previous_hero():
    projection = project_store_state(
        "set_featured_product", storefront(featured_product_id="p_soap"), storefront(), {}, CATALOG, NOW,
    )
    assert projection.calls == [StoreCall("reorder_featured", {"skus": ["SKU-SOAP"]})]


def test_threshold_rollback_points_the_discount_at_the_restored_subtotal():
    projection = project_store_state(
        "update_free_shipping_threshold", storefront(free_shipping_threshold=50.0), storefront(free_shipping_threshold=75.0), {}, CATALOG, NOW,
    )
    assert projection.calls == [StoreCall("set_free_shipping_threshold", {"threshold": 50.0, "starts_at": NOW})]


def test_threshold_rollback_to_none_deactivates_the_discount_the_action_created():
    projection = project_store_state(
        "update_free_shipping_threshold",
        storefront(free_shipping_threshold=None), storefront(free_shipping_threshold=75.0),
        {"discount": "gid://shopify/DiscountAutomaticNode/7"}, CATALOG, NOW,
    )
    assert projection.calls == [
        StoreCall("set_discount_active", {"discount_gid": "gid://shopify/DiscountAutomaticNode/7", "active": False})
    ]


def test_checkout_message_rollback_rewrites_the_metafield():
    projection = project_store_state(
        "update_checkout_message", storefront(checkout_message=""), storefront(checkout_message="Free shipping over $75"), {}, CATALOG, NOW,
    )
    assert projection.calls == [StoreCall("set_shop_metafield", {"key": "checkout_message", "value": ""})]


# --- campaigns ----------------------------------------------------------------------------------


def campaign(**changes):
    return {
        "campaigns/cmp_1": {
            "campaign_id": "cmp_1", "store_id": "demo_store", "name": "seg_loyal: 10% off p_shampoo",
            "status": "active", "offer": {"daily_budget": 25.0}, **changes,
        }
    }


def test_campaign_rollback_upserts_the_restored_status_and_budget():
    projection = project_store_state("create_campaign", campaign(status="paused"), campaign(), {}, CATALOG, NOW)
    assert projection.calls == [
        StoreCall(
            "upsert_campaign",
            {"campaign_id": "cmp_1", "title": "seg_loyal: 10% off p_shampoo", "active": False, "daily_budget": 25.0},
        )
    ]


# --- inventory ----------------------------------------------------------------------------------


def test_restock_rollback_deletes_the_transfer_named_on_the_ledger():
    docs = {"inventory/SKU-SHAMPOO": {"sku": "SKU-SHAMPOO", "inbound": []}}
    projection = project_store_state(
        "request_restock", docs, docs, {"transfer": "gid://shopify/InventoryTransfer/3"}, CATALOG, NOW,
    )
    assert projection.calls == [StoreCall("delete_transfer", {"transfer_gid": "gid://shopify/InventoryTransfer/3"})]


def test_restock_rollback_without_a_transfer_id_skips_with_a_reason():
    docs = {"inventory/SKU-SHAMPOO": {"sku": "SKU-SHAMPOO", "inbound": []}}
    projection = project_store_state("request_restock", docs, docs, {}, CATALOG, NOW)
    assert projection.calls == []
    assert projection.skipped == ["no transfer id on the ledger row; the store holds no transfer to withdraw"]


# --- the closed set -----------------------------------------------------------------------------


def test_every_method_a_projection_can_emit_is_invertible_in_store():
    emitted = {
        "set_price", "set_product_active", "set_discount_active", "update_bundle_discount",
        "reorder_featured", "set_free_shipping_threshold", "set_shop_metafield", "upsert_campaign",
        "delete_transfer",
    }
    assert emitted <= INVERTIBLE_IN_STORE
```

- [ ] **Step 6: Run — FAIL (`reversal.py` missing).**

- [ ] **Step 7: Implement `margvia_tools/shopify/reversal.py`**

```python
"""What a rollback writes to the store: a projection of the restored document.

The forward path writes the store before it commits Margvia's document. The
rollback keeps the same order, but its store write is not stored on the ledger
as frozen arguments: it is computed HERE, at rollback time, from the document
the rollback is about to produce. A rollback payload therefore cannot go stale
— a discount another action changed after the price change is the discount the
price rollback sends — and the rule is one sentence: after a rollback, the
store equals the restored document, translated by the field map
(``margvia_domain.shopify_map``).

Projection is per document family, not per tool: two tools that change the
same document must reverse to the same store state. :data:`STORE_REVERSALS`
names, for every reversible tool, the family and the fields it changes, so a
projection emits only the store writes those fields imply. A tool missing from
the registry fails ``tests/test_shopify_map.py`` — the miss is otherwise silent
(the tool would roll back in Margvia and leave the store changed).

Every method name emitted is a member of
:data:`margvia_tools.compensation.INVERTIBLE_IN_STORE`; the executor refuses
anything else.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from ..bundle_pricing import bundle_depth

Family = Literal["products", "bundles", "storefront", "campaigns", "inventory"]


@dataclass(frozen=True)
class StoreCall:
    """One writer method and its arguments, in execution order."""

    method: str
    kwargs: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"method": self.method, "kwargs": dict(self.kwargs)}


@dataclass(frozen=True)
class ReversalSpec:
    family: Family
    fields: tuple[str, ...]


@dataclass(frozen=True)
class Projection:
    calls: list[StoreCall]
    skipped: list[str]


STORE_REVERSALS: Final[dict[str, ReversalSpec]] = {
    "update_product_price": ReversalSpec("products", ("price",)),
    "update_product_discount": ReversalSpec("products", ("discount_pct",)),
    "update_product_status": ReversalSpec("products", ("active",)),
    "create_bundle": ReversalSpec("bundles", ("status",)),
    "pause_bundle": ReversalSpec("bundles", ("status",)),
    "replace_bundle_product": ReversalSpec("bundles", ("product_skus",)),
    "reorder_storefront": ReversalSpec("storefront", ("featured_ids",)),
    "set_featured_product": ReversalSpec("storefront", ("featured_product_id",)),
    "update_free_shipping_threshold": ReversalSpec("storefront", ("free_shipping_threshold",)),
    "update_checkout_message": ReversalSpec("storefront", ("checkout_message",)),
    "create_campaign": ReversalSpec("campaigns", ("status",)),
    "pause_campaign": ReversalSpec("campaigns", ("status",)),
    "request_restock": ReversalSpec("inventory", ("inbound",)),
}

#: Reversible tools that deliberately have no store reversal. Empty, and the
#: registry test keeps it that way: a name here is a documented decision, not
#: a shortcut.
NO_STORE_REVERSAL: Final[frozenset[str]] = frozenset()

_FAMILY_COLLECTION: Final[dict[str, str]] = {
    "products": "products", "bundles": "bundles", "storefront": "stores",
    "campaigns": "campaigns", "inventory": "inventory",
}


def _doc(docs: Mapping[str, Mapping[str, Any]], collection: str) -> tuple[str, Mapping[str, Any]] | None:
    for key, doc in docs.items():
        if key.startswith(f"{collection}/"):
            return key, doc
    return None


def project_store_state(
    tool: str,
    restored: Mapping[str, Mapping[str, Any]],
    current: Mapping[str, Mapping[str, Any]],
    external_ids: Mapping[str, str],
    catalog: Mapping[str, Mapping[str, Any]],
    now_iso: str,
) -> Projection:
    """The store calls that make the store equal to ``restored`` for ``tool``.

    Raises ``KeyError`` for a tool outside :data:`STORE_REVERSALS`.
    """
    spec = STORE_REVERSALS[tool]
    found = _doc(restored, _FAMILY_COLLECTION[spec.family])
    if found is None:
        return Projection(calls=[], skipped=[f"the rollback restores no {spec.family} document"])
    key, doc = found
    before = current.get(key) or {}
    by_sku = {str(p.get("sku")): p for p in catalog.values()}
    calls: list[StoreCall] = []
    skipped: list[str] = []

    if spec.family == "products":
        if {"price", "discount_pct"} & set(spec.fields):
            calls.append(StoreCall("set_price", {
                "sku": str(doc["sku"]),
                "list_price": float(doc["price"]),
                "discount_pct": float(doc.get("discount_pct", 0.0) or 0.0),
            }))
        if "active" in spec.fields:
            calls.append(StoreCall("set_product_active", {"sku": str(doc["sku"]), "active": bool(doc.get("active"))}))

    elif spec.family == "bundles":
        gid = str(doc.get("external_discount_id") or external_ids.get("discount") or "")
        if not gid:
            skipped.append(f"bundle {doc.get('bundle_id')} carries no store discount; nothing to reverse in the store")
        else:
            if "status" in spec.fields:
                calls.append(StoreCall("set_discount_active", {"discount_gid": gid, "active": doc.get("status") == "active"}))
            if "product_skus" in spec.fields:
                after = [str(s) for s in doc.get("product_skus") or []]
                members = [by_sku[s] for s in after if s in by_sku]
                calls.append(StoreCall("update_bundle_discount", {
                    "discount_gid": gid,
                    "skus_before": [str(s) for s in before.get("product_skus") or []],
                    "skus_after": after,
                    "discount_pct": bundle_depth(members, float(doc.get("bundle_price") or 0.0)),
                }))

    elif spec.family == "storefront":
        front = doc.get("storefront") or {}
        if "featured_ids" in spec.fields:
            skus = [str(catalog[pid]["sku"]) for pid in front.get("featured_ids") or [] if pid in catalog]
            calls.append(StoreCall("reorder_featured", {"skus": skus}))
        if "featured_product_id" in spec.fields:
            pid = front.get("featured_product_id")
            if pid is None:
                skipped.append("the restored storefront names no hero; the collection keeps its order")
            elif pid not in catalog:
                skipped.append(f"the restored hero {pid!r} is no longer in the catalog")
            else:
                calls.append(StoreCall("reorder_featured", {"skus": [str(catalog[pid]["sku"])]}))
        if "free_shipping_threshold" in spec.fields:
            threshold = front.get("free_shipping_threshold")
            if threshold is not None:
                calls.append(StoreCall("set_free_shipping_threshold", {"threshold": float(threshold), "starts_at": now_iso}))
            elif external_ids.get("discount"):
                calls.append(StoreCall("set_discount_active", {"discount_gid": str(external_ids["discount"]), "active": False}))
            else:
                skipped.append("the store carried no threshold before and the ledger names no discount to switch off")
        if "checkout_message" in spec.fields:
            calls.append(StoreCall("set_shop_metafield", {"key": "checkout_message", "value": str(front.get("checkout_message") or "")}))

    elif spec.family == "campaigns":
        calls.append(StoreCall("upsert_campaign", {
            "campaign_id": str(doc["campaign_id"]),
            "title": str(doc.get("name") or ""),
            "active": doc.get("status") == "active",
            "daily_budget": float((doc.get("offer") or {}).get("daily_budget") or 0.0),
        }))

    elif spec.family == "inventory":
        gid = str(external_ids.get("transfer") or "")
        if gid:
            calls.append(StoreCall("delete_transfer", {"transfer_gid": gid}))
        else:
            skipped.append("no transfer id on the ledger row; the store holds no transfer to withdraw")

    return Projection(calls=calls, skipped=skipped)
```

Add to `margvia_tools/compensation.py` `INVERTIBLE_IN_STORE`: `"update_bundle_discount"`, `"delete_transfer"`.
Rewrite the docstring of `build_rollback_payload` — `store_inverses` is now a legacy field: "Accepted for
rows written before the projection existed; new tools never pass it — the rollback computes its
store write from the restored document (`margvia_tools.shopify.reversal`)."

- [ ] **Step 8: Run `test_reversal.py` — PASS. Ruff. Commit.**

```bash
uv run ruff check margvia_tools/shopify/reversal.py margvia_tools/bundle_pricing.py margvia_tools/compensation.py packages/tool_gateway/tests/test_reversal.py
git add -A margvia_tools/shopify/reversal.py margvia_tools/compensation.py packages/tool_gateway/tests/test_reversal.py
git commit -m "feat(gateway): the store call a rollback makes is a projection of the restored document"
```

- [ ] **Step 9: The registry guards in `tests/test_shopify_map.py`** — add:

```python
from margvia_tools.catalog import TOOL_CATALOG
from margvia_tools.shopify.reversal import NO_STORE_REVERSAL, STORE_REVERSALS


def test_every_reversible_tool_has_a_store_reversal():
    """The silent miss: a tool that rolls back in Margvia and leaves the store changed."""
    reversible = {name for name, spec in TOOL_CATALOG.items() if spec.reversible}
    missing = sorted(reversible - set(STORE_REVERSALS) - NO_STORE_REVERSAL)
    assert not missing, (
        f"these tools are reversible locally but have no STORE_REVERSALS entry, so a rollback "
        f"would leave the merchant's store changed: {missing}"
    )
    stale = sorted(set(STORE_REVERSALS) - reversible)
    assert not stale, f"STORE_REVERSALS names tools that are not reversible (or not registered): {stale}"
    assert NO_STORE_REVERSAL == frozenset()


def test_rollback_can_only_name_methods_the_writer_has():   # existing test — keep; it now also covers the two new names
    ...
```

Run `uv run pytest tests/test_shopify_map.py -q -p no:cacheprovider`. `test_rollback_can_only_name_methods_the_writer_has`
FAILS until Task 2 adds the two writer methods — that is expected inside this lane; Task 2 makes
it green. Commit the guard now:

```bash
git commit -am "test(registry): every reversible tool must name its store reversal"
```

---

### Task 2: Two operations, the writer methods, lookup-before-create, and the recording fake (lane/ac)

**Files:**
- Modify: `margvia_tools/shopify/operations.py`
- Modify: `margvia_tools/shopify/writer.py`
- Modify: `margvia_domain/shopify_map.py`
- Modify: `packages/tool_gateway/tests/conftest.py` (`RecordingShopify`)
- Create: `packages/tool_gateway/tests/test_shopify_writer.py`

**Interfaces:**
- Produces:

```python
# operations.py
UPDATE_BXGY_DISCOUNT: ShopifyOperation      # name "update_bxgy_discount", inverse "update_bxgy_discount"
DELETE_INVENTORY_TRANSFER: ShopifyOperation # name "delete_inventory_transfer", inverse None
# CREATE_INVENTORY_TRANSFER.inverse == "delete_inventory_transfer"

# writer.py
async def update_bundle_discount(self, discount_gid: str, *, skus_before: list[str], skus_after: list[str], discount_pct: float) -> Receipt
async def delete_transfer(self, transfer_gid: str) -> Receipt
async def create_bundle_discount(self, bundle_id, *, skus, discount_pct, starts_at) -> Receipt   # unchanged signature; now reuses an existing discount
async def _find_automatic_discount(self, title: str) -> str | None                                 # any type, all pages

# tests/conftest.py
class RecordingShopify:
    calls: list[tuple[str, dict]]         # mutations, by operation name
    reads: list[tuple[str, dict]]         # every read query with its variables
    discounts_by_title: dict[str, str]    # what _find_automatic_discount finds
    collection: tuple[str, str] | None    # (gid, sortOrder) of the frontpage collection
SHOPIFY_TRANSFER_GID = "gid://shopify/InventoryTransfer/1"
SHOPIFY_ACTIVITY_GID = "gid://shopify/MarketingActivity/1"
```

- [ ] **Step 1: Failing tests** — `packages/tool_gateway/tests/test_shopify_writer.py`:

```python
"""ShopifyWriter: the two new operations, lookup-before-create, and the discount lookup."""

from margvia_platform.local.store import InMemoryDocumentStore
from margvia_tools.shopify import operations as ops
from margvia_tools.shopify.operations import OPERATIONS
from margvia_tools.shopify.writer import ShopifyWriter

from .conftest import (
    SHOPIFY_DISCOUNT_GID,
    SHOPIFY_TRANSFER_GID,
    STORE_ID,
    RecordingShopify,
    shopify_link_documents,
)


async def make_writer(api: RecordingShopify) -> ShopifyWriter:
    store = InMemoryDocumentStore()
    for sku, doc in shopify_link_documents().items():
        await store.put("shopify_links", sku, doc)
    return ShopifyWriter(api, store, STORE_ID)


def test_the_two_operations_are_registered_with_write_scopes_and_inverses():
    assert OPERATIONS["update_bxgy_discount"].scope == "write_discounts"
    assert OPERATIONS["update_bxgy_discount"].inverse == "update_bxgy_discount"
    assert OPERATIONS["delete_inventory_transfer"].scope == "write_inventory_transfers"
    assert OPERATIONS["create_inventory_transfer"].inverse == "delete_inventory_transfer"
    assert len(OPERATIONS) == 19


async def test_update_bundle_discount_sends_deltas_for_both_sides():
    api = RecordingShopify()
    writer = await make_writer(api)
    # SHAMPOO stays on the buy side; the get side swaps COND -> SOAP
    receipt = await writer.update_bundle_discount(
        SHOPIFY_DISCOUNT_GID, skus_before=["SKU-SHAMPOO", "SKU-COND"], skus_after=["SKU-SHAMPOO", "SKU-SOAP"], discount_pct=0.25,
    )
    variables = api.only_call("update_bxgy_discount")
    assert variables["id"] == SHOPIFY_DISCOUNT_GID
    discount = variables["discount"]
    assert "productsToAdd" not in discount["customerBuys"]["items"]["products"]   # nothing changed on the buy side
    assert discount["customerGets"]["items"]["products"] == {
        "productsToAdd": ["gid://shopify/Product/3"], "productsToRemove": ["gid://shopify/Product/2"],
    }
    assert discount["customerGets"]["value"]["discountOnQuantity"]["effect"]["percentage"] == 0.25
    assert receipt.operations == ["update_bxgy_discount"]
    assert receipt.external_ids == {"discount": SHOPIFY_DISCOUNT_GID}


async def test_delete_transfer_withdraws_the_draft():
    api = RecordingShopify()
    writer = await make_writer(api)
    receipt = await writer.delete_transfer(SHOPIFY_TRANSFER_GID)
    assert api.only_call("delete_inventory_transfer") == {"id": SHOPIFY_TRANSFER_GID}
    assert receipt.external_ids == {"transfer": SHOPIFY_TRANSFER_GID}


async def test_create_bundle_discount_reuses_the_discount_that_already_carries_its_title():
    api = RecordingShopify()
    api.discounts_by_title["Margvia bundle bnd_new"] = "gid://shopify/DiscountAutomaticNode/42"
    writer = await make_writer(api)
    receipt = await writer.create_bundle_discount("bnd_new", skus=["SKU-SHAMPOO", "SKU-COND"], discount_pct=0.13, starts_at="2026-08-28T00:00:00Z")
    assert [name for name, _ in api.calls] == ["update_bxgy_discount"]
    assert receipt.external_ids == {"discount": "gid://shopify/DiscountAutomaticNode/42"}
    assert receipt.detail["reused"] is True


async def test_create_bundle_discount_creates_when_none_carries_its_title():
    api = RecordingShopify()
    writer = await make_writer(api)
    await writer.create_bundle_discount("bnd_new", skus=["SKU-SHAMPOO", "SKU-COND"], discount_pct=0.13, starts_at="2026-08-28T00:00:00Z")
    assert [name for name, _ in api.calls] == ["create_bxgy_discount"]
    assert any("automaticDiscountNodes" in query for query, _ in api.reads)


async def test_discount_lookup_matches_any_automatic_discount_type_across_pages():
    api = RecordingShopify()
    api.discounts_by_title["Margvia free shipping"] = "gid://shopify/DiscountAutomaticNode/5"
    api.pages_before_match = 2   # the fake answers two full pages of other titles first
    writer = await make_writer(api)
    assert await writer._find_automatic_discount("Margvia free shipping") == "gid://shopify/DiscountAutomaticNode/5"
    lookups = [v for q, v in api.reads if "automaticDiscountNodes" in q]
    assert len(lookups) == 3
    assert lookups[1]["after"] is not None
```

- [ ] **Step 2: Run — FAIL. Then implement, in this order.**

`operations.py` — add after `CREATE_BXGY_DISCOUNT`:

```python
UPDATE_BXGY_DISCOUNT: Final = ShopifyOperation(
    name="update_bxgy_discount",
    mutation="""
        mutation MargviaUpdateBxgy($id: ID!, $discount: DiscountAutomaticBxgyInput!) {
          discountAutomaticBxgyUpdate(id: $id, automaticBxgyDiscount: $discount) {
            automaticDiscountNode { id }
            userErrors { field message }
          }
        }
    """,
    scope="write_discounts",
    payload_key="discountAutomaticBxgyUpdate",
    inverse="update_bxgy_discount",
    summary="change which products a bundle covers, and how deep its saving is",
)
```

after `CREATE_INVENTORY_TRANSFER` (and set its `inverse="delete_inventory_transfer"`):

```python
DELETE_INVENTORY_TRANSFER: Final = ShopifyOperation(
    name="delete_inventory_transfer",
    mutation="""
        mutation MargviaDeleteTransfer($id: ID!) {
          inventoryTransferDelete(id: $id) {
            deletedId
            userErrors { field message }
          }
        }
    """,
    scope="write_inventory_transfers",
    payload_key="inventoryTransferDelete",
    inverse=None,
    summary="withdraw a stock transfer the merchant has not started moving",
)
```

Register both in `OPERATIONS`. Update the module docstring: "Every mutation ... was verified against a
live store" — add "except the two marked *probe pending* below until Task 9 records their probe"
(and remove that note in Task 9).

`writer.py`:

```python
    async def update_bundle_discount(
        self, discount_gid: str, *, skus_before: list[str], skus_after: list[str], discount_pct: float
    ) -> Receipt:
        """Move the bundle's discount to new members, keeping the depth honest.

        The buy side is every member but the last, the get side the last member,
        so replacing the last member changes both sides. Only the sides that
        changed are sent: Shopify treats an omitted ``items`` as untouched.
        """
        before = [(await self.link(sku)).product_gid for sku in skus_before]
        after = [(await self.link(sku)).product_gid for sku in skus_after]

        def side(old: list[str], new: list[str]) -> dict[str, Any]:
            add = [gid for gid in new if gid not in old]
            remove = [gid for gid in old if gid not in new]
            products: dict[str, Any] = {}
            if add:
                products["productsToAdd"] = add
            if remove:
                products["productsToRemove"] = remove
            return {"products": products} if products else {}

        discount: dict[str, Any] = {
            "customerBuys": {"value": {"quantity": "1"}, "items": side(before[:-1], after[:-1])},
            "customerGets": {
                "value": {"discountOnQuantity": {"quantity": "1", "effect": {"percentage": round(discount_pct, 4)}}},
                "items": side(before[-1:], after[-1:]),
            },
        }
        await ops.execute(self._api, ops.UPDATE_BXGY_DISCOUNT, {"id": discount_gid, "discount": discount})
        receipt = Receipt(applied=True)
        receipt.record(ops.UPDATE_BXGY_DISCOUNT.name, discount=discount_gid)
        receipt.detail = {"skus": list(skus_after), "discount_pct": discount_pct}
        return receipt

    async def delete_transfer(self, transfer_gid: str) -> Receipt:
        """Withdraw the transfer a restock opened; Shopify refuses one already moving."""
        await ops.execute(self._api, ops.DELETE_INVENTORY_TRANSFER, {"id": transfer_gid})
        receipt = Receipt(applied=True)
        receipt.record(ops.DELETE_INVENTORY_TRANSFER.name, transfer=transfer_gid)
        return receipt
```

`create_bundle_discount`: before the create, `existing = await self._find_automatic_discount(f"{BUNDLE_TITLE_PREFIX} {bundle_id}")`;
when found, `receipt = await self.update_bundle_discount(existing, skus_before=[], skus_after=list(skus), discount_pct=discount_pct)`;
`receipt.detail["reused"] = True`; return it. (With `skus_before=[]` every member is on `productsToAdd`; Shopify ignores a product already in the set.)

`_find_automatic_discount`: paginate with `first: 50` and `after`, fragments for the four automatic
discount types (`DiscountAutomaticBxgy`, `DiscountAutomaticFreeShipping`, `DiscountAutomaticBasic`,
`DiscountAutomaticApp`, each `{ title }`), read `pageInfo { hasNextPage endCursor }`, return the
first node whose title matches exactly; `None` when the pages are exhausted.

`RecordingShopify` (conftest): answer reads and richer mutation payloads:

```python
class RecordingShopify:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.reads: list[tuple[str, dict[str, Any]]] = []
        self.discounts_by_title: dict[str, str] = {}
        self.collection: tuple[str, str] | None = ("gid://shopify/Collection/1", "MANUAL")
        self.pages_before_match = 0

    async def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        variables = dict(variables or {})
        operation = next((op for op in OPERATIONS.values() if op.mutation == query), None)
        if operation is None:
            return self._read(query, variables)
        self.calls.append((operation.name, variables))
        return {
            operation.payload_key: {
                "automaticDiscountNode": {"id": SHOPIFY_DISCOUNT_GID},
                "inventoryTransfer": {"id": SHOPIFY_TRANSFER_GID, "status": "DRAFT"},
                "marketingActivity": {"id": SHOPIFY_ACTIVITY_GID, "status": "ACTIVE"},
                "productVariants": [],
                "userErrors": [],
            }
        }

    def _read(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        self.reads.append((query, variables))
        if "shop {" in query:
            return {"shop": {"id": "gid://shopify/Shop/1"}}
        if "collections(" in query:
            nodes = [{"id": self.collection[0], "sortOrder": self.collection[1]}] if self.collection else []
            return {"collections": {"nodes": nodes}}
        if "automaticDiscountNodes(" in query:
            page = int((variables.get("after") or "cursor-0").rsplit("-", 1)[-1])
            if page < self.pages_before_match:
                filler = [{"id": f"gid://shopify/DiscountAutomaticNode/f{page}-{n}", "automaticDiscount": {"title": f"Other {n}"}} for n in range(50)]
                return {"automaticDiscountNodes": {"nodes": filler, "pageInfo": {"hasNextPage": True, "endCursor": f"cursor-{page + 1}"}}}
            wanted = str(variables.get("query", ""))
            title = wanted.split("'")[1] if "'" in wanted else ""
            gid = self.discounts_by_title.get(title)
            nodes = [{"id": gid, "automaticDiscount": {"title": title}}] if gid else []
            return {"automaticDiscountNodes": {"nodes": nodes, "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        raise AssertionError(f"RecordingShopify has no answer for read: {query.strip()[:80]}")
```

Keep `only_call`. The existing bundle tests in `test_tools_bundles.py` must stay green (they now
perform a lookup read before the create — `api.calls` still lists only mutations).

`shopify_map.py` — add after the `bundles.active` row:

```python
    FieldMap(
        margvia="bundles.product_skus",
        shopify="DiscountAutomaticBxgy customerBuys.items / customerGets.items",
        direction="outbound",
        transform=(
            "every member but the last is on the buy side, the last member on the get side; "
            "a swap sends productsToAdd/productsToRemove on the side(s) that changed and the "
            "depth is recomputed from the new members (margvia_tools.bundle_pricing)"
        ),
        write_op="update_bxgy_discount",
    ),
```

- [ ] **Step 3: Run** `uv run pytest packages/tool_gateway/tests tests/test_shopify_map.py -q -p no:cacheprovider` — all PASS (including Task 1's registry guard). Ruff. Commit.

```bash
git commit -am "feat(shopify): update_bxgy_discount and delete_inventory_transfer; creates reuse the discount that carries their title"
```

---

### Task 3: The transport retry only re-sends what never left (lane/client)

**Files:**
- Modify: `packages/platform/margvia_platform/shopify/client.py:104-118`
- Modify: `packages/platform/tests/test_shopify_client.py`

- [ ] **Step 1: Failing test** (append):

```python
async def test_graphql_does_not_retry_a_lost_reply():
    """A ReadTimeout may mean Shopify applied the mutation and the answer was lost;
    re-POSTing it could apply a create twice, so it fails at once."""
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("reply lost", request=request)

    client = make_client(handler, max_attempts=5)
    with pytest.raises(ShopifyApiError, match="not retried"):
        await client.graphql("mutation { x }")
    assert attempts == 1
```

- [ ] **Step 2: FAIL (attempts == 5). Implement:**

```python
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                # The request never reached Shopify, so re-sending it cannot
                # apply anything twice.
                if attempt + 1 == self._max_attempts:
                    raise ShopifyApiError(
                        f"Admin API transport error after {self._max_attempts} attempts"
                    ) from exc
                await self._sleep(min(2.0**attempt, 4.0))
                continue
            except httpx.TransportError as exc:
                # A lost reply looks like this too, and Shopify may already have
                # applied the mutation: re-sending a create could duplicate it.
                raise ShopifyApiError(
                    f"Admin API transport error: {type(exc).__name__}; not retried because "
                    "the request may have reached the store"
                ) from exc
```

- [ ] **Step 3: PASS (the two existing transport tests stay green). Ruff. Commit.**

```bash
git commit -am "fix(platform): retry only a request that never left the client"
```

---

### Task 4: The documents tell the truth (lane/docs)

**Files:** `docs/shopify-tools.md`, `Margvia_PRD_v3.0.md` (§17.8, §35.8, §35.12, §35.13, §35.14, §35.16, and the §35.10 evidence line), `docs/prd-index.md` (the §35.x one-liners), `docs/reference.md`, `README.md`, `CLAUDE.md`.

No code; describe the target state exactly as the spec states it. Read the spec sections 1–6 and 9
before editing. Per file:

- [ ] `docs/shopify-tools.md`: rollback section — replace "four tools record `store_inverses`" with
  the projection rule, the per-family table (copy the spec's table), conflict compensation and the
  `request_restock` exception; failure table row for the conflict (`reversed` + `reprojected`);
  idempotency section — lookup-before-create for both creates, the client retry limited to
  `ConnectError`/`ConnectTimeout`, and that the two creates are now covered; operations table: 19,
  the two new rows marked "probe: pending (Task 9)"; `replace_bundle_product` moves from "writes
  nothing" to the write-through list.
- [ ] `Margvia_PRD_v3.0.md`: §35.8 remove the three closed gaps (keep the conditional non-writes,
  the metafield theme note, the concentrated saving, session import); §35.12 nineteen operations
  and `replace_bundle_product` writes; §35.13 the conflict path is compensated by re-projection;
  §35.14 rewrite: the projection rule, computed at rollback time, coverage twelve of twelve,
  `store_inverses` legacy; §35.16 lookup-before-create and the retry scope; §17.8 "four tools" →
  "every write-through tool"; §35.10 the certification line becomes "a matrix over the twelve
  tools (Task 9 records the count)". No subsection renumbered.
- [ ] `docs/prd-index.md`: update the §35.8, §35.12–§35.14, §35.16 one-liners; line count.
- [ ] `docs/reference.md`: nineteen operations; new checklist point 10 (see CLAUDE.md).
- [ ] `README.md`: "A rollback reverses the shop first, then the local record" stays; drop any
  "four tools" qualifier if present.
- [ ] `CLAUDE.md`, "Adding a gateway tool": add
  `10. packages/tool_gateway/margvia_tools/shopify/reversal.py — STORE_REVERSALS (family + fields;
  **silent if missed: the tool rolls back in Margvia and leaves the store changed**; tests/test_shopify_map.py names the miss)`.
- [ ] Commit: `docs(shopify): the rollback reverses the store for every write-through tool`.

---

### Task 5: Two-phase restore, the executor's rollback flow, conflict compensation (lane/b)

**Files:**
- Modify: `margvia_tools/tools/rollback_action.py:119-158`
- Modify: `margvia_tools/executor.py` (`_reverse_in_store`, `_apply_rollback_tool`, the `VersionConflictError` handler)
- Modify: `packages/tool_gateway/tests/conftest.py` (fixtures only — `RecordingShopify` is Task 2's)
- Create: `packages/tool_gateway/tests/test_store_reversal.py`
- Modify: `packages/tool_gateway/tests/test_executor.py`

**Interfaces:**
- Consumes: `project_store_state`, `STORE_REVERSALS`, `StoreCall`, `Projection` (Task 1);
  `RecordingShopify` with `reads`, `discounts_by_title`, `collection` (Task 2).
- Produces:

```python
# rollback_action.py
@dataclass
class PlannedRestore:
    collection: str
    doc_id: str
    current: dict[str, Any] | None
    fields: dict[str, Any]        # the merged top-level fields commit_restore patches
    restored: dict[str, Any]      # {**current, **fields}: the document the rollback produces
    version: int                  # doc_version(current); commit asserts it

async def plan_restore(store: DocumentStore, clock: Clock, operations: list[dict[str, Any]]) -> list[PlannedRestore]
async def commit_restore(store: DocumentStore, planned: list[PlannedRestore]) -> list[RestoreResult]
async def apply_restore_operations(store, clock, operations) -> list[RestoreResult]   # = commit_restore(plan_restore(...)); kept

# executor.py
class StoreReversedConflict(VersionConflictError):
    """The store was reverted, then the local commit lost a version race."""
    shopify: dict[str, Any]       # {"reversed": [...], "reprojected": [...] | {"skipped": str}}
```

- [ ] **Step 1: Failing tests** — `packages/tool_gateway/tests/test_store_reversal.py`. Fixtures:
  `shopify_gateway`, `shopify_platform`, `shopify_api`, `make_request`. Add to conftest
  `shopify_link_documents` unchanged; add to `seed_documents()` a bundle `bnd_shop` identical to
  `bnd_hairduo` plus `"external_discount_id": SHOPIFY_DISCOUNT_GID` (simulated tests ignore it),
  and a campaign `cmp_shop` = `cmp_loyal` with `"offer": {"daily_budget": 25.0}`.

```python
"""A rollback makes the store equal to the restored document — for every write-through tool."""

import pytest
from margvia_platform.ports import VersionConflictError
from margvia_tools.executor import ToolGateway

from .conftest import (
    PRODUCER_VERSION, SHOPIFY_DISCOUNT_GID, SHOPIFY_TRANSFER_GID, make_request,
)


async def execute_then_rollback(gateway, api, tool, params):
    executed = await gateway.execute(make_request(tool, params))
    assert executed.status == "SUCCESS", executed
    api.calls.clear()
    rolled = await gateway.rollback_action(executed.action_id or make_request(tool, params).action_id, requested_by="test")
    return executed, rolled
```

Note: `ToolGateway.execute` returns the result without `action_id` set; `rollback_action` needs the
ledger's action id — use `req = make_request(...)`, `await gateway.execute(req)`, then
`gateway.rollback_action(req.action_id, requested_by="test")`. Write the helper that way.

Cases (one test each; assert on `api.calls` after the rollback and on `rolled.status == "SUCCESS"`):

1. `update_product_price` {"sku": "SKU-SHAMPOO", "new_price": 18.0} → `[("set_price", {"sku": "SKU-SHAMPOO", "list_price": 15.0, "discount_pct": 0.0})]` — assert the call name and the variables `productId`/`variants[0]["price"] == "15.00"` on the recorded `set_variant_price` mutation.
2. **the drift case**: price 15→18 (action A), then `update_product_discount` 0→0.2 (action B), then rollback A → the `set_variant_price` call carries `price "12.00"` and `compareAtPrice "15.00"` (15 × 0.8): the CURRENT discount, not the one A saw. Then `products/p_shampoo` reads `price 15.0, discount_pct 0.2`.
3. `update_product_discount` {"sku": "SKU-COND", "discount_pct": 0.3} → rollback writes `price "12.60"`, `compareAtPrice "14.00"` (COND's standing 10%).
4. `update_product_status` off sale → rollback `productUpdate` status `ACTIVE`.
5. `create_bundle` (`bnd_new`, 24.0) → rollback `discountAutomaticDeactivate` on `SHOPIFY_DISCOUNT_GID`; `bundles/bnd_new` status paused.
6. `pause_bundle` on `bnd_shop` → rollback `discountAutomaticActivate`.
7. `replace_bundle_product` on `bnd_shop` (COND → SOAP; `SKU-SOAP` has no stock in the seed — put 5 on hand first via `shopify_platform.store.patch("inventory", "SKU-SOAP", {"on_hand": 5}, expected_version=1)`) → rollback `update_bxgy_discount` with `customerGets.items.products == {"productsToAdd": [Product/2], "productsToRemove": [Product/3]}`.
   (This lane's worktree predates Task 6, so the FORWARD call may not write the store; the rollback projection must still be exactly this.)
8. `reorder_storefront` {"featured_ids": ["p_conditioner", "p_shampoo"]} → rollback `collectionReorderProducts` moves `[Product/1]` (previous featured `["p_shampoo"]`).
9. `set_featured_product` {"product_id": "p_conditioner"} → rollback leads with `Product/1`.
10. `update_free_shipping_threshold` {"threshold": 75.0} with `api.discounts_by_title["Margvia free shipping"] = SHOPIFY_DISCOUNT_GID` → rollback `discountAutomaticFreeShippingUpdate` with `greaterThanOrEqualToSubtotal "50.00"`.
11. same tool on a store without a threshold (patch `stores/demo_store` storefront `free_shipping_threshold: None` first; empty `discounts_by_title`) → forward creates; rollback `discountAutomaticDeactivate` on the created id.
12. `update_checkout_message` {"template_id": "reassurance", "message": "We ship today"} → rollback `metafieldsSet` with value `""`.
13. `create_campaign` {"segment_id": "seg_loyal", "product_or_bundle_id": "p_shampoo", "offer_pct": 0.1, "daily_budget": 20.0} → rollback `marketingActivityUpsertExternal` status `PAUSED`, budget `"20.00"`.
14. `pause_campaign` {"campaign_id": "cmp_shop"} → rollback upsert status `ACTIVE`, budget `"25.00"`.
15. `request_restock` {"sku": "SKU-SHAMPOO", "units": 20, "lead_time_days": 3} → rollback `inventoryTransferDelete` `{"id": SHOPIFY_TRANSFER_GID}`; `inventory/SKU-SHAMPOO.inbound == []`.
16. store refuses the reversal (`api.graphql` raises `RuntimeError("Access denied")` for the next mutation only — add a `refuse_next_mutation: bool` flag to `RecordingShopify` in conftest) → `rolled.status == "FAILED"`, `error_code == "EXTERNAL_STORE_REJECTED"`, `products/p_shampoo.price` still 18.0.
17. conflict after reversal: subclass the gateway's store with a `patch` that raises `VersionConflictError` once on `products` → rollback `FAILED / VERSION_CONFLICT`; the ledger row's `constraint_evaluation["shopify"]["reversed"]` has one receipt and `["reprojected"]` has one `set_variant_price` at `"18.00"` (the current price); the store's recorded calls end with that re-projection.
18. same for `request_restock` → `constraint_evaluation["shopify"]["reprojected"] == {"skipped": "a deleted transfer cannot be recreated under its original identity"}`.
19. legacy row: after executing `update_product_price`, edit the ledger row's `rollback_payload` to `{"kind": "restore_state", "operations": [...same...], "store_inverses": [{"method": "set_price", "kwargs": {"sku": "SKU-SHAMPOO", "list_price": 15.0, "discount_pct": 0.0}}]}` and remove `"tool"` from `STORE_REVERSALS` via `monkeypatch.delitem` → the rollback still writes `"15.00"` (the legacy path).
20. flag off (`gateway` fixture): every tool above rolls back with zero store calls and no `shopify` key in `after_state`.

`after_state["shopify"]` on a successful rollback is `{"reversed": [receipt dicts], "skipped": [reasons]}`; assert it in cases 1 and 11 (case 11 also asserts `skipped == []`).

- [ ] **Step 2: Run — FAIL. Implement `rollback_action.py`:**

```python
@dataclass
class PlannedRestore:
    collection: str
    doc_id: str
    current: dict[str, Any] | None
    fields: dict[str, Any]
    restored: dict[str, Any]
    version: int


async def plan_restore(
    store: DocumentStore, clock: Clock, operations: list[dict[str, Any]]
) -> list[PlannedRestore]:
    """Read every document a rollback touches and compute what it will become — no writes."""
    now_iso = clock.now().isoformat()
    planned: list[PlannedRestore] = []
    for operation in operations:
        collection = str(operation["collection"])
        doc_id = str(operation["doc_id"])
        restore = _stamp_rollback_time(dict(operation["restore"]), now_iso)
        current = await store.get(collection, doc_id)
        fields = {key: _merge_restore((current or {}).get(key), value) for key, value in restore.items()}
        planned.append(PlannedRestore(
            collection=collection, doc_id=doc_id, current=current, fields=fields,
            restored={**(current or {}), **fields}, version=doc_version(current),
        ))
    return planned


async def commit_restore(store: DocumentStore, planned: list[PlannedRestore]) -> list[RestoreResult]:
    """Patch each planned document, asserting the version plan_restore read."""
    results: list[RestoreResult] = []
    for item in planned:
        version = await store.patch(item.collection, item.doc_id, item.fields, expected_version=item.version)
        after = await store.get(item.collection, item.doc_id) or item.restored
        results.append(RestoreResult(item.collection, item.doc_id, item.current, after, version))
    return results


async def apply_restore_operations(store, clock, operations) -> list[RestoreResult]:
    return await commit_restore(store, await plan_restore(store, clock, operations))
```

(`doc_version` is in `tools/common.py` — import it; the old loop already used it.)

- [ ] **Step 3: Implement the executor flow** in `_apply_rollback_tool`, replacing the
  `_reverse_in_store` + `apply_restore_operations` lines:

```python
        planned = await plan_restore(self._store, self._clock, operations)
        calls, skipped = await self._plan_store_reversal(original, payload, planned)
        reversed_receipts = await self._reverse_in_store(calls)
        try:
            results = await commit_restore(self._store, planned)
        except VersionConflictError as exc:
            reprojected = await self._reproject_current(original, planned)
            raise StoreReversedConflict(
                str(exc), shopify={"reversed": reversed_receipts, "reprojected": reprojected}
            ) from exc
        ...
        if reversed_receipts or skipped:
            after_state["shopify"] = {"reversed": reversed_receipts, "skipped": skipped}
```

with:

```python
    async def _plan_store_reversal(self, original, payload, planned) -> tuple[list[StoreCall], list[str]]:
        if self._shopify is None:
            return [], []
        tool = str(original.get("tool") or "")
        if tool in STORE_REVERSALS:
            projection = project_store_state(
                tool,
                restored={f"{p.collection}/{p.doc_id}": p.restored for p in planned},
                current={f"{p.collection}/{p.doc_id}": (p.current or {}) for p in planned},
                external_ids=dict(((original.get("constraint_evaluation") or {}).get("shopify") or {}).get("external_ids") or {}),
                catalog=await self._catalog(),
                now_iso=self._clock.now().isoformat().replace("+00:00", "Z"),
            )
            return projection.calls, projection.skipped
        legacy = list(payload.get("store_inverses") or [])
        return [StoreCall(str(i.get("method") or ""), dict(i.get("kwargs") or {})) for i in reversed(legacy)], []

    async def _catalog(self) -> dict[str, dict[str, Any]]:
        docs = await self._store.query(PRODUCTS, [("store_id", "==", self._settings.store_id)])
        return {str(d["product_id"]): d for d in docs}

    async def _reproject_current(self, original, planned) -> dict[str, Any] | list[dict[str, Any]]:
        tool = str(original.get("tool") or "")
        if self._shopify is None or tool not in STORE_REVERSALS:
            return []
        if tool == "request_restock":
            return {"skipped": "a deleted transfer cannot be recreated under its original identity"}
        current = {}
        for p in planned:
            current[f"{p.collection}/{p.doc_id}"] = await self._store.get(p.collection, p.doc_id) or {}
        try:
            projection = project_store_state(tool, restored=current, current=current, external_ids=..., catalog=await self._catalog(), now_iso=...)
            return await self._reverse_in_store(projection.calls)
        except Exception as exc:  # the conflict is the error worth reporting
            logger.exception("could not re-project the store after a rollback conflict")
            return {"error": f"{type(exc).__name__}: {exc}"}
```

`_reverse_in_store(self, calls: list[StoreCall])` now takes execution-ordered `StoreCall`s (no
internal `reversed`), keeps the `INVERTIBLE_IN_STORE` guard, returns receipt dicts. The
`VersionConflictError` handler in `_execute` adds
`if isinstance(exc, StoreReversedConflict): constraint_evaluation["shopify"] = exc.shopify`.
`StoreReversedConflict` keeps the parent's constructor (check `margvia_platform.ports.VersionConflictError`'s
signature and mirror it) and stores `shopify`.

- [ ] **Step 4: Run** `uv run pytest packages/tool_gateway/tests -q -p no:cacheprovider` — PASS
  (existing rollback tests in `test_executor.py` included). Ruff. Commit:

```bash
git commit -am "feat(gateway): rollback restores in two phases and writes the store from the restored document"
```

---

### Task 6: `replace_bundle_product` writes through; the bundle tools drop their frozen inverses (lane/d)

**Files:**
- Modify: `margvia_tools/tools/create_bundle.py`, `margvia_tools/tools/pause_bundle.py`, `margvia_tools/tools/replace_bundle_product.py`
- Modify: `packages/tool_gateway/tests/test_tools_bundles.py`

**Interfaces:**
- Consumes: `margvia_tools.bundle_pricing.bundle_depth`, `MAX_DISCOUNT_PCT` (Task 1);
  `ShopifyWriter.update_bundle_discount` (Task 2); `RecordingShopify` (Task 2).

- [ ] **Step 1: Failing tests** (append to `test_tools_bundles.py`; put a discounted bundle in place inside the test with `await shopify_platform.store.put("bundles", "bnd_shop", {...bnd_hairduo..., "external_discount_id": SHOPIFY_DISCOUNT_GID})` and give `SKU-SOAP` stock with `store.patch`):

```python
async def test_replace_bundle_product_moves_the_store_discount_to_the_new_member(shopify_gateway, shopify_platform, shopify_api):
    ...  # swap SKU-COND -> SKU-SOAP on bnd_shop
    result = await shopify_gateway.execute(make_request("replace_bundle_product", {"bundle_id": "bnd_shop", "old_sku": "SKU-COND", "new_sku": "SKU-SOAP"}))
    assert result.status == "SUCCESS"
    variables = shopify_api.only_call("update_bxgy_discount")
    assert variables["id"] == SHOPIFY_DISCOUNT_GID
    assert variables["discount"]["customerGets"]["items"]["products"] == {"productsToAdd": ["gid://shopify/Product/3"], "productsToRemove": ["gid://shopify/Product/2"]}
    # depth recomputed from the new members: 15.00 + 6.00 = 21.00; 25.00 is no saving -> 0.0
    assert variables["discount"]["customerGets"]["value"]["discountOnQuantity"]["effect"]["percentage"] == 0.0
    action = await shopify_platform.store.get("actions", req.action_id)
    assert action["constraint_evaluation"]["shopify"]["operations"] == ["update_bxgy_discount"]
    assert "store_inverses" not in result.rollback_payload


async def test_replace_bundle_product_without_a_store_discount_swaps_locally_only(shopify_gateway, shopify_api):
    # bnd_hairduo carries no external_discount_id
    ...
    assert shopify_api.calls == []
    assert "skipped" in action["constraint_evaluation"]["store_discount"]


async def test_replace_bundle_product_touches_no_store_with_the_flag_off(gateway, platform):
    ...


async def test_create_bundle_and_pause_bundle_no_longer_freeze_a_store_inverse(shopify_gateway):
    created = await shopify_gateway.execute(make_request("create_bundle", {...}))
    paused = await shopify_gateway.execute(make_request("pause_bundle", {"bundle_id": "bnd_new"}))
    assert "store_inverses" not in created.rollback_payload
    assert "store_inverses" not in paused.rollback_payload
```

Update the two existing tests that assert `result.rollback_payload["store_inverses"] == [...]` to assert
the key is absent (the rollback now projects; `test_store_reversal.py` covers the store side).

- [ ] **Step 2: FAIL. Implement.**

`create_bundle.py`: `from ..bundle_pricing import bundle_depth`; delete the local `MAX_DISCOUNT_PCT`
and the inline `depth`/`discount_pct` arithmetic; collect the member product docs in the
precondition loop (`members.append(product)`) and set `discount_pct = bundle_depth(members, params.bundle_price)`;
drop `member_price_total` except for the `constraint_evaluation["bundle_discount"]["member_price_total"]`
line (compute it as `round(sum(p["price"] * (1 - p.get("discount_pct", 0.0)) for p in members), 2)`);
remove `store_inverses=` from `build_rollback_payload`; rewrite the docstring's last sentence: the
rollback projects the restored bundle (`margvia_tools.shopify.reversal`).

`pause_bundle.py`: remove `store_inverses=`; docstring likewise.

`replace_bundle_product.py`: after the stock precondition —

```python
    members_before = [await get_product_by_sku(inp.store, inp.store_id, sku) for sku in skus]
    members_after = [await get_product_by_sku(inp.store, inp.store_id, sku) for sku in new_skus]
    bundle_price = float(bundle.get("bundle_price") or 0.0)
    depth_before = bundle_depth([m for m in members_before if m], bundle_price)
    depth_after = bundle_depth([m for m in members_after if m], bundle_price)
    discount_gid = str(bundle.get("external_discount_id") or "")

    receipt = None
    if discount_gid:
        receipt = await write_through(
            inp,
            lambda writer: writer.update_bundle_discount(
                discount_gid, skus_before=skus, skus_after=new_skus, discount_pct=depth_after
            ),
        )
    version = await commit(
        inp, BUNDLES, params.bundle_id, data, expected,
        undo_external=(
            None if not discount_gid
            else lambda writer: writer.update_bundle_discount(
                discount_gid, skus_before=new_skus, skus_after=skus, discount_pct=depth_before
            )
        ),
    )
```

and in `constraint_evaluation`: `"store_discount": {"discount_id": discount_gid} if discount_gid else {"skipped": "this bundle carries no store discount; the swap is local only"}`,
`"bundle_discount": {"discount_pct": depth_after}`, `**({"shopify": receipt} if receipt else {})`.
Module docstring: the real-store paragraph (mirrors `pause_bundle`'s).

- [ ] **Step 3: PASS. Ruff. Commit.**

```bash
git commit -am "feat(tools): replace_bundle_product moves the store discount; bundle tools stop freezing inverses"
```

---

### Task 7: The other nine tools stop freezing inverses and stop overclaiming (lane/e)

**Files:**
- Modify: `margvia_tools/tools/update_product_price.py`, `update_product_status.py`,
  `update_product_discount.py`, `update_free_shipping_threshold.py`, `update_checkout_message.py`,
  `reorder_storefront.py`, `set_featured_product.py`, `create_campaign.py`, `pause_campaign.py`,
  `request_restock.py`
- Modify: `packages/tool_gateway/tests/test_update_product_status.py` (and any other test outside
  `test_tools_bundles.py` that asserts `store_inverses` — `grep -rn store_inverses packages/tool_gateway/tests`)

- [ ] **Step 1:** In `test_update_product_status.py::test_rollback_payload_restores_the_status_in_both_stores`
  replace the `store_inverses` assertion with `assert "store_inverses" not in result.rollback_payload`
  and rename the test `..._restores_the_status_field_only`. Run — FAIL.
- [ ] **Step 2:** `update_product_price.py`, `update_product_status.py`: remove `store_inverse` import
  and the `store_inverses=` argument. Run — PASS.
- [ ] **Step 3:** Docstrings. Every real-store paragraph must end with the same true sentence, adapted
  per tool: "A rollback reverses the store first, from the document the rollback restores
  (`margvia_tools.shopify.reversal`): …" then the per-tool specifics —
  price/discount: the price pair from the restored product, so a markdown changed after this action survives the rollback;
  status: the restored `active`;
  free shipping: the restored subtotal, or the discount this action created is switched off when the store carried no threshold;
  checkout message: the restored copy (an empty metafield for a store that carried none);
  reorder/featured: the restored featured order leads the collection; the membership is not undone, and a storefront that named no hero has no lead to restore;
  campaigns: the activity is upserted to the restored status and budget;
  restock: the transfer is withdrawn with `inventoryTransferDelete`; a transfer the merchant already started refuses the delete and the rollback fails with the store's own words.
- [ ] **Step 4:** `uv run pytest packages/tool_gateway/tests -q -p no:cacheprovider` PASS; ruff; commit
  `refactor(tools): rollback docstrings say what the projection does; no tool freezes a store inverse`.

---

### Task 8: Integration gate on `fix/shopify-store-reversal`

- [ ] Merge the lane branches in wave order (`git merge --no-ff lane/ac`, `lane/client`, `lane/docs`,
  then `lane/b`, `lane/d`, `lane/e`). Disjoint files: any conflict is a plan error — stop and report.
- [ ] `uv run pytest packages/tool_gateway/tests tests/test_shopify_map.py packages/platform/tests -q -p no:cacheprovider` — PASS.
- [ ] `grep -rn "store_inverse(" packages/tool_gateway/margvia_tools/tools/` → no matches.
- [ ] `uv run python scripts/check.py` — every lane green (ruff, pytest incl. evals, web lint, test, build).
- [ ] Adversarial review (three lenses, then verify, then fix): spec conformance (every §1–§6 statement has code and a test); byte-identical flag-off (no simulated-mode test changed its assertions except the four `store_inverses` ones); test quality (each `test_store_reversal.py` case asserts the store call's variables, not just its name).
- [ ] Commit any fixes; `scripts/check.py` again; push `fix/shopify-store-reversal`; open the PR against `feat/shopify-outbound-writes` with the spec's motivation as the body.

---

### Task 9: Live probe and re-certification (Walter's machine; sequential)

Prerequisites: stack up in real-store mode (`skill: shopify-real-store`), tunnel, subscriptions re-pointed.

- [ ] Probe `discountAutomaticBxgyUpdate` on a scratch bundle discount and `inventoryTransferDelete`
  on a scratch DRAFT transfer (and on one marked in transit, to record the refusal). Record the
  findings in `docs/shopify-tools.md` (replace "probe: pending") and in `operations.py`'s docstring.
- [ ] `gauntlet/scenarios.py::decision_reaches_the_store` → the matrix over the twelve tools plus the
  `replace_bundle_product` round trip (spec §9); `gauntlet/tests/test_scenarios.py` gets a unit
  test per matrix row's read-back parser.
- [ ] `uv run python -m gauntlet.runner --prepare && uv run python -m gauntlet.runner`; then
  `uv run python -m gauntlet.evidence`; commit the bundle with `CERTIFIED n/n`; update PRD §35.10's
  count and the README sentence.
- [ ] `uv run python scripts/check.py` once more; push.
