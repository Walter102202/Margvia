# Daily operations: goal-scoped marketing ledger, auditable strategic runs, morning brief

Date: 2026-08-30 · Status: approved in chat (Walter) · Delivery: three parallel PRs + one stitch PR

## 1. Problem (observed on a `weekly_autopilot` run, 2026-08-30)

1. **"Remaining marketing budget" reads "$93 used so far" the moment a goal is activated.** The
   figure is the store's lifetime campaign spend from the seed (`$45 + $30` on two campaigns that
   ended in July, `$18` on the one still running). The goal's `$300` cap — "spend no more than
   $300 on marketing *this week*" — is checked against that lifetime total everywhere
   (`signal_worker/state.py:344-352` sums every campaign; `dashboard_service.py:372`,
   `goal_summary_service.py:184`, `signal_worker/pipeline.py:348`, `agent_runtime/context.py:332`
   and `agent_runtime/verifier.py:791` read it).
2. **Strategic runs are invisible.** The `goal_activated` run and every `daily_review` run execute
   real plans (the activation run discounted `SKIN-SERUM-30` by 8%, which is the `−$17.93` lift the
   Console showed), but `GET /v1/decisions` and "What Margvia is handling" list *incidents* only
   (PRD §9.2 point 5: strategic runs are incident-less). The merchant sees the numbers move and no
   decision behind them.
3. **The daily review surfaces as one line that vanishes.** "Last review … — Margvia took a closer
   look" is derived client-side from `GET /v1/detector-runs` (500 most recent rows); with seven
   detectors per event the `daily_review_gate` rows fall out of the window by day 3.
4. **The Operating Brief is a template.** `narrative_service.py:1240-1290` composes "Your revenue
   goal is on track; Margvia is handling N situations: …" from open incidents. Nothing tells the
   merchant how the store is doing day by day, and the daily review — the one moment a model call
   for a merchant-facing summary would pay for itself — produces no text at all.

## 2. Decisions (taken with Walter)

- **Budget scope = spend incurred since activation, per campaign (option B).** The counter starts
  at `$0` when the goal is activated; each campaign contributes `max(0, spend_now −
  spend_at_activation)`. Campaigns that ended before activation contribute `$0`. Campaigns running
  at activation are **decided on by the activation plan**: kept ones are recorded as Margvia-decided
  spend, paused ones stop accruing.
- **Audit surface = click on the budget card** → inline ledger panel. Decisions is unchanged in
  shape; strategic runs simply appear there as decisions.
- **Morning brief = the daily review's merchant-facing output.** Written by the model at the end of
  the `daily_review` run, shown in the Operating Brief slot between **08:00 and 08:30 business
  time** with a **90-second real-time floor** (at 300× a business half hour is 6 s), then the
  deterministic brief returns. Written **every day, even when the PRD §9.3 gate suppresses
  planning** — one extra short call per day, a documented deviation from §9.3.
- Nothing here touches horizon, baseline revenue, simulation seeds or the policy rule set.

## 3. PR 1 — `feat/goal-marketing-ledger`

### 3.1 Domain — `packages/domain_models/margvia_domain/marketing_ledger.py` (new)

```python
def campaign_spend_baseline(campaigns: Iterable[dict]) -> dict[str, float]
    # {campaign_id: spend} for EVERY campaign doc present at activation, any status.

def goal_marketing_spend(goal: dict, campaigns: Iterable[dict]) -> float
    # Σ max(0, spend_now − baseline.get(campaign_id, 0.0)).
    # Goal without "marketing_spend_baseline" (activated before this change): fall back to
    # Σ spend_now (today's behaviour) — never raise.

class MarketingLedgerLine(BaseModel):
    campaign_id: str; name: str
    origin: Literal["inherited", "created_by_margvia"]      # started_at < activation ⇒ inherited
    status: str                                              # campaign doc status
    spend_at_activation: float; spend_now: float; spend_since_activation: float
    decision: LedgerDecision | None
    # LedgerDecision: kind ∈ {"kept_at_activation", "paused", "created"},
    #   action_id | None, workflow_run_id | None, incident_id | None

class MarketingLedger(BaseModel):
    goal_id: str; goal_version: int; baseline_missing: bool
    maximum_marketing_spend: float | None; spent: float; remaining: float | None
    lines: list[MarketingLedgerLine]                         # spend_since desc, then campaign_id

def build_marketing_ledger(goal, campaigns, actions, agent_runs) -> MarketingLedger
    # actions: tool_name ∈ {create_campaign, pause_campaign} attribute "created"/"paused"
    #   (action_id, workflow_run_id, incident_id from the action doc).
    # agent_runs: the SUCCESS run with trigger_type == "goal_activated" for this goal_id gives
    #   "kept_at_activation" its workflow_run_id for every inherited campaign still active after it.
```

