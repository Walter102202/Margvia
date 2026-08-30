# Scenario Intraday Poisson Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Spread every committed scenario's generated commerce flow across 08:00–02:00 UTC with deterministic conditional-Poisson arrivals while preserving live events at every business hour and restoring all scenario contracts.

**Architecture:** A pure forecasting helper allocates a fixed authored event count according to a piecewise-constant non-homogeneous Poisson process conditioned on that count. Scenario definitions name arrival profiles; the compiler assigns reproducible offsets only to orders, sessions, and checkouts, while fixed operational anchors retain authored times. Timeline events carry a server-owned scenario day for read-model grouping, while ad-hoc storefront, sandbox, and API events keep their actual business timestamp and remain visible in the run.

**Tech Stack:** Python 3.13, NumPy, Pydantic v2, FastAPI, pytest/pytest-asyncio, TypeScript, React 19, Next.js 16, Vitest/Testing Library, `uv`, `pnpm`.

**Spec:** `docs/superpowers/specs/2026-08-30-scenario-intraday-poisson-design.md`

## Global Constraints

- Work only in `.worktrees/scenario-intraday-spread` on `fix/scenario-intraday-spread`; never modify `main` directly.
- Bring current `main` into the branch before production edits; the reviewed merge is conflict-free.
- The 08:00–02:00 profile applies only to committed timeline entries carrying `arrival_profile`; never reject, delay, clamp, or restamp live events at other hours.
- Do not change `goal.daily_review_due`, `advance_day`, next-review calculation, daily-review gates, review wording, or review scheduling.
- Do not change detector thresholds, materiality, cooldowns, verification-window mappings, policy rules, time-scale behavior, or event payload quantities.
- Preserve exact event count, payload, authored order inside each arrival profile, and deterministic output for the same profile version and business identity.
- Add one focused behavior test per boundary and watch it fail before production code; use real components and literal expectations.
- Keep scenario/eval behavior deterministic: all 201 scenario e2e cases and `evals/runner.py` must finish green.

---

### Task 1: Synchronize the implementation branch

**Files:**
- Merge: `main` into `fix/scenario-intraday-spread`
- Preserve: `docs/superpowers/specs/2026-08-30-scenario-intraday-poisson-design.md`
- Preserve: `docs/superpowers/plans/2026-08-30-scenario-intraday-poisson.md`

**Interfaces:**
- Consumes: current local `main` at `6eb07cd` or newer.
- Produces: one clean branch containing the original intraday WIP plus current product code.

- [ ] **Step 1: Verify the branch and clean worktree**

Run:

```powershell
git branch --show-current
git status --short
git log -3 --oneline
```

Expected: branch is `fix/scenario-intraday-spread`; only the plan document may be uncommitted.

- [ ] **Step 2: Commit the implementation plan**

```powershell
git add docs/superpowers/plans/2026-08-30-scenario-intraday-poisson.md
git commit -m "docs(scenarios): plan Poisson intraday implementation"
```

- [ ] **Step 3: Merge current main**

```powershell
git merge --no-edit main
```

Expected: clean merge; no unresolved paths from `git diff --name-only --diff-filter=U`.

- [ ] **Step 4: Verify the synchronized baseline**

```powershell
uv run pytest -q tests/test_scenarios.py packages/domain_models/tests/test_business_clock.py services/commerce_api/tests/test_scenario_engine.py
uv run ruff check scenarios/intraday.py packages/domain_models/margvia_domain/business_clock.py services/commerce_api/margvia_commerce/domain/scenario_engine.py
```

Expected: focused structure/clock tests and Ruff pass. The known scenario e2e failures remain the RED baseline and are repaired in Tasks 6–9.

---

### Task 2: Conditional-Poisson arrival primitive

**Files:**
- Create: `packages/forecasting/margvia_forecasting/arrivals.py`
- Modify: `packages/forecasting/margvia_forecasting/__init__.py`
- Create: `packages/forecasting/tests/test_arrivals.py`

