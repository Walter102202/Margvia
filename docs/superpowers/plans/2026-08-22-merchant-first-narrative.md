# Merchant-first Narrative Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Overview, Goal, Decisions, and Scenario Lab explain Margvia's operation in goal-relative business English while keeping the complete technical evidence one click away.

**Architecture:** Add persisted goal-relevance evidence to emitted signals, then project existing incident traces through one deterministic commerce-API narrative service. Expose dedicated read endpoints for operating summaries and decisions; React consumes those shared read models so Overview, Decisions, and Lab cannot drift. Existing incident/trace endpoints remain the source for the optional technical layer.

**Tech Stack:** Python 3.13, FastAPI, Pydantic, in-memory/Firestore document-store ports, Next.js 16.3 App Router, React 19, TypeScript, SWR, Tailwind CSS 4, pytest, Vitest, Testing Library.

**Product contract:** `Margvia_PRD_v2.0.md` sections 22–25.

## Global Constraints

- All merchant-visible UI copy is English.
- No additional LLM call may be introduced for narrative copy.
- Existing events, detector runs, signals, incidents, plans, actions, verifications, costs, and traces remain authoritative.
- Default merchant views must not expose internal IDs, underscore enums, detector names, tool names, raw payload field names, or PRD references.
- Every decision must identify the exact active objective or constraint it affects.
- Missing values are omitted; narrative code must never invent a value.
- Technical details remain complete, collapsed by default, and reachable in one interaction.
- Preserve the existing uncommitted DetectorRun/Lab work in `EventFeed.tsx`, `RunView.tsx`, `ui.tsx`, `api.ts`, `lab.ts`, `commerce_api/app.py`, `routes/detector_runs.py`, and `test_detector_runs.py`.
- Never stage `.superpowers/` or `evals/out/report.json`.
- Before editing Next.js code, read `apps/web/node_modules/next/dist/docs/01-app/01-getting-started/05-server-and-client-components.md` and `04-linking-and-navigating.md` as required by `apps/web/AGENTS.md`.
- Use TDD for every behavior change and commit only task-owned hunks.

---

### Task 1: Persist goal relevance with every emitted signal

**Files:**
- Modify: `packages/domain_models/margvia_domain/summaries.py`
- Modify: `packages/domain_models/margvia_domain/__init__.py`
- Modify: `packages/domain_models/tests/test_summaries.py`
- Modify: `packages/detectors/margvia_detectors/materiality.py`
- Modify: `packages/detectors/tests/test_materiality_gate.py`
- Modify: `packages/detectors/tests/test_inventory_risk.py`
- Modify: `packages/detectors/tests/test_margin_floor.py`
- Modify: `services/signal_worker/tests/test_pipeline.py`
- Modify: `services/commerce_api/tests/test_incidents_trace.py`
- Modify: `Margvia_PRD_v2.0.md`

**Interfaces:**
- Produces: `GoalRelevance` and `BusinessSignal.goal_relevance`.
- Consumes: `Detection.goal_impact`, `Detection.estimated_impact`, `GoalContract`, and the post-policy eligible action list.

- [ ] **Step 1: Write failing domain-model tests**

Add assertions proving the stable wire shape:

```python
relevance = GoalRelevance(
    relationship="direct",
    objective_or_constraint="risk_constraints.maximum_stockout_probability_after_action",
    explanation="Projected availability exceeds the goal's accepted stockout-risk limit.",
    estimated_goal_impact=320.0,
    impact_calculation={"estimated_revenue_at_risk": 320.0},
    action_authorized=True,
)
assert relevance.model_dump(mode="json")["relationship"] == "direct"
```

Extend the `BusinessSignal` fixture to require `goal_relevance=relevance`.

- [ ] **Step 2: Run the domain test and verify it fails**

Run: `uv run pytest packages/domain_models/tests/test_summaries.py -q`

Expected: FAIL because `GoalRelevance` and `goal_relevance` do not exist.

- [ ] **Step 3: Add the Pydantic contract**

Implement:

```python
class GoalRelevance(DomainModel):
    relationship: Literal["direct", "indirect", "none"]
    objective_or_constraint: str
    explanation: str
    estimated_goal_impact: float | None = None
    impact_calculation: dict[str, Any] = Field(default_factory=dict)
    action_authorized: bool = False


class BusinessSignal(DomainModel):
    # existing fields remain unchanged
    goal_relevance: GoalRelevance
```

Export `GoalRelevance` from the domain package.

