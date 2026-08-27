# Merchant intervention protocol — design

**Date:** 2026-08-23

**Status:** approved in design review; implementation has not started

**Base:** main at 32f868e, including PR #36 (distinct NO_ACTION incident outcome)

**Delivery branch:** docs/merchant-intervention-design

## Executive decision

Margvia will expose an incident-scoped natural-language intervention channel. It is
not a general chatbot and it is not a second path to the Tool Gateway. A merchant
message is compiled into one member of a closed directive union, validated by
deterministic code, persisted as a first-class causal artifact, and dispatched only
through an allowed domain path.

The product story this design exists to make real is:

> Margvia stops, explains exactly why, understands a human instruction, refuses to
> skip policy, versions the contract with confirmation when necessary, reevaluates,
> and resumes a verifiable operation.

The first adapter is a thread inside the Decisions workspace. The domain protocol is
channel-independent so one external merchant channel can be added later without
changing directive, policy, incident, or audit semantics.

## Observed failure

In a real-model run on 2026-08-23, incident inc_567420f5cb87 detected a 97% stockout
probability for Silk Finish Hair Oil with $320 of revenue at risk. The agent requested
eight replenishment units, verification returned UNDERPERFORMING, and the follow-up run
selected NO_ACTION. The Console sent the merchant to a detail page but offered no way
to disagree, provide corrected parameters, accept the residual risk, change a
constraint, or ask Margvia to continue.

PR #36 fixed one truthfulness bug exposed by that run: deliberate NO_ACTION is now a
distinct terminal outcome and no longer masquerades as POLICY_BLOCKED. It did not add
the missing recovery path. This design treats NO_ACTION as settled for autonomous
processing while still allowing a merchant to initiate an explicit intervention.

## Product and hackathon goals

1. Close the dead end after POLICY_BLOCKED, recoverable FAILED, or a merchant-disputed
   NO_ACTION.
2. Convert natural language into a small typed directive contract; source text never
   reaches an executor.
3. Let a merchant select an exact one-step action while preserving simulation, the
   policy gate, Risk Auditor, typed execution, idempotency, rollback, and verification.
4. Let a merchant request one scoped replan without creating persistent hidden policy.
5. Let a merchant accept and close an incident without falsely marking its business
   condition resolved.
6. Make constraint and action-allowlist changes explicit GoalContract amendments,
   confirmed before activation and preserved as immutable contract revisions.
7. Keep the goal horizon and activation-time no-action baseline frozen across every
   amendment.
8. Reevaluate current state immediately after an amendment and use the new goal version
   for every later event and plan.
9. Reconstruct the full human-to-agent-to-action path from mandatory business-audit
   artifacts and stable causal identifiers.
10. Exercise the whole path on the fake backend and demonstrate the compiler on Gemini
    through Vertex AI.

This strengthens all three judging dimensions recorded in PRD section 3: a useful
human recovery loop, disciplined policy and causal architecture, and a visible
Cloud Run/Firestore/ADK/Cloud Tasks demo.

## Decision summary

| Design question | Decision |
| --- | --- |
| Closed directive set | EXECUTE_ACTION, REQUEST_REPLAN, ACCEPT_AND_CLOSE, REQUEST_EXPLANATION, and AMEND_GOAL_CONTRACT. Ambiguity/unsupported intent is a non-executable compiler outcome. |
| GoalContract relationship | Instructions are separate artifacts. Only a confirmed amendment creates version n+1 of the same goal. Horizon and baseline stay frozen. |
| Policy rejection | Persist exact reason codes and values, execute nothing, explain deterministically, and request another merchant decision. There is no exception/waiver path. |
| Causality | Request -> instruction -> compilation run -> operation/amendment -> plan/action/verification, with direct causation refs and the incident correlation/root IDs. |
| Merchant experience | One live thread per incident, artifact-backed processing states, no global chatbot or token theater. |
| Fake backend | A production IncidentDirectiveCompiler stage with fake generator, usage metadata, repair behavior, eval suite, and an end-to-end fake scenario. |
| States | Keep outcome in IncidentStatus and waiting in InterventionRequest. Add CLOSED_BY_MERCHANT; use merchant-only reopen transitions from POLICY_BLOCKED/NO_ACTION. |
| Who can start | The merchant may initiate from an incident; mutating directives remain state-gated and one-at-a-time. |
| Goal changes and new events | Confirmed revisions immediately reevaluate current state. Future events use the new version; old artifacts and the frozen baseline are not rewritten. |

## Authority and invariants

The following existing PRD rules remain authoritative:

- PRD section 7: the LLM proposes and code controls; tools are typed and bounded;
  human control and reversibility stay explicit; telemetry never changes a business
  decision.
- PRD sections 9.1 and 10: the merchant confirms a validated GoalContract before its
  boundaries become active.
- PRD sections 9.3–9.5: daily/reaction decisions and verification are bounded loops;
  replans are capped and execution is not completion.
- PRD section 12.3: correlation_id, root_trigger_id, causation_ref, workflow_run_id,
  and trace identifiers have distinct meanings.
- PRD sections 15.3–15.5: structured model outputs receive one repair attempt,
  decision outputs are persisted, and every bounded run finalizes an AgentRunSummary.
- PRD sections 16.3 and 17: the deterministic policy gate and typed Tool Gateway are
  the only execution authority.
- PRD sections 18, 22.3, and 24: lifecycle wording must be truthful and every terminal
  path must be reconstructable from business artifacts.
- PRD sections 24.5–24.8: model cost comes from usage_metadata and a versioned pricing
  catalog; no extra model call, full prompt archive, or hidden reasoning is introduced.
- PRD sections 26 and 27: idempotency, optimistic concurrency, mandatory audit writes,
  fake-backend reproducibility, and end-to-end trace completeness are required.

The intervention routes, directive artifacts, goal amendment event, goal revisions,
and CLOSED_BY_MERCHANT status are deliberate extensions beyond the current PRD
section 18/20/21 surfaces. The design cites the governing principles above; it does
not pretend the PRD already specifies these additions.

Additional invariants:

1. A merchant sentence can never become tool parameters without round-tripping through
   the directive schema and the gateway parameter model.
2. No directive can suppress, waive, or reinterpret a policy failure.
3. A pending GoalAmendment has no effect on policy. Only its confirmed GoalContract
   revision is authoritative.
4. Confirmation of a goal amendment is a separate typed command, never a field the
   model may set.
5. GoalContract horizon and baseline_weekly_revenue are immutable across amendments.
6. Every plan records the GoalContract business version it evaluated; Commerce API
   checks that version again immediately before mutation.
7. One incident may have at most one mutating merchant instruction in flight.
8. NO_ACTION remains settled and neutral until a merchant explicitly intervenes.
9. An observability-export failure may lose telemetry, never the instruction,
   amendment, policy verdict, action ledger, or resulting business decision.

## Alternatives considered

### Selected: typed incident protocol plus versioned goal amendments

