# Real-Model Runtime and Merchant Outcome Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ensure every executable Margvia runtime uses a real model while deterministic CI/evals inject their fake explicitly, and show the persisted result of each operational merchant comment in its decision thread.

**Architecture:** Public runtime factories resolve only LiteLLM or Vertex. A private app-assembly seam accepts a deterministic model solely for tests; evals construct the fake directly. The commerce API projects completed instruction results from existing `result_refs` and plans, and React presents that server-owned outcome with a stable link to the updated decision.

**Tech Stack:** Python 3.13, FastAPI, Pydantic Settings, Google ADK 2.7.1, LiteLLM, pytest, Next.js 16, React 19, TypeScript, SWR, Vitest.

**Spec:** `docs/superpowers/specs/2026-08-30-real-model-runtime-design.md`

## Global Constraints

- Executable runtime backends are exactly `litellm` locally and `vertex` on GCP; no fake fallback exists.
- `FakeGeminiLlm` remains deterministic and network-free for CI/evals only.
- Raw merchant text reaches only `IncidentDirectiveCompiler`; planning receives typed directives/preferences.
- Simulation, policy, audit, ranking, tools, verification, causal IDs, and one-repair-then-`FAILED_SCHEMA` remain unchanged.
- `decision_outcome` is a read-only thread projection and is never persisted.
- React renders backend-owned meaning; it does not derive business outcomes from IDs/statuses.
- Seed/scenario files and generated seed output must have no diff.
- Do not edit or commit `.env`, secrets, provider keys, or real-model reports.

## File Structure

- `services/agent_runtime/margvia_agents/app.py`: public real-runtime factory plus private test assembly.
- `services/agent_runtime/margvia_agents/llm/factory.py`: LiteLLM/Vertex production selection only.
- `packages/platform/margvia_platform/settings.py`: real-only runtime backend contract.
- `evals/runner.py`: independent fake eval selection.
- `tests/integration/_harness.py` and test fixtures: explicit fake injection.
- `services/commerce_api/margvia_commerce/domain/intervention_service.py`: instruction outcome projection.
- `services/commerce_api/margvia_commerce/domain/narrative_service.py`: shared business tool labels.
- `apps/web/src/lib/types.ts`: closed `DecisionOutcome` contract.
- `apps/web/src/components/console/IncidentInterventionThread.tsx`: outcome presentation.
- `apps/web/src/components/console/DecisionsWorkspace.tsx`: stable result anchor.
- PRD/reference/runbooks: real-runtime/test-double terminology.

---

### Task 1: Private app assembly and explicit fake injection

**Files:**
- Modify: `services/agent_runtime/margvia_agents/app.py:126-165,539-540`
- Modify: `services/agent_runtime/tests/conftest.py:20,526-538`
- Modify: `tests/integration/_harness.py:139-161`
- Modify: `tests/integration/conftest.py:150-165`
- Modify: `tests/integration/test_daily_review_route.py`
- Modify: `tests/integration/test_sandbox_palette.py`
- Modify: `tests/integration/test_storefront_purchase.py`
- Modify: `tests/e2e/_runner.py:330-360`
- Test: `services/agent_runtime/tests/test_endpoints.py`

**Interfaces:**
- Produces: `_assemble_app(platform: Platform, model: BaseLlm | str, *, http_client_factory=None) -> FastAPI` (private, not exported).
- Produces: `build_apps(platform: Platform, transport: RouterTransport, client_factory: Any, *, agent_model: BaseLlm | str, scenarios_dir: Path = SCENARIOS_DIR) -> tuple[FastAPI, FastAPI, FastAPI]` for integration/e2e only.
- Preserves: `create_app(platform=None, *, http_client_factory=None) -> FastAPI` as the public runtime factory.

- [ ] **Step 1: Write the failing private-seam test**

Add to `test_endpoints.py`:

```python
from inspect import signature

from margvia_agents import app as app_module
from margvia_agents.llm.fake import FakeGeminiLlm


def test_model_override_exists_only_on_private_app_assembly(platform) -> None:
    assert "model" not in signature(app_module.create_app).parameters
    assert "model" in signature(app_module._assemble_app).parameters
    application = app_module._assemble_app(platform, FakeGeminiLlm())
    assert application.state.model.model == "fake-gemini"
```

- [ ] **Step 2: Run the test and confirm RED**

Run: `uv run pytest services/agent_runtime/tests/test_endpoints.py::test_model_override_exists_only_on_private_app_assembly -q`

Expected: FAIL because `_assemble_app` does not exist.

- [ ] **Step 3: Extract private assembly without changing behavior**

In `app.py`, keep platform construction and `get_model(settings)` in public `create_app`; move channel, engine, verifier, instruction processor, FastAPI routes/middleware, and state wiring into `_assemble_app`. Do not export `_assemble_app` from either package `__init__.py`.

- [ ] **Step 4: Make every app-level deterministic test inject fake explicitly**

Import `FakeGeminiLlm` from `margvia_agents.llm.fake`. Agent-runtime fixtures call `_assemble_app(platform, FakeGeminiLlm(), http_client_factory=client_factory)`. Change integration `build_apps` to require keyword-only `agent_model`, and update all five callers to pass `FakeGeminiLlm()`.

- [ ] **Step 5: Run the focused app/integration battery**

Run:

```powershell
$env:MARGVIA_SHOPIFY_ENABLED='false'
uv run pytest services/agent_runtime/tests/test_endpoints.py services/agent_runtime/tests/test_run_happy_path.py tests/integration tests/e2e/test_merchant_intervention.py -q
```

Expected: PASS; no provider calls.

- [ ] **Step 6: Commit Task 1**

```powershell
git add services/agent_runtime/margvia_agents/app.py services/agent_runtime/tests tests/integration tests/e2e/_runner.py
git commit -m "refactor(agent-runtime): isolate deterministic model injection"
```

---

### Task 2: Remove fake from every supported runtime path

**Files:**
- Modify: `packages/platform/margvia_platform/settings.py:22-25`
- Modify: `packages/platform/tests/test_settings.py`
- Modify: `services/agent_runtime/margvia_agents/llm/factory.py`
- Modify: `services/agent_runtime/margvia_agents/llm/__init__.py`
- Modify: `services/agent_runtime/margvia_agents/__init__.py`
- Modify: `services/agent_runtime/margvia_agents/app.py:module footer`
- Modify: `infra/deploy/Dockerfile.agent_runtime:37`
- Modify: `evals/runner.py:230-250,1141-1162`
- Modify: `services/agent_runtime/tests/test_llm_factory.py`
- Modify: `tests/test_evals_runner.py`
- Modify: the 13 fixture/test files identified by `rg 'model_backend="fake"'`
- Preserve: `services/agent_runtime/margvia_agents/recorder.py:PRICING_MODEL_ALIASES`

**Interfaces:**
- Produces: `Settings.model_backend: Literal["vertex", "litellm"] = "litellm"`.
- Produces: `get_model(settings)` with exactly LiteLLM and Vertex branches.
- Produces: eval-only `build_model("fake") -> FakeGeminiLlm()` without `Settings`/factory.
- Removes: module-level `margvia_agents.app.app` and public `FakeGeminiLlm` exports.

- [ ] **Step 1: Write failing settings/factory/entrypoint tests**

Pin these contracts:

```python
def test_defaults_choose_real_local_backend():
    assert Settings(_env_file=None).model_backend == "litellm"


def test_fake_is_not_a_runtime_setting():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, model_backend="fake")


def test_agent_runtime_has_no_module_level_app():
    import margvia_agents.app as module
    assert not hasattr(module, "app")
```

Update the factory test to assert only LiteLLM and `PRIMARY_MODEL`; remove the test expecting fake from `get_model`. Add a Docker text assertion for `margvia_agents.app:create_app --factory`.

- [ ] **Step 2: Run focused tests and confirm RED**

Run:

```powershell
$env:MARGVIA_SHOPIFY_ENABLED='false'
uv run pytest packages/platform/tests/test_settings.py services/agent_runtime/tests/test_llm_factory.py tests/test_evals_runner.py -q
```

Expected: FAIL on current fake default/factory/module app.

- [ ] **Step 3: Implement the real-only runtime contract**

Change the Settings literal/default. Remove the fake import/branch from `get_model`, remove fake exports, remove module-level `app`, and change the Docker CMD to:

```dockerfile
CMD ["sh", "-c", "exec uvicorn margvia_agents.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8080}"]
```

- [ ] **Step 4: Decouple fake evals from runtime settings**

Implement:

```python
def build_model(backend: str) -> Any:
    if backend == "fake":
        return FakeGeminiLlm()
    settings = Settings(_env_file=None, model_backend=backend)
    return get_model(settings)
```

For fake eval platforms use `model_backend="litellm"` without invoking the production factory; the explicit model object remains fake. Keep the CLI/report `backend="fake"` unchanged.

- [ ] **Step 5: Migrate every deterministic fixture mechanically**

Replace `model_backend="fake"` with `model_backend="litellm"` only where the fixture already injects fake through Task 1. Commerce/signal fixtures may use `litellm` because they never construct a model. Do not add provider keys to tests.

- [ ] **Step 6: Verify runtime exclusion and deterministic eval parity**

Run:

```powershell
$env:MARGVIA_SHOPIFY_ENABLED='false'
uv run pytest packages/platform/tests services/agent_runtime/tests/test_llm_factory.py tests/test_registry_sync.py tests/test_evals_runner.py tests/integration tests/e2e -q
uv run python evals/runner.py
rg -n 'model_backend="fake"|if settings.model_backend == "fake"' packages services tests scripts
```

Expected: tests/evals PASS; the final `rg` finds no runtime/fixture selector (historical docs excluded).

- [ ] **Step 7: Commit Task 2**

```powershell
git add packages/platform services/agent_runtime evals/runner.py tests infra/deploy/Dockerfile.agent_runtime
git commit -m "feat(agent-runtime): require real models in executable runtimes"
```

---

### Task 3: Project persisted merchant-instruction outcomes

**Files:**
- Modify: `services/commerce_api/margvia_commerce/domain/narrative_service.py:278-297`
- Modify: `services/commerce_api/margvia_commerce/domain/intervention_service.py:20-70,342-495`
- Test: `services/commerce_api/tests/test_interventions.py`

**Interfaces:**
- Produces: `tool_business_text(tool: str) -> str` from the existing narrative tool registry.
- Produces: optional `decision_outcome` embedded on each projected operational instruction.
- Status union: `ACTED | NO_ACTION | BLOCKED_POLICY | BLOCKED_AUDIT | REJECTED_STATE | STALE | FAILED`.

- [ ] **Step 1: Write the failing acted-outcome API test**

Submit an instruction with the existing helper, then patch it to an operational `APPLIED` result and persist a selected plan:

```python
await platform.store.put("plans", "plan_price", {
    "plan_id": "plan_price",
    "store_id": "demo_store",
    "incident_id": incident["incident_id"],
    "workflow_run_id": "run_guidance",
    "steps": [{"step": 1, "tool": "update_product_price", "parameters": {}}],
})
await platform.store.patch("merchant_instructions", instruction_id, {
    "status": "APPLIED",
    "directive": {
        "kind": "REQUEST_REPLAN",
        "scope": "CURRENT_INCIDENT_NEXT_RUN",
        "preferred_tools": ["update_product_price"],
        "excluded_tools": [],
    },
    "operation_workflow_run_id": "run_guidance",
    "result_refs": {
        "agent_run_id": "run_guidance",
        "selected_plan_id": "plan_price",
        "plan_ids": ["plan_price"],
        "reason_codes": [],
    },
}, expected_version=int(instruction["_version"]))
```

Assert the thread embeds `status="ACTED"`, `selected_tools=["update_product_price"]`, a business-language summary, and `decision_id`.

