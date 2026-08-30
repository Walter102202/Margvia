# Scenario intraday Poisson design

## Context

Scenario events currently use small authored `at_offset_s` values. The scenario
engine correctly persists `occurred_at = virtual_start + day + at_offset_s`, so
the Lab shows most activity inside the first 35–77 minutes of each simulated
day even while the business clock continues through the afternoon. The existing
`fix/scenario-intraday-spread` branch proves that anchoring a run at midnight and
spreading the offsets produces truthful clock times, but its first global
re-stamp moved narrative-critical events as well as commerce flow. That changed
detector windows, verification outcomes, and the weekly rollback experiment;
9 of the 201 scenario e2e cases fail on the branch.

The correction applies to all eight committed scenarios. Commerce flow should
look like a real online shop between 08:00 and 02:00 UTC, while the number and
identity of committed events remain fixed. Daily-review scheduling is explicitly
outside this work because it is being changed separately.

## Goals

- Distribute orders, sessions, and checkouts across 08:00–02:00 UTC with a
  deterministic non-homogeneous Poisson arrival profile.
- Preserve every authored event, its payload, causal identity, and relative
  order inside its named flow.
- Keep operational anchors such as inventory adjustments, cost changes, and
  campaign syncs at deliberately authored times.
- Preserve the intended detector, plan, verification, rollback, and final-week
  outcomes under the real business clock.
- Keep live purchases and perturbations visible and effective at every business
  hour so a merchant can deliberately stress a running simulation.
- Keep activity after midnight attached to its authored scenario day on the Lab
  grid and causal journal.
- Make the committed JSON reproducible and drift-checkable from one generator.

## Non-goals

- Do not change `goal.daily_review_due`, `advance_day`, the dashboard's next
  review calculation, review gates, review wording, or review tests beyond
  resolving incidental merge conflicts.
- Do not change detector thresholds, materiality, cooldowns, verification-window
  mappings, policy rules, or time-scale behavior.
- Do not generate or delete scenario events. Poisson controls arrival instants,
  not the scenario's authored event count or business payloads.
- Do not synthesize display-only timestamps. Persisted business time remains the
  source of truth.
- Do not enforce store opening hours. The 08:00–02:00 profile controls only the
  committed scenario generator; it is not validation on commerce ingestion.

## Generated flow versus live activity

The intraday profile answers only "when should the scenario's pre-authored
background events arrive?" It does not answer "when is the store allowed to
trade?" These paths remain business-clock-stamped and available at every hour:

- a product-detail purchase from the storefront;
- a sandbox perturbation that synthesizes purchases or other raw events;
- a direct commerce API order, session, or checkout;
- an agent/tool effect that produces a commerce event.

For example, if a running simulation's business clock reads 04:00, a storefront
purchase is accepted immediately and persists with `occurred_at` at 04:00. It
is not rejected, delayed, clamped, or re-stamped into the 08:00–02:00 profile.
It appears in the run's event list, the current simulated day's Business
activity, and the causal journal; it traverses the ordinary signal pipeline and
contributes to detector thresholds. Repeated purchases or a sandbox burst at
04:00 can therefore create a material signal and incident exactly as they can
at 14:00. Only timeline entries carrying `arrival_profile` are compiled through
Poisson.

`GET /v1/scenarios/runs/{run_id}/events` includes every supported live commerce
event whose business timestamp falls inside the run interval, not only committed
timeline ids and product-detail purchases. The read remains store-scoped,
time-bounded, deduplicated by `event_id`, and side-effect free. Seed history ends
before `virtual_start`, so it does not leak into the run. Unsupported technical
events may remain in the causal journal without being rendered as Business
activity.

## Arrival model

### Conditional non-homogeneous Poisson process

Each arrival profile has a fixed authored count `N` and a piecewise-constant
hourly rate vector over a bounded business-time window. Independent Poisson
counts conditioned on their total being `N` follow a multinomial distribution.
The generator therefore:

1. normalizes the applicable hourly rates;
2. draws per-hour counts with `rng.multinomial(N, probabilities)`;
3. draws each arrival uniformly within its assigned hour and profile bounds;
4. sorts the resulting offsets and assigns them to events in authored order.