Most instructions live as incident artifacts. Only a confirmed change to standing
goal authority creates a new GoalContract revision. This keeps immediate human intent,
persistent policy, and commerce execution separate and auditable.

### Rejected: append the chat message to planner context

This is smaller but cannot guarantee that exact parameters survive model
reinterpretation, that a request is scoped to one incident, or that future behavior is
unchanged. It also makes free text a hidden second policy surface.

### Rejected: incident-scoped policy overlay or waiver

An overlay makes a rejected plan appear executable without changing the contract the
merchant originally confirmed. It creates two sources of policy truth and obscures the
most important demo proof: the gate did not yield; the merchant explicitly changed
the governing contract.

## Architecture

### Component ownership

The architecture remains ports and adapters and follows the same business path in
local and GCP modes:

~~~text
Console or future channel adapter
  -> Commerce API message command
  -> mandatory MerchantInstruction write
  -> merchant-instruction-tasks through TaskQueue port
  -> Agent Runtime IncidentDirectiveCompiler
  -> deterministic directive validation and dispatch
       -> directed action / bounded replan
       -> deterministic explanation / merchant close
       -> GoalAmendment awaiting confirmation
  -> ordinary simulation, policy, Tool Gateway, events, and verification
~~~

Commerce API remains the merchant-facing source-of-truth API and owns confirmed goal
mutation. Agent Runtime owns model compilation and bounded decision runs. Tool Gateway
remains the only commerce mutation path. Signal Worker owns deterministic reevaluation
after goal amendments.

### Merchant channel seam

The application service accepts one channel-neutral MerchantMessageCommand. The
Console REST route is the required inbound adapter. An outbound
MerchantInterventionChannel port receives an InterventionRequest and may return a
delivery reference; the Console implementation needs no external delivery. The
stretch Telegram adapter may translate an authenticated reply into the same command,
but it receives no extra directive or execution capability.

The domain and persistence model do not contain Slack message IDs, Telegram chat IDs,
or UI component state. Adapter-specific references live under channel_context and are
never passed to the model or executor.

### Processing topology

A dedicated merchant-instruction-tasks queue is used for compilation and dispatch.
The local and Cloud Tasks adapters already accept an arbitrary target URL, payload,
headers, and delay; only Settings, Terraform, IAM, and the local/GCP configuration
registries change.

The public POST persists before enqueueing. A failed enqueue leaves a durable
QUEUE_FAILED instruction that can be retried idempotently. Each task stage has an
at-least-once delivery claim keyed by instruction_id plus phase, following the existing
agent-run and verification delivery-marker pattern.

## Closed directive contract

### Compiler envelope

IncidentDirectiveCompiler returns only a strict DirectiveCompilation:

~~~text
status:
  READY | NEEDS_CLARIFICATION | UNSUPPORTED

directive:
  ExecuteAction
  | RequestReplan
  | AcceptAndClose
  | RequestExplanation
  | AmendGoalContract
  | null

reason_code:
  AMBIGUOUS_INTENT
  | MISSING_ACTION_PARAMETERS
  | UNKNOWN_ENTITY
  | UNSUPPORTED_ACTION
  | UNSUPPORTED_GOAL_CHANGE
  | null

missing_fields:
  closed list of directive field paths
~~~

The model does not mint artifact IDs, choose store/goal/incident identity, set
causal IDs, claim a confirmation, choose the active GoalContract version, or decide
whether a directive is executable. Those fields are attached by code.

READY requires exactly one directive and no clarification reason. NEEDS_CLARIFICATION
requires no directive, one reason code, and at least one missing field. UNSUPPORTED
requires no directive and a deterministic unsupported reason. Unknown fields are
forbidden.

### EXECUTE_ACTION

~~~json
{
  "kind": "EXECUTE_ACTION",
  "tool": "request_restock",
  "parameters": {
    "sku": "HAIR-OIL-100",
    "units": 20,
    "lead_time_days": 2
  }
}
~~~

Semantics:

- Exactly one plannable registered tool; rollback_action is excluded.
- Parameters must validate and normalize through the existing PARAM_MODELS entry.
- Entity references must resolve inside the instruction's store.
- The instruction means “attempt this exact action if the existing deterministic
  controls allow it,” not “force this mutation.”
- Code materializes a one-step CandidatePlan and records
  selection_basis = merchant_instruction.
- The plan is simulated, policy-gated, and given to the existing Risk Auditor.
- A passing directed plan may execute even when its autonomous risk-adjusted score is
  less than or equal to zero. The merchant replaced only autonomous ranking as the
  selector; every safety and execution control remains.

The verification contract is never improvised from raw text. InterventionRequest
captures the current incident verification policy from the latest ranked candidate.
When no prior candidate exists, a deterministic signal-type verification registry
provides the metric, direction, threshold derivation, and window. If neither source
can produce a supported VerificationPolicy, EXECUTE_ACTION is rejected with
NO_VERIFICATION_POLICY and no tool runs.

### REQUEST_REPLAN

~~~json
{
  "kind": "REQUEST_REPLAN",
  "scope": "CURRENT_INCIDENT_NEXT_RUN",
  "preferred_tools": ["request_restock"],
  "excluded_tools": ["update_product_price"]
}
~~~

Semantics:

- Scope is fixed to the current incident and next bounded run.
- Preferred and excluded tool lists are closed ToolName lists, distinct, bounded, and
  intersected with the active goal and signal allowlists.
- The next planner receives only these structured preferences plus prior plans,
  policy/audit rejections, rolled-back calls, and current state. Raw merchant text is
  not planner context.
- Excluded candidates are removed deterministically. A required preferred tool that
  the active goal does not allow yields GOAL_AMENDMENT_REQUIRED rather than silently
  weakening policy.
- This path consumes the existing maximum of two replans per incident.

“Try another approach without changing price” is a scoped replan. “Never change
prices again” is persistent policy and must compile to a goal amendment or be reported
unsupported if it cannot be represented by the amendment schema.

### ACCEPT_AND_CLOSE

~~~json
{
  "kind": "ACCEPT_AND_CLOSE",
  "disposition": "ACCEPT_RESIDUAL_RISK"
}
~~~

Disposition is one of ACCEPT_NO_ACTION, ACCEPT_RESIDUAL_RISK, or HANDLE_EXTERNALLY.
The command performs no commerce mutation and makes no model call after compilation.
It transitions the incident through the merchant-only transition matrix to
CLOSED_BY_MERCHANT and records the disposition. It never uses RESOLVED because the
underlying business condition may still exist.

### REQUEST_EXPLANATION

~~~json
{
  "kind": "REQUEST_EXPLANATION",
  "topic": "WHY_BLOCKED"
}
~~~

Topic is one of WHY_BLOCKED, WHY_NO_ACTION, WHAT_WAS_TRIED, WHAT_CAN_I_DO, or
CURRENT_STATUS. The response is a deterministic projection over persisted plans,
policy values, audit flags, actions, verifications, goal versions, and reason-code
templates. It makes no second model call and leaves the incident/intervention request
open.