**Interfaces:**
- Consumes: NumPy `Generator.multinomial` and `Generator.uniform`.
- Produces: `conditional_poisson_arrival_offsets(count: int, *, start_offset_s: int, end_offset_s: int, hourly_rates: Sequence[float], seed: int) -> list[int]`.

- [ ] **Step 1: Write failing public-contract tests**

Add tests that name these breaks:

```python
def test_arrivals_keep_the_authored_count_inside_the_window():
    offsets = conditional_poisson_arrival_offsets(
        6,
        start_offset_s=8 * 3600,
        end_offset_s=10 * 3600,
        hourly_rates=[1.0, 0.0],
        seed=20260830,
    )
    assert len(offsets) == 6
    assert offsets == sorted(offsets)
    assert all(8 * 3600 <= offset < 9 * 3600 for offset in offsets)


def test_arrivals_are_reproducible_from_the_seed():
    kwargs = {
        "count": 12,
        "start_offset_s": 8 * 3600,
        "end_offset_s": 11 * 3600,
        "hourly_rates": [1.0, 3.0, 1.0],
    }
    assert conditional_poisson_arrival_offsets(seed=17, **kwargs) == (
        conditional_poisson_arrival_offsets(seed=17, **kwargs)
    )
    assert conditional_poisson_arrival_offsets(seed=17, **kwargs) != (
        conditional_poisson_arrival_offsets(seed=18, **kwargs)
    )
```

Also cover zero count and literal `ValueError` cases for negative count, non-positive total rate, mismatched rate-vector/window length, and non-increasing bounds.

- [ ] **Step 2: Run tests and verify RED**

```powershell
uv run pytest -q packages/forecasting/tests/test_arrivals.py
```

Expected: import failure because `margvia_forecasting.arrivals` does not exist.

- [ ] **Step 3: Implement the minimal pure helper**

Implement validation, multinomial hourly allocation, bounded uniform seconds, sorting, and exact-count return. Allow zero-valued individual hourly rates when the total rate is positive; this makes the first literal test meaningful and lets profiles close selected hours.

- [ ] **Step 4: Export and verify GREEN**

Export the helper from `margvia_forecasting.__init__`, then run:

```powershell
uv run pytest -q packages/forecasting/tests/test_arrivals.py packages/forecasting/tests
uv run ruff check packages/forecasting
```

Expected: forecasting suite and Ruff pass.

- [ ] **Step 5: Commit**

```powershell
git add packages/forecasting
git commit -m "feat(forecasting): add conditional Poisson arrivals"
```

---

### Task 3: Arrival-profile schema and deterministic compiler

**Files:**
- Modify: `services/commerce_api/margvia_commerce/domain/scenario_engine.py`
- Modify: `scenarios/intraday.py`
- Modify: `tests/test_scenarios.py`
- Modify: `services/commerce_api/tests/test_scenario_engine.py`

**Interfaces:**
- Consumes: `conditional_poisson_arrival_offsets` from Task 2.
- Produces: `ArrivalProfile`, `TimelineEntry.arrival_profile`, `ScenarioDefinition.arrival_profiles`, and `compile_definition(definition: dict[str, Any]) -> dict[str, Any]`.

- [ ] **Step 1: Write failing schema tests**

Construct one literal scenario definition with a same-day profile and two order entries. Assert that the engine loads it and the compiler returns exactly two ascending offsets inside the declared window. Add rejection cases for an unknown profile, day mismatch, a non-flow endpoint carrying a profile, and a committed order/session/checkout without a profile.

- [ ] **Step 2: Verify schema/compiler tests fail**

```powershell
uv run pytest -q tests/test_scenarios.py -k "arrival_profile or trading_day"
uv run pytest -q services/commerce_api/tests/test_scenario_engine.py -k arrival_profile
```

Expected: missing schema fields/compiler API.

- [ ] **Step 3: Add closed Pydantic models**

Add:

