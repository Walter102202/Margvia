# Shopify real-store mode (experimental, flag-gated)

## Deviation notice

PRD v2.0 lists production commerce integrations (Shopify, WooCommerce, Meta Ads, and Google
Ads) as explicit non-goals (PRD section 6 non-goals and the section 31 risk table). This mode is a deliberate,
documented hackathon deviation: a narrow connection to one Shopify development store and one
inventory location. It is entirely behind settings that default off. With the flag off, Shopify
routes and adapter imports remain absent and the simulated-store path is unchanged.

## Current scope

Real when enabled:

- HMAC-verified Shopify webhooks with exact shop-domain validation.
- `orders/create`, `orders/paid`, `orders/cancelled`, `inventory_levels/update`, and
  `checkouts/create` projected through the existing deterministic commerce-event pipeline.
- Paid-order revenue only; pending orders never appear as realized sales.
- Absolute, timestamp-ordered inventory snapshots for one configured location. Shopify is the
  source of truth for real-store `on_hand`; order webhooks do not apply a second delta.
- A complete paginated catalog reconciliation that preserves Margvia-owned operational fields
  and uses stable variant identity across missing, duplicate, or renamed SKUs.
- Shopify redelivery idempotency through `X-Shopify-Webhook-Id` and natural resource keys.
- Shopper-visible stock from synchronized `on_hand - reserved`. Local Margvia inbound lots are
  not credited because Shopify remains authoritative.
- A closed simulated-write boundary (the agent's own tools are unaffected — they write the store,
  `docs/shopify-tools.md`): storefront purchase controls are hidden, and public simulated
  order/inventory, Scenario Lab playback and sandbox mutation routes answer a deterministic 409.

Explicitly not implemented in this PR:

- Admin API writes, merchant approval, or remote rollback. The outbound-execution work has since
  landed and is documented in [`docs/shopify-tools.md`](shopify-tools.md) (PRD section 35.11–35.16):
  the tools do write the store, and rollback reverses it for every one of them (`STORE_REVERSALS`,
  thirteen tools, PRD section 35.14). Merchant approval of an
  outbound change is still not implemented, in this mode or any other.
- Multiple Shopify locations.
- Partial-refund and order-edit reconciliation.
- Shopify session/product-view/cart telemetry; real-data conversion and checkout-friction
  detection therefore remains partial.
- OAuth/App Store distribution or production merchant data. Development stores only.
- Simulated storefront purchases or Scenario Lab mutations while Shopify mode is enabled.

## Configuration

All settings use the `MARGVIA_` prefix. When `MARGVIA_SHOPIFY_ENABLED=true`, every other row is
required and startup fails with an actionable validation error if one is missing.

| Variable | Default | Meaning |
| --- | --- | --- |
| `MARGVIA_SHOPIFY_ENABLED` | `false` | mount inbound routes and catalog reconciliation |
| `MARGVIA_SHOPIFY_SHOP_DOMAIN` | — | exact `*.myshopify.com` domain |
| `MARGVIA_SHOPIFY_ADMIN_TOKEN` | — | custom-app Admin API token; never commit |
| `MARGVIA_SHOPIFY_WEBHOOK_SECRET` | — | HMAC signing secret |
| `MARGVIA_SHOPIFY_LOCATION_ID` | — | the single inventory location GID |

Find the location GID with the Admin GraphQL query:

```graphql
query DemoLocations {
  locations(first: 10) {
    nodes { id name isActive }
  }
}
```

The platform building blocks are:

- `margvia_platform.security.verify_shopify_webhook`: raw-body HMAC-SHA256 verification.
- `margvia_platform.shopify.client.ShopifyClient`: lifecycle-owned Admin GraphQL client with
  bounded transient retry and complete variant pagination.
- `ShopifyCatalogSync`: fetch-first, validate-first catalog reconciliation.
- `ShopifyBridgeService`: typed, order-independent webhook projection.

## Demo runbook

1. Create a Shopify development store and custom app with at least
   `read_products, read_orders, read_inventory`.
2. Configure subscriptions for `orders/create`, `orders/paid`, `orders/cancelled`,
   `inventory_levels/update`, and `checkouts/create`, all targeting
   `<tunnel>/v1/shopify/webhooks`.
3. Put the five `MARGVIA_SHOPIFY_*` values in the ignored `.env`.
4. Start the stack and tunnel:

   ```bash
   uv run python scripts/dev_all.py
   pnpm --dir apps/web dev
   cloudflared tunnel --url http://localhost:8001
   ```

5. Re-point all five subscriptions whenever the ephemeral tunnel hostname changes.
6. Reconcile the catalog after every in-memory backend restart:

   ```bash
   curl -X POST localhost:8001/internal/shopify/sync-catalog \
     -H "X-Margvia-Internal: local-dev-token"
   ```

7. Create a paid order in Shopify Admin. Expected proof:

   - webhook answers 200 after HMAC/shop validation;
   - the paid order appears once with `source="shopify"`;
   - the location's inventory snapshot converges independently of webhook order;
   - dashboard realized revenue and detector evaluations reflect the sale;
   - storefront stock reflects the synchronized location and has no simulated `Buy now` control;
   - redelivery reports deduplicated and causes no second mutation.

That is where this document stops: it certifies the inbound half only. A Margvia decision does now
write back to Shopify — the tools, their execution order, rollback and the live proof are in
[`docs/shopify-tools.md`](shopify-tools.md).

## Secrets handling

1. Nothing secret enters the repository. Local values live only in `.env`, which is ignored.
2. Prefer one development store/app per developer. Share the submission store's credentials only
   through the team's approved private secret channel, never PRs, issues, commits, or logs.
3. Repository/Cloud Run values belong in GitHub Actions secrets or Secret Manager. Set secret
   values interactively so they do not enter shell history:

   ```bash
   gh secret set MARGVIA_SHOPIFY_ADMIN_TOKEN
   gh secret set MARGVIA_SHOPIFY_WEBHOOK_SECRET
   gh secret set MARGVIA_SHOPIFY_LOCATION_ID
   ```

4. App-created webhook subscriptions are signed with the app client/API secret. Manually created
   notification webhooks can use a different notification secret; configure the value that
   matches the subscription mechanism.
5. Rotate the demo credentials after the hackathon or immediately after suspected exposure.

## Operational limitations and recovery

- Quick-tunnel URLs are ephemeral; stale subscription URLs receive nothing.
- The in-memory store is intentionally wiped on backend restart; run catalog reconciliation
  before accepting new webhook traffic.
- Webhook delivery is not a durable source of truth. The manual sync is the development-mode
  recovery path for missed inventory/catalog facts.
- Checkout webhooks can lag; use a paid order for the time-sensitive video proof.
- HMAC verification uses the raw bytes. Never parse and re-serialize before verification.
- A wrong shop or location is acknowledged/rejected without mutating Margvia.

## Verified status

The original development-store exercise proved catalog pull, real paid order ingress, HMAC
rejection, redelivery deduplication, dashboard revenue, and detector evaluation. The correctness
remediation adds official checkout payload handling, paid-state gating, stable catalog identity,
single-location enforcement, and order-independent inventory/cancellation behavior. The final PR
must record a fresh live smoke after the automated Definition of Done passes.