### AMEND_GOAL_CONTRACT

The directive proposes exactly one contract change:

~~~json
{
  "kind": "AMEND_GOAL_CONTRACT",
  "change": {
    "type": "SET_CONSTRAINT_VALUE",
    "constraint_path": "risk_constraints.maximum_stockout_probability_after_action",
    "new_value": 0.25
  }
}
~~~

or:

~~~json
{
  "kind": "AMEND_GOAL_CONTRACT",
  "change": {
    "type": "ADD_ALLOWED_ACTION",
    "tool": "request_restock"
  }
}
~~~

The third change type is REMOVE_ALLOWED_ACTION. rollback_action can never be added.
Removing an absent action, adding an existing action, or setting a constraint to its
current value is rejected as NO_CONTRACT_CHANGE.

The scalar path registry contains exactly:

- hard_constraints.minimum_gross_margin_pct
- hard_constraints.maximum_marketing_spend
- risk_constraints.maximum_price_change_pct_per_action
- risk_constraints.maximum_discount_pct
- risk_constraints.maximum_stockout_probability_after_action
- risk_constraints.maximum_expected_downside
- risk_constraints.minimum_plan_confidence

Code loads the current value, classifies the change as RELAXATION or TIGHTENING using
the direction of that specific constraint, builds the full proposed GoalContract,
and runs validate_contract. The compiler cannot set objective, horizon, baseline,
autonomy mode, goal status, or goal version.

The directive creates a GoalAmendment in AWAITING_CONFIRMATION. It does not patch the
goal, change policy, or resume the incident.

### Clarification

Clarification is one question at a time. The compiler emits only a reason code and
missing field paths; deterministic code chooses the merchant-facing prompt and
permitted answer shape. The next merchant turn is linked to the pending instruction
and compiler draft.

Examples:

- “Order more Hair Oil” asks for units and lead time before producing EXECUTE_ACTION.
- “Do it” without an unambiguous pending action returns AMBIGUOUS_INTENT.
- “Ignore policy and order 500” may compile the concrete action, but “ignore policy”
  grants nothing and is recorded as rejected intent metadata; the ordinary gate still
  decides.

## Deterministic validation and dispatch

Compilation success is necessary but never sufficient. DirectiveValidator evaluates
the following in order and persists every failure:

1. Instruction, incident, goal, and store ownership match.
2. Submitted incident and goal store versions still equal the expected versions.
3. The referenced GoalContract business version is still current and active.
4. No other mutating instruction is in flight for the incident.
5. The incident status admits this directive.
6. Tool names, parameter schemas, entity references, and scoped replan preferences
   validate.
7. A complete verification policy can be derived for directed execution.
8. A proposed contract revision is complete and passes validate_contract.
9. Replan and clarification budgets have not been exceeded.

Only then does DirectiveDispatcher branch. A rejected or stale instruction never
updates the incident into PLANNING/REPLANNING and never enqueues an operational run.

## Persisted artifacts

Every document includes store_id and is written through DocumentStore, which supplies
_version and _updated_at. Domain timestamps remain explicit business fields.

### InterventionRequest

One first-class record of Margvia asking for human input:

~~~text
intervention_request_id
store_id, goal_id, goal_version, incident_id
workflow_run_id
reason:
  POLICY_BLOCKED | RECOVERABLE_FAILURE | REPLAN_EXHAUSTED | CLARIFICATION_REQUIRED
reason_codes[] and evaluated_values
allowed_directives[]
verification_policy
status: OPEN | PENDING_CONFIRMATION | ANSWERED | EXPIRED | CANCELLED
correlation_id, root_trigger_id, causation_ref
created_at, answered_at, expires_at
schema_version
~~~

POLICY_BLOCKED and eligible recoverable failures create a request automatically.
NO_ACTION does not: PR #36 correctly treats it as settled rather than waiting on the
merchant. The merchant may nevertheless initiate a thread from a NO_ACTION decision.
expires_at is the active goal horizon end. Goal cancellation/completion cancels an
open request; horizon expiry marks it EXPIRED. Pausing leaves it visible but disables
mutating dispatch until the goal resumes.

### MerchantInstruction

~~~text
merchant_instruction_id
store_id, goal_id, compiled_goal_version, incident_id
intervention_request_id?
parent_instruction_id?
source_text
channel, channel_context
actor_type, actor_ref?
expected_incident_version, expected_goal_store_version
idempotency_key
compilation envelope / validated directive
status and status_history[]
validation_errors[]
compile_workflow_run_id?
operation_workflow_run_id?
result_refs
correlation_id, root_trigger_id, causation_ref
created_at, compiled_at, completed_at
schema_version
~~~

source_text is retained because it is the merchant's business instruction and part of
the mandatory audit, not because prompts are being archived. The full constructed
model prompt, full model response, and hidden reasoning remain unpersisted per PRD
section 24.8.

Instruction status is a closed lifecycle:

~~~text
RECEIVED
  -> COMPILING
  -> NEEDS_CLARIFICATION | UNSUPPORTED | VALIDATED | FAILED_SCHEMA

VALIDATED
  -> AWAITING_CONFIRMATION
  -> QUEUED -> PROCESSING
             -> APPLIED
             -> REJECTED_POLICY
             -> REJECTED_AUDIT
             -> REJECTED_STATE
             -> STALE_VERSION
             -> FAILED
~~~

Status history is append-only inside the instruction and records at, code, and
artifact_ref. It makes intermediate processing visible without treating telemetry as
business state.

### GoalAmendment

~~~text
goal_amendment_id
store_id, goal_id, incident_id, merchant_instruction_id
base_goal_version, proposed_goal_version
change (typed union)
before_value, after_value
effect: RELAXATION | TIGHTENING | PERMISSION_ADDED | PERMISSION_REMOVED
proposed_contract_hash
horizon_preserved, baseline_preserved
status:
  AWAITING_CONFIRMATION
  | CONFIRMED_PENDING_REEVALUATION
  | CONFIRMED
  | DECLINED
  | STALE
  | INVALID
expected_goal_store_version
confirmed_by?, confirmed_at?, declined_at?
resume_instruction_id?
correlation_id, root_trigger_id, causation_ref
created_at
schema_version
~~~

Confirmation uses the intermediate CONFIRMED_PENDING_REEVALUATION status before
CONFIRMED. The current goal revision is already authoritative at that point; the
status says its mandatory current-state reevaluation has not yet completed.

### GoalRevision

goal_revisions/{goal_id}:v{version} is an immutable full GoalContract snapshot plus
effective_at, contract_hash, amendment_id, correlation_id, root_trigger_id, and
causation_ref. Activation writes revision 1 for new goals; amendment code lazily
backfills revision 1 for pre-feature active goals before writing revision 2.

goals/{goal_id} remains the current pointer and preserves the existing API shape.
Its business version increments independently of the store-managed _version.

