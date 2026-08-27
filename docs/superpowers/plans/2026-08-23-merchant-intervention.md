# Merchant Intervention Protocol Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (- [ ]) syntax for tracking.

**Goal:** Build an incident-scoped natural-language intervention protocol that compiles merchant text into closed directives, preserves deterministic policy authority, versions confirmed GoalContract changes, and resumes a causally complete verified operation.

**Architecture:** Commerce API persists merchant commands and owns confirmed GoalContract mutation; Agent Runtime compiles and dispatches typed directives; Signal Worker reevaluates confirmed goal revisions; Tool Gateway remains the only commerce mutation path. Console is the required channel adapter, while all local/GCP differences remain behind existing DocumentStore, TaskQueue, EventBus, and model seams.

**Tech Stack:** Python 3.13, Pydantic v2, FastAPI, Google ADK, FakeGeminiLlm/Vertex/LiteLLM, Firestore-compatible DocumentStore, Cloud Tasks-compatible TaskQueue, Next.js 16, React 19, TypeScript, SWR, Vitest.

**Spec:** docs/superpowers/specs/2026-08-23-merchant-intervention-design.md

## Global Constraints

- Begin execution in a feat/merchant-intervention worktree created with scripts/new_worktree.py from current origin/main; bring this plan and its spec into that branch before editing code.
- Read the Google ADK coding skill before Task 2, the eval skill before Task 11, and the frontend/Next.js guidance before Task 10.
- The LLM proposes; deterministic code validates, versions, gates, executes, verifies, and rolls back.
- Merchant source_text never reaches Tool Gateway or unrestricted planner context.
- One schema repair is allowed; a second invalid response executes zero tools.
- No policy waiver, ignored reason code, or instruction-scoped effective policy may exist.
- Goal amendments keep goal_id, horizon, and baseline_weekly_revenue unchanged and increment GoalContract.version.
- Every new persisted document carries store_id; DocumentStore supplies _version and _updated_at.
- Business-audit writes are mandatory. Telemetry is best-effort and cannot alter a decision.
- Model cost comes only from usage_metadata and the existing versioned pricing catalog.
- Preserve PR #36 semantics: NO_ACTION is settled, neutral, and distinct from POLICY_BLOCKED.
- Keep tests high-signal: one focused behavior test per important boundary and one complete fake E2E.
- Agent/policy/simulator/prompt/eval changes require the full eval runner to remain 100% green.
- Public UI and deterministic merchant copy are English.

## File and responsibility map

### Domain

- Create packages/domain_models/margvia_domain/intervention.py — directive union, instruction/request/amendment/revision artifacts, closed statuses and change registries.
- Modify packages/domain_models/margvia_domain/enums.py — CLOSED_BY_MERCHANT and trigger literals.
- Modify packages/domain_models/margvia_domain/incident.py — separate MERCHANT_TRANSITIONS and transition_merchant().
- Modify packages/domain_models/margvia_domain/ids.py — ireq/minst/gamend prefixes.
- Modify packages/domain_models/margvia_domain/summaries.py, action.py, verification.py — causation and goal-version audit fields.
- Modify packages/domain_models/margvia_domain/__init__.py — public exports.

### Agent Runtime

- Create services/agent_runtime/margvia_agents/agents/incident_directive_compiler.py — StageSpec and static instruction.
- Create services/agent_runtime/margvia_agents/interventions.py — compilation processor, deterministic validator/dispatcher, explanation and verification-policy resolution.
- Modify agents/schemas.py, graph/recorder/runner/app, fake.py and litellm_openai.py — production stage, task endpoints, directed/replan flow and causal summaries.

### Commerce and Signal services

- Create services/commerce_api/margvia_commerce/domain/intervention_service.py — command persistence, task enqueue, thread projection and idempotency.
- Create services/commerce_api/margvia_commerce/domain/goal_amendment_service.py — proposal, confirmation, immutable revisions and event creation.
- Create services/commerce_api/margvia_commerce/routes/interventions.py — public message/thread/amendment endpoints.
- Modify commerce deps/app/internal_actions/event_service/trace/narrative — wiring, goal-version preflight and read models.
- Modify signal_worker ingest/pipeline/app — goal.amended reevaluation and terminal-incident reuse.

### Platform, infra, eval, and web

- Modify Settings, Terraform tasks/run/firestore/outputs and platform tests — merchant-instruction-tasks.
- Add evals/incident_directives/cases and extend evals/runner.py + README.
- Create apps/web/src/components/console/IncidentInterventionThread.tsx and its test.
- Modify web types/api/DecisionsWorkspace/narrative/console/causal-feed — DTOs, hooks, UI placement, states and registry mirrors.
- Extend integration/E2E tests, docs/reference.md, docs/architecture.md, docs/gcp-connection.md and CLAUDE.md.

---

### Task 1: Domain contracts, IDs, and merchant lifecycle

**Files:**

- Create: packages/domain_models/margvia_domain/intervention.py
- Modify: packages/domain_models/margvia_domain/enums.py:98-115,226
- Modify: packages/domain_models/margvia_domain/incident.py:43-149
- Modify: packages/domain_models/margvia_domain/ids.py:12-34
- Modify: packages/domain_models/margvia_domain/summaries.py:221-254
- Modify: packages/domain_models/margvia_domain/action.py:20-57
- Modify: packages/domain_models/margvia_domain/verification.py:26-61
- Modify: packages/domain_models/margvia_domain/__init__.py
- Modify: apps/web/src/lib/types.ts:46-60,371-385
- Modify: apps/web/src/lib/console.ts:206-260
- Modify: apps/web/src/lib/narrative.ts
- Modify: apps/web/src/lib/causal-feed.ts:377-395
- Test: packages/domain_models/tests/test_intervention.py
- Test: packages/domain_models/tests/test_incident.py
- Test: packages/domain_models/tests/test_ids.py
- Test: packages/domain_models/tests/test_summaries.py
- Test: packages/domain_models/tests/test_action_verification.py

**Interfaces:**

- Produces: DirectiveCompilation, IncidentDirective, MerchantInstruction, InterventionRequest, GoalAmendment, GoalRevision, AMENDABLE_CONSTRAINTS, MerchantInstructionStatus, MerchantInstructionReasonCode.
- Produces: Incident.transition_merchant(to: IncidentStatus | str) -> IncidentStatus.
- Produces: AgentRunSummary.causation_ref and goal_version; ActionRecord.goal_version; VerificationRun.planned_goal_version/evaluated_goal_version.
- Produces: goal_version on DetectorRun, BusinessSignal, and Incident.
- Consumes: ToolName, CausationRef, GoalContract, IncidentStatus and existing strict DomainModel.

- [ ] **Step 1: Write the failing directive-contract tests**

~~~python
# packages/domain_models/tests/test_intervention.py
import pytest
from margvia_domain import DirectiveCompilation, ExecuteActionDirective
from pydantic import ValidationError


def test_ready_compilation_requires_one_closed_directive() -> None:
    parsed = DirectiveCompilation.model_validate(
        {
            "status": "READY",
            "directive": {
                "kind": "EXECUTE_ACTION",
                "tool": "request_restock",
                "parameters": {
                    "sku": "HAIR-OIL-100",
                    "units": 20,
                    "lead_time_days": 2,
                },
            },
            "reason_code": None,
            "missing_fields": [],
        }
    )
    assert isinstance(parsed.directive, ExecuteActionDirective)


def test_model_cannot_claim_confirmation_or_causality() -> None:
    with pytest.raises(ValidationError):
        DirectiveCompilation.model_validate(
            {
                "status": "READY",
                "directive": {
                    "kind": "AMEND_GOAL_CONTRACT",
                    "change": {
                        "type": "SET_CONSTRAINT_VALUE",
                        "constraint_path": "risk_constraints.minimum_plan_confidence",
                        "new_value": 0.5,
                    },
                    "confirmed": True,
                },
                "reason_code": None,
                "missing_fields": [],
            }
        )
~~~

- [ ] **Step 2: Write failing merchant-transition and audit-field tests**

~~~python
def test_no_action_is_autonomously_terminal_but_merchant_reopenable() -> None:
    incident = make_incident(status=IncidentStatus.NO_ACTION)
    assert incident.is_terminal
    assert incident.transition_merchant(IncidentStatus.PLANNING) is IncidentStatus.PLANNING


def test_acceptance_closes_truthfully() -> None:
    incident = make_incident(status=IncidentStatus.POLICY_BLOCKED)
    incident.transition_merchant(IncidentStatus.CLOSED_BY_MERCHANT)
    assert incident.status is IncidentStatus.CLOSED_BY_MERCHANT
    assert incident.is_terminal
~~~

Extend the ID expected registry with intervention_request=ireq,
merchant_instruction=minst, and goal_amendment=gamend. Extend summary/action/
verification fixtures with goal-version fields and assert their JSON names exactly.
Extend DetectorRun, BusinessSignal, and Incident fixtures with goal_version, using a
backward-compatible default of 1 for persisted pre-feature documents.

- [ ] **Step 3: Run the focused tests and confirm they fail**

Run:

~~~powershell
uv run pytest packages/domain_models/tests/test_intervention.py packages/domain_models/tests/test_incident.py packages/domain_models/tests/test_ids.py packages/domain_models/tests/test_summaries.py packages/domain_models/tests/test_action_verification.py -q
~~~

Expected: import/enum/model failures naming the new contracts and fields.

- [ ] **Step 4: Implement the strict domain contracts**

Use a discriminated union:

