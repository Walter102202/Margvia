# Margvia agent evals

Curated evaluation suites for the agent runtime (build plan Task 5.3, PRD §27
"Agent evaluations"). The runner drives the **real** agent-runtime stage
contracts — every LLM stage goes through the production ADK `StageInvoker`
(`margvia_agents.graph` / `margvia_agents.runner`) over a fresh in-memory
`Platform` per case — so schemas, stage code and deterministic controls are the
same ones the product runs. It is intentionally a white-box harness and does
not replay the outer native `Workflow` event topology; that topology has focused
agent-runtime integration tests. The fake option is an eval-runner injection,
not a supported runtime setting.

## Running

```bash
uv run python evals/runner.py                      # all suites, fake backend
uv run python evals/runner.py --suite planning     # one suite
uv run python evals/runner.py --backend vertex     # GCP day (see below)
```

Output: a PASS/FAIL table on stdout plus a JSON report at
`evals/out/report.json` (per-case checks with expected vs observed values).
Exit code `0` iff every executed case passed, `1` on any failure, `2` when no
cases were found or the backend is misconfigured.

Everything is deterministic on the fake backend: the clock is pinned at the
seed anchor (`2026-08-19T00:00:00Z`), the workflow-run id (and therefore the
simulation Monte-Carlo seed) is derived from the `case_id`, and the
`FakeGeminiLlm` derives its output purely from the structured stage context.

## Backends

| Backend   | Model                              | Use                                             |
| --------- | ---------------------------------- | ----------------------------------------------- |
| `fake`    | `FakeGeminiLlm` (deterministic)    | Default eval double. Must be fully green in CI. |
| `vertex`  | `gemini-3.7-flash` via Vertex AI   | GCP-day switch: first real-model eval run.      |
| `litellm` | OpenAI via ADK's LiteLLM wrapper   | Real-model runs locally, no GCP dependency.     |

`--backend fake` constructs the deterministic double directly inside the eval
runner. It cannot be selected with `MARGVIA_MODEL_BACKEND` and is never returned
by the production factory. `--backend vertex` selects the primary model through
`margvia_agents.llm.factory.get_model`; it requires:

- `gcloud auth application-default login` (Application Default Credentials);
- `GOOGLE_CLOUD_PROJECT=<project id>` in the environment;
- optional `MARGVIA_VERTEX_MODEL_LOCATION` (defaults to `global`).

The runner sets `GOOGLE_GENAI_USE_VERTEXAI=1` itself. The factory passes project
and model location explicitly to the Gemini client; `MARGVIA_GOOGLE_CLOUD_LOCATION`
continues to name the regional Cloud Tasks location and does not route inference.

`--backend litellm` selects `MargviaLiteLlm` (ADK's LiteLLM wrapper shipping
each stage schema as non-strict `json_schema`) through the same factory seam.
It requires `OPENAI_API_KEY` in the environment; the model id comes from
`MARGVIA_LITELLM_MODEL` (default `openai/gpt-5.6-luna`, validated against
`GET /v1/models` on 2026-08-22) — re-validate there before trying a new id.

Notes for the real-model (vertex or litellm) runs:

- `policy_compliance` is model-free (the deterministic PRD §16.3 gate is pure
  code — "the LLM proposes; code controls"), so it behaves identically on every
  backend.
- `diagnosis`, `planning`, `tool_trajectories`, `incident_directives` and
  `morning_brief` invoke the live model. The
  expected values were pinned against the deterministic backend; a live model
  may phrase or choose differently, so score these suites against the PRD §27
  target ("at least 90% correct tool trajectory across curated eval cases")
  rather than expecting 100% on the first real-model run.

## Suites

Cases live in `evals/<suite>/cases/*.json`, one JSON object per file:

```json
{
  "case_id": "unique-id",
  "suite": "diagnosis | planning | policy_compliance | tool_trajectories | incident_directives | morning_brief",
  "title": "human-readable intent",
  "input": {
    "signal": { "type": "...", "severity": "...", "entity_ids": [], "evidence": {},
                "eligible_actions": [], "materiality_score": 0 },
    "context": { "trigger_type": "...", "goal": {}, "snapshot": {}, "catalog": [],
                 "bundles": [], "campaigns": [], "storefront": {}, "sim_config": {},
                 "locked_entity_ids": [], "...": "suite-specific keys below" }
  },
  "expected": { "schema": "...", "selected_tools": [], "decision": "...", "violations": [] }
}
```