```python
class ArrivalProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: int = Field(ge=0)
    start_offset_s: int = Field(ge=0)
    end_offset_s: int = Field(gt=0)
    hourly_rates: list[float] = Field(min_length=1)
```

Add `arrival_profile: str | None = None` to `TimelineEntry`, `arrival_profiles: dict[str, ArrivalProfile] = Field(default_factory=dict)` to `ScenarioDefinition`, and a model validator enforcing the endpoint/day/reference rules.

- [ ] **Step 4: Rewrite the compiler around complete definitions**

Replace the global all-events redraw with `compile_definition`. Use SHA-256 of `scenario_id:profile_id:v1` for the seed, call the Task 2 helper once per profile, preserve fixed offsets, and stably sort by absolute offset plus original index. `restamp_file` and `--check` call the same compiler.

- [ ] **Step 5: Verify GREEN**

```powershell
uv run pytest -q tests/test_scenarios.py services/commerce_api/tests/test_scenario_engine.py
uv run ruff check scenarios/intraday.py services/commerce_api/margvia_commerce/domain/scenario_engine.py tests/test_scenarios.py services/commerce_api/tests/test_scenario_engine.py
```

Expected: new schema/compiler tests pass; committed definitions may still report drift until Task 6.

- [ ] **Step 6: Commit**

```powershell
git add scenarios/intraday.py tests/test_scenarios.py services/commerce_api/margvia_commerce/domain/scenario_engine.py services/commerce_api/tests/test_scenario_engine.py
git commit -m "feat(scenarios): compile named Poisson arrival profiles"
```

---

### Task 4: Persist authored scenario day without restricting live events

**Files:**
- Modify: `services/commerce_api/margvia_commerce/domain/scenario_engine.py`
- Modify: `services/commerce_api/tests/test_scenario_engine.py`
- Modify: `tests/integration/test_storefront_purchase.py`

**Interfaces:**
- Consumes: `TimelineEntry.day`, run id, and scenario id.
- Produces: server-owned `source_context.{scenario,scenario_id,scenario_run_id,scenario_day}` on committed timeline events; live events retain their real business time and source context.

- [ ] **Step 1: Write a failing persisted-event test**

Create a scenario entry authored as `day=0, at_offset_s=90_000`, step it, and assert the stored event contains:

```python
assert event["occurred_at"].endswith("01:00:00+00:00")
assert event["source_context"] == {
    "scenario": True,
    "scenario_id": "demo_flow",
    "scenario_run_id": run["scenario_run_id"],
    "scenario_day": 1,
}
```

Add a malicious authored `source_context.scenario_day=99` and assert the server-owned value remains `1`.

- [ ] **Step 2: Verify RED**

```powershell
uv run pytest -q services/commerce_api/tests/test_scenario_engine.py -k scenario_day
```

Expected: stored `source_context` lacks the four scenario fields.

- [ ] **Step 3: Implement server-owned context injection**

Pass run/scenario identity into `_inject_event`, merge user context first, then overwrite the four server-owned keys. Do not add these keys in `EventService`; only the scenario engine knows the authored day.

- [ ] **Step 4: Prove a 04:00 live purchase remains live**

In the existing real-component storefront integration harness, put a running scenario clock at 04:00, create a product-detail purchase, and assert `occurred_at` is 04:00, the event is published, inventory moves, and no `arrival_profile` or `scenario_day` is added.

- [ ] **Step 5: Verify GREEN and commit**

```powershell
uv run pytest -q services/commerce_api/tests/test_scenario_engine.py tests/integration/test_storefront_purchase.py
git add services/commerce_api/margvia_commerce/domain/scenario_engine.py services/commerce_api/tests/test_scenario_engine.py tests/integration/test_storefront_purchase.py
git commit -m "feat(scenarios): retain authored day on timeline events"
```

---

### Task 5: Include every live commerce event in run activity