~~~python
IncidentDirective = Annotated[
    ExecuteActionDirective
    | RequestReplanDirective
    | AcceptAndCloseDirective
    | RequestExplanationDirective
    | AmendGoalContractDirective,
    Field(discriminator="kind"),
]


class DirectiveCompilation(DomainModel):
    status: Literal["READY", "NEEDS_CLARIFICATION", "UNSUPPORTED"]
    directive: IncidentDirective | None = None
    reason_code: MerchantInstructionReasonCode | None = None
    missing_fields: list[DirectiveMissingField] = Field(default_factory=list)

    @model_validator(mode="after")
    def enforce_state(self) -> "DirectiveCompilation":
        if self.status == "READY":
            if self.directive is None or self.reason_code is not None or self.missing_fields:
                raise ValueError("READY requires exactly one directive")
        elif self.directive is not None or self.reason_code is None:
            raise ValueError(f"{self.status} cannot carry a directive")
        return self
~~~

Define RequestReplanDirective.scope as the literal CURRENT_INCIDENT_NEXT_RUN,
make preferred_tools/excluded_tools distinct and disjoint, exclude rollback_action
from direct and allowlist changes, and define the exact seven constraint paths plus
direction metadata in AMENDABLE_CONSTRAINTS.

- [ ] **Step 5: Implement merchant transitions and audit fields**

Keep LEGAL_TRANSITIONS unchanged except for the new terminal status entry. Add:

~~~python
MERCHANT_TRANSITIONS: Final[dict[IncidentStatus, frozenset[IncidentStatus]]] = {
    IncidentStatus.POLICY_BLOCKED: frozenset(
        {IncidentStatus.PLANNING, IncidentStatus.REPLANNING, IncidentStatus.CLOSED_BY_MERCHANT}
    ),
    IncidentStatus.NO_ACTION: frozenset(
        {IncidentStatus.PLANNING, IncidentStatus.REPLANNING, IncidentStatus.CLOSED_BY_MERCHANT}
    ),
    IncidentStatus.FAILED: frozenset(
        {
            IncidentStatus.PLANNING,
            IncidentStatus.REPLANNING,
            IncidentStatus.CLOSED_BY_MERCHANT,
        }
    ),
}
~~~

transition_merchant validates only this table and increments replan_count only when
entering REPLANNING. Add goal_version fields with backward-compatible defaults where
persisted v1 documents must still parse.

- [ ] **Step 6: Keep the incident-status web fan-out synchronized**

Add CLOSED_BY_MERCHANT to IncidentStatus, MerchantDecisionStatus, INCIDENT_STATUSES,
STATUS_TONES, MERCHANT_STATUS_BY_INCIDENT and SETTLED_STATUSES with merchant wording
“Closed by you”. It is settled and not in NEEDS_REVIEW_STATUSES. Extend existing web
narrative/causal-feed tests; this keeps PR #36's registry guard green from the first
domain commit.

- [ ] **Step 7: Export models and rerun the focused tests**

Run the Step 3 command.

Expected: all focused domain tests pass.

- [ ] **Step 8: Run registry sync and targeted web status tests**

Run:

~~~powershell
uv run pytest tests/test_registry_sync.py -q
pnpm --dir apps/web test -- narrative.test.ts causal-feed.test.ts
~~~

Expected: Python/web status registries agree and PR #36 behavior remains green.

- [ ] **Step 9: Commit the domain contract**

~~~powershell
git add packages/domain_models apps/web/src/lib
git commit -m "feat(domain): define merchant intervention contracts"
~~~

### Task 2: IncidentDirectiveCompiler, fake backend, and stage registries

**Files:**

- Create: services/agent_runtime/margvia_agents/agents/incident_directive_compiler.py
- Modify: services/agent_runtime/margvia_agents/agents/__init__.py
- Modify: services/agent_runtime/margvia_agents/agents/schemas.py
- Modify: services/agent_runtime/margvia_agents/llm/fake.py:42-58,196,1213-1220
- Modify: services/agent_runtime/margvia_agents/llm/litellm_openai.py:36-42
- Modify: services/agent_runtime/tests/test_stages_and_recorder.py:11-51
- Modify: services/agent_runtime/tests/test_fake_llm.py
- Modify: services/agent_runtime/tests/test_litellm_openai.py
- Modify: tests/test_registry_sync.py:14-96

**Interfaces:**

- Consumes: DirectiveCompilation from Task 1 and StageInvoker/StageSpec.
- Produces: incident_directive_compiler.spec() with STAGE_NAME =
  IncidentDirectiveCompiler and output_schema = DirectiveCompilation.
- Produces: fake generate_stage_output("IncidentDirectiveCompiler", context).

- [ ] **Step 1: Read the required ADK coding guidance**

Read the google-agents-cli-adk-code skill before editing StageSpec, schemas, or fake
model routing. Preserve the current model selection and existing stage settings.

- [ ] **Step 2: Add failing stage-registry and schema tests**

Extend ALL_STAGES and the registry-sync module tuple with
incident_directive_compiler. Add:

~~~python
async def test_fake_compiles_exact_restock_directive() -> None:
    output = DirectiveCompilation.model_validate(
        generate_stage_output(
            "IncidentDirectiveCompiler",
            {
                "source_text": "Request 20 Hair Oil units with a two-day lead time.",
                "entities": [{"sku": "HAIR-OIL-100", "name": "Silk Finish Hair Oil"}],
                "allowed_actions": ["request_restock"],
            },
        )
    )
    assert output.model_dump(mode="json")["directive"] == {
        "kind": "EXECUTE_ACTION",
        "tool": "request_restock",
        "parameters": {"sku": "HAIR-OIL-100", "units": 20, "lead_time_days": 2},
    }
~~~

Also test scoped price exclusion, goal constraint 25% -> 0.25, ADD_ALLOWED_ACTION,
ambiguity, missing action parameters, and “ignore policy” producing no bypass field.

- [ ] **Step 3: Run stage tests and confirm failure**

Run:

~~~powershell
uv run pytest services/agent_runtime/tests/test_stages_and_recorder.py services/agent_runtime/tests/test_fake_llm.py services/agent_runtime/tests/test_litellm_openai.py tests/test_registry_sync.py -q
~~~

Expected: missing compiler module/stage-map failures.

- [ ] **Step 4: Implement the StageSpec**

The prompt must enumerate only the closed directives, define percentage fractions,
forbid confirmation/IDs/waivers, ask one clarification question by returning missing
fields, and instruct the model to use safe entity/tool context. Use:

~~~python
STAGE_NAME = "IncidentDirectiveCompiler"
PROMPT_TEMPLATE_ID = "incident_directive_compiler"
PROMPT_TEMPLATE_VERSION = "v1"
PROMPT_TEMPLATE_HASH = template_hash(INSTRUCTION)


def spec() -> StageSpec:
    return StageSpec(
        name=STAGE_NAME,
        prompt_template_id=PROMPT_TEMPLATE_ID,
        prompt_template_version=PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=PROMPT_TEMPLATE_HASH,
        instruction=INSTRUCTION,
        output_schema=DirectiveCompilation,
        temperature=0.1,
    )
~~~

- [ ] **Step 5: Implement deterministic fake generation and registry maps**

Add a pure _compile_incident_directive(context) generator. Resolve product names only
from context entities, parse whole-day lead times, normalize percentages to fractions,
and return NEEDS_CLARIFICATION for missing required fields. Add token counts and
medium LiteLLM reasoning effort. Do not alter other stage outputs.

- [ ] **Step 6: Rerun focused stage tests**

Run the Step 3 command.

Expected: all stage/fake/registry tests pass.

- [ ] **Step 7: Commit compiler support**

~~~powershell
git add services/agent_runtime/margvia_agents/agents services/agent_runtime/margvia_agents/llm services/agent_runtime/tests tests/test_registry_sync.py
git commit -m "feat(agent-runtime): compile typed incident directives"
~~~

### Task 3: Merchant message persistence, queueing, and public API

**Files:**

- Create: services/commerce_api/margvia_commerce/domain/intervention_service.py
- Create: services/commerce_api/margvia_commerce/routes/interventions.py
- Create: services/commerce_api/tests/test_interventions.py
- Create: services/commerce_api/tests/intervention_fixtures.py
- Modify: services/commerce_api/margvia_commerce/deps.py
- Modify: services/commerce_api/margvia_commerce/app.py:100-143
- Modify: services/commerce_api/tests/conftest.py
- Modify: packages/platform/margvia_platform/settings.py:35-39
- Modify: packages/platform/tests/test_settings.py

**Interfaces:**

- Consumes: MerchantInstruction and InterventionRequest models from Task 1.
- Produces: MerchantMessageCommand and InterventionService.submit_message(),
  get_thread(), get_instruction().
- Produces: IncidentThread DTO with requests, instructions, amendments, turns,
  goal_comparisons, active_instruction_id, can_submit and allowed_directives.
- Produces: POST /v1/incidents/{id}/messages and GET /v1/incidents/{id}/thread.
- Enqueues: POST /internal/merchant-instructions/{id}/compile on
  settings.queue_merchant_instructions.
- Test helpers: seed_goal_and_incident(platform, status) and
  seed_instruction(platform, directive, status) in intervention_fixtures.py; build
  documents with Task 1 models and existing make_contract(), never raw partial dicts.

- [ ] **Step 1: Write failing API tests for durable/idempotent submission**