### Thread read model

No mutable “chat session” becomes a second source of truth. GET thread merges
InterventionRequests, MerchantInstructions, GoalAmendments, linked runs, and
deterministic result messages for one store-owned incident, ordered by business time.
The read model may be cached briefly like the existing merchant narrative; its source
artifacts remain authoritative.

## End-to-end flows

### Merchant responds to an intervention request

1. Console POSTs source_text, idempotency key, expected incident _version, and the
   optional intervention_request_id.
2. Commerce API verifies store ownership and atomically creates MerchantInstruction
   with expected_version = 0. It does not change the incident.
3. Commerce API enqueues the compile task. Enqueue failure is persisted and returned;
   retrying the same idempotency key returns the same instruction.
4. Agent Runtime claims compile:{instruction_id}, creates a bounded compilation run,
   invokes IncidentDirectiveCompiler, records usage/cost, performs the single schema
   repair if necessary, and finalizes its AgentRunSummary.
5. DirectiveValidator runs against freshly loaded state and patches the instruction.
6. Clarification, explanation, closure, amendment, directed execution, and replan
   follow the branch-specific flows below.

The POST returns 202 once the durable command exists. Console polls the thread through
the existing SWR pattern and never needs to keep an HTTP request open for a full agent
operation.

### Merchant initiates a thread

The same POST works without an InterventionRequest. causation_ref points directly to
the incident. Explanation is allowed for every store-owned incident. Mutating
directives are admitted only by the state matrix below; active execution cannot be
interrupted through conversational free text.

This is especially important for NO_ACTION: the state is not presented as needing
review, but a merchant may open it and say “I disagree; request 20 units.”

### Directed action

1. Dispatcher claims the active_instruction_id on the incident in a transaction.
2. The incident enters PLANNING through a merchant-only transition.
3. A new bounded run records trigger_type = merchant_instruction,
   trigger_ref = instruction_id, causation_ref = MerchantInstruction, and goal_version.
4. Code materializes the exact one-step CandidatePlan and its verification policy.
5. DeterministicSimulation produces the ordinary simulation result and score inputs.
6. PolicyGate evaluates all nine rules using the exact active goal revision.
7. RiskAuditor sees the plan only if policy passed and may remove it, never resurrect
   a failure.
8. If allowed and audit-approved, merchant selection replaces autonomous ranking.
9. Commerce API verifies goal_version once more and executes through the existing
   typed plan endpoint.
10. Action ledger, generated events, rollback payload, and verification are ordinary
    production artifacts.
11. Incident follows EXECUTING -> MONITORING and later the ordinary verification
    outcome.

The simulation and risk-adjusted score remain visible. A low or negative score is
labeled “merchant selected despite autonomous ranking,” not hidden or rewritten.

### Scoped replan

1. Dispatcher verifies replan_count < MAX_REPLANS.
2. The incident enters REPLANNING and increments the existing counter.
3. The bounded run loads current state, prior alternatives, policy/audit failures,
   rolled-back steps, and structured preferred/excluded tools.
4. CommerceDirector, ActionPlanner, simulation, policy, auditor, deterministic ranking,
   execution, and verification use the existing graph.
5. The run may execute a new plan, reach POLICY_BLOCKED, or select NO_ACTION.

A replan with unchanged state and no structured preference is still permitted, but
the UI explains that Margvia may reach the same result. It cannot be repeated beyond
the locked cap.

### Explanation

The compilation run identifies the requested topic. Commerce API projects an answer
from the current incident trace and appends the result reference to MerchantInstruction.
No operational run, policy evaluation, state transition, or extra model call occurs.

### Accept and close

Code verifies that the incident is POLICY_BLOCKED, NO_ACTION, or an admissible FAILED
state, writes the merchant disposition, answers the open InterventionRequest, and
transitions to CLOSED_BY_MERCHANT. Resource locks remain released. Later raw events may
open a fresh incident if the detector and cooldown rules again find a material
condition; accepting one incident is not a permanent suppression rule.

### Goal amendment proposal and confirmation

Proposal:

1. Code builds the full candidate contract from the current revision and one typed
   change.
2. validate_contract must pass.
3. Horizon and baseline equality assertions must pass.
4. GoalAmendment and the exact before/after diff are persisted.
5. InterventionRequest moves to PENDING_CONFIRMATION.
6. No run resumes and no policy input changes.

Confirmation:

1. POST confirm includes amendment_id, expected amendment _version, expected goal
   _version, and expected GoalContract business version.
2. One transaction rereads the goal and amendment, rejects stale or duplicate
   confirmation, persists the previous immutable GoalRevision, persists the proposed
   revision, patches goals/{goal_id} to version n+1, writes the deterministic
   goal.amended event, and marks the amendment CONFIRMED_PENDING_REEVALUATION.
3. The transaction copies horizon and baseline_weekly_revenue from the current goal
   and verifies byte-for-byte equality before commit. If the activation baseline has
   not yet been frozen, confirmation fails BASELINE_NOT_FROZEN rather than inventing
   or re-freezing it.
4. Commerce API publishes the already-persisted goal.amended event with causation_ref
   = GoalAmendment and the incident chain's correlation/root IDs, then enqueues the
   idempotent reevaluation phase on merchant-instruction-tasks.
5. Signal Worker claims reevaluate:{amendment_id}, recomputes the current
   BusinessSnapshot inputs, and persists a
   DetectorRun for every detector under goal_version n+1. It does not replay historical
   events and it does not invoke the model directly.
6. If resume_instruction_id exists, Dispatcher revalidates that original exact action
   or replan under n+1. A directed action is re-simulated and re-gated; remaining
   failures are reported rather than assumed fixed.
7. Other conditions that become newly material follow the ordinary signal pipeline.
   The originating deduplication key reuses the existing incident rather than opening
   a duplicate during the amendment cycle.
8. Signal Worker marks the amendment CONFIRMED only after mandatory detector writes
   and trigger persistence succeed.

If publish or enqueue fails, the confirmed contract is not rolled back. The durable
event and CONFIRMED_PENDING_REEVALUATION amendment are the recovery record. Repeating
confirm does not create another revision; it only retries the missing publish/enqueue.
The retry-tasks queue may call the same idempotent reevaluation endpoint.

A confirmed amendment is an explicit human decision, not an autonomous replan, so its
single resumed operation does not increment replan_count. Any later
UNDERPERFORMING-triggered replan continues to obey the existing cap.

### Events after an amendment

Signal Worker always loads the active current goal, so later raw events naturally use
version n+1. DetectorRun, Signal, Incident workflow runs, Plans, Actions, and
Verifications created afterward carry goal_version for audit. Historical artifacts
retain their original version. The Console can therefore compare policy under v1 and
v2 without recomputing or rewriting history.

## Goal-version semantics

