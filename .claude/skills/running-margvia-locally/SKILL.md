---
name: running-margvia-locally
description: Use when launching, restarting, or verifying the Margvia app locally — to review the UI (storefront/console/lab), demo a scenario, or confirm a change works in the running app. Covers backend services (dev_all.py, ports 8001-8003), the Next.js web app (port 3000), health checks, and readiness gotchas.
---

# Running Margvia locally

## Launch (two background processes, from repo root)

```bash
uv run python scripts/dev_all.py       # ALL 3 backend services in ONE process
pnpm --dir apps/web dev                # Next.js dev server on :3000
```

Run both in background. If deps were never installed: `uv sync --all-packages` and `pnpm --dir apps/web install` first.

## Verify readiness

If checking an app that may already be running (not one you just launched), run each check below once — single-shot, no polling. Poll only while waiting on a fresh launch.

Backends are up within ~10s of launch. Each has a `/healthz`:

```bash
for p in 8001 8002 8003; do curl -s -m 2 "http://localhost:$p/healthz"; echo; done
# {"status":"ok","service":"commerce-api","mode":"local"}   :8001
# {"status":"ok","service":"signal-worker"}                 :8002
# {"status":"ok","service":"agent_runtime"}                 :8003
```

Web app: `http://localhost:3000/` returns HTTP 200 (after a launch, up to ~90s cold). Then the other two routes — dev mode compiles each route on first hit, hence the 30s timeout:

```bash
for path in / /console /lab; do echo "$path: $(curl -s -o /dev/null -w '%{http_code}' -m 30 http://localhost:3000$path)"; done
curl -s -m 15 http://localhost:3000/ | grep -oE '<title>[^<]*</title>'   # must contain "Margvia" — proves it's OUR app on :3000, not another process
```

| Route | Page |
|---|---|
| `/` | Storefront (Lenis smooth scroll lives only here) |
| `/console` | Operator console |
| `/lab` | Scenario Lab |

All three returning 200 = app is usable.

## Seed data (the store starts EMPTY)

The in-memory store has no data until a Scenario Lab reset loads the committed seed (same `SeedLoader` as `scripts/seed.py`, which only *validates* — it exits and takes its memory with it):

```bash
curl -s -X POST http://localhost:8001/v1/scenarios/weekly_autopilot/reset
# → "status":"ready" + seed_counts: 12 products, 12 inventory, 3 campaigns, 531 orders, 3022 sessions, 774 checkouts
```

Any scenario id works for a plain UI review (`GET /v1/scenarios` lists them); reset loads the seed and leaves the run in `ready` without playing the timeline. The `/lab` page can also do this. The storefront fetches client-side (SWR polling `:8001`), so after the reset just reload the browser — the SSR HTML never contains product data, don't judge emptiness by `curl`ing the page.

## Gotchas

- **Backend must be ONE process.** `dev_all.py` shares one in-memory platform across the 3 services — launching services individually breaks cross-service state (it's the local stand-in for shared Firestore).
- Ports 8001-8003 and 3000 must be free. If 3000 is busy, Next silently picks 3001 — check the pnpm output for the real URL.
- A 200 with a slow first response is normal (on-demand compile); a hanging `/` beyond ~90s means the dev server died — read its output.
- Local mode needs no env vars or GCP credentials; adapters default to local (`mode":"local"` in the :8001 healthz confirms it).
- Time compression for Scenario Lab runs comes from `MARGVIA_TIME_SCALE` (see `.env.example`) — not needed for a plain UI review.

## Stop

Kill both background processes (dev_all.py owns all 3 services, so that's one kill each).