This is the exact conditional arrival-time law for a piecewise-constant
non-homogeneous Poisson process. Conditioning is required: drawing an
unconditional Poisson count could add or remove raw events and invalidate the
scenario's detector arithmetic.

The existing private `_poisson_from_uniforms` helper in forecasting is not
called directly because it samples counts for stockout paths rather than event
instants. The new arrival helper lives beside it in the pure forecasting package
and uses the same NumPy-only, seed-deterministic discipline.

### Public helper

Add `margvia_forecasting.arrivals.conditional_poisson_arrival_offsets`:

```python
def conditional_poisson_arrival_offsets(
    count: int,
    *,
    start_offset_s: int,
    end_offset_s: int,
    hourly_rates: Sequence[float],
    seed: int,
) -> list[int]:
    ...
```

The helper rejects negative counts, empty profiles, negative or non-finite rates, a non-positive total rate,
misaligned rate-vector lengths, and windows where
`end_offset_s <= start_offset_s`. It returns exactly `count` ascending integer offsets in
`[start_offset_s, end_offset_s)`. A zero count returns an empty list.

Seeds derive from SHA-256 of
`scenario_id:arrival_profile_id:profile_version`, truncated to an unsigned
64-bit integer. A profile-version constant makes an intentional future change
to the distribution explicit rather than silently rewriting every fixture.

## Scenario schema and compiler

`ScenarioDefinition` gains a closed `arrival_profiles` mapping. Each profile
contains:

```json
{
  "day": 2,
  "start_offset_s": 32400,
  "end_offset_s": 50400,
  "hourly_rates": [3, 4, 5, 6]
}
```

`TimelineEntry` gains optional `arrival_profile`. Every `/v1/orders`,
`/v1/sessions`, and `/v1/checkouts` entry in committed scenarios must reference
one profile. The profile's `day` must equal the entry's authored `day`.
Inventory, cost, campaign, `advance_day`, and `expect` entries must not reference
an arrival profile and retain explicit offsets.

`scenarios/intraday.py` becomes the compiler for this metadata:

- group entries by `arrival_profile`;
- call `conditional_poisson_arrival_offsets` once per profile;
- assign offsets without changing payloads or cross-profile list order;
- sort the final timeline by absolute virtual offset, stably on original index;
- preserve fixed operational anchors;
- support `--check` to fail on committed drift.

The compiler validates that profile windows do not cross an incompatible fixed
anchor and that generated offsets remain globally monotonic. Invalid schedule
metadata fails with the scenario id and profile id; it never silently clips or
reorders a business beat.

## Scenario-day attribution

The run remains anchored at 00:00 UTC so offsets render as true UTC times of
day. Daily reviews and `advance_day` remain untouched.

An arrival may use an `at_offset_s` between 86,400 and 93,600, representing
00:00–02:00 after midnight while still belonging to its authored trading day.
When the scenario engine injects any timeline event, it adds these server-owned
fields to the existing `source_context` envelope:

```json
{
  "scenario": true,
  "scenario_id": "weekly_autopilot",
  "scenario_run_id": "scn_...",
  "scenario_day": 5
}
```

`scenario_day` is one-based and derives from the timeline entry's authored
`day`, never from its timestamp. User-supplied context cannot override these
server-owned keys. Detectors continue to read the event payload and
`occurred_at`; the attribution changes only scenario read models.

The Lab activity aggregate prefers `source_context.scenario_day` when assigning
day cards and propagates that explicit day through individual facts and the
order/session/checkout aggregates. The causal-feed service uses the same value
for the root event's cycle day. Non-scenario events, sandbox injections, and
storefront purchases continue to bucket from business time. Daily-review rows
continue to use their existing `payload.virtual_day` rule.

## Authored intraday phases

The common hourly curve is low in the morning, rises through lunch, peaks from
18:00–22:00, and tapers to 02:00. Profiles narrow that curve to the phase the
scenario needs:

| Scenario | Poisson flows | Fixed anchors and required ordering |
| --- | --- | --- |
| `inventory_risk` | Six demand-spike orders during the daytime | Damaged-stock adjustment after the burst; leave the configured six-hour verification window before the scenario closes |
| `conversion_drop` | Low-intent traffic and recovery traffic in separate profiles | Recovery begins only after the trigger/action buffer and supplies the 100-session observation before its read |
| `margin_risk` | Three margin-destructive sales waves and one healthy-margin recovery flow | Cost changes and campaign sync stay fixed; the complete recovery flow precedes the horizon-bounded margin read |
| `campaign_failure` | None required | Healthy metrics sync, failed metrics sync, and six-hour observation remain explicit anchors |
| `bundle_opportunity` | Shampoo/conditioner co-purchases across the trading day | The final co-purchase remains the trigger boundary; subsequent observation remains after it |
| `overstock` | Background orders and sell-through orders in separate profiles | Warehouse recount stays fixed; sell-through starts after the selected action can be live |
| `checkout_friction` | Problem checkouts and recovery checkouts in separate profiles | Recovery is separated from the trigger and fills the mapped 50-session observation window |
| `weekly_autopilot` | Independent profiles per day and narrative phase | Inventory shock, campaign syncs, review entries, verification boundaries, rollback, post-rollback read, and recovery remain fixed or separated by explicit buffers |

The implementation calibrates the exact phase bounds against persisted
`business_scheduled_for` and `business_due_at` evidence from the e2e run. It
changes fixture timings, not production verification rules. A real-model buffer
of at least two virtual hours separates a material trigger from any flow meant
to measure its action, matching the shipped 300x clock's bounded model latency.

## Repairing the current branch failures

- Recompute the inventory and bundle deterministic trigger observations from
  the final business-time windows; retain authored quantities and adjust phase
  placement until the documented arithmetic is true.
- Move the full margin recovery profile before the bounded verification read so
  `margin_risk` resolves instead of reaching `POLICY_BREACH`/`FAILED`.
- Re-author the weekly harmful, rollback, post-rollback, environment-recovery,
  and repeated-reorder phases around their persisted due times so both natural
  experiments occur with the intended attribution.
- Move the hostile-order e2e injection from the obsolete 700-second offset into
  the inventory scenario's demand profile without changing the security claim.
- Update expected numeric fixtures only after the scenario again proves the
  same business outcome; do not weaken thresholds or assertion tolerances to
  make a changed story pass.

## Testing and acceptance

Add focused tests for the arrival helper: zero count, exact count, bounds,
ordering, deterministic seed, different-profile seed separation, invalid
inputs, and a fixed-seed hourly allocation. No probabilistic tolerance test is
needed; exact seeded output is higher signal.

Scenario structure tests assert:

- every flow event references a valid same-day profile;
- fixed operational anchors reference none;
- generated offsets match the committed JSON (`--check`);
- all flow offsets lie between 08:00 and 02:00;
- events after midnight retain their authored `scenario_day` in persisted
  `source_context`;
- the web activity grid and causal feed prefer that authored day;
- a storefront purchase injected while business time is 04:00 persists at
  04:00, appears in the run event list and current day card, and is neither
  rejected nor moved into an arrival profile;
- repeated 04:00 purchases contribute to the same detector state as scheduled
  purchases and can cross a material trigger;
- daily-review behavior is unchanged.

Acceptance requires:

1. the focused forecasting, clock, scenario-engine, scenario-definition, web,
   and causal-feed tests pass;
2. all 201 scenario e2e cases pass, including the margin terminal state and both
   weekly rollback-attribution experiments;
3. `uv run python scenarios/intraday.py --check` reports no drift;
4. `uv run python evals/runner.py` remains 100% green because scenario timing
   must not alter agent contracts;
5. `uv run python scripts/check.py` exits successfully.

## Integration sequence

Bring current `main` into `fix/scenario-intraday-spread` first; the reviewed
merge is conflict-free. Implement the arrival primitive and tests, then schema
and compiler, then scenario-day attribution/read models, and finally re-author
the eight timelines one scenario at a time. Each scenario must regain its e2e
contract before moving to the next; `weekly_autopilot` is last because it
depends on all seven detector stories and the rollback experiment.
