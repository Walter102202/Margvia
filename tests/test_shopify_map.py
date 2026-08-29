"""The Margvia <-> Shopify translation is one registry, and it must stay closed.

Two independently-written code paths cross this boundary — the inbound catalog
sync and the outbound Tool Gateway operations — and when they disagree the
agent reasons about a store that does not exist. These tests hold the registry,
the operations and the writer to each other so a half-finished mapping fails
here rather than in the merchant's shop.
"""

import inspect

import pytest
from margvia_domain.shopify_map import (
    MARGVIA_ONLY,
    SHOPIFY_FIELD_MAP,
    WRITE_OPS,
    field_map,
    from_shopify_price,
    to_shopify_price,
)
from margvia_platform.shopify import client as client_module
from margvia_platform.shopify.client import is_mutation
from margvia_tools.catalog import TOOL_CATALOG
from margvia_tools.compensation import INVERTIBLE_IN_STORE
from margvia_tools.shopify import operations as operations_module
from margvia_tools.shopify.operations import OPERATIONS, ShopifyOperation
from margvia_tools.shopify.reversal import NO_STORE_REVERSAL, STORE_REVERSALS
from margvia_tools.shopify.writer import READ_DOCUMENTS, ShopifyWriter

#: The one operation defined ahead of the tool that will use it. Reporting a
#: campaign's spend into the merchant's Shopify marketing report is a write
#: Margvia genuinely owns (``campaigns.spend`` maps it), but no tool reports it
#: yet. Naming it here is what keeps the check below strict for everything
#: else: a NEW operation nothing composes fails rather than accumulating.
UNCOMPOSED_OPERATIONS = frozenset({"report_marketing_engagement"})


def test_every_mapped_write_names_a_real_operation():
    unknown = sorted(set(WRITE_OPS) - set(OPERATIONS))
    assert not unknown, (
        f"the field map promises these outbound operations, but margvia_tools.shopify "
        f"does not implement them: {unknown}"
    )


def test_every_operation_is_composed_by_a_writer_method():
    """An operation nothing calls is scaffolding, and scaffolding lies.

    The field map reads as a promise — a row naming a ``write_op`` says Margvia
    can change that field in the store — so an operation that exists but is
    composed by no writer method makes the registry describe a capability the
    agent does not have. Existing is not implementing.
    """
    constants = {
        op.name: attribute
        for attribute, op in vars(operations_module).items()
        if isinstance(op, ShopifyOperation)
    }
    source = inspect.getsource(ShopifyWriter)
    orphans = sorted(
        name
        for name, constant in constants.items()
        if f"ops.{constant}" not in source and name not in UNCOMPOSED_OPERATIONS
    )
    assert not orphans, (
        f"these operations are defined and registered but no ShopifyWriter method "
        f"composes them, so nothing can ever issue them: {orphans}"
    )
    assert constants.keys() == OPERATIONS.keys(), (
        "an operation defined in the module but missing from OPERATIONS (or vice "
        "versa) is invisible to every registry check here"
    )
    stale = sorted(UNCOMPOSED_OPERATIONS - set(OPERATIONS))
    assert not stale, f"UNCOMPOSED_OPERATIONS names operations that no longer exist: {stale}"


def test_every_operation_inverse_is_itself_an_operation():
    dangling = sorted(
        {
            op.inverse
            for op in OPERATIONS.values()
            if op.inverse is not None and op.inverse not in OPERATIONS
        }
    )
    assert not dangling, f"operations name inverses that do not exist: {dangling}"


def test_every_operation_declares_a_write_scope():
    # A read scope on a mutation would fail only at the moment the agent first
    # tries to change the store, which is the worst possible time to find out.
    for name, op in OPERATIONS.items():
        assert op.scope.startswith("write_"), f"{name} declares the non-write scope {op.scope!r}"


def test_the_client_classifies_every_operation_as_a_mutation_and_every_read_as_a_read():
    """``is_mutation`` decides what the client may re-send after a lost reply.

    It reads the document's first keyword. An operation whose document opened
    with a comment or a fragment would be classified as a read and re-POSTed
    after a lost reply — a create applied twice. And a read classified as a
    mutation would not be retried on the transport errors a slow page hits.
    Both halves are pinned here, so the classifier and the documents it
    classifies cannot drift apart unnoticed.
    """
    misread = sorted(name for name, op in OPERATIONS.items() if not is_mutation(op.mutation))
    assert not misread, (
        f"these operations' documents do not open with the `mutation` keyword, so the client "
        f"would re-send them after a lost reply as if they were reads: {misread}"
    )
    reads = (*READ_DOCUMENTS, client_module._VARIANTS_PAGE_QUERY)
    mistaken = [doc.strip()[:40] for doc in reads if is_mutation(doc)]
    assert not mistaken, f"these read documents are classified as mutations: {mistaken}"