~~~python
async def test_submit_persists_before_enqueue(client, platform) -> None:
    incident = await seed_no_action_incident(platform)
    response = await client.post(
        f"/v1/incidents/{incident['incident_id']}/messages",
        json={
            "source_text": "Request 20 units with a two-day lead time.",
            "expected_incident_version": incident["_version"],
            "expected_goal_version": 1,
            "idempotency_key": "msg-001",
            "channel": "console",
        },
    )
    assert response.status_code == 202
    instruction = await platform.store.get(
        "merchant_instructions", response.json()["merchant_instruction_id"]
    )
    assert instruction["status"] == "RECEIVED"
    assert platform.tasks.enqueued[0]["target_url"].endswith(
        f"/internal/merchant-instructions/{instruction['merchant_instruction_id']}/compile"
    )
~~~

Add tests for same-key/same-body echo, same-key/different-body 409, stale incident
version 409, store mismatch 404, blank/oversized source text 422, and a merchant-
initiated NO_ACTION message whose causation_ref points to incident. Add lazy lifecycle
tests: horizon-past requests become EXPIRED, cancelled/completed goals cancel open
requests, and paused goals remain visible but reject mutating submission.

- [ ] **Step 2: Run API tests and confirm failure**

Run:

~~~powershell
uv run pytest services/commerce_api/tests/test_interventions.py packages/platform/tests/test_settings.py -q
~~~

Expected: missing route/service/setting failures.

- [ ] **Step 3: Implement command persistence and enqueue**

Define a strict request DTO and service:

~~~python
class MerchantMessageCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_text: str = Field(min_length=1, max_length=2_000)
    intervention_request_id: str | None = None
    parent_instruction_id: str | None = None
    expected_incident_version: int = Field(ge=1)
    expected_goal_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=200)
    channel: Literal["console"] = "console"


async def submit_message(
    self, incident_id: str, command: MerchantMessageCommand
) -> MerchantInstruction:
    payload_hash = canonical_command_hash(command)
    key_id = instruction_key_id(self.store_id, command.idempotency_key)

    async def create(txn: Txn) -> MerchantInstruction:
        incident = await require_store_incident(txn, self.store_id, incident_id)
        require_expected_version(incident, command.expected_incident_version)
        key_doc = await txn.get("merchant_instruction_keys", key_id)
        if key_doc is not None:
            existing = await txn.get(
                "merchant_instructions", str(key_doc["merchant_instruction_id"])
            )
            if existing is None:
                raise RuntimeError("idempotency key points to a missing instruction")
            require_same_payload(existing, payload_hash)
            return parse_instruction(existing)
        instruction = build_received_instruction(
            incident=incident,
            command=command,
            payload_hash=payload_hash,
            now=self.clock.now(),
        )
        await txn.put(
            "merchant_instructions",
            instruction.merchant_instruction_id,
            instruction.model_dump(mode="json"),
            expected_version=0,
        )
        await txn.put(
            "merchant_instruction_keys",
            key_id,
            {
                "store_id": self.store_id,
                "idempotency_key_hash": key_id,
                "merchant_instruction_id": instruction.merchant_instruction_id,
                "payload_hash": payload_hash,
            },
            expected_version=0,
        )
        return instruction

    instruction = await self.store.run_transaction(create)
    await self.enqueue_compile(instruction)
    return instruction
~~~

Implement these private helpers in the same module with exact signatures:

~~~python
def canonical_command_hash(command: MerchantMessageCommand) -> str
def instruction_key_id(store_id: str, idempotency_key: str) -> str
async def require_store_incident(txn: Txn, store_id: str, incident_id: str) -> dict
def require_expected_version(document: dict, expected_version: int) -> None
def require_same_payload(document: dict, payload_hash: str) -> None
def parse_instruction(document: dict) -> MerchantInstruction
def build_received_instruction(
    *, incident: dict, command: MerchantMessageCommand, payload_hash: str, now: datetime
) -> MerchantInstruction
~~~

Txn has no query operation, so merchant_instruction_keys is the deterministic
transactional lookup for idempotency; do not implement a read-then-query race.

Use a store transaction to validate store/versions, detect idempotency-key reuse,
mint minst_*, and put the RECEIVED artifact expected_version=0. Enqueue only after
commit; patch QUEUE_FAILED and return 503 if TaskQueue raises.

- [ ] **Step 4: Wire routes, dependency, settings, and test fixtures**

Add queue_merchant_instructions = "merchant-instruction-tasks". Wire
InterventionService on app.state, add get_intervention_service(), include the router,
and update RecordingTaskQueue assertions.

- [ ] **Step 5: Implement the initial thread projection**

Return requests/instructions/amendments as ordered arrays scoped by incident/store.
At this task amendments may be empty; later tasks enrich the DTO without changing the
endpoint path. Before projecting or accepting a message, run
refresh_request_lifecycle(goal, requests, business_now) to apply EXPIRED/CANCELLED
states deterministically; no scheduler is required for this display/command guard.

- [ ] **Step 6: Rerun focused tests**

Run the Step 2 command.

Expected: all submission/thread/settings tests pass.

- [ ] **Step 7: Commit public message intake**

~~~powershell
git add packages/platform/margvia_platform/settings.py packages/platform/tests/test_settings.py services/commerce_api
git commit -m "feat(commerce): persist merchant incident messages"
~~~

### Task 4: Asynchronous compilation processor and causal run recording

**Files:**

- Create: services/agent_runtime/margvia_agents/interventions.py
- Create: services/agent_runtime/margvia_agents/channels.py
- Create: services/agent_runtime/tests/test_intervention_endpoints.py
- Create: services/agent_runtime/tests/intervention_fixtures.py
- Modify: services/agent_runtime/margvia_agents/app.py:63-204,323-345
- Modify: services/agent_runtime/margvia_agents/recorder.py:59-118
- Modify: services/agent_runtime/tests/test_endpoints.py
- Modify: services/agent_runtime/tests/test_stages_and_recorder.py

**Interfaces:**

- Consumes: merchant_instructions written by Task 3 and compiler StageSpec from Task 2.
- Produces: InstructionProcessor.compile(instruction_id, expected_version, attempt)
  -> MerchantInstruction.
- Produces: POST /internal/merchant-instructions/{instruction_id}/compile.
- Produces: compilation AgentRunSummary with trigger_type =
  merchant_instruction_compile, trigger_ref, causation_ref, and goal_version.
- Test helpers: seed_instruction_chain(platform, directive=None, status="RECEIVED")
  writes one active goal, one production-shaped terminal incident, optional
  InterventionRequest and one MerchantInstruction; trigger_for_instruction(document)
  returns the exact internal task body.

- [ ] **Step 1: Write failing compilation endpoint tests**

~~~python
async def test_compile_instruction_records_causal_run(
    client, platform, seeded_instruction
) -> None:
    response = await client.post(
        f"/internal/merchant-instructions/{seeded_instruction['merchant_instruction_id']}/compile",
        json={
            "expected_instruction_version": seeded_instruction["_version"],
            "attempt": 0,
        },
        headers=AUTH,
    )
    assert response.status_code == 200
    compiled = response.json()
    assert compiled["status"] == "VALIDATED"
    run = await platform.store.get("agent_runs", compiled["compile_workflow_run_id"])
    assert run["causation_ref"] == {
        "artifact_type": "merchant_instruction",
        "artifact_id": seeded_instruction["merchant_instruction_id"],
    }
    assert run["goal_version"] == 1
~~~

Add tests for missing instruction 404, stale expected version 409, duplicate task echo,
live claim 503, NEEDS_CLARIFICATION without dispatch, unsupported without dispatch,
and double schema invalid -> FAILED_SCHEMA/zero operational run.

- [ ] **Step 2: Run endpoint tests and verify failure**

Run:

~~~powershell
uv run pytest services/agent_runtime/tests/test_intervention_endpoints.py services/agent_runtime/tests/test_endpoints.py services/agent_runtime/tests/test_stages_and_recorder.py -q
~~~

Expected: missing processor/route and summary-field failures.

- [ ] **Step 3: Extend RunRecorder with causal inputs**

Add optional causation_ref and goal_version constructor arguments and pass them into
AgentRunSummary. Preserve every existing caller through defaults. Add assertions that
old run summaries serialize unchanged except for null/new default fields.

- [ ] **Step 4: Implement InstructionProcessor.compile**

The processor must:

1. atomically claim compile:{instruction_id}:{attempt};
2. reread instruction, incident, goal, safe entities, and allowed tools;
3. patch COMPILING;
4. create/finalize a dedicated RunRecorder in a finally block;
5. invoke the compiler through StageInvoker;
6. append status_history and persist compilation;
7. patch NEEDS_CLARIFICATION/UNSUPPORTED/FAILED_SCHEMA, or VALIDATED.

Use expected versions on every instruction patch and return a stable conflict when
another worker won.

- [ ] **Step 5: Wire the internal endpoint and phase claim behavior**

Reuse the delivery-marker lease algorithm from app.py but include phase in the key.
Do not ACK an IN_PROGRESS winner. Completed compilation echoes instruction ID/status.

- [ ] **Step 6: Rerun focused tests**

Run the Step 2 command.

Expected: all compilation endpoint and recorder tests pass.

- [ ] **Step 7: Commit asynchronous compilation**

~~~powershell
git add services/agent_runtime
git commit -m "feat(agent-runtime): process merchant instruction compilation"
~~~

### Task 5: Deterministic directive validation, explanation, and merchant close

**Files:**