**Files:**
- Modify: `services/commerce_api/margvia_commerce/domain/scenario_engine.py`
- Modify: `services/commerce_api/tests/test_scenario_engine.py`
- Modify: `apps/web/src/lib/lab.ts`
- Modify: `apps/web/src/components/lab/RunStory.test.tsx`
- Modify: `services/commerce_api/margvia_commerce/domain/causal_feed_service.py`
- Modify: `services/commerce_api/tests/test_causal_feed.py`

**Interfaces:**
- Consumes: store-scoped raw events inside `[virtual_start, business_now]` and optional `source_context.scenario_day`.
- Produces: deduplicated run event list, explicit `BusinessActivityItem.day`, and causal-cycle day preference.

- [ ] **Step 1: Write failing run-event visibility tests**

Post a direct `/v1/orders` event while a run clock is at 04:00. Assert `GET /v1/scenarios/runs/{id}/events` includes it once even though `source == "api"`. Keep the existing foreign-store exclusion and historical-before-start assertions.

- [ ] **Step 2: Verify API RED**

```powershell
uv run pytest -q services/commerce_api/tests/test_scenario_engine.py -k "run_events and live"
```

Expected: the current source allowlist omits the direct order.

- [ ] **Step 3: Generalize the side-effect-free run query**

Include supported raw commerce types in the run interval regardless of `source`, dedupe by `event_id`, and keep store/time filters. Do not include seed history before `virtual_start`.

- [ ] **Step 4: Write failing web grouping tests**

Add one order at next-calendar-day `01:00` carrying `source_context.scenario_day=1` and assert its aggregate has `day === 1`. Add a live 04:00 order without the marker and assert it buckets from actual business time and remains visible.

- [ ] **Step 5: Implement explicit-day propagation**

Make the activity bucket prefer a valid positive integer `source_context.scenario_day`. Propagate it into inventory/cost/campaign facts and the purchase/session/checkout aggregates so `BusinessActivity.tsx` can use its existing `item.day` branch.

- [ ] **Step 6: Align the causal feed**

Add a test where a root event occurs after midnight with `scenario_day=1`; assert its cycle remains in day 1. Prefer the marker for ordinary scenario roots while retaining `payload.virtual_day` for daily-review rows.

- [ ] **Step 7: Verify and commit**

```powershell
uv run pytest -q services/commerce_api/tests/test_scenario_engine.py services/commerce_api/tests/test_causal_feed.py
pnpm --dir apps/web test -- RunStory.test.tsx
pnpm --dir apps/web lint
git add services/commerce_api/margvia_commerce/domain/scenario_engine.py services/commerce_api/tests/test_scenario_engine.py services/commerce_api/margvia_commerce/domain/causal_feed_service.py services/commerce_api/tests/test_causal_feed.py apps/web/src/lib/lab.ts apps/web/src/components/lab/RunStory.test.tsx
git commit -m "fix(lab): keep live and late events in the run story"
```

---

### Task 6: Re-author inventory, bundle, and overstock flows

**Files:**
- Modify: `scenarios/inventory_risk/scenario.json`
- Modify: `scenarios/bundle_opportunity/scenario.json`
- Modify: `scenarios/overstock/scenario.json`
- Modify: `tests/e2e/conftest.py`
- Modify: `tests/test_scenarios.py`

**Interfaces:**
- Consumes: named arrival profiles and compiler from Task 3.
- Produces: deterministic profiles for inventory demand, bundle co-purchases, overstock background sales, and overstock recovery sales.

- [ ] **Step 1: Add arrival metadata and run the compiler**

Use these initial windows:

- inventory demand: 08:00–14:00; fixed damage adjustment after the final demand arrival;
- bundle co-purchases: 09:00–20:00;
- overstock background: 09:00–12:00; recovery sell-through: 16:00–22:00.

Run `uv run python scenarios/intraday.py` to commit generated offsets.

- [ ] **Step 2: Verify structure and observe the existing RED outcomes**

```powershell
uv run pytest -q tests/test_scenarios.py -k "inventory_risk or bundle_opportunity or overstock"
uv run pytest -q tests/e2e/test_scenarios.py -k "inventory_risk or bundle_opportunity or overstock"
```