Update the two hand-built `BusinessSignal` fixtures in `services/signal_worker/tests/test_pipeline.py` and `services/commerce_api/tests/test_incidents_trace.py` with explicit relevance matching their goal and evidence; do not add a permissive default that would hide missing production data.

- [ ] **Step 4: Write failing materiality tests for direct and indirect relevance**

Assert these exact classifications:

```python
assert inventory_outcome.signal.goal_relevance.relationship == "direct"
assert inventory_outcome.signal.goal_relevance.objective_or_constraint == (
    "risk_constraints.maximum_stockout_probability_after_action"
)
assert margin_outcome.signal.goal_relevance.objective_or_constraint == (
    "hard_constraints.minimum_gross_margin_pct"
)
assert conversion_outcome.signal.goal_relevance.relationship == "indirect"
assert conversion_outcome.signal.goal_relevance.objective_or_constraint == "objective.net_revenue"
```

- [ ] **Step 5: Run the detector tests and verify they fail**

Run: `uv run pytest packages/detectors/tests/test_materiality_gate.py packages/detectors/tests/test_inventory_risk.py packages/detectors/tests/test_margin_floor.py -q`

Expected: FAIL because materiality does not populate `goal_relevance`.

- [ ] **Step 6: Add a deterministic relevance builder**

Add a private helper in `materiality.py` using this mapping:

```python
DIRECT_CONSTRAINT_BY_SIGNAL = {
    "inventory_plan_at_risk": "risk_constraints.maximum_stockout_probability_after_action",
    "margin_floor_at_risk": "hard_constraints.minimum_gross_margin_pct",
    "campaign_underperforming": "hard_constraints.maximum_marketing_spend",
}
```

For `conversion_drop_detected`, `bundle_opportunity_detected`, `overstock_risk_detected`, and `checkout_friction_detected`, use `objective.net_revenue` and relationship `indirect`. Set `estimated_goal_impact` from `detection.estimated_impact`, copy `detection.goal_impact` into `impact_calculation`, and set `action_authorized=bool(eligible)`.

- [ ] **Step 7: Run domain and detector tests**

Run: `uv run pytest packages/domain_models/tests/test_summaries.py packages/detectors/tests -q`

Expected: PASS.

- [ ] **Step 8: Amend the PRD contracts and gate language**

In PRD sections 13.1–13.3, add the approved `goal_relevance` shape and require emitted signals to name the objective or constraint. State that `GOAL_NOT_AFFECTED` evaluations do not authorize action.

- [ ] **Step 9: Commit Task 1**

```bash
git add packages/domain_models/margvia_domain/summaries.py packages/domain_models/margvia_domain/__init__.py packages/domain_models/tests/test_summaries.py packages/detectors/margvia_detectors/materiality.py packages/detectors/tests/test_materiality_gate.py packages/detectors/tests/test_inventory_risk.py packages/detectors/tests/test_margin_floor.py services/signal_worker/tests/test_pipeline.py services/commerce_api/tests/test_incidents_trace.py Margvia_PRD_v2.0.md
git commit -m "feat: persist goal relevance for business signals"
```

### Task 2: Build the deterministic narrative projection service

**Files:**
- Create: `services/commerce_api/margvia_commerce/domain/narrative_service.py`
- Create: `services/commerce_api/tests/test_narrative_service.py`
- Modify: `services/commerce_api/margvia_commerce/domain/__init__.py`

**Interfaces:**
- Consumes: `assemble_incident_trace(store, incident_id)`, active goal documents, and product/campaign collections.
- Produces: `load_entity_catalog`, `project_business_story`, `build_decision_list`, and `build_operating_summary`.

- [ ] **Step 1: Write failing tests for entity resolution and status mapping**

Seed `Herbal Shampoo`, `Hair Care Push`, and one incident trace. Assert:

```python
story = await project_business_story(platform, INC, goal)
assert story["headline"] == "Herbal Shampoo may sell out before the goal ends"
assert story["status"] == "Resolved"
assert "SKU-1" not in story["headline"]
```

Parametrize internal statuses:

```python
EXPECTED = {
    "OPEN": "Evaluating options",
    "PLANNING": "Evaluating options",
    "EXECUTING": "Taking action",
    "MONITORING": "Measuring results",
    "REPLANNING": "Adjusting strategy",
    "ROLLING_BACK": "Change reversed",
    "ROLLED_BACK": "Change reversed",
    "RESOLVED": "Resolved",
    "POLICY_BLOCKED": "Watching",
    "FAILED": "Watching",
}
```