Pure functions, no I/O, no clock. Unit tests: inherited/new/paused/ended/missing-baseline/
negative delta clamped to 0.

### 3.2 Signal worker

- `services/signal_worker/margvia_signals/ingest.py`, `GOAL_ACTIVATED` branch (next to
  `baseline_weekly_revenue`, ~line 185): write `goal_doc["marketing_spend_baseline"] =
  campaign_spend_baseline(source.campaigns)` **only if absent**, never overwritten.
- `pipeline.py:348` (`remaining_budget` handed to the gate): use `goal_marketing_spend`.
- The snapshot's `marketing_spend_total` stays as is (store lifetime figure; nothing else changes
  in `state.py`).

### 3.3 Readers switched to the goal-scoped figure (when a goal is active)

`dashboard_service.py:372` (`marketing_spend`, `remaining_budget`), `goal_summary_service.py:184`,
`agent_runtime/context.py:332` (`remaining_budget` → policy rule 2 and the planner's context
projection), `agent_runtime/verifier.py:791` (budget breach). Grep for every other reader of
`marketing_spend_total` outside `state.py` and switch it or justify in the PR why not.

### 3.4 API

`GET /v1/goals/{id}/marketing-ledger` (`routes/goals.py`) → `MarketingLedger` JSON; 404 unknown
goal. Add to `docs/reference.md` routes, `apps/web/src/lib/api.ts` (`useMarketingLedger`).

### 3.5 The activation plan decides on inherited campaigns

- `agents/action_planner.py` prompt: "Campaigns already running when the goal was activated count
  against the marketing budget from activation onward. On a `goal_activated` run evaluate each
  active campaign and either keep it (no step) or propose `pause_campaign`." The context already
  carries campaigns with `incremental_profit` (`context.py:266-285`); no schema change.
- `llm/fake.py`: on `goal_activated`, add a candidate plan pausing every active campaign with
  `incremental_profit < 0`; keep otherwise. Deterministic.
- `evals/planning/cases/`: one case with an unprofitable inherited campaign at activation → a
  `pause_campaign` candidate is proposed (strict keys per `evals/README.md`).

### 3.6 Web