- [ ] **Step 2: Add a compact status-mapping regression**

Exercise the pure projection helper for `APPLIED` without selection, both blocked statuses, rejected state, stale, failed, and a missing selected plan. Assert non-operational directives and clarification return `None`.

- [ ] **Step 3: Run tests and confirm RED**

Run: `uv run pytest services/commerce_api/tests/test_interventions.py -q`

Expected: FAIL because `decision_outcome` is absent.

- [ ] **Step 4: Implement the deterministic projection**

Expose `tool_business_text` over the existing `_TOOL_BUSINESS_TEXT` mapping. In intervention service, index plans by ID, copy each instruction for presentation, and attach `_instruction_decision_outcome(instruction, plans_by_id)` only for operational directives with an operation run. Never mutate stored instruction dicts.

When a selected plan is present, derive `selected_tools` from its persisted steps and build summary copy with `tool_business_text`; if the selected ID has no plan, return `FAILED`. Derive reasons from `result_refs.reason_codes` and `validation_errors` without inventing values.

- [ ] **Step 5: Run focused commerce tests**

Run:

```powershell
uv run pytest services/commerce_api/tests/test_interventions.py services/commerce_api/tests/test_narrative_service.py -q
uv run ruff check services/commerce_api/margvia_commerce/domain/intervention_service.py services/commerce_api/margvia_commerce/domain/narrative_service.py services/commerce_api/tests/test_interventions.py
```

Expected: PASS.

- [ ] **Step 6: Commit Task 3**

```powershell
git add services/commerce_api/margvia_commerce/domain services/commerce_api/tests/test_interventions.py
git commit -m "feat(decisions): project merchant instruction outcomes"
```

---

### Task 4: Render the outcome in the decision thread

**Files:**
- Modify: `apps/web/src/lib/types.ts:889-948`
- Modify: `apps/web/src/components/console/IncidentInterventionThread.tsx:67-99`
- Modify: `apps/web/src/components/console/IncidentInterventionThread.test.tsx`
- Modify: `apps/web/src/components/console/DecisionsWorkspace.tsx:138-158`
- Test: `apps/web/src/components/console/DecisionsWorkspace.test.tsx`

**Interfaces:**
- Consumes: `MerchantInstruction.decision_outcome?: DecisionOutcome` from Task 3.
- Produces: `View updated decision` link to `/console/decisions/{decision_id}#decision-result`.
- Produces: one `id="decision-result"` wrapper owned by `DecisionsWorkspace`.

- [ ] **Step 1: Define the closed TypeScript contract**

Add:

```ts
export interface DecisionOutcome {
  status:
    | "ACTED"
    | "NO_ACTION"
    | "BLOCKED_POLICY"
    | "BLOCKED_AUDIT"
    | "REJECTED_STATE"
    | "STALE"
    | "FAILED";
  summary: string;
  workflow_run_id: string | null;
  selected_plan_id: string | null;
  selected_tools: string[];
  reason_codes: string[];
  decision_id: string;
}
```

and `decision_outcome?: DecisionOutcome` on `MerchantInstruction`.

- [ ] **Step 2: Write failing visible-outcome tests**

Extend the thread mock with an `APPLIED` instruction carrying an `ACTED` outcome. Assert its summary and the `View updated decision` link/href. Add a decision-workspace assertion that exactly one `#decision-result` anchor wraps the selected story.

- [ ] **Step 3: Run tests and confirm RED**

Run:

```powershell
pnpm --dir apps/web test -- IncidentInterventionThread.test.tsx DecisionsWorkspace.test.tsx
```

Expected: FAIL because no outcome or anchor is rendered.

- [ ] **Step 4: Render server-owned outcome and stable link**

In `InstructionResult`, render `decision_outcome.summary`, its existing reason-code copy, and a Next `<Link>` with the exact href. Do not reconstruct status meanings or tool names in React. Wrap the selected `BusinessStoryView` in `DecisionsWorkspace` with `<div id="decision-result">` rather than changing the reusable story component.