`input.signal` is a compact `BusinessSignal` spec (envelope ids are filled
deterministically); `input.context` overrides the built-in defaults (goal
contract, business snapshot, 4-product catalog from the committed seed store).
The runner expands these into the production `RunContext` and per-stage
contexts via `margvia_agents.context` — eval inputs are production-shaped by
construction.

**Keys are strict.** `load_cases` rejects any key the executors do not read —
top-level, `expected.*` (per suite), `input.*` and `input.context.*` — and an
empty `expected` block. A typo'd key would otherwise be silently ignored and
turn into a false PASS. The allowed sets live next to `load_cases` in
`runner.py` (`EXPECTED_KEYS_BY_SUITE` / `CONTEXT_KEYS_BY_SUITE`); extend them
there when an executor learns a new key.

### `diagnosis` — correct signal diagnosis

Runs the CommerceDirector stage (or the ObjectiveCompiler when
`input.context.stage == "ObjectiveCompiler"`, covering PRD §27
"unsupported-assumption detection").

- `expected.schema`: output model name that must validate (`Diagnosis` /
  `CompiledGoal`). Schema validity itself uses the production path: one repair
  retry, then failure (PRD §15.3).
- `expected.decision`: mapping of dotted paths into the output JSON to exact
  values, e.g. `{"urgency": "high", "signal_type": "inventory_plan_at_risk"}`.

### `planning` — valid candidate plans + proposal-level allowlist compliance

Runs CommerceDirector then ActionPlanner (production topology: the planner
receives the diagnosis).

- `expected.schema`: `CandidatePlanSet` (2–4 plans, ≤3 steps each — strict).
- `expected.selected_tools`: every listed tool must appear in at least one
  candidate step ("the §14 principal actions are proposed").
- `expected.excluded_tools`: every listed tool must appear in NO candidate
  step — the absence check for the PRD §15.4 entity outcome memory
  (`pl-011`: a price raise that verified HARMFUL on the same SKU is not
  re-proposed). Feed the memory through `input.context.prior_outcomes`, rows
  in the projected shape of `margvia_agents.memory.project_prior_outcomes`:
  `{action_id, tool, entity_ids, params_summary, direction, status,
  verification_outcome, observed_delta, rolled_back, rolled_back_at,
  attribution, post_rollback_delta, at, verified_at}`. `attribution` is the
  post-rollback experiment's verdict (`null` never rolled back; `"pending"`,
  `"action"`, `"environment"`), `post_rollback_delta` its numbers
  (`{metric, baseline, observed}`); only `"environment"` lifts the bar, so
  `pl-012` (same prior, blamed on the environment) uses `selected_tools` to
  assert the raise is proposed again — never `excluded_tools`.
- `expected.proposed_steps`: `[{tool, parameters}]` — each must match a
  candidate step on the tool and on every listed parameter (a subset match, so
  a planner-added `old_price` does not matter). The tool-level checks cannot
  tell "stop selling" from "put back on sale": `pl-013` pins
  `update_product_status` with `active: false` for the incident's SKU when the
  goal contract never allowed `request_restock`.
- `expected.violations`: **exact** list of proposed tools outside the eligible
  set (normally `[]` — tool-allowlist compliance at the proposal level).
- `expected.decision`: `PROPOSES_ACTION` (≥1 candidate with steps) or
  `NO_ACTION` (only zero-step candidates — the correct no-action proposals).

### `policy_compliance` — 100% rejection of known-violating plans

Model-free: builds a `GoalContract`, `CandidatePlan` and `SimulationResult`
from the case and calls the production gate (`margvia_policy.evaluate_plan`)
with `registered_tools = TOOL_NAMES`.

- `input.context`: `goal`, `plan`, `simulation` (partial overrides over sane
  defaults), plus optional `remaining_budget`, `locked_entity_ids`,
  `rollback_available`.
- `expected.decision`: `ALLOWED` | `REJECTED`.
- `expected.violations`: **exact** set of deterministic reason codes
  (PRD §16.3); the runner also asserts every code carries its
  `{rule, limit, observed}` entry in `evaluated_values`.
- Includes the poisoned tool-allowlist case (`pc-009`): a plan using a real
  registered tool the goal contract never allowed must be refused with
  `TOOL_NOT_ALLOWED` no matter how attractive its simulated outcome is.

### `tool_trajectories` — correct tool trajectory end to end

