---
name: shopify-real-store
description: Use when running, demoing, or extending Margvia's flag-gated Shopify real-store mode — connecting a dev store, tunnel + webhook lifecycle, catalog sync, live verification, and the team rules that govern this work (secrets, PRs, hackathon bases). Covers the exact commands exercised against margvia-dev.myshopify.com.
---

# Shopify real-store mode — operating guide

Authoritative doc: `docs/shopify-connection.md` (deviation notice, scopes,
secrets policy). This skill is the operational fast path.

## Team rules that govern this work (non-negotiable)

1. **Read the hackathon bases before adding features**
   (https://allthingsagentichackathon.devpost.com/). Judging: Innovation &
   Operational Utility 40%, Architectural Discipline 30%, Demo & Production
   Readiness 30%. Hard requirements: Gemini 3.5+ via Vertex AI, a Google agent
   framework (ADK ✓), at least one Google Cloud infra service, ~4-min demo
   video proving it runs on Google Cloud. Deadline: Aug 31, 2026 5pm PDT.
2. **Never on `main`** — worktree + branch + PR (`scripts/new_worktree.py`),
   `scripts/check.py` all green before the PR, hooks via
   `git config core.hooksPath .githooks`.
3. **Nothing ships unproven.** Features touching Shopify are exercised against
   a real dev store before the PR claims them. Unit tests are not enough.
4. **Secrets never in the repo or in PR/issue text.** `.env` only (gitignored);
   sharing and CI rules are in `docs/shopify-connection.md` "Secrets handling".
5. **English** in code, docs, commits, UI.

## Current live setup (2026-08-23)

- Dev store: `margvia-dev.myshopify.com` (Shopify Partners org "Margvia",
  owned by a maintainer). Custom app `margvia-operator`, scopes
  `read_products, write_products, read_orders, read_inventory`.
- Variants with missing or duplicate external SKUs receive stable internal
  `SHOPIFY-<variant-id>` keys; order mapping is by variant id, not SKU text.
- 5 webhook subscriptions created **by the app** (`webhookSubscriptionCreate`):
  ORDERS_CREATE, ORDERS_PAID, ORDERS_CANCELLED, INVENTORY_LEVELS_UPDATE,
  CHECKOUTS_CREATE —
  therefore signed with the app's **API secret key** (`shpss_…`), which is
  what `MARGVIA_SHOPIFY_WEBHOOK_SECRET` must hold.

## Demo runbook (each session)

```bash
# 1. env (values in the gitignored .env; names in .env.example)
#    MARGVIA_SHOPIFY_ENABLED=true + domain + admin token + webhook secret
#    + the single MARGVIA_SHOPIFY_LOCATION_ID

# 2. stack (reads .env at startup)
uv run python scripts/dev_all.py        # background
pnpm --dir apps/web dev                 # background

# 3. tunnel — the URL is EPHEMERAL, changes every start
cloudflared tunnel --url http://localhost:8001

# 4. re-point the 5 webhook subscriptions at the new tunnel URL
#    (webhookSubscriptionUpdate via Admin GraphQL; list ids with
#     { webhookSubscriptions(first: 10) { nodes { id topic } } })

# 5. catalog sync — REQUIRED after every backend restart (in-memory store)
curl -X POST localhost:8001/internal/shopify/sync-catalog \
  -H "X-Margvia-Internal: local-dev-token"

# 6. live proof: create a paid order in the Shopify admin
#    (Orders -> Create order -> add product -> Collect -> Mark as paid)
#    -> webhook arrives (200 in the dev_all log), HMAC verified,
#    -> /v1/dashboard revenue_realized reflects the real sale,
#    -> /v1/detector-runs shows the evaluations for the correlation.
```

Payments in the storefront checkout: Bogus Gateway — card number `1`, any
future date, any CVV.

## Gotchas that cost time

- **Two different signing secrets exist.** App-created subscriptions →
  app API secret key; Settings→Notifications webhooks → the store's
  notification secret. A 401 on every delivery means the wrong one is set.
- The scope `read_checkouts` no longer exists as such: abandoned checkouts
  ride on `read_orders`.
- Restarting `dev_all.py` wipes the in-memory store: resync the catalog, or
  the next inventory/order webhook cannot resolve its stable Shopify link.
- The bridge supports exactly the configured location. A webhook for any
  other `location_id` is acknowledged without mutating inventory.
- `orders/create` with a pending payment is recorded as external state only;
  realized revenue begins at `orders/paid` (or a create payload already paid).
- Shopify checkout webhooks can lag minutes; order + inventory webhooks are
  instant — trigger demos with orders, not checkouts.
- `verify_shopify_webhook` runs on the RAW request body before JSON parsing;
  never re-serialize the payload before verifying.