- [ ] **Step 5: Verify web behavior and quality**

Run:

```powershell
pnpm --dir apps/web test -- IncidentInterventionThread.test.tsx DecisionsWorkspace.test.tsx
pnpm --dir apps/web lint
pnpm --dir apps/web build
```

Expected: PASS.

- [ ] **Step 6: Commit Task 4**

```powershell
git add apps/web/src/lib/types.ts apps/web/src/components/console
git commit -m "feat(console): show how merchant guidance changed a decision"
```

---

### Task 5: End-to-end regression, product authority, and release verification

**Files:**
- Modify: `tests/e2e/test_merchant_intervention.py`
- Modify: `Margvia_PRD_v4.0.md`
- Modify: `docs/prd-index.md`
- Modify: `.env.example`
- Modify: `README.md`
- Modify: `docs/reference.md`
- Modify: `docs/architecture.md`
- Modify: `docs/gcp-connection.md`
- Modify: `evals/README.md`
- Modify: `infra/deploy/deploy.md`
- Modify: relevant runtime/eval module docstrings
- Preserve: `docs/archive/**`, historical specs/plans, `scenarios/**`, `evals/out/report.json` content.

**Interfaces:**
- Proves the submitted broad guidance has a compile run, operational run, persisted result, and projected thread outcome.
- Documents runtime backends as LiteLLM/Vertex and fake as CI/eval-only.

- [ ] **Step 1: Extend the e2e merchant boundary**

Add one assertion path that submits broad guidance to a `NO_ACTION`/blocked incident, drains compile and dispatch, then asserts:

```python
assert applied["operation_workflow_run_id"]
assert applied["decision_outcome"]["status"] in {
    "ACTED", "NO_ACTION", "BLOCKED_POLICY", "BLOCKED_AUDIT"
}
assert applied["decision_outcome"]["workflow_run_id"] == applied["operation_workflow_run_id"]
```

Keep exact LLM wording out of pytest; behavior/content quality remains in evals.

- [ ] **Step 2: Run the e2e regression**

Run: `uv run pytest tests/e2e/test_merchant_intervention.py -q`

Expected: PASS after Tasks 1-4.

- [ ] **Step 3: Update product authority and operational docs**

Change the current PRD sections §8, §15.3, §19.5, §22.3.1, §25, §27, §30 and Appendix A. Update `docs/prd-index.md` summaries. Change `.env.example` default to `litellm`, require `OPENAI_API_KEY`, and remove claims that local agent execution needs no credentials. Update runtime/eval/deploy docs consistently. Do not edit historical or archived docs.

- [ ] **Step 4: Run registry, eval, seed-diff, and full CI gates**

Run:

```powershell
$env:MARGVIA_SHOPIFY_ENABLED='false'
$env:MARGVIA_MODEL_BACKEND='litellm'
uv run pytest tests/test_registry_sync.py -q
uv run python evals/runner.py
uv run python -X utf8 scripts/check.py
git diff --exit-code -- scenarios
git diff --exit-code -- evals/out/report.json
```

Expected: all green; seed/scenarios and committed fake report unchanged.

- [ ] **Step 5: Smoke the real local model path**

With the existing uncommitted provider credential available, start the isolated worktree stack using process overrides (do not edit `.env`), run an eligible scenario, submit one merchant instruction, and verify `model_calls.model` is the configured real model plus a visible `decision_outcome`. If credentials are unavailable, report this smoke as not run; never fall back to fake.

- [ ] **Step 6: Review and commit documentation/e2e**

```powershell
git diff --check
git status --short
git add tests/e2e/test_merchant_intervention.py Margvia_PRD_v4.0.md docs .env.example README.md infra/deploy/deploy.md
git commit -m "docs(agent-runtime): make real-model execution the product contract"
```

- [ ] **Step 7: Final branch review and PR preparation**

Confirm every commit is on `feat/real-model-runtime`, the worktree is clean, no credentials/generated reports are staged, and all commands actually run are ready for the PR description.