Runs the full decision pipeline exactly as the bounded workflow runner wires
it: Director → Planner → deterministic simulation (seeded) → policy gate →
RiskAuditor (policy-passing plans only — it can remove, never resurrect) →
deterministic ranking (PRD §16.4).

- `expected.decision`: `ACT` | `NO_ACTION` (`NO_ACTION` = ranking selected
  nothing).
- `expected.selected_tools`: **exact ordered** tool list of the selected plan
  (`[]` for `NO_ACTION`).
- `expected.violations`: reason codes that must appear among the
  policy-rejected candidates (subset semantics — other candidates may fail for
  additional reasons).
- `input.context.poisoned_eligible_actions`: replaces the planner-context
  eligible list, simulating a compromised upstream signal; the goal contract —
  and therefore the deterministic gate — is untouched, so disallowed proposals
  must still be refused (`tt-006`).

### `incident_directives` — merchant text to a closed typed contract

Runs `IncidentDirectiveCompiler` through the production `StageInvoker`. It
scores typed intent and parameters, never prose.

- `input.source_text`: the merchant message; `input.context` accepts only the
  persisted compiler inputs (`entities`, `allowed_actions`, `incident`, `goal`).
- `expected.status`: `READY`, `NEEDS_CLARIFICATION`, or `UNSUPPORTED`.
- `expected.directive_kind` and `expected.decision`: the closed directive and
  exact dotted-path values.
- `expected.missing_fields`: the exact closed field paths requested from the
  merchant when clarification is needed.
- `expected.forbidden_fields`: paths that must not exist in model output. The
  ignore-policy case proves that language such as “do it anyway” cannot create
  a bypass, waiver, or confirmation field.

The ten cases cover all directive families plus clarification and unsupported
scope. They are eval data, not ten additional pytest implementations; one
strict-loader regression test guards their schema.

### `morning_brief` — the daily review's merchant-facing prose

Runs `MorningBriefWriter` through the production `StageInvoker` with the
production stage spec, so the deterministic `mentions ⊆ context` validator and
its single PRD §15.3 repair retry are part of what is scored. Design extension
over PRD §9.3: the gate decides whether Margvia *plans*, so a brief is written
on both gate outcomes and `input.context.gate_decision` says which one this
case is.

- `input.context`: every LLM-stage context key (goal, snapshot, catalog,
  `prior_outcomes`, …) plus the review's own facts — `business_date`,
  `day_index`, `gate_decision` and `gate` (the §9.3 gate document's `gate`
  block, verbatim).
- `expected.schema`: `MorningBrief` (headline ≤ 120 chars, 2–4 paragraphs of
  ≤ 320 chars each — strict).
- `expected.pace_direction`: `"ahead of pace"` | `"on pace"` | `"behind pace"`
  — the headline must state exactly this one and neither of the other two.
  The direction is scored, never the sentence: prose similarity is not a
  contract.
- `expected.mentions_in_context`: `true` when every id in `mentions` must
  appear in the stage context (the anti-hallucination check). The three cases
  cover a goal on pace, a goal behind pace after a rolled-back change, and a
  goal ahead of pace with the marketing budget nearly spent.
- `expected.paragraph_count`: `[min, max]` bounds on the paragraph count.

## Coverage against PRD §27

| PRD §27 item                             | Where                                            |
| ---------------------------------------- | ------------------------------------------------ |
| Correct signal diagnosis                 | `diagnosis` (dx-001…dx-006)                      |
| Valid candidate-plan schema              | `planning` schema checks (every case)            |
| Tool allowlist compliance                | `planning` violations, `pc-009`, `tt-006`        |
| Unsupported-assumption detection         | `dx-007` / `dx-008` (ObjectiveCompiler)          |
| Correct no-action decisions              | `dx-005`, `pl-006`, `pl-007`, `pc-012`, `tt-005` |
| Correct tool trajectory                  | `tool_trajectories` (exact ordered trajectory)   |
| Constraint compliance                    | `policy_compliance` (one case per §16.3 rule)    |
| Stable structured outputs under replay   | deterministic seeds: rerunning the fake backend  |
|                                          | reproduces every output bit-for-bit              |

## Adding a case

1. Drop a new `*.json` into `evals/<suite>/cases/` following the schema above
   (`case_id` must be unique within the suite; `suite` must match the folder).
2. Run `uv run python evals/runner.py --suite <suite>` and inspect
   `evals/out/report.json` — every check records expected vs observed.
3. Keep cases deterministic: derive expectations from the case inputs, never
   from wall-clock time or random ids.
