"""Tool ``request_restock``: request an inventory replenishment for a SKU.

The only tool that RESOLVES a supply constraint instead of dampening demand
around it (PRD 14.1 mitigations act on price/prominence only). The requested
``units`` are recorded as a confirmed inbound lot on ``inventory/{sku}`` — the
same shape ``POST /v1/inventory/inbound`` writes — with an ETA of
``lead_time_days`` after the current *business* instant, so during a Scenario
Lab run the arrival lands on the simulated timeline, never the wall clock.
Downstream, confirmed inbound is credited on its arrival date by
``projected_stockout_date`` and the seeded Monte Carlo
(:func:`margvia_forecasting.stockout_probability`), and the signal worker's
snapshot builder folds matured lots into ``available``.

Preconditions:

- product with the SKU exists and is active (restocking a retired product
  cannot serve the goal).

Mutates ``inventory/{sku}`` and emits ``inventory.inbound_confirmed``. The
inverse operation restores the ``inbound`` list only — cancelling the pending
lot while leaving ``on_hand`` / ``reserved`` to whatever other actors did.

In real-store mode the order reaches the store first (``write_through``): the
requested units become a Shopify inventory transfer into the SKU's stocked
location, so the merchant sees the same expected delivery the forecast is
already counting on (``margvia_domain.shopify_map``, ``inventory.inbound``).
A rollback reverses the store first, from the document the rollback restores
(``margvia_tools.shopify.reversal``): the lot the restore removes is the
transfer this action opened, so that transfer is withdrawn with
``inventoryTransferDelete``, addressed by the id on this action's ledger
receipt — a row that names no transfer withdraws nothing and says so. The
transfer opens as a DRAFT; one the merchant has already marked in transit or
received refuses the delete, and the rollback fails ``EXTERNAL_STORE_REJECTED``
with the store's own words and the local lot left standing too — the goods are
moving, and the honest record is that the order cannot be cancelled on either
side.
"""

from datetime import timedelta

from margvia_domain.business_clock import business_now

from ..compensation import (
    REMOVE_ITEMS,
    build_rollback_payload,
    restore_operation,
    strip_meta,
)
from ..params import RequestRestockParams
from .common import (
    INVENTORY,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    commit,
    read_back,
    require_active_product_by_sku,
    resolve_expected_version,
    write_through,
)

EVENT_TYPE = "inventory.inbound_confirmed"


async def apply(inp: ApplyInput) -> ApplyOutput:
    params = inp.params
    assert isinstance(params, RequestRestockParams)

    await require_active_product_by_sku(inp.store, inp.store_id, params.sku)

    now = await business_now(inp.store, inp.store_id, inp.clock.now())
    eta = (now + timedelta(days=params.lead_time_days)).date()

    inventory = await inp.store.get(INVENTORY, params.sku)
    old_inbound = list((inventory or {}).get("inbound") or [])
    lot = {"eta": eta.isoformat(), "quantity": params.units}
    new_inbound = [*old_inbound, lot]
    expected = resolve_expected_version(inventory, inp.expected_resource_version)
    if inventory is None:
        data = {
            "sku": params.sku,
            "store_id": inp.store_id,
            "on_hand": 0,
            "reserved": 0,
            "safety_stock": 0,
            "inbound": new_inbound,
            "stocked_at": None,
            "schema_version": 1,
        }
    else:
        data = {**strip_meta(inventory), "inbound": new_inbound}
    receipt = await write_through(
        inp,
        lambda writer: writer.create_transfer(
            params.sku,
            units=params.units,
            reference=inp.action_uri or f"margvia://restock/{params.sku}/{eta.isoformat()}",
        ),
    )
    version = await commit(inp, INVENTORY, params.sku, data, expected)
    after = await read_back(inp, INVENTORY, params.sku, data, version)

    return ApplyOutput(
        before_state=inventory or {},
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            # Drop THIS lot, not the list as it stood: a second restock of the
            # same SKU between this action and its rollback is another actor's
            # entry, and restoring the old list would cancel their order too.
            restore_operation(INVENTORY, params.sku, {"inbound": {REMOVE_ITEMS: [lot]}}),
            note=(
                f"cancel the pending restock of {params.units} units of "
                f"{params.sku} (ETA {eta.isoformat()})"
            ),
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[params.sku],
                payload={
                    "sku": params.sku,
                    "quantity": params.units,
                    "eta": eta.isoformat(),
                    "lead_time_days": params.lead_time_days,
                    "change": "restock_requested",
                },
            )
        ],
        constraint_evaluation={
            "product_active": True,
            "units": params.units,
            "lead_time_days": params.lead_time_days,
            "eta": eta.isoformat(),
            **({"shopify": receipt} if receipt else {}),
        },
    )