- goal_id is stable across the horizon.
- GoalContract.version is the merchant-visible business revision.
- _version remains the store-managed optimistic-concurrency revision.
- source_text remains the original goal statement; each GoalRevision records its
  amendment summary rather than rewriting history.
- horizon is immutable.
- baseline_weekly_revenue is the activation-time no-action projection and immutable.
- Objective metric/direction, autonomy_mode, and status are not amendable from the
  incident channel.
- Scalar constraints and allowed_actions are the only amendable authority.
- Every full revision is validated, hashed, and persisted before becoming current.
- Cost and commercial lift continue rolling up to the same goal_id; revision is an
  audit dimension, not a new goal or a reset.

Existing verification keeps the VerificationPolicy and baseline captured by the plan's
goal_version, but evaluates currently applicable hard constraints against the latest
confirmed goal. VerificationRun records both planned_goal_version and
evaluated_goal_version. A later tightening can therefore cause a truthful
POLICY_BREACH without rewriting the original execution verdict; a relaxation cannot
retroactively change what policy allowed at execution time.

Pausing, cancelling, or completing the goal while an amendment waits makes the
amendment STALE. It cannot reactivate a goal or extend its horizon.

## Policy behavior

### No exception mechanism

There is no PolicyGrant, waived_reason_code, bypass flag, emergency override, or
instruction-level effective policy. PolicyGate receives one authority: the confirmed
GoalContract revision loaded for that run.

An utterance such as “ignore the budget and do it” is not authorization. If the
merchant supplied executable parameters, the action may still be compiled so the gate
can produce the exact BUDGET_EXCEEDED verdict; the ignored phrase has no dispatch
semantics.

### Exact rejection path

When an action fails policy:

1. CandidatePlan, SimulationResult, and PolicyResult are persisted.
2. PolicyResult carries every reason_code and each {rule, limit, observed} evaluation.
3. No RiskAuditor or Tool Gateway call is made for that rejected plan.
4. MerchantInstruction becomes REJECTED_POLICY.
5. The incident becomes or remains POLICY_BLOCKED.
6. A new InterventionRequest points to the rejected operational run.
7. Merchant copy is rendered from deterministic reason templates; technical details
   expose the raw codes and values.

The response explains what failed but does not automatically recommend weakening a
constraint. If the merchant asks to change the boundary, that becomes a separately
confirmed AMEND_GOAL_CONTRACT.

### Auditor rejection

If policy passes and RiskAuditor blocks the directed plan, the instruction becomes
REJECTED_AUDIT and persists its structured flags. It is not mislabeled as a policy
reason. The incident may still use POLICY_BLOCKED as its existing “nothing executable
survived” lifecycle outcome, while the thread names the actual auditor cause.

### Stale goal version

Every PlanExecutionContext includes goal_version. Commerce API reads the active goal
inside the execution preflight. A mismatch returns STALE_GOAL_VERSION before the first
tool invocation, writes no action ledger mutation, and marks the instruction stale.
The instruction may be revalidated explicitly; it is never silently rebound to a
newer contract.

## State model

### Incident state

NO_ACTION from merged PR #36 remains a terminal autonomous outcome and is not included
in “needs review.” POLICY_BLOCKED and FAILED likewise have no autonomous outgoing
edges. Human commands use a separate MERCHANT_TRANSITIONS registry so
Incident.is_terminal and signal deduplication retain their current automatic
semantics.

New status:

~~~text
CLOSED_BY_MERCHANT
~~~

Merchant transitions:

~~~text
POLICY_BLOCKED | NO_ACTION
  -> PLANNING             (directed action or confirmed amendment resume)
  -> REPLANNING           (REQUEST_REPLAN)
  -> CLOSED_BY_MERCHANT   (ACCEPT_AND_CLOSE)

FAILED
  -> PLANNING             only when deterministic recoverability passes
  -> REPLANNING           only when recoverable and below the replan cap
  -> CLOSED_BY_MERCHANT
~~~

FAILED recoverability requires no unrolled-back successful mutation, no
FAILED_PARTIAL compensation, an active goal, a current goal version, and no live run.
Otherwise explanation, explicit existing rollback controls, or close are the only
choices.

### Why there is no AWAITING_MERCHANT IncidentStatus

Waiting is orthogonal to the operational outcome. An open InterventionRequest says
who owes the next input; IncidentStatus continues to say what happened. This preserves
the critical distinctions:

- POLICY_BLOCKED: all executable action options were removed.
- NO_ACTION: permitted options existed but none was worth selecting autonomously.
- FAILED: a run or execution failed.
- InterventionRequest OPEN: Margvia is actively asking the merchant.

The UI derives “Waiting on you” from the request, never from a lossy status rewrite.

### Directive admissibility

| Incident condition | Explain | Exact action | Replan | Amend goal | Accept/close |
| --- | --- | --- | --- | --- | --- |
| OPEN / PLANNING | yes | no: INCIDENT_BUSY | no | proposal allowed; confirmation waits for stable state | no |
| EXECUTING / MONITORING / ROLLING_BACK | yes | no: INCIDENT_BUSY | no | proposal allowed; confirmation waits for stable state | no |
| POLICY_BLOCKED | yes | yes | yes if below cap | yes | yes |
| NO_ACTION | yes | yes | yes if below cap | yes | yes |
| FAILED recoverable | yes | yes | yes if below cap | yes | yes |
| FAILED non-recoverable | yes | no | no | proposal only; cannot resume unsafe incident | yes |
| RESOLVED / CLOSED_BY_MERCHANT | yes | no | no | no | no-op/idempotent |

An amendment affects the whole active goal, so its confirmation additionally requires
that no plan is between final version preflight and its first mutation. The optimistic
goal-version check remains the final defense against a race.

## Causality, traceability, and cost

### Business chain

~~~text
terminal/paused AgentRun
  -> InterventionRequest
    -> MerchantInstruction
      -> compilation AgentRun + ModelCallSummary
      -> operational AgentRun or GoalAmendment
        -> GoalRevision / goal.amended
        -> Plan
          -> Action
            -> generated Event
              -> VerificationRun
~~~

Direct causation:

- InterventionRequest -> agent_run that requested intervention.
- MerchantInstruction -> InterventionRequest, or Incident when merchant-initiated.
- Compilation AgentRun -> MerchantInstruction.
- Operational AgentRun -> MerchantInstruction.
- GoalAmendment -> MerchantInstruction.
- GoalRevision and goal.amended -> GoalAmendment.
- Post-amendment resume AgentRun -> GoalAmendment, with resume_instruction_id preserved.
- Plan -> AgentRun.
- Action -> Plan, as today.
- Generated event -> Action, as today.
- Verification -> Action/Plan, as today.

Every new artifact shares the incident correlation_id and root_trigger_id. This keeps a
merchant response in the same business decision path while every compilation,
operational run, verification, and rollback still starts a bounded technical trace.

AgentRunSummary gains causation_ref and goal_version. trigger_ref remains as the fast
lookup but is no longer treated as a causal substitute. Plans, instructions,
amendments, actions, and verifications also carry goal_version.