- `components/console/ConsoleDashboard.tsx`: the budget `StatCard` becomes a button ("Where the
  budget went") toggling a new `components/console/MarketingLedgerPanel.tsx` under the cards.
  Rows = ledger lines: name, origin badge (*Running when the goal started* / *Created by Margvia*),
  status, spend since activation, decision text (*Kept running by Margvia at activation* / *Paused
  by Margvia* / *Created by Margvia*) linking to `/console/decisions/{incident_id}` when there is
  one, otherwise plain text (PR 4 adds run-level links). Empty state: "No marketing spend since the
  goal started."
- `lib/types.ts` (`MarketingLedger*`), `lib/console.ts` labels. Vitest: panel rendering + toggle;
  keep `ConsoleDashboard.test.tsx` green.

### 3.7 Scenario and tests

- `scenarios/weekly_autopilot/scenario.json`: notes and any `expect` entries assuming lifetime
  spend (`$45 + $30 + $185 = $260`) become goal-scoped (`$185 − $18 = $167` + whatever Margvia
  creates). `tests/test_scenarios.py` green.
- Tests: domain unit; ingest freeze; dashboard, summary, verifier, context, pipeline gate; route;
  web. `uv run python scripts/check.py` and `uv run python evals/runner.py` green.

### 3.8 Do not touch (owned by PR 2 / PR 3)

`narrative_service.py`, `trace_service.py`, `routes/decisions.py`, `DecisionsWorkspace.tsx`,
`OperatingSummary.tsx`, `runner.py` stage flow, `graph.py`, `agents/schemas.py`,
`ConsoleDashboard.tsx` outside the budget card block.

## 4. PR 2 — `feat/strategic-runs-visible`

### 4.1 Decisions include incident-less strategic runs

- `narrative_service.py`: `GET /v1/decisions` and `/v1/decisions/{id}` add one decision per
  `agent_runs` doc with `trigger_type ∈ {goal_activated, daily_review}` and status SUCCESS.
  `decision_id = workflow_run_id`; `kind ∈ {"goal_activation", "daily_review"}` (incidents keep
  `kind = "incident"`); `day_index` for daily reviews (from the run's gate facts / business day).
  Headline from the executed steps via the existing `_step_summary` / `_action_change` helpers —
  e.g. "Discounted Vitamin C Serum 8% and kept Skin Ritual VIP Preview running" — or "Reviewed the
  store; no changes needed" for `NO_ACTION` / no executed plan. Merchant status from the run's
  verification: pending → *Measuring results*, `CONFIRMED` → the confirmed vocabulary,
  `HARMFUL`/`POLICY_BREACH` → the reverted vocabulary. **Reuse `_MERCHANT_STATUS` wording; do not
  add an `IncidentStatus`** (strategic runs have no incident state machine).
- Detail view: the planner hypothesis, alternatives not selected, verification read, and the gate
  facts for daily reviews (realized vs pace, remaining budget, opportunities, revisited incidents)
  in the technical evidence.
- `routes/decisions.py`: `run_*` ids resolve; `trace_service` builds a trace for a run without an
  incident (check what "incident-less verifications" already produce; extend `STAGE_ORDER` only if
  a stage is genuinely missing and update `tests/test_registry_sync.py` accordingly).
- Story buckets / `_UNRESOLVED_INCIDENT_STATUSES`: a strategic decision whose verification is
  pending counts as "measuring", never as an "open situation" in the brief.

### 4.2 Dashboard: `last_daily_review`

`GET /v1/dashboard` gains `last_daily_review`: the latest `daily_review_gate` detector run for the
store, **queried by `detector_name`** (not the 500-row list): `{evaluated_at, decision,
reason_code, gate: {realized_revenue, target_pace, underperforming, remaining_budget,
opportunities_count}, decision_id | null}` where `decision_id` is the `workflow_run_id` of the run
the gate triggered (null when suppressed).

### 4.3 Operating summary

Append one deterministic sentence to the headline payload of `/v1/operating-summary`: "Since
activation Margvia made N changes; latest: <headline of the most recent executed decision, any
kind>." `N` = executed plans across incident and strategic runs.

### 4.4 Web

- `DecisionsWorkspace.tsx`, `lib/types.ts` (`DecisionKind`, `day_index`), `lib/console.ts`
  labels/tones: kind chip ("Goal activation", "Daily review · Day 3"); same detail component.
- `ConsoleDashboard.tsx` "Last review" line reads `data.last_daily_review` (delete
  `latestDailyReviewGate` and the `useDetectorRuns` dependency there; keep `dailyReviewOutcome`),
  links to `/console/decisions/{decision_id}` when present.
- `OperatingSummary.tsx` renders the appended sentence if the payload shape needs it.

### 4.5 Tests / do not touch

Narrative tests for both kinds and both verification outcomes; dashboard test for
`last_daily_review`; web tests for the chip and the last-review line; registry sync.
Do not touch: `marketing_ledger.py`, `ingest.py`, `context.py`, `verifier.py`, `pipeline.py`,
`llm/fake.py` planner branch, `runner.py`, `graph.py`, the budget card block, `GoalWorkbench.tsx`.

## 5. PR 3 — `feat/morning-brief`

### 5.1 Runtime stage `MorningBriefWriter`

- `agents/morning_brief.py` (an ADK `LlmAgent` spec like `verifier_summary.py`) + `MorningBrief`
  in `agents/schemas.py`: `headline` (≤ 120 chars), `paragraphs` (2–4 strings, ≤ 320 chars each),
  `mentions` (entity ids referenced; the deterministic validator rejects ids absent from the
  context — no hallucinated products or campaigns). Exactly one repair retry, then the brief is
  `FAILED_SCHEMA` and **the run's decision is unaffected** (the brief is prose; it never gates
  anything).
- Input = structured context only: goal text + day index + business date; gate facts (realized vs
  pace, underperforming flag, remaining budget — read from the snapshot's lifetime figure until
  PR 4 switches it to the ledger); yesterday's decisions with verification outcomes (any trigger
  type); open incidents; top opportunities; stockout risks.
- `runner.py`: on a `daily_review` trigger run the planning stages only when
  `gate_decision == "TRIGGERED"`; run the writer **always**, after the decision. Persist
  `daily_briefs/{brief_id}`: `goal_id, goal_version, store_id, business_date (YYYY-MM-DD, business
  clock), day_index, generated_business_at, generated_at (real clock), workflow_run_id, headline,
  paragraphs, mentions, model_call_id, status`. Idempotent per `(goal_id, business_date)`.
  `RunRecorder` prices the call like every other.