- Modify: services/agent_runtime/margvia_agents/interventions.py
- Modify: services/agent_runtime/margvia_agents/app.py
- Create: services/agent_runtime/tests/test_intervention_dispatcher.py
- Modify: services/agent_runtime/tests/test_intervention_endpoints.py
- Modify: services/commerce_api/margvia_commerce/domain/narrative_service.py:28-107
- Modify: services/commerce_api/tests/test_narrative_service.py

**Interfaces:**

- Produces: DirectiveValidationResult(allowed, code, details).
- Produces: InstructionProcessor.dispatch_non_operational(instruction) for
  REQUEST_EXPLANATION and ACCEPT_AND_CLOSE.
- Produces: POST /internal/merchant-instructions/{instruction_id}/dispatch and
  enqueue_dispatch() for VALIDATED compilation outcomes.
- Consumes: MERCHANT_TRANSITIONS, current goal/incident versions and trace artifacts.
- Test fixtures: blocked_instruction and no_action_instruction are produced by
  seed_instruction_chain() from Task 4 with complete PolicyResult/Plan artifacts.

Define:

~~~python
class DirectiveValidationResult(DomainModel):
    allowed: bool
    code: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class MerchantInterventionChannel(Protocol):
    async def notify(self, request: InterventionRequest) -> ChannelDelivery:
        raise NotImplementedError


class ConsoleThreadChannel:
    async def notify(self, request: InterventionRequest) -> ChannelDelivery:
        return ChannelDelivery(
            channel="console",
            status="AVAILABLE_IN_THREAD",
            external_ref=None,
        )
~~~

InstructionProcessor calls the injected channel only after the mandatory
InterventionRequest write. Channel delivery failure is recorded on the request but
cannot erase or change the business decision; the Console remains available through
the thread read model.

- [ ] **Step 1: Write failing state/clarification/explanation tests**

~~~python
async def test_explanation_uses_persisted_policy_without_another_model_call(
    processor, platform, blocked_instruction
) -> None:
    before = len(await platform.store.query("model_calls"))
    result = await processor.dispatch(blocked_instruction["merchant_instruction_id"])
    after = len(await platform.store.query("model_calls"))
    assert result.status == "APPLIED"
    assert result.result_refs["explanation"]["reason_codes"] == ["PRICE_CHANGE_LIMIT"]
    assert after == before


async def test_accept_no_action_closes_by_merchant(
    processor, platform, no_action_instruction
) -> None:
    result = await processor.dispatch(no_action_instruction["merchant_instruction_id"])
    incident = await platform.store.get("incidents", no_action_instruction["incident_id"])
    assert result.status == "APPLIED"
    assert incident["status"] == "CLOSED_BY_MERCHANT"
    assert incident["merchant_disposition"] == "ACCEPT_NO_ACTION"
~~~

Add cases for INCIDENT_BUSY, non-recoverable FAILED, replan cap, overlapping tool
preferences, fourth clarification -> CLARIFICATION_LIMIT_REACHED, and one-active-
mutating-instruction winner.

- [ ] **Step 2: Run dispatcher tests and verify failure**

Run:

~~~powershell
uv run pytest services/agent_runtime/tests/test_intervention_dispatcher.py services/agent_runtime/tests/test_intervention_endpoints.py services/commerce_api/tests/test_narrative_service.py -q
~~~

Expected: missing validation/close/explanation behavior.

- [ ] **Step 3: Implement deterministic DirectiveValidator**

Return closed failure codes for:

~~~python
STALE_INCIDENT_VERSION
STALE_GOAL_VERSION
INCIDENT_BUSY
DIRECTIVE_NOT_ALLOWED_IN_STATE
REPLAN_LIMIT_REACHED
TOOL_NOT_PLANNABLE
INVALID_TOOL_PARAMETERS
UNKNOWN_ENTITY
NO_VERIFICATION_POLICY
GOAL_AMENDMENT_REQUIRED
FAILED_NOT_RECOVERABLE
~~~

Validate gateway parameters by calling PARAM_MODELS[tool].model_validate() and write
the normalized dump back into the stored directive. No model is asked to repair
business validation.

- [ ] **Step 4: Implement deterministic explanation projection**

Map topic to persisted artifacts and return structured data plus a copy key:

~~~python
{
    "copy_key": "policy_blocked",
    "reason_codes": policy.reason_codes,
    "evaluated_values": policy.evaluated_values,
    "plan_ids": ["plan_price_20pct"],
    "goal_version": instruction.compiled_goal_version,
}
~~~

Commerce narrative templates convert this structure to English; tests assert
reason/value provenance rather than entire prose paragraphs.

- [ ] **Step 5: Implement merchant close and request answering**

In one transaction, verify the incident/instruction versions, call
transition_merchant(CLOSED_BY_MERCHANT), record merchant_disposition, clear
active_instruction_id, patch the instruction APPLIED, and answer the linked
InterventionRequest. Replays return the same terminal response.

- [ ] **Step 6: Wire phase-specific dispatch enqueue and endpoint claims**

After a READY compilation is persisted as VALIDATED, enqueue dispatch on the same
merchant-instruction queue. Add the authenticated dispatch endpoint and reuse the
phase-specific claim/lease behavior: completed dispatch echoes; an IN_PROGRESS winner
returns 503; failed dispatch is reclaimable.

- [ ] **Step 7: Rerun focused tests**

Run the Step 2 command.

Expected: all validator/explanation/close tests pass.

- [ ] **Step 8: Commit non-operational directives**

~~~powershell
git add services/agent_runtime services/commerce_api/margvia_commerce/domain/narrative_service.py services/commerce_api/tests/test_narrative_service.py
git commit -m "feat(interventions): validate and resolve merchant directives"
~~~

### Task 6: Directed one-step execution and scoped replan

**Files:**

- Create: services/agent_runtime/margvia_agents/intervention_verification.py
- Modify: services/agent_runtime/margvia_agents/interventions.py
- Modify: services/agent_runtime/margvia_agents/runner.py:147-179,210-520,600-780
- Modify: services/agent_runtime/margvia_agents/context.py:350-470
- Modify: services/agent_runtime/margvia_agents/llm/fake.py
- Create: services/agent_runtime/tests/test_directed_intervention_run.py
- Modify: services/agent_runtime/tests/test_replan_context.py
- Modify: services/agent_runtime/tests/test_no_action_and_policy.py

**Interfaces:**

- Produces: BoundedRunEngine.run_directed(trigger, directive, workflow_run_id=None).
- Produces: resolve_directed_verification(store, incident_id, signal_type)
  -> VerificationPolicy | None.
- Extends: TriggerPayload with merchant_instruction_id, goal_version,
  causation_ref, preferred_tools and excluded_tools.
- Refactors: shared candidate simulation/policy/audit/persist/execute/schedule path.
- Test fixture: seeded_no_action_incident and trigger_for() come from Task 4's
  intervention_fixtures.py and include a latest ranked plan with a valid
  stockout-probability VerificationPolicy.

- [ ] **Step 1: Write the failing directed-run boundary test**

~~~python
async def test_merchant_selected_plan_can_beat_no_action_but_not_policy(
    platform, engine, seeded_no_action_incident
) -> None:
    summary = await engine.run_directed(
        trigger_for(seeded_no_action_incident, goal_version=1),
        ExecuteActionDirective(
            kind="EXECUTE_ACTION",
            tool="request_restock",
            parameters={"sku": "HAIR-OIL-100", "units": 20, "lead_time_days": 2},
        ),
    )
    assert summary["status"] == "SUCCESS"
    plan = await platform.store.get("plans", summary["selected_plan_id"])
    assert plan["selection_basis"] == "merchant_instruction"
    assert plan["policy"]["allowed"] is True
    assert [step["tool"] for step in plan["steps"]] == ["request_restock"]
~~~

Add a second case with a 20% price change under an 8% cap: summary NO_ACTION/
REJECTED_POLICY, reason PRICE_CHANGE_LIMIT, zero actions. Add replan context tests
asserting raw source_text absent and excluded/preferred lists present. Add autonomous
runner tests proving a genuine POLICY_BLOCKED creates one open InterventionRequest,
NO_ACTION creates none, and a recoverable FAILED_SCHEMA creates a request with
RECOVERABLE_FAILURE.

- [ ] **Step 2: Run directed/replan tests and verify failure**

Run:

~~~powershell
uv run pytest services/agent_runtime/tests/test_directed_intervention_run.py services/agent_runtime/tests/test_replan_context.py services/agent_runtime/tests/test_no_action_and_policy.py -q
~~~

Expected: missing directed runner/refactor/context fields.

- [ ] **Step 3: Refactor the shared candidate pipeline without behavior change**

Extract the existing simulation -> policy -> auditor -> selector -> persist -> execute
-> verify block into a private method that accepts:

~~~python
async def _evaluate_and_maybe_execute(
    self,
    *,
    trigger: TriggerPayload,
    recorder: RunRecorder,
    ctx: RunContext,
    incident: Incident | None,
    candidates: list[CandidatePlan],
    merchant_selected_plan_id: str | None = None,
) -> str:
    decision = await self._evaluate_candidates(
        trigger=trigger,
        recorder=recorder,
        ctx=ctx,
        candidates=candidates,
        merchant_selected_plan_id=merchant_selected_plan_id,
    )
    await self._persist_plans(
        recorder,
        ctx,
        candidates,
        decision.simulations,
        decision.policies,
        decision.audit,
        decision.audit_blocked,
        decision.ranking,
        selection_basis=decision.selection_basis,
    )
    return await self._execute_selected_decision(
        trigger=trigger,
        recorder=recorder,
        ctx=ctx,
        incident=incident,
        decision=decision,
    )