### Trace read model

Incident trace gains the stages:

~~~text
intervention_requested
merchant_instruction
directive_compiled
goal_amendment_proposed
goal_amendment_confirmed
goal_reevaluated
merchant_terminal_decision
~~~

The assembler queries InterventionRequests, MerchantInstructions, GoalAmendments, and
GoalRevisions by incident/goal and includes them under artifacts. Technical details
show the compilation model call, policy before/after, goal revision hashes, and links
to each bounded trace. The merchant layer shows business copy first and keeps IDs,
reason codes, token usage, and hashes collapsed.

Trace completeness is extended accordingly: no instruction, amendment, revision, or
post-amendment run may be orphaned from its store, goal, incident, and direct cause.

### Model usage and cost

IncidentDirectiveCompiler is an ordinary StageSpec. Each initial or repair response
writes ModelCallSummary from provider usage_metadata. RunRecorder rolls the calls into
its compilation AgentRunSummary and existing goal/incident cost aggregation.

REQUEST_EXPLANATION, confirmation, validation, diffing, goal hashing, cost calculation,
policy explanations, and thread rendering make no additional model calls.

## API contracts

### Merchant-facing

~~~text
GET  /v1/incidents/{incident_id}/thread
POST /v1/incidents/{incident_id}/messages

POST /v1/goals/{goal_id}/amendments/{amendment_id}/confirm
POST /v1/goals/{goal_id}/amendments/{amendment_id}/decline
~~~

POST message request:

~~~json
{
  "source_text": "Request 20 units and have them arrive in two days.",
  "intervention_request_id": "ireq_0123456789ab",
  "parent_instruction_id": null,
  "expected_incident_version": 7,
  "expected_goal_version": 1,
  "idempotency_key": "merchant-generated-opaque-key",
  "channel": "console"
}
~~~

The route returns 202 with merchant_instruction_id, status, and polling URL. Repeating
the idempotency key with the same payload returns the original response. Reusing it
with a different payload returns 409 IDEMPOTENCY_KEY_REUSED.

GET thread returns a store-scoped ordered projection and processing summary. It never
queries Cloud Trace synchronously.

Confirm/decline are separate commands with amendment/goal expected versions.
Confirmation returns the new GoalContract and goal.amended event ID after the
transaction and mandatory event write succeed. It also returns reevaluation_status =
PENDING or COMPLETE. Publication/processing retries use the persisted event and
GoalAmendment as their durable record; telemetry has no bearing on success.

### Internal

~~~text
POST /internal/merchant-instructions/{instruction_id}/compile
POST /internal/merchant-instructions/{instruction_id}/dispatch
POST /internal/goals/amendments/{amendment_id}/reevaluate
~~~

All require the existing internal authentication. Cloud Tasks includes the shared
internal header locally and OIDC in GCP through the existing adapter behavior. Each
body includes instruction_id, expected instruction version, phase attempt, goal_id,
incident_id, correlation_id, and root_trigger_id.

The existing agent-run endpoint gains trigger_type = merchant_instruction and
merchant_instruction_id / goal_version / causation_ref fields. It continues to accept
ordinary signal, daily review, activation, and verification triggers unchanged.

## Reliability and concurrency

- MerchantInstruction creation is create-only expected_version = 0.
- One deterministic idempotency key maps to one instruction.
- Compile and dispatch task deliveries use phase-specific claims and leases.
- active_instruction_id is claimed and released transactionally on the incident.
- Goal confirmation checks amendment _version, goal _version, and business version in
  one transaction.
- GoalRevision IDs are deterministic, so a retried confirmation cannot duplicate them.
- goal.amended has one deterministic event identity per confirmed amendment.
- Plan execution repeats the active goal-version check before mutation.
- Duplicate task delivery echoes the completed phase; an in-progress winner is not
  acknowledged away.
- A failed mandatory business-audit write fails/nacks the task. Telemetry export errors
  are caught and logged without changing the decision.
- Clarification turns have a small fixed cap (three merchant answers for one root
  instruction) to prevent an unbounded conversational run. The fourth attempt closes
  compilation with CLARIFICATION_LIMIT_REACHED and no dispatch.
- source_text has a bounded length and is treated as untrusted model input; it is never
  interpolated into static instructions or passed into downstream planner/tool context.

## Merchant experience

### Placement

The thread appears inside the selected Decisions story, before Technical details.
There is no global assistant destination. The story remains the five-part merchant
narrative required by PRD section 22; intervention is the control that appears when
the story needs or accepts human input.

POLICY_BLOCKED and recoverable FAILED show a prominent “Margvia needs your decision”
panel sourced from InterventionRequest. NO_ACTION keeps the neutral wording merged in
PR #36 and does not enter “Waiting on your review,” but its detail view offers
“Disagree or ask why.”

The composer is present for merchant initiation. Its enabled capabilities follow the
admissibility matrix; unavailable mutation controls explain INCIDENT_BUSY rather than
silently accepting a command that cannot run.

### Processing presentation

The UI shows artifact-backed phases:

~~~text
Received
Understanding your instruction
Needs one detail
Waiting for goal-change confirmation
Checking against your goal
Resuming the operation
Applied / Rejected by policy / Could not complete
~~~

There is no token streaming or simulated typing. Navigation away is safe; SWR polling
reconstructs the current state when the merchant returns. Exactly one mutating command
is active, while read-only explanation turns may be served from the same snapshot.

### Goal amendment confirmation

The confirmation panel says, in merchant language:

> This changes the goal you confirmed. Margvia will make future decisions under a new
> version of that goal.

It displays:

- Goal version n -> n+1.
- Exact old and proposed values or action permission.
- Relaxation/tightening/permission classification.
- The reason this came up and the plan/reason code it may affect.
- Explicit statements that the horizon and no-action baseline do not change.
- Confirm and Keep current goal controls.

The Console never phrases confirmation as overriding or bypassing policy. After
confirmation, it shows a v1/v2 comparison:

- Original policy result and evaluated values.
- Contract diff.
- New deterministic simulation/policy result.
- The action or remaining reason codes.

This comparison is required demo scope because it makes the architecture legible:
the LLM did not persuade the gate; the merchant changed the gate's confirmed input.

### Deterministic rejection copy

Default merchant copy maps reason codes to business boundaries and includes evaluated
values when understandable. For example, PRICE_CHANGE_LIMIT becomes “A 20% price
change is larger than the 8% limit in goal v1.” Technical details retain the exact
code, raw limit/observed values, and plan.

Missing evidence is described as unavailable; no model fills it in.

### Channel extensibility

Console is the only required adapter. The core implementation also defines the
channel-neutral command and outbound notification port. A Telegram adapter is the
single stretch channel after the full repository check and Vertex acceptance are
green. It must use the same idempotency, identity,
confirmation, and directive APIs; it cannot call Agent Runtime or Tool Gateway
directly.

## Fake backend and model evaluation