- [ ] **Step 2: Run the focused test and verify it fails**

Run: `uv run pytest services/commerce_api/tests/test_narrative_service.py -q`

Expected: FAIL because the service does not exist.

- [ ] **Step 3: Implement the catalog and stable story shell**

Create:

```python
@dataclass(frozen=True)
class EntityCatalog:
    products_by_sku: dict[str, dict]
    products_by_id: dict[str, dict]
    campaigns_by_id: dict[str, dict]


async def load_entity_catalog(store: DocumentStore, store_id: str) -> EntityCatalog:
    products = await store.query("products", [("store_id", "==", store_id)])
    campaigns = await store.query("campaigns", [("store_id", "==", store_id)])
    return EntityCatalog(
        products_by_sku={str(doc["sku"]): doc for doc in products if doc.get("sku")},
        products_by_id={
            str(doc["product_id"]): doc for doc in products if doc.get("product_id")
        },
        campaigns_by_id={
            str(doc["campaign_id"]): doc
            for doc in campaigns
            if doc.get("campaign_id")
        },
    )


async def project_business_story(
    platform: Platform,
    incident_id: str,
    goal: dict | None,
) -> dict[str, Any] | None:
    trace = await assemble_incident_trace(platform.store, incident_id)
    if trace is None:
        return None
    catalog = await load_entity_catalog(platform.store, platform.settings.store_id)
    return _project_story(trace, goal, catalog)
```

The projection must return every `BusinessStory` field from the spec and keep raw artifacts only inside `technical_evidence`.

- [ ] **Step 4: Write the seven-situation copy matrix tests**

Parametrize signal type to business headline and impact vocabulary:

```python
CASES = [
    ("inventory_plan_at_risk", "may sell out", "stockout risk"),
    ("conversion_drop_detected", "Fewer visitors are buying", "revenue at risk"),
    ("margin_floor_at_risk", "Projected margin is below", "margin target"),
    ("campaign_underperforming", "is losing money", "incremental profit"),
    ("bundle_opportunity_detected", "Customers frequently buy", "purchase affinity"),
    ("overstock_risk_detected", "may remain unsold", "capital tied up"),
    ("checkout_friction_detected", "More customers are abandoning checkout", "lost revenue"),
]
```

Each case must assert that the primary fields contain no `_`, internal prefix, detector name, or tool name.

- [ ] **Step 5: Implement situation templates and safe formatters**

Add one template function per signal type. Use helpers for currency, percentages, product/campaign display names, abandonment reasons, and dates. Templates must omit optional values when absent.

- [ ] **Step 6: Write failing action and verification tests**

For `update_product_price`, assert exact specific copy:

```python
assert story["decision"]["selected_action"] == (
    "Increase Herbal Shampoo's price by 5%, from $20.00 to $21.00."
)
assert story["actions"][0]["what_changed"] == (
    "Herbal Shampoo's price changed from $20.00 to $21.00."
)
```

For a pending verification, assert “Results will be evaluated…”; for `SUCCESS`, assert the observed result; for `HARMFUL`, assert that the change was reversed or is being reversed.

- [ ] **Step 7: Implement action, alternative, fallback, and outcome projection**

Use the selected plan, action ledger before/after state, plan simulation, policy verdicts, and latest verification. The fallback comes from the highest-ranked allowed unselected plan; rejected plans retain their business-readable rejection reason.

- [ ] **Step 8: Write and implement operating-summary ranking tests**

Rank stories in this order: harmful/policy breach, taking action, measuring results, evaluating options, watching/opportunity, resolved. Assert the zero, one, three, and five-story sentence forms from the spec.

- [ ] **Step 9: Run service tests**

Run: `uv run pytest services/commerce_api/tests/test_narrative_service.py services/commerce_api/tests/test_incidents_trace.py -q`

Expected: PASS.

- [ ] **Step 10: Commit Task 2**

```bash
git add services/commerce_api/margvia_commerce/domain/narrative_service.py services/commerce_api/margvia_commerce/domain/__init__.py services/commerce_api/tests/test_narrative_service.py
git commit -m "feat: project deterministic business narratives"
```

### Task 3: Expose operating-summary and decision read APIs

**Files:**
- Create: `services/commerce_api/margvia_commerce/routes/decisions.py`
- Create: `services/commerce_api/tests/test_decisions.py`
- Modify: `services/commerce_api/margvia_commerce/app.py`
- Modify: `services/commerce_api/margvia_commerce/routes/__init__.py`
- Modify: `Margvia_PRD_v2.0.md`

