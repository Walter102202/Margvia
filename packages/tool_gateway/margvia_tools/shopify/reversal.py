"""What a rollback writes to the store: a projection of the restored document.

The forward path writes the store before it commits Margvia's document. The
rollback keeps the same order, but its store write is not stored on the ledger
as frozen arguments: it is computed HERE, at rollback time, from the document
the rollback is about to produce. A rollback payload therefore cannot go stale
— a markdown another action changed after the price change is the markdown the
price rollback sends — and the rule is one sentence: after a rollback, the
store equals the restored document, translated by the field map
(``margvia_domain.shopify_map``).

Projection is per document family, not per tool: two tools that change the
same document must reverse to the same store state. :data:`STORE_REVERSALS`
names, for every reversible tool, the family and the fields it changes, so a
projection emits only the store writes those fields imply. A tool missing from
the registry fails ``tests/test_shopify_map.py`` — the miss is otherwise silent
(the tool would roll back in Margvia and leave the store changed).

Where identity comes from, in order: the document itself
(``bundles.external_discount_id``), the original action's ledger receipt
(``external_ids``: ``discount``, ``transfer``), and the catalog links the
writer resolves for a SKU-addressed call. A projection that needs an id it
cannot find emits nothing and says so — the same honest outcome the
conditional writes report on the forward path.

The function is pure: the executor reads the documents and the catalog once
and passes them in (``now_iso`` too — the projection never reads a clock).
Every method name emitted is a member of
:data:`margvia_tools.compensation.INVERTIBLE_IN_STORE`; the executor refuses
anything else.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from ..bundle_pricing import bundle_depth

Family = Literal["products", "bundles", "storefront", "campaigns", "inventory"]

Documents = Mapping[str, Mapping[str, Any]]


@dataclass(frozen=True)
class StoreCall:
    """One writer method and its arguments, in execution order."""

    method: str
    kwargs: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"method": self.method, "kwargs": dict(self.kwargs)}


@dataclass(frozen=True)
class ReversalSpec:
    """Which document a tool changes, and which of its fields."""

    family: Family
    fields: tuple[str, ...]


@dataclass(frozen=True)
class Projection:
    """The store calls a rollback makes, and one sentence per call it could not build."""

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

#: The collection each family's document lives in (``storefront`` is a section
#: of the store document).
_FAMILY_COLLECTION: Final[dict[str, str]] = {
    "products": "products",
    "bundles": "bundles",
    "storefront": "stores",
    "campaigns": "campaigns",
    "inventory": "inventory",
}


def _doc(docs: Documents, collection: str) -> tuple[str, Mapping[str, Any]] | None:
    for key, doc in docs.items():
        if key.startswith(f"{collection}/"):
            return key, doc
    return None


def project_store_state(
    tool: str,
    restored: Documents,
    current: Documents,
    external_ids: Mapping[str, str],
    catalog: Documents,
    now_iso: str,
) -> Projection:
    """The store calls that make the store equal to ``restored`` for ``tool``.

    ``restored`` and ``current`` are keyed ``"{collection}/{doc_id}"``: the
    documents as the rollback will leave them and as they are now (the bundle
    projection needs the current members to compute a delta). ``external_ids``
    is the original action's Shopify receipt; ``catalog`` maps product id to
    product document; ``now_iso`` is the ``starts_at`` of a re-pointed
    free-shipping discount.

    Raises ``KeyError`` for a tool outside :data:`STORE_REVERSALS`.
    """
    spec = STORE_REVERSALS[tool]
    found = _doc(restored, _FAMILY_COLLECTION[spec.family])
    if found is None:
        return Projection(calls=[], skipped=[f"the rollback restores no {spec.family} document"])
    key, doc = found
    before = current.get(key) or {}
    fields = set(spec.fields)

    if spec.family == "products":
        return _project_product(doc, fields)
    if spec.family == "bundles":
        return _project_bundle(doc, before, fields, external_ids, catalog)
    if spec.family == "storefront":
        return _project_storefront(doc, fields, external_ids, catalog, now_iso)
    if spec.family == "campaigns":
        return _project_campaign(doc)
    return _project_inventory(external_ids)


def _project_product(doc: Mapping[str, Any], fields: set[str]) -> Projection:
    # Shopify's price pair is one write, so a restored price or a restored
    # markdown both send the pair the document now holds.
    calls: list[StoreCall] = []
    if {"price", "discount_pct"} & fields:
        calls.append(
            StoreCall(
                "set_price",
                {
                    "sku": str(doc["sku"]),
                    "list_price": float(doc["price"]),
                    "discount_pct": float(doc.get("discount_pct", 0.0) or 0.0),
                },
            )
        )
    if "active" in fields:
        calls.append(
            StoreCall(
                "set_product_active", {"sku": str(doc["sku"]), "active": bool(doc.get("active"))}
            )
        )
    return Projection(calls=calls, skipped=[])


def _project_bundle(
    doc: Mapping[str, Any],
    before: Mapping[str, Any],
    fields: set[str],
    external_ids: Mapping[str, str],
    catalog: Documents,
) -> Projection:
    # The discount id lives on the bundle document once created; a rollback of
    # the creation itself finds it on the ledger receipt instead.
    gid = str(doc.get("external_discount_id") or external_ids.get("discount") or "")
    if not gid:
        return Projection(
            calls=[],
            skipped=[
                f"bundle {doc.get('bundle_id')} carries no store discount; "
                "nothing to reverse in the store"
            ],
        )
    calls: list[StoreCall] = []
    if "status" in fields:
        calls.append(
            StoreCall(
                "set_discount_active",
                {"discount_gid": gid, "active": doc.get("status") == "active"},
            )
        )
    if "product_skus" in fields:
        by_sku = {str(product.get("sku")): product for product in catalog.values()}
        after = [str(sku) for sku in doc.get("product_skus") or []]
        members = [by_sku[sku] for sku in after if sku in by_sku]
        calls.append(
            StoreCall(
                "update_bundle_discount",
                {
                    "discount_gid": gid,
                    "skus_before": [str(sku) for sku in before.get("product_skus") or []],
                    "skus_after": after,
                    "discount_pct": bundle_depth(members, float(doc.get("bundle_price") or 0.0)),
                },
            )
        )
    return Projection(calls=calls, skipped=[])


def _project_storefront(
    doc: Mapping[str, Any],
    fields: set[str],
    external_ids: Mapping[str, str],
    catalog: Documents,
    now_iso: str,
) -> Projection:
    front = doc.get("storefront") or {}
    calls: list[StoreCall] = []
    skipped: list[str] = []
    if "featured_ids" in fields:
        featured = front.get("featured_ids") or []
        skus = [str(catalog[pid]["sku"]) for pid in featured if pid in catalog]
        if skus:
            calls.append(StoreCall("reorder_featured", {"skus": skus}))
        else:
            # Nothing to lead with: an empty order would only switch the
            # merchant's collection to MANUAL, a change the restore never needed.
            skipped.append(
                "the restored storefront leads with nothing the catalog carries; "
                "the collection keeps its order"
            )
    if "featured_product_id" in fields:
        # A storefront that named no hero has no lead to restore; the
        # collection membership the action added is not undone.
        pid = front.get("featured_product_id")
        if pid is None:
            skipped.append("the restored storefront names no hero; the collection keeps its order")
        elif pid not in catalog:
            skipped.append(f"the restored hero {pid!r} is no longer in the catalog")
        else:
            calls.append(StoreCall("reorder_featured", {"skus": [str(catalog[pid]["sku"])]}))
    if "free_shipping_threshold" in fields:
        # A threshold restored to None means the action created the discount:
        # the store carried none before, so the created one is switched off.
        threshold = front.get("free_shipping_threshold")
        if threshold is not None:
            calls.append(
                StoreCall(
                    "set_free_shipping_threshold",
                    {"threshold": float(threshold), "starts_at": now_iso},
                )
            )
        elif external_ids.get("discount"):
            calls.append(
                StoreCall(
                    "set_discount_active",
                    {"discount_gid": str(external_ids["discount"]), "active": False},
                )
            )
        else:
            skipped.append(
                "the store carried no threshold before and the ledger names no discount "
                "to switch off"
            )
    if "checkout_message" in fields:
        calls.append(
            StoreCall(
                "set_shop_metafield",
                {"key": "checkout_message", "value": str(front.get("checkout_message") or "")},
            )
        )
    return Projection(calls=calls, skipped=skipped)


def _project_campaign(doc: Mapping[str, Any]) -> Projection:
    # The upsert is addressed by Margvia's campaign id, so one call carries the
    # restored status and budget whichever of them the tool changed.
    return Projection(
        calls=[
            StoreCall(
                "upsert_campaign",
                {
                    "campaign_id": str(doc["campaign_id"]),
                    "title": str(doc.get("name") or ""),
                    "active": doc.get("status") == "active",
                    "daily_budget": float((doc.get("offer") or {}).get("daily_budget") or 0.0),
                },
            )
        ],
        skipped=[],
    )


def _project_inventory(external_ids: Mapping[str, str]) -> Projection:
    # The lot the restore removes is the transfer the action opened; only the
    # ledger receipt knows its id.
    gid = str(external_ids.get("transfer") or "")
    if not gid:
        return Projection(
            calls=[],
            skipped=["no transfer id on the ledger row; the store holds no transfer to withdraw"],
        )
    return Projection(calls=[StoreCall("delete_transfer", {"transfer_gid": gid})], skipped=[])