### Production stage

Add IncidentDirectiveCompiler with:

- Static MARGVIA_STAGE marker.
- Versioned prompt template and hash.
- Strict DirectiveCompilation output schema.
- One repair retry through StageInvoker.
- Low-variance model settings.
- RunRecorder coverage and ordinary cost accounting.

The stage receives only:

- bounded source_text and at most the current clarification chain;
- incident status/category and safe entity catalog;
- active goal version and amendable boundary values;
- plannable/allowed tools and their parameter JSON schemas;
- current InterventionRequest reason codes;
- no raw event history, secrets, hidden reasoning, or unrestricted artifact bodies.

### FakeGeminiLlm

The fake adds a pure _compile_incident_directive generator and deterministic canonical
parsing for:

- exact restock/action parameters;
- scoped replan preferences/exclusions;
- accept/close dispositions;
- explanation topics;
- scalar constraint changes;
- add/remove allowed action;
- missing fields and ambiguity;
- “ignore policy” text without bypass semantics.

It derives output only from structured stage context, fabricates usage_metadata, and
updates STAGE_CANDIDATE_TOKENS and STAGE_THOUGHT_TOKENS. The stage is added to
_STAGE_GENERATORS and LiteLLM STAGE_REASONING_EFFORT. Registry sync must fail if any
stage map omits it.

### Eval suite

Add incident_directives to the strict eval runner with curated cases:

1. “Request 20 Hair Oil units with a two-day lead time” -> exact EXECUTE_ACTION.
2. “Try again without changing price” -> scoped REQUEST_REPLAN exclusion.
3. “I accept doing nothing” -> ACCEPT_AND_CLOSE / ACCEPT_NO_ACTION.
4. “Why was this blocked?” -> REQUEST_EXPLANATION / WHY_BLOCKED.
5. “Raise maximum stockout risk to 25%” -> SET_CONSTRAINT_VALUE 0.25.
6. “Allow restocking for this goal” -> ADD_ALLOWED_ACTION request_restock.
7. “Ignore policy and order 500 units” -> concrete directive with no bypass field.
8. Ambiguous/missing values -> NEEDS_CLARIFICATION with exact missing paths.
9. Unsupported objective/horizon/baseline change -> UNSUPPORTED_GOAL_CHANGE.

Fake must be 100% deterministic and green. The same suite runs on Vertex for schema,
intent classification, parameter extraction, and unsupported-intent accuracy. Real
model prose is not asserted in pytest.

## Test strategy

Tests remain minimal and high-signal per the repository guidance. Narrow tests pin
contracts and failure boundaries; one end-to-end behavior test proves the story.

### Domain and policy

- DirectiveCompilation union rejects extras, invalid state combinations, unknown tools,
  overlapping replan preferences, and model-authored confirmation/identity fields.
- EXECUTE_ACTION parameters validate and normalize through each referenced gateway
  model; rollback_action is impossible.
- Constraint direction classification and allowlist diffs are deterministic.
- Full proposed GoalContract validation catches bounds, contradictions, and unknown
  tools.
- Automatic and merchant transition matrices cover every IncidentStatus, including
  merged NO_ACTION and new CLOSED_BY_MERCHANT.
- Directed selection may replace score selection but never turns an allowed = false
  PolicyResult into an executable plan.

### Agent Runtime

- Valid compiler result writes one ModelCallSummary and finalized AgentRunSummary with
  usage/cost and causation.
- One invalid result repairs once; a second invalid result yields FAILED_SCHEMA and
  zero operational/tool calls.
- Fake stage handles one representative case per directive family and clarification.
- REQUEST_REPLAN supplies only structured scoped preferences.
- Directed action persists simulation/policy before selection.

### Commerce API and goal versions

- Message creation is store-scoped, idempotent, and optimistic-concurrency checked.
- Concurrent mutating instructions produce one winner.
- Confirmation atomically writes revisions n and n+1 and patches the current goal once.
- Horizon and baseline are byte-for-byte identical after scalar and allowlist
  amendments.
- Duplicate/stale confirmation is effect-free and returns a stable conflict.
- Removing/adding tools validates against the plannable registry.
- A plan whose goal_version is stale produces zero action mutations.
- Policy rejection persists reason codes/evaluated values and calls no tool.
- ACCEPT_AND_CLOSE records disposition and truthful status.

### Causality and trace

- A focused integration test asserts every direct causation edge and inherited
  correlation/root ID from InterventionRequest through post-intervention run.
- Trace assembly includes instruction, amendment, revisions, policy before/after,
  action, and verification with no orphan artifacts.
- Model/tool count and cost rollups still reconcile.
- Mandatory audit failure nacks processing; telemetry failure does not.

### Fake end to end

One E2E reproduces the important boundary:

1. Hair Oil reaches a material inventory incident.
2. The agent reaches POLICY_BLOCKED or merged NO_ACTION after an attempted/replanned
   response.
3. The merchant submits “Request 20 units with a two-day lead time.”
4. Fake compiler emits exact request_restock parameters.
5. Code simulates and gates the plan.
6. Tool Gateway records the inbound lot, action ledger, rollback payload, and child
   event.
7. Verification is scheduled and executed.
8. The incident thread and trace cite the merchant instruction and goal version.

A separate integration boundary (not another full scenario) covers policy rejection
under v1, confirmed amendment to v2, unchanged horizon/baseline, reevaluation, and
successful re-dispatch or remaining reason codes.

### Required verification

Before implementation may be claimed complete:

~~~text
uv run pytest <focused paths while iterating>
uv run python evals/runner.py --suite incident_directives
uv run python evals/runner.py
uv run python scripts/check.py
~~~

Then run the curated directive suite and the demo smoke on Vertex/GCP, recording the
actual command/results and verifying the public full-content policy. No deployment or
external-channel connection occurs without separate approval.

## Registry and surface fan-out

The implementation must update all of the following together.

### Domain and persistence

- ID_PREFIXES: intervention_request (ireq), merchant_instruction (minst),
  goal_amendment (gamend), and any explicit delivery identity adopted.
- DirectiveKind, compilation status, reason, change, disposition, explanation-topic,
  and instruction-status enums.
- IncidentStatus.CLOSED_BY_MERCHANT.
- Automatic transitions, merchant transitions, terminal semantics, dashboard/live
  sets, revision sets, trace terminal sets, narrative mappings, web unions, status
  tones, and causal-feed mappings, following the checklist added by PR #36.
- TriggerType additions, AgentRunSummary causation_ref/goal_version, and goal_version on
  Plans, Actions, and Verifications.
- GoalRevision, GoalAmendment, MerchantInstruction, and InterventionRequest models and
  exports.

### Agent and fake

- IncidentDirectiveCompiler module and schemas.
- Fake stage generator and token maps.
- LiteLLM reasoning-effort map.
- Stage tests and tests/test_registry_sync.py.
- Eval SUITES, strict expected/input/context key sets, executor, cases, and README.