**Interfaces:**
- Consumes: Task 2 narrative functions and `GoalService.current()`.
- Produces: `GET /v1/operating-summary`, `GET /v1/decisions`, and `GET /v1/decisions/{decision_id}`.

- [ ] **Step 1: Write failing endpoint tests**

Assert:

```python
summary = await client.get("/v1/operating-summary")
assert summary.status_code == 200
assert summary.json()["active_story_count"] == 1

listing = await client.get("/v1/decisions")
assert listing.json()["decisions"][0]["decision_id"] == INC

detail = await client.get(f"/v1/decisions/{INC}")
assert detail.json()["headline"].startswith("Herbal Shampoo")

missing = await client.get("/v1/decisions/inc_missing")
assert missing.status_code == 404
```

Also assert the no-active-goal operating sentence and store scoping.

- [ ] **Step 2: Run tests and verify 404 failures**

Run: `uv run pytest services/commerce_api/tests/test_decisions.py -q`

Expected: FAIL because the routes are absent.

- [ ] **Step 3: Implement the routes**

Use one router with prefix `/v1`:

```python
PlatformDep = Annotated[Platform, Depends(get_platform)]
GoalServiceDep = Annotated[GoalService, Depends(get_goal_service)]
LimitDep = Annotated[int, Query(ge=1, le=500)]


@router.get("/operating-summary")
async def operating_summary(platform: PlatformDep, goals: GoalServiceDep) -> dict:
    return await build_operating_summary(platform, await goals.current())

@router.get("/decisions")
async def decisions(
    platform: PlatformDep,
    goals: GoalServiceDep,
    limit: LimitDep = 100,
) -> dict:
    rows = await build_decision_list(platform, await goals.current(), limit=limit)
    return {"decisions": rows, "count": len(rows)}

@router.get("/decisions/{decision_id}")
async def decision(
    decision_id: str,
    platform: PlatformDep,
    goals: GoalServiceDep,
) -> dict:
    story = await project_business_story(platform, decision_id, await goals.current())
    if story is None:
        raise HTTPException(status_code=404, detail="decision does not exist")
    return story
```

Include this router without removing the existing uncommitted `detector_runs` router inclusion.

- [ ] **Step 4: Run API tests**

Run: `uv run pytest services/commerce_api/tests/test_decisions.py services/commerce_api/tests/test_detector_runs.py services/commerce_api/tests/test_dashboard.py -q`

Expected: PASS.

- [ ] **Step 5: Amend PRD section 21**

Document the three presentation endpoints and state that `/v1/incidents/{id}/trace` remains the technical source of truth.

- [ ] **Step 6: Commit Task 3 without staging pre-existing app.py hunks**

Stage `decisions.py`, its tests, route export, PRD hunk, and only the new decisions-router lines in `app.py`. Preserve the existing detector-runs hunk unstaged if it is still user-owned.

Commit: `feat: expose merchant decision narratives`

### Task 4: Add web contracts, hooks, and shared narrative primitives

**Files:**
- Modify: `apps/web/src/lib/types.ts`
- Modify: `apps/web/src/lib/api.ts`
- Create: `apps/web/src/lib/narrative.ts`
- Create: `apps/web/src/lib/narrative.test.ts`
- Create: `apps/web/src/components/narrative/DecisionStatus.tsx`
- Create: `apps/web/src/components/narrative/BusinessStoryView.tsx`
- Create: `apps/web/src/components/narrative/GoalContext.tsx`
- Create: `apps/web/src/components/narrative/TechnicalDetails.tsx`
- Create: `apps/web/src/components/narrative/BusinessStoryView.test.tsx`

**Interfaces:**
- Consumes: Task 3 API JSON.
- Produces: `useOperatingSummary`, `useDecisions`, `useDecision`, and reusable merchant-story components.

- [ ] **Step 1: Read the required Next.js 16.3 docs**

Read the complete server/client-components and linking/navigation guides named in Global Constraints. Record no code change for this step.

- [ ] **Step 2: Write failing TypeScript formatter and component tests**

Test that:

```tsx
render(<BusinessStoryView story={inventoryStory} />);
expect(screen.getByText("What happened")).toBeTruthy();
expect(screen.getByText(/from \$32.00 to \$33.60/)).toBeTruthy();
expect(screen.queryByText(/inventory_plan_at_risk/)).toBeNull();
expect(screen.queryByText(/update_product_price/)).toBeNull();
expect(screen.getByText("Technical details")).toBeTruthy();
```