Expected before calibration: the branch's exact-observed inventory/bundle assertions fail.

- [ ] **Step 3: Calibrate fixed anchors, not thresholds**

Move only the inventory adjustment and profile bounds until the original quantities again produce the documented trigger and leave the six-hour verification window. Keep bundle/overstock quantities, detector limits, and assertion tolerances unchanged. Move the hostile test order from offset 700 into the inventory demand window.

- [ ] **Step 4: Verify GREEN and commit**

```powershell
uv run pytest -q tests/test_scenarios.py tests/e2e/test_scenarios.py -k "inventory_risk or bundle_opportunity or overstock"
uv run python scenarios/intraday.py --check
git add scenarios/inventory_risk/scenario.json scenarios/bundle_opportunity/scenario.json scenarios/overstock/scenario.json tests/e2e/conftest.py tests/test_scenarios.py
git commit -m "fix(scenarios): spread inventory and merchandising flows"
```

---

### Task 7: Re-author conversion and checkout flows

**Files:**
- Modify: `scenarios/conversion_drop/scenario.json`
- Modify: `scenarios/checkout_friction/scenario.json`
- Modify: `tests/test_scenarios.py`

**Interfaces:**
- Produces: distinct degraded and recovery profiles on both rate-based scenarios.

- [ ] **Step 1: Add profiles and compile**

Use degraded traffic/checkouts from 08:00–14:00 and recovery from 16:00–23:00. Keep all authored counts and conversion/completion payloads unchanged.

- [ ] **Step 2: Run focused e2e and verify any timing RED**

```powershell
uv run pytest -q tests/e2e/test_scenarios.py -k "conversion_drop or checkout_friction"
```

- [ ] **Step 3: Place recovery on the correct side of persisted due time**

Inspect the failed run's `business_scheduled_for` and `business_due_at`. Adjust only the recovery profile start/end so sufficient recovery events land inside the existing mapped 100-session/50-session read. Retain at least a two-virtual-hour trigger-to-recovery buffer.

- [ ] **Step 4: Verify GREEN and commit**

```powershell
uv run pytest -q tests/test_scenarios.py tests/e2e/test_scenarios.py -k "conversion_drop or checkout_friction"
uv run python scenarios/intraday.py --check
git add scenarios/conversion_drop/scenario.json scenarios/checkout_friction/scenario.json tests/test_scenarios.py
git commit -m "fix(scenarios): spread conversion and checkout flows"
```

---

### Task 8: Re-author margin and campaign timing

**Files:**
- Modify: `scenarios/margin_risk/scenario.json`
- Modify: `scenarios/campaign_failure/scenario.json`
- Modify: `tests/test_scenarios.py`

**Interfaces:**
- Produces: fixed cost/campaign anchors, Poisson destructive/recovery order flows, and a resolved margin incident.

- [ ] **Step 1: Profile only margin orders**

Keep the three cost changes and campaign sync fixed. Allocate destructive sales between 10:00–18:00 and healthy-margin recovery between 20:00–01:30. Keep campaign failure's two metrics syncs fixed with six business hours available after the bad sync.

- [ ] **Step 2: Verify the existing margin RED**

```powershell
uv run pytest -q tests/e2e/test_scenarios.py -k "margin_risk or campaign_failure"
```

Expected before calibration: `margin_risk` reaches `POLICY_BREACH`/`FAILED`.

- [ ] **Step 3: Calibrate recovery before the bounded read**

Use persisted due-time evidence to ensure all 18 recovery orders precede the margin read. Do not change cost, quantity, price, goal floor, verification window, or policy gate.

- [ ] **Step 4: Verify GREEN and commit**

```powershell
uv run pytest -q tests/test_scenarios.py tests/e2e/test_scenarios.py -k "margin_risk or campaign_failure"
uv run python scenarios/intraday.py --check
git add scenarios/margin_risk/scenario.json scenarios/campaign_failure/scenario.json tests/test_scenarios.py
git commit -m "fix(scenarios): preserve margin and campaign outcomes"
```