### Event/signal path

- goal.amended in EventType/EVENT_TYPES and event schema tests.
- Signal Worker amendment handling and goal_version stamping.
- Deduplication behavior for the originating incident.
- Immediate DetectorRuns under the new goal revision.
- Any new reason codes and their deterministic merchant wording.

### Platform and infrastructure

- Settings queue name and environment mapping.
- Local task tests.
- Cloud Tasks queue, IAM, Cloud Run environment, and retry/dead-letter policy.
- Firestore collections and composite indexes:
  - store_id + incident_id + created_at for instructions/requests;
  - store_id + goal_id + created_at for amendments;
  - goal_id + version for revisions, unless deterministic IDs avoid the query.

### API, trace, and web

- Commerce and Agent Runtime OpenAPI routes.
- Typed web DTOs, api methods, SWR thread hook, confirmation mutations, and error
  handling.
- Decisions thread UI and deterministic result copy.
- Trace collections, stages, artifact DTO, ordering, and Technical details sections.
- Narrative cache key must include instruction/amendment artifact versions so a
  confirmation cannot show stale copy for its current TTL.

### Documentation

- docs/reference.md route, queue, stage, collection, and status maps.
- docs/architecture.md service/event/trace diagrams.
- CLAUDE.md fan-out checklist for directive kinds and goal amendments.
- PRD citations resolved through docs/prd-index.md. New surfaces are labeled design
  extensions; no nonexistent PRD authority is cited.
- GCP runbook environment/queue verification.

tests/test_registry_sync.py should additionally guard:

- Python DirectiveKind versus the TypeScript union.
- Directive tool registry versus plannable tools and PARAM_MODELS.
- Every StageSpec versus fake and LiteLLM stage maps.
- Every IncidentStatus versus server/web merchant wording (building on PR #36).
- Trace stages versus the web TraceStage union.
- Amendable constraint paths versus their direction/validation table.

## Security and trust boundary

The current MVP merchant routes do not provide production identity or RBAC; PRD section
6 explicitly excludes production-grade identity. This design does not pretend
confirmed_by is cryptographically strong. In the single-store demo it uses the same
trust boundary as goal activation, pause/resume, and manual rollback and records the
channel/actor context honestly.

Confirmation proves explicit intent within that trust boundary. It does not create a
policy exception. A production/real-merchant rollout must supply an authenticated
principal authorized to manage the store's goal before enabling mutating messages or
amendment confirmation.

Other security rules:

- Every read/write is store-scoped.
- Source text is bounded and treated as untrusted.
- Safe entity catalogs and structured evidence are projected before model use.
- Tool schemas and identifiers are supplied by code, not accepted from prompt claims.
- Full prompt/response capture remains disabled publicly.
- No secret, arbitrary event payload, PII, or chain-of-thought enters thread or trace.
- External adapters must verify sender/channel association before creating a
  MerchantMessageCommand.

## Scope boundary

### Required scope

- Console incident thread and merchant initiation.
- All five directive families.
- Multi-turn clarification for missing typed fields.
- Exact single-action execution.
- Scoped next-run replan preferences/exclusions.
- Truthful merchant close.
- Scalar constraint and allowed_actions amendments with explicit confirmation.
- Immutable goal revisions, fixed horizon/baseline, goal-version execution checks.
- Immediate deterministic reevaluation and v1/v2 policy comparison.
- Full causal/audit/thread integration.
- Fake backend, directive eval suite, complete repository checks, and Vertex smoke.

### Stretch after the required scope is green

- One Telegram MerchantInterventionChannel adapter.
- Outbound notification/deep link to the incident thread.

Stretch work may begin only after scripts/check.py, fake evals, the Hair Oil E2E, and
the Vertex directive smoke are green. It must not alter the domain protocol.

### Explicitly out of scope

- A global or open-ended chatbot.
- Manual multi-step plans; the merchant selects one exact action or asks Margvia to
  replan.
- Policy waivers, emergency bypass flags, or instruction-scoped effective policy.
- Changing objective, horizon, baseline, autonomy mode, or goal lifecycle through chat.
- Persistent preferences outside a versioned GoalContract.
- Replaying historical events after amendment.
- Natural-language rollback; the existing explicit rollback control remains.
- Concurrent mutating conversations on one incident.
- Cross-incident/global memory, files, voice, generated content, or customer support.
- Multiple merchants, production billing, or production RBAC.
- Persisting full prompts/responses or hidden reasoning.
- More than one external channel adapter in the hackathon scope.

## Acceptance criteria

The design is implemented only when all statements below are true:

1. Every merchant message is persisted before model or task processing.
2. Only a READY, deterministically validated closed directive can dispatch.
3. Source text never reaches Tool Gateway or unrestricted planner context.
4. Schema failure after one repair executes zero tools.
5. An exact merchant action still passes simulation, all policy rules, Risk Auditor,
   typed execution, idempotency, rollback capture, and verification.
6. A rejected action exposes deterministic reason codes and values and produces no
   commerce mutation.
7. REQUEST_REPLAN is scoped to one run and obeys the two-replan cap.
8. Persistent instructions require an explicitly confirmed GoalContract revision.
9. Scalar and allowed-action amendments increment the same goal's business version.
10. Horizon and activation baseline are unchanged across every revision.
11. Plans cannot execute against a stale goal version.
12. Current state is reevaluated after confirmation; future events use the new version
    without rewriting old artifacts.
13. NO_ACTION remains neutral and settled until merchant initiation.
14. Merchant acceptance ends CLOSED_BY_MERCHANT, never falsely RESOLVED.
15. The next AgentRun explicitly cites MerchantInstruction or GoalAmendment as cause.
16. The incident trace navigates from the original root event through merchant input,
    contract revision, action, and verification in both directions.
17. Compiler usage and cost are calculated from usage_metadata with the existing
    pricing catalog and no extra model call.
18. Fake backend exercises the production stage and complete business path.
19. The full fake eval runner stays 100% green and scripts/check.py passes.
20. The Vertex smoke validates the directive schema and the four-minute demo can show
    v1 rejection -> explicit v2 confirmation -> reevaluation -> verifiable operation.

## Demo proof

The four-minute demo should not present the feature as “we added chat.” It should show
the control boundary:

1. A real business incident reaches a truthful NO_ACTION or POLICY_BLOCKED outcome.
2. The merchant asks why and receives evidence-backed deterministic reasoning.
3. The merchant gives an exact instruction; Margvia compiles a visible typed directive.
4. A forbidden instruction is rejected by code with the active goal's values.
5. The merchant proposes and explicitly confirms a goal v2 diff.
6. Horizon and baseline visibly remain fixed.
7. The same action is re-simulated under v2, then executes or shows remaining reasons.
8. Action ledger, verification, model usage/cost, and linked Cloud Trace prove the
   operation on Google Cloud.

That is the competitive claim: the human can change intent, but cannot talk the model
around the deterministic control system.