After expanding Technical details, assert the raw signal/action values become visible.

- [ ] **Step 3: Run tests and verify missing-module failures**

Run: `pnpm --dir apps/web test -- narrative.test.ts BusinessStoryView.test.tsx`

Expected: FAIL because types, hooks, and components are absent.

- [ ] **Step 4: Add exact TypeScript contracts**

Mirror `OperatingSummary`, `BusinessStory`, `GoalRelevance`, `DecisionNarrative`, merchant statuses, supporting metrics, actions, alternatives, and technical evidence from the spec. Keep technical evidence typed as the existing `IncidentTrace` rather than duplicating trace types.

- [ ] **Step 5: Add API methods and SWR hooks**

Add:

```typescript
api.operatingSummary()
api.listDecisions({ limit?: number })
api.decision(decisionId)

useOperatingSummary()
useDecisions()
useDecision(decisionId)
```

Preserve the existing uncommitted `listDetectorRuns` method and its type-only import.

- [ ] **Step 6: Implement shared components**

`BusinessStoryView` renders the five fixed sections. `GoalContext` renders the goal clause and relevant metrics. `TechnicalDetails` uses native `<details>` and the existing trace panels/JSON viewers without default expansion. `DecisionStatus` maps only the approved merchant statuses to existing palette tones.

- [ ] **Step 7: Run component tests, lint touched files, and commit**

Run:

```bash
pnpm --dir apps/web test -- narrative.test.ts BusinessStoryView.test.tsx
pnpm --dir apps/web lint -- src/lib/narrative.ts src/components/narrative
```

Expected: PASS.

Commit only Task 4 hunks: `feat(web): add shared business narrative UI`.

### Task 5: Replace the incident-first Console with Decisions

**Files:**
- Create: `apps/web/src/components/console/DecisionsWorkspace.tsx`
- Create: `apps/web/src/components/console/DecisionsWorkspace.test.tsx`
- Create: `apps/web/src/app/console/decisions/page.tsx`
- Create: `apps/web/src/app/console/decisions/[id]/page.tsx`
- Modify: `apps/web/src/components/console/ConsoleNav.tsx`
- Modify: `apps/web/src/app/console/incidents/page.tsx`
- Modify: `apps/web/src/app/console/incidents/[id]/page.tsx`
- Modify: `apps/web/src/components/console/IncidentDetail.tsx`
- Modify: `apps/web/src/components/console/IncidentsBoard.tsx`

**Interfaces:**
- Consumes: Task 4 hooks and shared components.
- Produces: merchant-first list/detail routes; legacy incident routes redirect to matching decision routes.

- [ ] **Step 1: Write failing workspace tests**

Mock three decisions and assert:

```tsx
expect(screen.getByRole("heading", { name: "What Margvia is working on" })).toBeTruthy();
expect(screen.getByText("Hair Oil may sell out before the week ends")).toBeTruthy();
await user.click(screen.getByText("VIP campaign is losing money"));
expect(screen.getByText(/−\$119\.62/)).toBeTruthy();
```

Assert the decision rail, story, and goal context render in that DOM order and internal labels remain absent.

- [ ] **Step 2: Run the test and verify failure**

Run: `pnpm --dir apps/web test -- DecisionsWorkspace.test.tsx`

- [ ] **Step 3: Implement the workspace and routes**

Use `/console/decisions` as the canonical route. Clicking a rail item updates the URL to `/console/decisions/{id}`. `ConsoleNav` labels the tab “Decisions.” Legacy incident pages call Next's `redirect()` to the canonical routes.

- [ ] **Step 4: Keep legacy technical components behind Technical details**

Do not delete `IncidentDetail`, `IncidentsBoard`, `TraceTimeline`, `PlanDetailPanel`, or `ActionDetail`; remove them from primary navigation and reuse their panels through `TechnicalDetails` where appropriate.

- [ ] **Step 5: Run tests and build route types**

Run:

```bash
pnpm --dir apps/web test -- DecisionsWorkspace.test.tsx
pnpm --dir apps/web build
```

Expected: PASS and generated Next route types include `/console/decisions/[id]`.

- [ ] **Step 6: Commit Task 5**

Commit: `feat(web): add merchant decisions workspace`.

### Task 6: Redesign Overview and Goal around business outcomes