---

### Task 9: Re-author the integrated week

**Files:**
- Modify: `scenarios/weekly_autopilot/scenario.json`
- Modify: `tests/e2e/test_scenarios.py` only if a literal timestamp fixture moves; do not weaken business assertions.

**Interfaces:**
- Consumes: all arrival/compiler/day/read-model behavior from Tasks 2–8.
- Produces: a seven-day run with four material changes, campaign replan, both rollback experiments, recovery, and final report.

- [ ] **Step 1: Define per-day, per-phase profiles**

Keep inventory shocks, campaign syncs, `advance_day`, verification/rollback ordering, and recovery boundaries fixed. Give baseline, demand shock, low-intent, harmful, opportunity, and recovery flows separate profile ids. Allow 00:00–02:00 only where the authored `scenario_day` keeps the event in its intended card.

- [ ] **Step 2: Compile and verify the known weekly RED**

```powershell
uv run python scenarios/intraday.py
uv run pytest -q tests/e2e/test_scenarios.py -k weekly
```

Expected initially: rollback attribution/repeated-reorder assertions identify phases still on the wrong side of due times.

- [ ] **Step 3: Restore the natural experiments from evidence**

Adjust only profile bounds and fixed campaign/recovery anchors until the persisted trace proves:

- the featured swap verifies harmful, rolls back, and its post-rollback read attributes the action;
- the first reorder verifies harmful, rolls back, and its post-rollback read attributes the environment;
- the later reorder happens only after that environment read and verifies success;
- marketing spend, margin floor, stockout, replan, rollback, and final-summary requirements stay unchanged.

- [ ] **Step 4: Verify all 201 e2e cases and commit**

```powershell
uv run pytest -q tests/e2e/test_scenarios.py
uv run python scenarios/intraday.py --check
git add scenarios/weekly_autopilot/scenario.json tests/e2e/test_scenarios.py
git commit -m "fix(scenarios): restore the Poisson-timed integrated week"
```

---

### Task 10: Product documentation and full verification

**Files:**
- Modify: `Margvia_PRD_v3.1.md`
- Modify: `docs/reference.md`
- Verify: all changed Python/TypeScript/scenario files

**Interfaces:**
- Produces: as-built documentation and evidence that the branch is merge-ready.

- [ ] **Step 1: Update as-built documentation**

Replace the PRD's pending intraday-profile note and open-gap table row with the shipped behavior: conditional-Poisson generated flow from 08:00–02:00, live events at any hour, server-authored scenario day, and unchanged daily-review scheduling. Update the reference with the new arrival-profile fields and run-event inclusion semantics.

- [ ] **Step 2: Run focused regression suites**

```powershell
uv run pytest -q packages/forecasting/tests/test_arrivals.py tests/test_scenarios.py services/commerce_api/tests/test_scenario_engine.py services/commerce_api/tests/test_causal_feed.py tests/integration/test_storefront_purchase.py tests/e2e/test_scenarios.py
pnpm --dir apps/web test -- RunStory.test.tsx
```

Expected: all focused tests pass with no warnings introduced by this change.

- [ ] **Step 3: Run deterministic evals**

```powershell
uv run python evals/runner.py
```

Expected: every eval suite reports 100% pass.

- [ ] **Step 4: Run the repository Definition of Done**

```powershell
uv run python scripts/check.py
```

Expected: exit code 0 for Python tests, Ruff, web lint/test/build, and eval gates.

- [ ] **Step 5: Inspect final state**

```powershell
git status --short
git diff --check main...HEAD
git log --oneline main..HEAD
```

Expected: clean worktree, no whitespace errors, and only scoped commits.

- [ ] **Step 6: Commit documentation if changed after the scenario commit**

```powershell
git add Margvia_PRD_v3.1.md docs/reference.md
git commit -m "docs(prd): record Poisson intraday scenario flow"
```