- `signal_worker/ingest.py` `DAILY_REVIEW_DUE` branch: publish the `daily_review` trigger **for
  both gate outcomes**, carrying `gate_decision` and the gate facts; the persisted
  `daily_review_gate` detector run is unchanged. Document the deviation in `docs/reference.md`
  (daily review section) — "§9.3 gates planning, not the brief".
- `llm/fake.py`: deterministic brief from the context (headline = pace sentence; paragraphs from
  counts and the latest decision).
- `evals/morning_brief/` suite (≥ 3 cases: on pace / behind pace / budget nearly exhausted) scoring
  schema validity, `mentions ⊆ context`, and that the headline states the pace direction — never
  prose similarity. Register in `evals/runner.py`.

### 5.2 Commerce API

- `GET /v1/goals/{id}/briefs` (newest first) and `GET /v1/goals/{id}/briefs/{business_date}`.
- `GET /v1/dashboard` gains `morning_brief` (`{brief_id, day_index, business_date, headline,
  paragraphs, visible_until}` | null) and `todays_brief_id` (string | null). Visibility, computed
  in `dashboard_service.py` on the business clock (`compute_business_clock`): the brief for the
  current business date is visible while `business_now ∈ [08:00, 08:30)` of that date **or** less
  than 90 real seconds have passed since the window opened in real time. Scenario Lab days start at
  `virtual_start`, not midnight — compute 08:00 on the business clock, never assume UTC midnight.
  Without a scenario run (1×) the floor is irrelevant.

### 5.3 Web

- `ConsoleDashboard.tsx` brief slot: when `data.morning_brief` is set render a new
  `components/console/MorningBriefCard.tsx` ("MORNING BRIEF · DAY N", headline, paragraphs) in
  place of `OperatingSummary`; otherwise the existing brief plus a small link "Read today's morning
  brief" (when `todays_brief_id`) to the Goal tab section.
- Goal tab (`app/console/goal`, `GoalWorkbench.tsx`): "Morning briefs" section — every brief of
  the goal (day, date, headline, paragraphs, run id) — the audit trail.
- `lib/types.ts`, `lib/api.ts` (`useMorningBriefs`), tests for both states of the slot.

### 5.4 Do not touch

`marketing_ledger.py`, the decisions listing in `narrative_service.py`, `DecisionsWorkspace.tsx`,
the dashboard spend fields, the budget card block, `trace_service.py`.

## 6. PR 4 — `chore/daily-operations-stitch` (after the three merge)

1. Ledger lines `kept_at_activation` / `paused` link to `/console/decisions/{workflow_run_id}`.
2. The daily-review decision page shows that day's morning brief; the brief's budget facts come
   from `goal_marketing_spend` / the ledger.
3. The operating-summary sentence and the brief share one "latest change" helper.
4. `docs/reference.md`, `CLAUDE.md` fan-out checklists (new registries: decision kinds, the
   `morning_brief` stage, `daily_briefs` collection), PRD v3.2 notes.

## 7. Merge order and expected conflicts

All three branch from `origin/main` at `94699aa` and are developed in parallel. Merge PR 1 →
rebase PR 2 on main, resolve, merge → rebase PR 3, resolve, merge → PR 4. Known hotspots, all
different regions of the same files: `ConsoleDashboard.tsx` (budget card / last-review line /
brief slot), `dashboard_service.py` payload dict, `lib/types.ts`, `lib/api.ts`,
`docs/reference.md` route table. Each PR passes `uv run python scripts/check.py` and
`uv run python evals/runner.py` (fake backend, 100%) on its own before merge.

## 8. Acceptance (what the demo shows)

- Activate the goal: budget card reads `$0.00 used so far`; the activation decision appears in
  Decisions ("Goal activation") with the serum discount and the campaign kept.
- Day 1 sync raises the inherited campaign to `$60`: card reads `$42.00 used so far`; clicking it
  lists *Skin Ritual VIP Preview — running when the goal started — kept by Margvia at activation —
  $42.00*.
- Each simulated morning the Operating Brief slot shows the model-written brief for ≥ 90 s, then
  the deterministic brief returns with "Read today's morning brief"; every brief is on the Goal
  tab and on its "Daily review · Day N" decision.
- "Last review" never disappears again.