**Files:**
- Modify: `apps/web/src/components/console/ConsoleDashboard.tsx`
- Modify: `apps/web/src/components/console/ConsoleDashboard.test.tsx`
- Modify: `apps/web/src/components/console/GoalWorkbench.tsx`
- Modify: `apps/web/src/components/console/GoalWorkbench.test.tsx`
- Modify: `apps/web/src/components/console/ContractEditor.tsx`
- Create: `apps/web/src/components/console/OperatingSummary.tsx`
- Create: `apps/web/src/components/console/GoalBoundaries.tsx`

**Interfaces:**
- Consumes: `useOperatingSummary`, existing `useDashboard`, current guided-goal API, and `GoalContract`.
- Produces: one-glance Overview and business-readable goal review without changing goal activation semantics.

- [ ] **Step 1: Write failing Overview tests**

Assert the dynamic sentence is the first `h2`, the three goal metrics follow it, and active decisions link to `/console/decisions`. Assert “Model calls,” “Estimated model cost,” `state v`, signal names, and incident IDs are absent from the default dashboard.

- [ ] **Step 2: Implement `OperatingSummary` and reorder Overview**

Render:

1. Operating sentence and active goal.
2. Revenue versus no-action baseline, projected margin, and remaining budget.
3. “What Margvia is handling” decision summaries.
4. Goal health.
5. Existing sales-by-category chart.

Move model usage and state-version data out of the default view; do not remove it from API contracts.

- [ ] **Step 3: Write failing Goal copy tests**

Keep the current guided intake behavior but assert these merchant labels:

```text
Describe the outcome you want
Review goal
What Margvia understood
Boundaries Margvia must respect
What Margvia may change
Activate Margvia
```

Assert “Compile objective,” “Parsed contract,” raw tool enums, and “Model spend for this goal (PRD 24.7)” are absent before Technical details expands.

- [ ] **Step 4: Implement Goal presentation without changing API sequencing**

Retain compile → guided clarification → create draft → explicit activation. Translate current and draft contracts into business-readable objective, boundaries, allowed changes, horizon, progress, and next review. Keep raw editable fields and cost detail in a collapsed Technical details disclosure.

- [ ] **Step 5: Run Console tests and lint**

Run:

```bash
pnpm --dir apps/web test -- ConsoleDashboard.test.tsx GoalWorkbench.test.tsx
pnpm --dir apps/web lint -- src/components/console
```

Expected: PASS.

- [ ] **Step 6: Commit Task 6**

Commit: `feat(web): make overview and goal merchant first`.

### Task 7: Make Scenario Lab setup and scenario cards story-first

**Files:**
- Create: `apps/web/src/lib/scenario-copy.ts`
- Create: `apps/web/src/lib/scenario-copy.test.ts`
- Create: `apps/web/src/components/lab/ScenarioCard.tsx`
- Create: `apps/web/src/components/lab/ScenarioCard.test.tsx`
- Modify: `apps/web/src/components/lab/LabHome.tsx`
- Modify: `apps/web/src/lib/api.ts`
- Modify: `apps/web/src/app/lab/page.tsx`

**Interfaces:**
- Consumes: existing scenario summaries and reset/goal APIs.
- Produces: copy for all eight scenarios and `prepareScenario(scenario)` orchestration.

- [ ] **Step 1: Write the scenario-copy matrix test**

Require exactly these IDs:

```typescript
[
  "inventory_risk",
  "conversion_drop",
  "margin_risk",
  "campaign_failure",
  "bundle_opportunity",
  "overstock",
  "checkout_friction",
  "weekly_autopilot",
]
```

Every entry must contain `situation`, `whyItMatters`, `whatToWatch`, `successLooksLike`, and `durationLabel`, with no PRD references or underscore enums in values.

- [ ] **Step 2: Write the failing preparation-flow test**

Assert one click calls, in order:

```text
resetScenario
compileGoal
createGoal
activateGoal
refreshGoal
```

If compile or activation fails, display which preparation step failed and keep Run disabled.

- [ ] **Step 3: Implement scenario copy and `Prepare scenario`**

Replace the raw description/expected JSON default with the four business sections. Show **Prepare scenario**, **Run automatically**, **Step through**, and **Pause**. Keep Reset demo data, IDs, time scale, timeline count, raw expected JSON, and goal sentence inside Technical details.

Preserve the current reset warning and backend `NO_ACTIVE_GOAL` guardrail.

- [ ] **Step 4: Run Lab-home tests and lint**

Run:

```bash
pnpm --dir apps/web test -- scenario-copy.test.ts ScenarioCard.test.tsx
pnpm --dir apps/web lint -- src/components/lab/LabHome.tsx src/components/lab/ScenarioCard.tsx src/lib/scenario-copy.ts
```

Expected: PASS.

- [ ] **Step 5: Commit Task 7**

Commit: `feat(web): make scenario setup business readable`.

### Task 8: Make live scenario runs story-first

**Files:**
- Create: `apps/web/src/components/lab/BusinessStageRail.tsx`
- Create: `apps/web/src/components/lab/BusinessActivity.tsx`
- Create: `apps/web/src/components/lab/RunStory.tsx`
- Create: `apps/web/src/components/lab/RunStory.test.tsx`
- Modify: `apps/web/src/components/lab/RunView.tsx`
- Modify: `apps/web/src/lib/lab.ts`
- Modify: `apps/web/src/lib/api.ts`
- Modify: `apps/web/src/app/lab/runs/[id]/page.tsx`

**Interfaces:**
- Consumes: `useDecisions`, existing scenario-run polling, and the current `LabAggregate` including the uncommitted live DetectorRun feed.
- Produces: five-stage run narrative and aggregated business activity; existing technical panels remain collapsed.

- [ ] **Step 1: Write failing stage-derivation tests**

Add `businessStage(run, aggregate, decisions)` and assert:

```typescript
no artifacts -> "Business activity"
signal or decision exists -> "Situation found"
selected plan exists -> "Decision made"
successful action exists -> "Change live"
verification outcome exists -> "Result measured"
```

- [ ] **Step 2: Write failing activity aggregation tests**

Given six `order.created` events totaling 26 Hair Oil units plus one `inventory.adjusted` event of `-8` with reason `damaged_shipment`, assert:

```text
Customers purchased 26 units of Silk Finish Hair Oil in 12 minutes.
8 units were removed after a damaged shipment.
```

Individual raw events remain available only inside Technical details.

- [ ] **Step 3: Implement the stage rail and story layout**

Render the run in this order:

1. Business status sentence.
2. Active goal context.
3. Five-stage rail.
4. Current Business Story.
5. Aggregated Business activity.
6. Run controls.
7. Collapsed Technical details.

Reuse the exact `BusinessStory` payload from the Decisions API.

- [ ] **Step 4: Preserve all existing technical proof**

Move current Detector runs, Signals, Incidents, Model calls, Tool calls, Verifications, Injected raw events, and Trace references beneath one collapsed Technical details group. Preserve the existing user changes that poll live detector runs and collapse injected events.

- [ ] **Step 5: Add weekly-autopilot chapter grouping**

Group activity by `virtual_day`; label day boundaries “Day 1” through “Day 7.” Surface Adjusting strategy and Change reversed stories in their day, then show the final goal report when the run completes.

- [ ] **Step 6: Run Lab tests and build**

Run:

```bash
pnpm --dir apps/web test -- RunStory.test.tsx
pnpm --dir apps/web build
```

Expected: PASS.

- [ ] **Step 7: Commit only Task 8 hunks**

Because `RunView.tsx`, `lab.ts`, and `api.ts` contain pre-existing user changes, stage only the story-first hunks and new files. Commit: `feat(web): tell the live scenario story`.

### Task 9: Add storefront proof links and finish Technical details

**Files:**
- Modify: `services/commerce_api/margvia_commerce/domain/narrative_service.py`
- Modify: `services/commerce_api/tests/test_narrative_service.py`
- Modify: `apps/web/src/components/narrative/BusinessStoryView.tsx`
- Modify: `apps/web/src/components/narrative/TechnicalDetails.tsx`
- Modify: `apps/web/src/components/narrative/BusinessStoryView.test.tsx`
- Modify: `apps/web/src/components/storefront/StorefrontHome.tsx`

**Interfaces:**
- Consumes: selected action entity and before/after state.
- Produces: `storefront_url` and a business-readable before/after proof link; no production shopper technical copy.

- [ ] **Step 1: Write failing proof-link tests**

For a product action, assert `storefront_url == "/products/prod_hair_oil"` when a product route exists, otherwise `/`. For a bundle/storefront-order action, assert `/`. In React, assert “View the change on the storefront” links to that URL.

- [ ] **Step 2: Implement URL projection and link rendering**

Resolve product IDs from SKU/action parameters. Show the link only after a successful action. Keep the production Storefront free of decision, detector, or model copy.

- [ ] **Step 3: Complete Technical details sections**