def test_every_reversible_tool_has_a_store_reversal():
    """The silent miss: a tool that rolls back in Margvia and leaves the store changed.

    A rollback computes its store write from the restored document through
    :data:`STORE_REVERSALS`; a reversible tool with no entry there restores
    Margvia's document and leaves the merchant's store as the action left it,
    and nothing else would ever say so.
    """
    reversible = {name for name, spec in TOOL_CATALOG.items() if spec.reversible}
    missing = sorted(reversible - set(STORE_REVERSALS) - NO_STORE_REVERSAL)
    assert not missing, (
        f"these tools are reversible locally but have no STORE_REVERSALS entry, so a rollback "
        f"would leave the merchant's store changed: {missing}"
    )
    stale = sorted(set(STORE_REVERSALS) - reversible)
    assert not stale, (
        f"STORE_REVERSALS names tools that are not reversible (or not registered): {stale}"
    )
    assert NO_STORE_REVERSAL == frozenset()


def test_rollback_can_only_name_methods_the_writer_has():
    for method in sorted(INVERTIBLE_IN_STORE):
        assert hasattr(ShopifyWriter, method), (
            f"a rollback payload may name {method!r}, but ShopifyWriter has no such method"
        )
        assert inspect.iscoroutinefunction(getattr(ShopifyWriter, method))


def test_margvia_only_rows_claim_no_shopify_field():
    for row in SHOPIFY_FIELD_MAP:
        if row.direction == "margvia_only":
            assert row.shopify is None and row.write_op is None, (
                f"{row.margvia} is declared Margvia-only but names a Shopify counterpart"
            )
        else:
            assert row.shopify, f"{row.margvia} is mapped but names no Shopify field"


def test_every_field_is_mapped_once():
    paths = [row.margvia for row in SHOPIFY_FIELD_MAP]
    duplicates = sorted({path for path in paths if paths.count(path) > 1})
    assert not duplicates, f"a field mapped twice can be translated two ways: {duplicates}"


def test_the_four_invented_fields_are_the_ones_we_think():
    # Each of these is a number the agent reasons with that no merchant ever
    # entered. Adding a fifth silently would widen that surface unnoticed.
    assert set(MARGVIA_ONLY) == {
        "products.elasticity",
        "inventory.reserved",
        "inventory.safety_stock",
        "inventory.stocked_at",
    }


def test_unmapped_field_raises_rather_than_guessing():
    with pytest.raises(KeyError, match="not in the Shopify field map"):
        field_map("products.invented_yesterday")


@pytest.mark.parametrize(
    ("list_price", "discount_pct"),
    [(42.0, 0.0), (42.0, 0.25), (19.99, 0.10), (100.0, 0.5), (7.5, 0.33), (250.0, 0.05)],
)
def test_price_survives_the_round_trip(list_price: float, discount_pct: float):
    """What the customer pays must be the same number after a round trip.

    This is the double-discount guard. The obvious inbound translation — read
    Shopify's price into Margvia's price AND derive the markdown from
    compareAtPrice — passes every type check and quietly makes every margin,
    revenue and elasticity figure downstream wrong by a factor of
    ``(1 - discount_pct)``.
    """
    shopify_price, compare_at = to_shopify_price(list_price, discount_pct)
    back_price, back_discount = from_shopify_price(
        float(shopify_price), float(compare_at) if compare_at else None
    )
    assert back_price == pytest.approx(list_price, abs=0.01)
    # The effective price is what the shopper is charged: it must round-trip to
    # the cent even where the discount fraction cannot (17.99 / 19.99 is not
    # exactly 0.10).
    effective_before = round(list_price * (1 - discount_pct), 2)
    effective_after = round(back_price * (1 - back_discount), 2)
    assert effective_after == pytest.approx(effective_before, abs=0.01)


def test_an_undiscounted_price_clears_the_strikethrough():
    # Shopify keeps the previous compareAtPrice until it is explicitly cleared,
    # so "no markdown" must be sent as an explicit null, not omitted.
    _, compare_at = to_shopify_price(42.0, 0.0)
    assert compare_at is None