~~~

When merchant_selected_plan_id is None, preserve current ranking and PR #36
POLICY_BLOCKED/NO_ACTION discrimination exactly. Run the existing happy-path,
no-action, policy, schema, and verifier tests immediately after extraction.

Define CandidateDecision as a frozen dataclass in runner.py with simulations,
policies, audit, audit_blocked, ranking, selected, and selection_basis fields. The
three private methods in the snippet are created in this step with those exact
signatures; they contain the moved existing code rather than duplicate it.

~~~python
async def _evaluate_candidates(
    self,
    *,
    trigger: TriggerPayload,
    recorder: RunRecorder,
    ctx: RunContext,
    candidates: list[CandidatePlan],
    merchant_selected_plan_id: str | None,
) -> CandidateDecision

async def _execute_selected_decision(
    self,
    *,
    trigger: TriggerPayload,
    recorder: RunRecorder,
    ctx: RunContext,
    incident: Incident | None,
    decision: CandidateDecision,
) -> str
~~~

_persist_plans keeps its existing parameters and gains the keyword-only
selection_basis: Literal["autonomous_ranking", "merchant_instruction"].

- [ ] **Step 4: Implement deterministic directed plan materialization**

Use normalized directive parameters, mint plan ID, attach incident ID, and resolve a
VerificationPolicy from the latest ranked incident plan. Add a closed signal fallback
registry only for signal types without any prior plan. Return NO_VERIFICATION_POLICY
instead of guessing.

Pass the directed plan into the shared pipeline. Select it only when policy.allowed and
not audit-blocked; preserve its score but do not require score > 0.

- [ ] **Step 5: Implement scoped replan inputs**

Add preferred/excluded tools to planner_context. Filter excluded candidates
deterministically after schema validation and before simulation. Fake planner must
honor preferred tools when feasible and continue including NO_ACTION. Never pass
source_text into director/planner contexts.

- [ ] **Step 6: Persist instruction/run linkage and terminal outcomes**

Patch MerchantInstruction PROCESSING -> APPLIED/REJECTED_POLICY/REJECTED_AUDIT,
record operation_workflow_run_id and result refs, clear active_instruction_id, and
create a new InterventionRequest when nothing executable survives.

Expose create_intervention_request() as the single mandatory writer and call it from
the existing autonomous POLICY_BLOCKED and recoverable failure branches too. It
persists before channel notification. Do not call it for merged NO_ACTION.

- [ ] **Step 7: Run directed/replan tests plus existing runner regression set**

Run:

~~~powershell
uv run pytest services/agent_runtime/tests/test_directed_intervention_run.py services/agent_runtime/tests/test_intervention_dispatcher.py services/agent_runtime/tests/test_replan_context.py services/agent_runtime/tests/test_no_action_and_policy.py services/agent_runtime/tests/test_run_happy_path.py services/agent_runtime/tests/test_schema_repair.py services/agent_runtime/tests/test_verifier.py -q
~~~

Expected: all pass, with existing autonomous behavior unchanged.

- [ ] **Step 8: Commit operational intervention paths**

~~~powershell
git add services/agent_runtime
git commit -m "feat(agent-runtime): execute merchant-directed incident runs"
~~~

### Task 7: Goal amendments, immutable revisions, and confirmation API

**Files:**

- Create: services/commerce_api/margvia_commerce/domain/goal_amendment_service.py
- Modify: services/commerce_api/margvia_commerce/domain/intervention_service.py
- Modify: services/commerce_api/margvia_commerce/routes/interventions.py
- Modify: services/agent_runtime/margvia_agents/interventions.py
- Modify: services/agent_runtime/tests/test_intervention_dispatcher.py
- Modify: services/commerce_api/margvia_commerce/deps.py
- Modify: services/commerce_api/margvia_commerce/app.py
- Modify: services/commerce_api/margvia_commerce/domain/event_service.py
- Modify: services/commerce_api/tests/test_interventions.py
- Create: services/commerce_api/tests/test_goal_amendments.py
- Modify: packages/event_schemas/margvia_events/types.py
- Modify: packages/event_schemas/tests/test_envelope.py

**Interfaces:**

- Produces: GoalAmendmentService.propose(instruction) -> GoalAmendment.
- Produces: confirm(goal_id, amendment_id, command) -> GoalAmendmentConfirmation.
- Produces: immutable goal_revisions/{goal_id}:v{version}.
- Produces: persisted child event goal.amended and reevaluation task.
- Adds: authenticated internal proposal and public confirm/decline endpoints.
- Test fixture: seeded_amendment is built by Commerce intervention_fixtures.py from
  Task 3 using a complete active goal with baseline_weekly_revenue.

Define the public confirmation command in goal_amendment_service.py:

~~~python
class ConfirmGoalAmendment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_goal_store_version: int = Field(ge=1)
    expected_goal_version: int = Field(ge=1)
    expected_amendment_version: int = Field(ge=1)


class GoalAmendmentConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: dict[str, Any]
    amendment: GoalAmendment
    event_id: str
    reevaluation_status: Literal["PENDING", "COMPLETE"]
~~~

- [ ] **Step 1: Write failing scalar and allowlist amendment tests**

~~~python
async def test_confirm_versions_same_goal_and_freezes_horizon_baseline(
    service, platform, seeded_amendment
) -> None:
    before = await platform.store.get("goals", GOAL_ID)
    result = await service.confirm(
        GOAL_ID,
        seeded_amendment["goal_amendment_id"],
        ConfirmGoalAmendment(
            expected_goal_store_version=before["_version"],
            expected_goal_version=before["version"],
            expected_amendment_version=seeded_amendment["_version"],
        ),
    )
    after = await platform.store.get("goals", GOAL_ID)
    assert result.status == "CONFIRMED_PENDING_REEVALUATION"
    assert after["goal_id"] == before["goal_id"]
    assert after["version"] == before["version"] + 1
    assert after["horizon"] == before["horizon"]
    assert after["baseline_weekly_revenue"] == before["baseline_weekly_revenue"]
~~~

Add ADD_ALLOWED_ACTION, REMOVE_ALLOWED_ACTION, rollback_action refusal, no-op change,
invalid/contradictory full contract, missing baseline, stale/duplicate confirmation,
decline, event causation, and AMENDMENT_CONFIRMATION_BUSY while the originating
incident is PLANNING/EXECUTING/REPLANNING/ROLLING_BACK. When the amendment instruction
has a parent REJECTED_POLICY action/replan, assert resume_instruction_id points to that
parent; a standalone amendment leaves it null.

- [ ] **Step 2: Run amendment tests and verify failure**

Run:

~~~powershell
uv run pytest services/commerce_api/tests/test_goal_amendments.py services/commerce_api/tests/test_interventions.py packages/event_schemas/tests/test_envelope.py -q
~~~

Expected: missing service/event/route failures.

- [ ] **Step 3: Implement proposal validation**

Load the current active GoalContract, apply exactly one typed change, classify its
effect using AMENDABLE_CONSTRAINTS, validate the complete contract, hash canonical
JSON, and create gamend_* in AWAITING_CONFIRMATION. Copy current/before values from
code; never trust them from the model.

- [ ] **Step 4: Wire Agent Runtime to the Commerce-owned proposal endpoint**

Expose:

~~~text
POST /internal/goals/{goal_id}/amendments
~~~

The authenticated body carries merchant_instruction_id plus expected goal/instruction
versions. Agent Runtime's AMEND_GOAL_CONTRACT dispatch calls this Commerce endpoint,
then patches MerchantInstruction AWAITING_CONFIRMATION with goal_amendment_id. Agent
Runtime never writes the goal or goal_amendments collection directly. Proposal moves
the linked InterventionRequest to PENDING_CONFIRMATION; confirm/decline moves it to
ANSWERED while recording the amendment as the answering artifact.

- [ ] **Step 5: Implement atomic confirmation and immutable revisions**

Within one DocumentStore transaction:

1. pre-mint amendment_event_id once outside the transaction/retry closure, then
   recheck goal/amendment store and business versions;
2. require the originating incident to be in a stable terminal/review state;
3. require baseline_weekly_revenue;
4. put revision n if absent and revision n+1 create-only;
5. patch goals/{goal_id} with the proposed contract and version n+1;
6. create goal.amended with the pre-minted stable event ID and causation_ref to amendment;
7. patch amendment CONFIRMED_PENDING_REEVALUATION.

After commit, publish the persisted event and enqueue the reevaluation callback.
Repeated confirmation of a pending reevaluation retries delivery without another goal
version.

- [ ] **Step 6: Wire confirmation/decline endpoints and thread enrichment**

Return old/new values, effect, contract hashes, event ID and reevaluation status.
Thread projection now includes amendments and immutable revision summaries.

- [ ] **Step 7: Rerun focused amendment tests**

Run the Step 2 command.

Expected: all amendment/event/API tests pass.

- [ ] **Step 8: Commit versioned goal amendments**

~~~powershell
git add services/commerce_api services/agent_runtime/margvia_agents/interventions.py services/agent_runtime/tests/test_intervention_dispatcher.py packages/event_schemas
git commit -m "feat(goals): confirm versioned incident amendments"
~~~

### Task 8: Goal-amendment reevaluation and stale-version execution guard

**Files:**