Ensure the disclosure includes Evidence, Alternatives, Policy checks, Actions, Verification, Model usage, Raw events, and Cloud Trace. Reuse existing console/lab technical components; do not duplicate their data transformations.

- [ ] **Step 4: Run focused tests and build**

Run:

```bash
uv run pytest services/commerce_api/tests/test_narrative_service.py -q
pnpm --dir apps/web test -- BusinessStoryView.test.tsx
pnpm --dir apps/web build
```

Expected: PASS.

- [ ] **Step 5: Commit Task 9**

Commit: `feat: link decisions to visible storefront changes`.

### Task 10: Finish PRD, copy audit, accessibility, and end-to-end verification

**Files:**
- Modify: `Margvia_PRD_v2.0.md`
- Create: `apps/web/src/components/narrative/merchant-copy.test.tsx`
- Modify: `tests/e2e/test_scenarios.py`
- Modify: `README.md`
- Modify: `docs/demo-script.md`

**Interfaces:**
- Consumes: every previous task.
- Produces: final documented behavior and whole-system regression coverage.

- [ ] **Step 1: Complete PRD sections 22–25**

Specify Overview, Goal, Decisions, Scenario Lab, Storefront, Technical details, deterministic narrative generation, goal relevance, and acceptance criteria exactly as approved in the design spec.

- [ ] **Step 2: Add the forbidden-vocabulary merchant-view test**

Render the default Overview, Goal, Decisions, and Lab views and fail if visible text matches:

```typescript
const forbidden = [
  /DetectorRun/i,
  /signal_type/i,
  /workflow_run/i,
  /update_product_price/i,
  /inventory_plan_at_risk/i,
  /PRD \d/i,
  /\b(?:inc|sig|det|run|act)_[a-z0-9_]+\b/i,
];
```

Expand Technical details and assert representative technical strings become visible there.

- [ ] **Step 3: Extend e2e scenario assertions**

For all seven individual scenarios and `weekly_autopilot`, call the Decisions API and assert:

```python
assert story["goal_relevance"]["action_authorized"] is True
assert story["what_happened"]
assert story["business_impact"]
assert story["decision"]
assert story["actions"]
assert story["outcome"] or story["next_check"]
```

Also assert the operating summary uses the same `primary_story_id` and headline.

- [ ] **Step 4: Update README and demo script**

Replace the raw-pipeline-first demo language with the business story sequence, then direct evaluators to Technical details for proof.

- [ ] **Step 5: Run complete verification**

Run:

```bash
uv run pytest -q
uv run ruff check .
pnpm --dir apps/web test
pnpm --dir apps/web lint
pnpm --dir apps/web build
```

Expected: every command exits 0.

- [ ] **Step 6: Perform browser verification**

Start the local stack and inspect `/console`, `/console/goal`, `/console/decisions`, `/lab`, one individual live run, `weekly_autopilot`, and `/`. Verify desktop and narrow layouts, keyboard focus, collapsed Technical details, live updates, storefront proof links, and the no-goal/empty states.

- [ ] **Step 7: Commit Task 10**

```bash
git add Margvia_PRD_v2.0.md apps/web/src/components/narrative/merchant-copy.test.tsx tests/e2e/test_scenarios.py README.md docs/demo-script.md
git commit -m "docs: make merchant narrative the product contract"
```

### Task 11: Final diff audit and handoff

**Files:**
- Review only: all task-owned files.

**Interfaces:**
- Consumes: the complete implementation.
- Produces: verified handoff with no user-owned changes accidentally committed.

- [ ] **Step 1: Audit commits and working tree**

Run:

```bash
git status --short
git log --oneline --decorate -12
git diff HEAD~10..HEAD --check
```

Confirm `.superpowers/`, `evals/out/report.json`, and every pre-existing DetectorRun/Lab hunk were not accidentally staged unless explicitly integrated and attributed.

- [ ] **Step 2: Re-run risk-focused tests**

Run:

```bash
uv run pytest packages/detectors/tests services/commerce_api/tests tests/e2e/test_scenarios.py -q
pnpm --dir apps/web test
pnpm --dir apps/web build
```

Expected: every command exits 0.

- [ ] **Step 3: Compare implementation with the design acceptance criteria**

Check each of the ten acceptance criteria in the design spec and record the supporting test or browser observation in the final handoff.

- [ ] **Step 4: Commit any final task-owned correction and report remaining user changes**

Use a narrowly scoped commit message for an actual correction. If no correction is needed, create no empty commit. Report all remaining uncommitted user-owned files without modifying them.