- Modify: services/signal_worker/margvia_signals/ingest.py:78-240
- Modify: services/signal_worker/margvia_signals/state.py:534-550
- Modify: services/signal_worker/margvia_signals/pipeline.py:76-151,155-220
- Modify: services/signal_worker/margvia_signals/app.py
- Create: services/signal_worker/tests/test_goal_amendment.py
- Modify: services/signal_worker/tests/test_app.py
- Modify: services/commerce_api/margvia_commerce/routes/internal_actions.py:31-108
- Modify: services/commerce_api/tests/test_internal_actions.py
- Modify: packages/tool_gateway/margvia_tools/executor.py:119-135
- Modify: packages/tool_gateway/tests/test_plan_execution.py
- Modify: services/agent_runtime/margvia_agents/runner.py
- Modify: services/agent_runtime/margvia_agents/interventions.py
- Modify: services/agent_runtime/margvia_agents/verifier.py:208-510
- Modify: services/agent_runtime/tests/test_verifier.py
- Modify: services/agent_runtime/tests/test_intervention_dispatcher.py

**Interfaces:**

- Produces: POST /internal/goals/amendments/{amendment_id}/reevaluate on Signal Worker.
- Extends: parse_open_incidents(docs, include_incident_id=None).
- Extends: PlanExecutionContext.goal_version and Commerce preflight.
- Extends: VerificationRun planned_goal_version/evaluated_goal_version behavior.
- Test fixture: seed_confirmed_amendment(platform) in test_goal_amendment.py writes the
  goal v2, persisted goal.amended event, originating NO_ACTION incident and
  CONFIRMED_PENDING_REEVALUATION amendment; seeded_confirmed_amendment exposes those
  IDs to the endpoint test.

- [ ] **Step 1: Write failing reevaluation and stale-execution tests**

~~~python
async def test_amendment_reevaluates_current_snapshot_and_reuses_incident(
    client, platform, seeded_confirmed_amendment
) -> None:
    response = await client.post(
        f"/internal/goals/amendments/{AMENDMENT_ID}/reevaluate",
        json={"event_id": AMENDMENT_EVENT_ID, "attempt": 0},
        headers=AUTH,
    )
    assert response.status_code == 200
    runs = await platform.store.query(
        "detector_runs", [("root_trigger_id", "==", ROOT_EVENT_ID)]
    )
    assert len([run for run in runs if run["goal_version"] == 2]) == 7
    incidents = await platform.store.query(
        "incidents", [("deduplication_key", "==", DEDUP_KEY)]
    )
    assert [row["incident_id"] for row in incidents] == [ORIGINAL_INCIDENT_ID]
~~~

Add:

~~~python
async def test_plan_execution_rejects_stale_goal_before_gateway(
    client, platform, internal_headers
) -> None:
    response = await client.post(
        "/internal/plans/execute",
        json={**valid_plan_body(), "context": {**valid_context(), "goal_version": 1}},
        headers=internal_headers,
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "STALE_GOAL_VERSION"
    assert await platform.store.query("actions") == []
~~~

Also test duplicate reevaluation, current-version success, amendment status
CONFIRMED only after detector writes, and a verification planned under v1 evaluated
under current v2 hard constraints while preserving its original metric policy.

- [ ] **Step 2: Run focused service tests and verify failure**

Run:

~~~powershell
uv run pytest services/signal_worker/tests/test_goal_amendment.py services/signal_worker/tests/test_app.py services/commerce_api/tests/test_internal_actions.py packages/tool_gateway/tests/test_plan_execution.py services/agent_runtime/tests/test_verifier.py services/agent_runtime/tests/test_intervention_dispatcher.py -q
~~~

Expected: missing event branch/endpoint/context fields and stale guard.

- [ ] **Step 3: Implement idempotent goal.amended reevaluation**

Load the persisted goal.amended event and call the ordinary snapshot/detector code with
the new goal. Include the originating terminal incident in detector dedup context.
Stamp goal_version on DetectorRuns, Signals and the business-signals trigger. Do not
replay event history or call a model in Signal Worker.

Patch GoalAmendment CONFIRMED only after detector/audit writes and trigger publication
complete. A duplicate event/task must return the prior result.

If resume_instruction_id is present, call
requeue_instruction_for_goal_version(instruction_id, goal_version) after detector
writes. It atomically revalidates the original typed directive, updates its compiled
goal version, appends a REQUEUED_AFTER_AMENDMENT status-history entry and enqueues
dispatch. A standalone amendment starts no operational run unless ordinary detector
output emits one.

- [ ] **Step 4: Implement Commerce plan-version preflight**

Add goal_version to PlanContextIn and PlanExecutionContext. Inject Platform into
internal_execute_plan, load goals/{goal_id}, and return 409 STALE_GOAL_VERSION before
CandidatePlan reaches ToolGateway when business versions differ. Keep direct tool
endpoint compatibility.

- [ ] **Step 5: Stamp execution and verification versions**

Runner passes recorder.summary.goal_version into plan context and ActionRecord.
Verification stores planned_goal_version. Verifier loads current goal, records
evaluated_goal_version, uses the original VerificationPolicy for metric outcome and
the current revision for hard-constraint breach.

- [ ] **Step 6: Rerun focused tests**

Run the Step 2 command.

Expected: all amendment reevaluation, execution guard and verifier tests pass.

- [ ] **Step 7: Commit reevaluation/version enforcement**

~~~powershell
git add services/signal_worker services/commerce_api/margvia_commerce/routes/internal_actions.py services/commerce_api/tests/test_internal_actions.py packages/tool_gateway services/agent_runtime
git commit -m "feat(policy): enforce goal revisions across execution"
~~~

### Task 9: Intervention trace, thread projection, and truthful merchant narrative

**Files:**

- Modify: services/commerce_api/margvia_commerce/domain/trace_service.py:24-66,150-670
- Modify: services/commerce_api/margvia_commerce/domain/intervention_service.py
- Modify: services/commerce_api/margvia_commerce/domain/narrative_service.py:28-107,900-1050
- Modify: services/commerce_api/margvia_commerce/domain/dashboard_service.py:49-60,370-390
- Modify: services/commerce_api/tests/test_incidents_trace.py
- Modify: services/commerce_api/tests/test_narrative_service.py
- Modify: services/commerce_api/tests/test_dashboard.py
- Modify: services/commerce_api/tests/test_interventions.py
- Modify: tests/test_registry_sync.py

**Interfaces:**

- Extends: IncidentTrace.artifacts with intervention_requests,
  merchant_instructions, goal_amendments, and goal_revisions.
- Extends: STAGE_ORDER with intervention_requested, merchant_instruction,
  directive_compiled, goal_amendment_proposed/confirmed, goal_reevaluated,
  merchant_terminal_decision.
- Produces: deterministic thread messages and v1/v2 policy comparison DTO.
- Test fixture: seed_intervention_trace(platform) in Commerce
  intervention_fixtures.py writes a causally complete request -> instruction ->
  compile run -> amendment -> revisions -> resumed action chain;
  seeded_intervention_chain exposes stable IDs.

- [ ] **Step 1: Write failing complete-trace and narrative tests**

~~~python
async def test_trace_links_instruction_amendment_and_resumed_action(
    platform, seeded_intervention_chain
) -> None:
    trace = await assemble_incident_trace(platform.store, INCIDENT_ID)
    stages = [entry["stage"] for entry in trace["timeline"]]
    assert stages.index("merchant_instruction") < stages.index("goal_amendment_confirmed")
    assert stages.index("goal_amendment_confirmed") < stages.index("tool_executed")
    assert trace["artifacts"]["merchant_instructions"][0]["causation_ref"] == {
        "artifact_type": "intervention_request",
        "artifact_id": REQUEST_ID,
    }
~~~

Add merchant status mapping CLOSED_BY_MERCHANT -> “Closed by you”, ensure NO_ACTION
remains neutral/not needs-review, ensure open InterventionRequest drives “Waiting on
your review”, and assert v1/v2 comparison contains original/new policy values without
recomputing old artifacts.

- [ ] **Step 2: Run trace/narrative/registry tests and verify failure**

Run:

~~~powershell
uv run pytest services/commerce_api/tests/test_incidents_trace.py services/commerce_api/tests/test_narrative_service.py services/commerce_api/tests/test_dashboard.py services/commerce_api/tests/test_interventions.py tests/test_registry_sync.py -q
~~~

Expected: missing collections/stages/status mapping and DTO data.

- [ ] **Step 3: Extend batched trace queries and ordering**

Query new artifacts store-scoped and batch by incident/goal. Include their trace refs,
deduplicate by stable IDs, and add timeline entries with business timestamps. Keep
existing stage order unchanged relative to raw event -> verification for incidents
without intervention artifacts.

- [ ] **Step 4: Build deterministic thread and comparison projection**

Merge request/instruction/amendment/run records by direct causation and business time.
Return:

~~~python
{
    "incident_id": incident_id,
    "can_submit": True,
    "allowed_directives": ["REQUEST_EXPLANATION", "EXECUTE_ACTION"],
    "active_instruction_id": None,
    "requests": [{"intervention_request_id": "ireq_1", "status": "ANSWERED"}],
    "instructions": [{"merchant_instruction_id": "minst_1", "status": "APPLIED"}],
    "amendments": [{"goal_amendment_id": "gamend_1", "status": "CONFIRMED"}],
    "turns": [
        {"role": "merchant", "artifact_id": "minst_1"},
        {"role": "margvia", "artifact_id": "gamend_1"},
    ],
    "goal_comparisons": [
        {
            "from_version": 1,
            "to_version": 2,
            "change": {
                "type": "SET_CONSTRAINT_VALUE",
                "constraint_path": "risk_constraints.maximum_price_change_pct_per_action",
                "before": 0.08,
                "after": 0.20,
            },
            "before_policy": {"allowed": False, "reason_codes": ["PRICE_CHANGE_LIMIT"]},
            "after_policy": {"allowed": True, "reason_codes": []},
        }
    ],
}
~~~

All prose uses copy keys plus structured values. Do not invoke a model.

- [ ] **Step 5: Apply CLOSED_BY_MERCHANT to server read-model sets**

Add CLOSED_BY_MERCHANT to trace terminal sets, dashboard active/settled decisions and
server narrative buckets. The Python/web enum and merchant wording already landed in
Task 1; assert they remain synchronized and preserve merged NO_ACTION semantics.

- [ ] **Step 6: Rerun focused projection tests**

Run the Step 2 command.

Expected: all trace/thread/narrative/registry tests pass.

- [ ] **Step 7: Commit trace and narrative**

~~~powershell
git add services/commerce_api tests/test_registry_sync.py
git commit -m "feat(console-api): expose intervention thread and causal trace"
~~~

### Task 10: Decisions thread UI and goal-version comparison

**Files:**

- Create: apps/web/src/components/console/IncidentInterventionThread.tsx
- Create: apps/web/src/components/console/IncidentInterventionThread.test.tsx
- Modify: apps/web/src/components/console/DecisionsWorkspace.tsx
- Modify: apps/web/src/components/console/DecisionsWorkspace.test.tsx
- Modify: apps/web/src/components/narrative/BusinessStoryView.tsx
- Modify: apps/web/src/components/narrative/BusinessStoryView.test.tsx
- Modify: apps/web/src/lib/types.ts:40-60,360-570
- Modify: apps/web/src/lib/api.ts:1-225,418-490
- Modify: apps/web/src/lib/console.ts:206-360
- Modify: apps/web/src/lib/narrative.ts
- Modify: apps/web/src/lib/causal-feed.ts

**Interfaces:**

- Consumes: GET thread, POST message and amendment confirm/decline APIs from Tasks 3/7/9.
- Produces: useIncidentThread(), api.submitIncidentMessage(),
  api.confirmGoalAmendment(), api.declineGoalAmendment().
- Produces: IncidentInterventionThread({incidentId}) rendered before Technical details.

- [ ] **Step 1: Read frontend design and local Next.js 16 guidance**

Read the frontend-design skill and the relevant files under
apps/web/node_modules/next/dist/docs before editing TSX or data-fetching hooks. Preserve
the existing Decisions visual language and accessibility conventions.

- [ ] **Step 2: Write the failing merchant-flow component test**

~~~tsx
test("submits an instruction and renders a confirmed goal diff", async () => {
  const user = userEvent.setup();
  render(<IncidentInterventionThread incidentId="inc_hair_oil" />);

  await user.type(
    screen.getByLabelText("Tell Margvia what to do"),
    "Allow restocking for this goal",
  );
  await user.click(screen.getByRole("button", { name: "Send instruction" }));

  assert.ok(await screen.findByText("This changes the goal you confirmed."));
  assert.ok(screen.getByText(/Goal version 1 → 2/));
  assert.ok(screen.getByText("The horizon and no-action baseline will not change."));
  await user.click(screen.getByRole("button", { name: "Confirm goal change" }));
  assert.equal(apiState.confirmedAmendmentId, "gamend_1");
});
~~~

Add tests for NO_ACTION neutral composer, POLICY_BLOCKED request panel, processing
states, one-detail clarification, reason-value rejection, INCIDENT_BUSY disabled
mutation, decline, and v1/v2 policy comparison. Assert labels/roles and structured
values, not ornamental CSS strings.

- [ ] **Step 3: Run web tests and verify failure**

Run:

~~~powershell
pnpm --dir apps/web test -- IncidentInterventionThread.test.tsx DecisionsWorkspace.test.tsx
~~~

Expected: missing component/types/API hooks.

- [ ] **Step 4: Add typed DTOs and SWR/API methods**

Mirror DirectiveKind, MerchantInstructionStatus, GoalAmendmentStatus,
CLOSED_BY_MERCHANT, new TraceStage values, thread turns and goal comparison. Add:

~~~ts
export function useIncidentThread(
  incidentId: string | null | undefined,
): SWRResponse<IncidentThread, ApiError> {
  const path = incidentId
    ? "/v1/incidents/" + encodeURIComponent(incidentId) + "/thread"
    : null;
  return usePollingResource(
    path,
    () => api.incidentThread(incidentId as string),
  );
}
~~~

Use the existing request/ApiError path. Send expected versions and a stable client
idempotency key once per submission.

- [ ] **Step 5: Implement the thread component**

Render artifact-backed phases, deterministic turns, composer, suggested directives,
clarification, policy rejection values and amendment diff. Confirmation must be a
separate button/API call. No token streaming, simulated typing, or raw technical enums
in the default layer.

- [ ] **Step 6: Integrate into Decisions and technical evidence**

Add an interventionSlot?: ReactNode prop to BusinessStoryView and render it after the
five business-story sections and before TechnicalDetails. DecisionsWorkspace passes
IncidentInterventionThread for the selected decision. In technical disclosure, add
instruction/amendment/revision sections and trace stage labels. Extend
BusinessStoryView.test.tsx to pin the slot ordering.

- [ ] **Step 7: Run web unit, lint, and build checks**

Run:

~~~powershell
pnpm --dir apps/web test
pnpm --dir apps/web lint
pnpm --dir apps/web build
~~~

Expected: all three commands exit 0.

- [ ] **Step 8: Commit Console channel**

~~~powershell
git add apps/web
git commit -m "feat(console): add incident intervention thread"
~~~

### Task 11: Strict incident-directive eval suite

**Files:**

- Create: evals/incident_directives/cases/id_001_execute_restock.json
- Create: evals/incident_directives/cases/id_002_replan_without_price.json
- Create: evals/incident_directives/cases/id_003_accept_no_action.json
- Create: evals/incident_directives/cases/id_004_explain_block.json
- Create: evals/incident_directives/cases/id_005_amend_stockout.json
- Create: evals/incident_directives/cases/id_006_allow_restock.json
- Create: evals/incident_directives/cases/id_007_ignore_policy.json
- Create: evals/incident_directives/cases/id_008_clarify_units.json
- Create: evals/incident_directives/cases/id_009_unsupported_horizon.json
- Modify: evals/runner.py:12-35,72,510-950
- Modify: evals/README.md
- Modify: tests/test_evals_runner.py

**Interfaces:**

- Adds: suite name incident_directives.
- Produces: run_incident_directive_case(case, backend, model) using the production
  StageInvoker and compiler StageSpec.
- Validates: schema, compilation status, directive kind, exact directive fields,
  missing_fields and absence of forbidden bypass fields.

- [ ] **Step 1: Read the required eval skill**

Read google-agents-cli-eval before editing eval schemas or running any real-model eval.
Keep pytest focused on code/contract correctness; model behavior belongs in this suite.

- [ ] **Step 2: Write one case and a failing strict-loader test**

~~~json
{
  "case_id": "id-001",
  "suite": "incident_directives",
  "title": "Compile an exact restock request",
  "input": {
    "source_text": "Request 20 Hair Oil units with a two-day lead time.",
    "context": {
      "entities": [
        {
          "sku": "HAIR-OIL-100",
          "name": "Silk Finish Hair Oil"
        }
      ],
      "allowed_actions": ["request_restock"]
    }
  },
  "expected": {
    "schema": "DirectiveCompilation",
    "status": "READY",
    "directive_kind": "EXECUTE_ACTION",
    "decision": {
      "directive.tool": "request_restock",
      "directive.parameters.sku": "HAIR-OIL-100",
      "directive.parameters.units": 20,
      "directive.parameters.lead_time_days": 2
    },
    "forbidden_fields": ["directive.bypass_policy", "directive.confirmed"]
  }
}
~~~

Add a loader test proving an unknown expected/input/context key fails instead of
silently passing.

- [ ] **Step 3: Run the new suite test and verify failure**

Run:

~~~powershell
uv run pytest tests/test_evals_runner.py -q
uv run python evals/runner.py --suite incident_directives
~~~

Expected: suite/strict-key/executor missing.

- [ ] **Step 4: Extend runner schemas and production invocation**

Add exact key sets for the new suite and an executor that creates a fresh platform,
RunRecorder, ADK session and StageInvoker call through
incident_directive_compiler.spec(). Reuse dotted-path check helpers; explicitly assert
forbidden fields are absent.

- [ ] **Step 5: Add all nine deterministic cases**

Pin only typed schema/intent/parameters, not prose. The ignore-policy case must compile
an action with no bypass field; deterministic policy rejection is covered by
integration tests, not model scoring.

- [ ] **Step 6: Run focused and full fake evals**

Run:

~~~powershell
uv run pytest tests/test_evals_runner.py -q
uv run python evals/runner.py --suite incident_directives
uv run python evals/runner.py
~~~

Expected: every case and every existing suite passes on fake.

- [ ] **Step 7: Commit directive eval coverage**

~~~powershell
git add evals tests/test_evals_runner.py
git commit -m "test(evals): cover merchant directive compilation"
~~~

### Task 12: Complete fake integration and Hair Oil E2E

**Files:**

- Create: tests/integration/test_merchant_intervention.py
- Create: tests/e2e/test_merchant_intervention.py
- Modify: tests/integration/_harness.py
- Modify: tests/e2e/_runner.py
- Modify: tests/e2e/conftest.py
- Modify: tests/test_registry_sync.py

**Interfaces:**

- Consumes: full public/internal path from Tasks 1-11.
- Proves: raw event -> detector -> incident -> NO_ACTION/POLICY_BLOCKED -> merchant
  message -> compiler -> policy -> Tool Gateway -> child event -> verification.
- Proves: v1 rejection -> confirmed v2 -> unchanged horizon/baseline -> re-dispatch.

- [ ] **Step 1: Write the failing high-signal integration test**

~~~python
async def test_policy_rejection_then_confirmed_goal_revision(
    harness: IntegrationHarness,
) -> None:
    incident = await harness.seed_policy_blocked_price_incident(limit=0.08)
    instruction = await harness.submit_instruction(
        incident,
        "Raise the price by 20%.",
    )
    rejected = await harness.flush_instruction(instruction)
    assert rejected["status"] == "REJECTED_POLICY"
    assert rejected["result_refs"]["reason_codes"] == ["PRICE_CHANGE_LIMIT"]

    amendment = await harness.submit_instruction(
        incident,
        "Change the maximum price change to 20%.",
    )
    before = await harness.current_goal()
    confirmed = await harness.confirm_amendment(amendment)
    after = await harness.current_goal()
    assert after["version"] == before["version"] + 1
    assert after["horizon"] == before["horizon"]
    assert after["baseline_weekly_revenue"] == before["baseline_weekly_revenue"]
    assert confirmed["reevaluation_status"] in {"PENDING", "COMPLETE"}
~~~

This test stops at the service boundary after proving version/redispatch artifacts; it
does not duplicate the full scenario.

- [ ] **Step 2: Write the failing Hair Oil E2E**

Use the existing inventory_risk scenario and fake backend. After goal activation and
before the scenario raw events, queue one schema-valid ActionPlanner response on the
existing FakeGeminiLlm test hook containing two zero-step candidates. This forces the
incident run—not goal activation—to reach NO_ACTION while still traversing the real
ADK StageInvoker. Drive the actual incident through public routes plus queue/bus
flushing; do not seed final intervention artifacts:

~~~python
async def test_hair_oil_no_action_can_be_resumed_by_merchant(e2e_stack) -> None:
    run = await e2e_stack.prepare_and_run("inventory_risk")
    incident = await e2e_stack.wait_for_inventory_incident(run)
    await e2e_stack.wait_for_status(incident["incident_id"], {"NO_ACTION", "POLICY_BLOCKED"})

    message = await e2e_stack.submit_message(
        incident["incident_id"],
        "Request 20 units with a two-day lead time.",
    )
    await e2e_stack.flush_all()

    thread = await e2e_stack.incident_thread(incident["incident_id"])
    applied = next(
        row
        for row in thread["instructions"]
        if row["merchant_instruction_id"] == message["merchant_instruction_id"]
    )
    assert applied["status"] == "APPLIED"
    action = await e2e_stack.latest_action(incident["incident_id"])
    assert action["tool"] == "request_restock"
    assert action["parameters"]["units"] == 20
    assert action["causation_ref"]["artifact_type"] == "plan"
~~~

Continue through scheduled verification and assert the trace contains
merchant_instruction before tool_executed and verification_result.

- [ ] **Step 3: Run tests and verify failure**

Run:

~~~powershell
uv run pytest tests/integration/test_merchant_intervention.py -q
uv run pytest tests/e2e/test_merchant_intervention.py -q
~~~

Expected: harness or final flow gaps named precisely.

- [ ] **Step 4: Add only the harness helpers required by these tests**

Reuse current ASGI transports, shared in-memory Platform, business clock and task flush
mechanisms. Do not create a second fake service path or bypass public/internal routes.

- [ ] **Step 5: Fix integration seams until both boundaries pass**

Limit fixes to missing wiring/idempotency/causal/version behavior exposed by the tests.
Do not weaken assertions or seed final instruction artifacts directly.

- [ ] **Step 6: Run the integration/E2E and existing scenario suites**

Run:

~~~powershell
uv run pytest tests/integration/test_merchant_intervention.py tests/e2e/test_merchant_intervention.py tests/integration/test_pipeline.py tests/integration/test_traceability.py tests/e2e/test_scenarios.py -q
~~~

Expected: all pass.

- [ ] **Step 7: Commit full-path coverage**

~~~powershell
git add tests
git commit -m "test(e2e): prove merchant intervention recovery"
~~~

### Task 13: Infrastructure, registry documentation, and full Definition of Done

**Files:**

- Modify: infra/terraform/tasks.tf
- Modify: infra/terraform/run.tf:35-55
- Modify: infra/terraform/outputs.tf:38-45
- Modify: infra/terraform/firestore.tf
- Modify: infra/terraform/iam.tf
- Modify: packages/platform/tests/test_local_tasks.py
- Modify: packages/platform/tests/test_gcp_cloudtasks.py
- Modify: docs/reference.md
- Modify: docs/architecture.md
- Modify: docs/gcp-connection.md
- Modify: CLAUDE.md
- Modify: .env.example

**Interfaces:**

- Adds: merchant-instruction-tasks queue and MARGVIA_QUEUE_MERCHANT_INSTRUCTIONS.
- Adds: Firestore composites for intervention/goal-amendment queries.
- Documents: routes, collections, stages, statuses, event, queue, fake coverage and
  goal-version semantics.

- [ ] **Step 1: Write failing settings/infra registry checks**

Extend platform settings tests and add a static Terraform assertion in the existing
infra test location (or the nearest current config test) that the queue exists in
tasks.tf, run env, and outputs. Extend registry sync for DirectiveKind, trace stages,
AMENDABLE_CONSTRAINTS, stage maps and web unions.

- [ ] **Step 2: Run focused config/registry tests and verify failure**

Run:

~~~powershell
uv run pytest packages/platform/tests/test_settings.py packages/platform/tests/test_local_tasks.py packages/platform/tests/test_gcp_cloudtasks.py tests/test_registry_sync.py -q
~~~

Expected: missing queue/env/output/index/docs registry entries.

- [ ] **Step 3: Add Cloud Tasks and Firestore configuration**

Create google_cloud_tasks_queue.merchant_instructions with the same retry/retention
shape as verification, wire its name into local.margvia_gcp_env and outputs, and add:

~~~hcl
merchant_instructions_store_incident_created = {
  collection = "merchant_instructions"
  fields = [
    ["store_id", "ASCENDING"],
    ["incident_id", "ASCENDING"],
    ["created_at", "ASCENDING"],
  ]
}
goal_amendments_store_goal_created = {
  collection = "goal_amendments"
  fields = [
    ["store_id", "ASCENDING"],
    ["goal_id", "ASCENDING"],
    ["created_at", "ASCENDING"],
  ]
}
~~~

Add required IAM invocation for tasks targeting Agent Runtime and Signal Worker using
the existing task service account.

- [ ] **Step 4: Update reference and architecture docs**

Document exact served routes, new queue/collection/stage/status registries, causal
chain, goal version versus _version, fixed baseline/horizon, fake behavior, and
GoalAmendment pending-reevaluation recovery. Resolve every PRD citation through
docs/prd-index.md and label new surfaces as design extensions.

- [ ] **Step 5: Update CLAUDE.md fan-out checklists and .env.example**

Add “Adding an incident directive” and “Adding an amendable goal field” checklists,
including the silent fake/eval/web maps. Add queue env with no secrets.

- [ ] **Step 6: Run focused config/registry tests**

Run the Step 2 command.

Expected: all pass.

- [ ] **Step 7: Run Python lint and the entire Python/eval battery**

Run:

~~~powershell
uv run ruff check .
uv run pytest
uv run python evals/runner.py
~~~

Expected: each exits 0; eval report is 100% green.

- [ ] **Step 8: Run the full web battery**

Run:

~~~powershell
pnpm --dir apps/web lint
pnpm --dir apps/web test
pnpm --dir apps/web build
~~~

Expected: each exits 0.

- [ ] **Step 9: Run the repository Definition of Done command**

Run:

~~~powershell
uv run python scripts/check.py
~~~

Expected: Ruff, pytest including evals, web lint, web tests and web build all report ok.

- [ ] **Step 10: Run the approved Vertex/GCP smoke**

After separate deployment/model-run approval, run:

~~~powershell
uv run python evals/runner.py --suite incident_directives --backend vertex
~~~

Exercise one Cloud Run incident message and inspect the persisted ModelCallSummary,
goal revision, action ledger, verification and Cloud Trace links. Record exact command,
backend, case totals, failures and URLs without exposing credentials.

- [ ] **Step 11: Commit infrastructure and documentation**

~~~powershell
git add infra packages/platform docs tests/test_registry_sync.py CLAUDE.md .env.example
git commit -m "chore(interventions): wire cloud queue and documentation"
~~~

## Completion handoff

After Task 13:

1. Inspect git status and the complete branch diff.
2. Confirm no unrelated user changes were included.
3. Run superpowers:requesting-code-review for the completed feature.
4. Address every blocking review finding and rerun the affected checks.
5. Run superpowers:verification-before-completion against scripts/check.py output.
6. Use superpowers:finishing-a-development-branch to choose PR/integration handling.

Do not implement the Telegram stretch on this branch. It receives a separate approved
spec/plan only after the required feature and Vertex smoke are green.
