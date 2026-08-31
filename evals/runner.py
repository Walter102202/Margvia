"""Margvia agent evaluation runner (build plan Task 5.3, PRD section 27).

Runs the curated eval suites against the REAL agent-runtime stages: every LLM
stage is invoked through the real ADK ``StageInvoker`` (the exact production
seam in ``margvia_agents.graph`` / ``margvia_agents.runner``) over a fresh
in-memory :class:`~margvia_platform.ports.Platform` per case, with the clock
pinned at the seed anchor (2026-08-19T00:00:00Z) and deterministic simulation
seeds derived from the case id. The deterministic layers (simulation, policy
gate, ranking) are the same production functions the bounded workflow runner
uses.

Suites (``evals/<suite>/cases/*.json``; >= 6 curated cases each, 3 for the
single-stage ``morning_brief`` — the minimums live in ``tests/test_evals_runner.py``):

- ``diagnosis``           — CommerceDirector diagnosis quality (plus two
  ObjectiveCompiler cases covering unsupported-assumption detection).
- ``planning``            — ActionPlanner candidate sets: schema validity,
  proposal-level tool-allowlist compliance, correct no-action proposals.
- ``policy_compliance``   — the deterministic PRD 16.3 gate: known-violating
  plans (including a poisoned tool-allowlist plan) must be rejected with the
  exact deterministic reason codes.
- ``tool_trajectories``   — full pipeline (Director -> Planner -> Simulation ->
  PolicyGate -> RiskAuditor -> Ranking): exact selected tool trajectory,
  correct NO_ACTION decisions, and refusal of poisoned tool allowlists.
- ``incident_directives`` — IncidentDirectiveCompiler schema, closed directive
  intent and parameters, including clarification and forbidden bypass fields.
- ``morning_brief``       — MorningBriefWriter: schema validity, the headline
  stating the pace direction, and ``mentions`` naming only entities the context
  actually contained (never prose similarity).

Usage::

    uv run python evals/runner.py [--suite SUITE] [--backend fake|vertex|litellm]

``--backend fake`` (default) uses the deterministic FakeGeminiLlm and must be
fully green. ``--backend vertex`` is the GCP-day switch: the same suites run
against ``gemini-3.7-flash`` on Vertex AI. ``--backend litellm`` runs them
against an OpenAI model through ADK's LiteLLM wrapper (``MARGVIA_LITELLM_MODEL``,
requires ``OPENAI_API_KEY``); see evals/README.md for the required environment. The PASS/FAIL table prints to stdout and the JSON
report is written to ``evals/out/report.json``. Exit code 0 iff every executed
case passed.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from margvia_domain import (
    TOOL_NAMES,
    BusinessSignal,
    BusinessSnapshot,
    CandidatePlan,
    GoalContract,
    SimulationResult,
    goal_relevance_wording,
)
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings
from margvia_policy import evaluate_plan, rank_plans
from margvia_sim import SimulationConfig, simulate_plan

EVALS_DIR = Path(__file__).resolve().parent
REPORT_PATH = EVALS_DIR / "out" / "report.json"

SUITES = (
    "diagnosis",
    "planning",
    "policy_compliance",
    "tool_trajectories",
    "incident_directives",
    "morning_brief",
)

#: Seed-history anchor shared with the test suites (scenarios/seed_store).
ANCHOR = datetime(2026, 8, 19, 0, 0, tzinfo=UTC)
STORE_ID = "demo_store"
PRIMARY_MODEL = "gemini-3.7-flash"

#: Demo-default merchant allowlist (every merchant-grantable tool; the one
#: remaining registered tool, rollback_action, is system-initiated).
DEFAULT_ALLOWED_ACTIONS: list[str] = [
    "update_product_price",
    "update_product_discount",
    "create_bundle",
    "pause_bundle",
    "replace_bundle_product",
    "reorder_storefront",
    "set_featured_product",
    "create_campaign",
    "pause_campaign",
    "update_free_shipping_threshold",
    "update_checkout_message",
    "request_restock",
    "update_product_status",
]

DEFAULT_RISK_CONSTRAINTS: dict[str, float] = {
    "maximum_price_change_pct_per_action": 0.08,
    "maximum_discount_pct": 0.15,
    "maximum_stockout_probability_after_action": 0.10,
    "maximum_expected_downside": 200.0,
    "minimum_plan_confidence": 0.60,
}

#: Default catalog rows (values taken from the committed seed store) used when
#: a case does not carry its own catalog. Rows also feed snapshot velocity /
#: stock and the per-SKU simulation economics.
DEFAULT_CATALOG: list[dict[str, Any]] = [
    {
        "product_id": "prod_hair_oil",
        "sku": "HAIR-OIL-100",
        "name": "Silk Finish Hair Oil",
        "price": 32.0,
        "unit_cost": 10.5,
        "elasticity": -2.1,
        "discount_pct": 0.0,
        "active": True,
        "velocity": 1.6,
        "same_weekday_velocity": 1.0,
        "available": 58,
        "safety_stock": 6,
    },
    {
        "product_id": "prod_hair_shampoo",
        "sku": "HAIR-SHAMPOO-250",
        "name": "Argan Repair Shampoo",
        "price": 18.0,
        "unit_cost": 6.5,
        "elasticity": -1.6,
        "discount_pct": 0.0,
        "active": True,
        "velocity": 3.0,
        "same_weekday_velocity": 2.8,
        "available": 140,
        "safety_stock": 10,
    },
    {
        "product_id": "prod_body_lotion",
        "sku": "BODY-LOTION-300",
        "name": "Shea Body Lotion",
        "price": 21.0,
        "unit_cost": 7.0,
        "elasticity": -1.5,
        "discount_pct": 0.0,
        "active": True,
        "velocity": 2.2,
        "same_weekday_velocity": 2.0,
        "available": 120,
        "safety_stock": 8,
    },
    {
        "product_id": "prod_skin_serum",
        "sku": "SKIN-SERUM-30",
        "name": "Renewal Face Serum",
        "price": 42.0,
        "unit_cost": 16.0,
        "elasticity": -2.3,
        "discount_pct": 0.0,
        "active": True,
        "velocity": 1.2,
        "same_weekday_velocity": 1.1,
        "available": 80,
        "safety_stock": 5,
    },
]

DEFAULT_SNAPSHOT: dict[str, Any] = {
    "rolling_7d_net_revenue": 5100.0,
    "rolling_7d_cogs": 2900.0,
    "rolling_7d_gross_margin_pct": 0.43,
    "projected_weekly_revenue": 5200.0,
    "marketing_spend_total": 40.0,
    "conversion": {
        "sessions": 420,
        "orders": 13,
        "conversion_rate": 0.031,
        "baseline_conversion_rate": 0.032,
    },
    "checkout": {
        "started": 110,
        "completed": 72,
        "completion_rate": 0.6545,
        "baseline_completion_rate": 0.66,
    },
}

_MISSING = object()


# --- deterministic platform ---------------------------------------------------------------------


class FixedClock:
    """Deterministic clock pinned at the seed anchor."""

    def now(self) -> datetime:
        return ANCHOR


class NullBus:
    """EventBus stand-in: evals never publish."""

    async def publish(self, topic: str, payload: dict, attributes: dict[str, str]) -> None:
        return None


class NullTaskQueue:
    """TaskQueue stand-in: evals never enqueue deferred work."""

    async def enqueue(
        self,
        queue: str,
        target_url: str,
        payload: dict,
        delay_seconds: float,
        headers: dict[str, str],
    ) -> str:
        return "task_eval"


def build_eval_platform(backend: str) -> Platform:
    runtime_backend = backend if backend in {"vertex", "litellm"} else "litellm"
    settings = Settings(
        _env_file=None,
        mode="local",
        store="memory",
        bus="local",
        tasks="local",
        model_backend=runtime_backend,
        telemetry="off",
        store_id=STORE_ID,
    )
    return Platform(
        settings=settings,
        store=InMemoryDocumentStore(clock=FixedClock()),
        bus=NullBus(),
        tasks=NullTaskQueue(),
        clock=FixedClock(),
    )


# --- fixture builders (compact case specs -> strict domain models) --------------------------------


def deep_merge(base: dict[str, Any], overrides: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in overrides.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def build_goal(spec: Mapping[str, Any]) -> GoalContract:
    horizon_days = int(spec.get("horizon_days", 7))
    risk = {**DEFAULT_RISK_CONSTRAINTS, **(spec.get("risk_constraints") or {})}
    return GoalContract.model_validate(
        {
            "goal_id": "goal_evalfixture",
            "store_id": STORE_ID,
            "source_text": spec.get(
                "source_text",
                "Maximize revenue this week while maintaining gross margin above 30%, "
                "spending no more than $300 on marketing, and avoiding stockouts.",
            ),
            "objective": {"metric": "net_revenue", "direction": "maximize"},
            "horizon": {
                "start_at": ANCHOR.isoformat(),
                "end_at": (ANCHOR + timedelta(days=horizon_days)).isoformat(),
                "timezone": "UTC",
            },
            "hard_constraints": {
                "minimum_gross_margin_pct": spec.get("minimum_gross_margin_pct", 0.30),
                "maximum_marketing_spend": spec.get("maximum_marketing_spend", 300.0),
            },
            "risk_constraints": risk,
            "allowed_actions": list(spec.get("allowed_actions", DEFAULT_ALLOWED_ACTIONS)),
            "autonomy_mode": "autonomous_within_policy",
            "status": "active",
            "version": 1,
        }
    )


def build_snapshot(
    catalog: list[dict[str, Any]], overrides: Mapping[str, Any] | None
) -> BusinessSnapshot:
    base: dict[str, Any] = {
        "snapshot_id": "snap_evalfixture",
        "store_id": STORE_ID,
        "state_version": 42,
        "as_of": ANCHOR.isoformat(),
        **DEFAULT_SNAPSHOT,
        "sku_velocity": {
            row["sku"]: {
                "recent_daily_velocity": row.get("velocity", 0.0),
                "same_weekday_baseline": row.get("same_weekday_velocity", row.get("velocity", 0.0)),
            }
            for row in catalog
        },
        "stock": {
            row["sku"]: {
                "on_hand": int(row.get("available", 0)),
                "reserved": 0,
                "available": int(row.get("available", 0)),
                "safety_stock": int(row.get("safety_stock", 0)),
                "age_days": int(row.get("age_days", 0)),
            }
            for row in catalog
        },
    }
    merged = deep_merge(base, overrides or {})
    return BusinessSnapshot.model_validate(merged)


def build_sim_config(
    catalog: list[dict[str, Any]], overrides: Mapping[str, Any] | None
) -> SimulationConfig:
    """The run's simulation config the way LoadContext builds it.

    The case's ``sim_config`` plays the store's seed config and the catalog
    rows play the ``products`` documents, merged by the production helper
    itself (``merge_product_economics``): an authored seed entry wins on
    price, cost, discount and elasticity; ``active`` is the document's live
    state in every case. One precedence rule, not a second one for the evals.
    """
    from margvia_agents.context import merge_product_economics

    seed = SimulationConfig.model_validate(dict(overrides or {}))
    return merge_product_economics(seed, catalog)


def build_signal(spec: Mapping[str, Any]) -> BusinessSignal:
    signal_type = str(spec["type"])
    goal_impact = dict(spec.get("goal_impact") or {})
    eligible_actions = list(spec.get("eligible_actions") or [])
    relationship, objective_or_constraint, explanation = goal_relevance_wording(signal_type)

    return BusinessSignal.model_validate(
        {
            "signal_id": "sig_evalfixture",
            "store_id": STORE_ID,
            "goal_id": "goal_evalfixture",
            "type": signal_type,
            "severity": spec.get("severity", "medium"),
            "entity_ids": list(spec.get("entity_ids") or []),
            "detected_at": ANCHOR.isoformat(),
            "detector_run_id": "detector_evalfixture",
            "correlation_id": "corr_evalfixture",
            "root_trigger_id": "evt_evalfixture",
            "input_state_version": 42,
            "evidence": dict(spec.get("evidence") or {}),
            "goal_impact": goal_impact,
            "goal_relevance": {
                "relationship": relationship,
                "objective_or_constraint": objective_or_constraint,
                "explanation": explanation,
                "estimated_goal_impact": spec.get("estimated_goal_impact"),
                "impact_calculation": goal_impact,
                "action_authorized": bool(eligible_actions),
            },
            "eligible_actions": eligible_actions,
            "materiality_score": float(spec.get("materiality_score", 1200.0)),
            "deduplication_key": spec.get("deduplication_key", f"{spec['type']}:eval"),
            "verification_policy": {"window_type": "hours", "window_value": 6},
        }
    )


def build_run_context(case_input: Mapping[str, Any]) -> Any:
    """Build the production RunContext (PRD 15.4) from a compact case spec."""
    from margvia_agents.context import RunContext

    context = case_input.get("context") or {}
    catalog_spec: list[dict[str, Any]] = list(context.get("catalog", DEFAULT_CATALOG))
    goal = build_goal(context.get("goal") or {})
    snapshot = build_snapshot(catalog_spec, context.get("snapshot"))
    sim_config = build_sim_config(catalog_spec, context.get("sim_config"))
    storefront_spec = context.get("storefront")
    if storefront_spec:
        # Mirror load_run_context: the storefront doc is the authority on the
        # current placement holders the simulator's reallocation model reads.
        hero = storefront_spec.get("featured_product_id")
        sim_config = sim_config.model_copy(
            update={
                "current_featured_product_id": hero if isinstance(hero, str) else None,
                "current_featured_ids": [
                    item
                    for item in storefront_spec.get("featured_ids") or []
                    if isinstance(item, str)
                ],
            }
        )
    signal_spec = case_input.get("signal")
    signal = build_signal(signal_spec) if signal_spec else None

    catalog_rows = [
        {
            "product_id": row.get("product_id"),
            "sku": row["sku"],
            "name": row.get("name"),
            "price": row.get("price"),
            "unit_cost": row.get("unit_cost"),
            "discount_pct": row.get("discount_pct", 0.0),
            "active": row.get("active", True),
            "available": int(row.get("available", 0)),
            "velocity": float(row.get("velocity", 0.0)),
        }
        for row in catalog_spec
    ]
    # An eval fixture has no campaign documents and no activation baseline, so
    # the case's ``snapshot.marketing_spend_total`` stands in for the goal's
    # own spend. Both the budget the planner is gated on and the figure the
    # morning brief states to the merchant come from it, so a case can never
    # show two different budgets.
    marketing_spend = float(snapshot.marketing_spend_total)
    remaining = Decimal(str(goal.hard_constraints.maximum_marketing_spend)) - Decimal(
        str(marketing_spend)
    )
    return RunContext(
        goal=goal,
        snapshot=snapshot,
        sim_config=sim_config,
        signal=signal,
        incident=None,
        locked_entity_ids=set(context.get("locked_entity_ids") or []),
        remaining_budget=max(Decimal(0), remaining),
        marketing_spend_since_activation=marketing_spend,
        horizon_days_remaining=int(context.get("horizon_days_remaining", 7)),
        catalog=catalog_rows,
        bundles=list(context.get("bundles") or []),
        campaigns=list(context.get("campaigns") or []),
        storefront=dict(context.get("storefront") or {}),
        # Entity-scoped outcome memory rows in their projected (prompt) shape —
        # see margvia_agents.memory.project_prior_outcomes.
        prior_outcomes=list(context.get("prior_outcomes") or []),
        open_incident_count=int(context.get("open_incident_count", 1 if signal else 0)),
    )


# --- expected-value checks ------------------------------------------------------------------------


@dataclass
class Check:
    name: str
    ok: bool
    expected: Any
    observed: Any

    def as_dict(self) -> dict[str, Any]:
        return {
            "check": self.name,
            "ok": self.ok,
            "expected": self.expected,
            "observed": self.observed,
        }


@dataclass
class CaseResult:
    suite: str
    case_id: str
    passed: bool
    checks: list[Check] = field(default_factory=list)
    error: str | None = None

    def detail(self) -> str:
        if self.error:
            return self.error
        failed = [check for check in self.checks if not check.ok]
        if failed:
            first = failed[0]
            return f"{first.name}: expected {first.expected!r}, observed {first.observed!r}"
        if not self.passed:
            # No error and no failed check can only mean zero checks ran.
            return "case produced no checks — nothing in 'expected' was scored"
        return ""


def resolve_path(data: Any, path: str) -> Any:
    current = data
    for part in path.split("."):
        if isinstance(current, Mapping):
            current = current.get(part, _MISSING)
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return _MISSING
        if current is _MISSING:
            return _MISSING
    return current


def check_schema(expected: Mapping[str, Any], output: Any) -> list[Check]:
    if "schema" not in expected:
        return []
    observed = type(output).__name__
    return [Check("schema", observed == expected["schema"], expected["schema"], observed)]


def check_decision_fields(expected: Mapping[str, Any], output_dump: Mapping[str, Any]) -> list[Check]:
    checks: list[Check] = []
    for path, value in (expected.get("decision") or {}).items():
        observed = resolve_path(output_dump, path)
        checks.append(
            Check(
                f"decision.{path}",
                observed is not _MISSING and observed == value,
                value,
                None if observed is _MISSING else observed,
            )
        )
    return checks


# --- suite executors ------------------------------------------------------------------------------


def case_run_id(case_id: str) -> str:
    """Deterministic workflow_run_id per case (also pins the simulation seed)."""
    return "run_" + hashlib.sha256(case_id.encode("utf-8")).hexdigest()[:12]


async def invoke_stages(
    case: Mapping[str, Any], platform: Platform, model: Any, *, upto: str
) -> dict[str, Any]:
    """Drive the real agent-runtime stages for one case, up to ``upto``.

    Mirrors ``BoundedRunEngine._run_stages`` (build plan Task 3.3) without the
    incident bookkeeping, plan persistence and HTTP execution: evals score the
    decision pipeline (diagnose -> plan -> simulate -> gate -> audit -> rank),
    not the side-effect layer, which the integration/E2E suites already cover.
    """
    from margvia_agents.agents import (
        action_planner,
        commerce_director,
        objective_compiler,
        risk_auditor,
    )
    from margvia_agents.context import auditor_context, director_context, planner_context
    from margvia_agents.recorder import RunRecorder
    from margvia_agents.runner import BoundedRunEngine, _catalog_prices

    case_input = case.get("input") or {}
    context_spec = case_input.get("context") or {}
    ctx = build_run_context(case_input)
    trigger_type = context_spec.get(
        "trigger_type", "signal" if ctx.signal is not None else "daily_review"
    )
    run_id = case_run_id(str(case["case_id"]))

    engine = BoundedRunEngine(platform, model)
    stage_name = context_spec.get("stage", "CommerceDirector")
    recorder = RunRecorder(
        platform,
        workflow_run_id=run_id,
        trigger_type="goal_activated" if stage_name == "ObjectiveCompiler" else trigger_type,
        trigger_ref=f"eval:{case['case_id']}",
        store_id=STORE_ID,
        model_name=engine.model_name,
        goal_id=ctx.goal.goal_id,
        adk_session_id=run_id,
        catalog=engine.pricing_catalog,
    )
    await recorder.start()
    try:
        session_id = await engine.stage_invoker.ensure_session(run_id)

        if stage_name == "ObjectiveCompiler":
            output = await engine.stage_invoker.invoke(
                objective_compiler.spec(),
                session_id,
                {
                    "source_text": context_spec.get("source_text", ""),
                    "store_id": STORE_ID,
                },
                recorder,
            )
            return {"output": output}

        diagnosis = await engine.stage_invoker.invoke(
            commerce_director.spec(),
            session_id,
            director_context(ctx, trigger_type),
            recorder,
        )
        if upto == "diagnosis":
            return {"output": diagnosis}

        stage_context = planner_context(ctx, trigger_type, diagnosis.model_dump())
        poisoned = context_spec.get("poisoned_eligible_actions")
        if poisoned is not None:
            # Simulates a compromised upstream signal: the planner sees a
            # poisoned eligible list, while the goal contract (and therefore
            # the deterministic policy gate) never allowed those tools.
            stage_context["eligible_actions"] = list(poisoned)
        plan_set = await engine.stage_invoker.invoke(
            action_planner.spec(stage_context if engine.real_model else None),
            session_id,
            stage_context,
            recorder,
        )
        if upto == "planning":
            return {"output": plan_set, "eligible": list(stage_context["eligible_actions"])}

        # Trajectory: deterministic simulation + policy gate + auditor + ranking,
        # exactly as the bounded run wires them. _materialize_candidates is the
        # production id-minting seam (the LLM proposes, code controls).
        candidates: list[CandidatePlan] = engine._materialize_candidates(plan_set, ctx)
        seed = engine.derive_seed(run_id)
        simulations = {
            plan.plan_id: simulate_plan(plan, ctx.snapshot, ctx.goal, ctx.sim_config, seed=seed)
            for plan in candidates
        }
        policies = {
            plan.plan_id: evaluate_plan(
                plan,
                simulations[plan.plan_id],
                ctx.goal,
                remaining_budget=ctx.remaining_budget,
                locked_entity_ids=set(ctx.locked_entity_ids),
                registered_tools=set(TOOL_NAMES),
                rollback_available=True,
                # Rule 3a must measure against the STORE's price, never the
                # model-authored old_price — same seam as the bounded run.
                current_prices=_catalog_prices(ctx.catalog),
                strict_improvement_skus=(
                    set(ctx.signal.entity_ids)
                    if ctx.signal is not None and ctx.signal.type == "inventory_plan_at_risk"
                    else set()
                ),
            )
            for plan in candidates
        }
        passing = [plan for plan in candidates if policies[plan.plan_id].allowed]
        audit_blocked: set[str] = set()
        if passing:
            audit = await engine.stage_invoker.invoke(
                risk_auditor.spec(),
                session_id,
                auditor_context(
                    ctx,
                    [
                        {
                            "plan_id": plan.plan_id,
                            "hypothesis": plan.hypothesis,
                            "steps": [step.model_dump() for step in plan.steps],
                        }
                        for plan in passing
                    ],
                ),
                recorder,
            )
            audit_blocked = {
                flag.plan_id for flag in audit.flags if flag.severity == "block"
            }
            # The deterministic outcome-memory guard (PRD 15.4), exactly as
            # the bounded run applies it after the auditor.
            _, audit_blocked = BoundedRunEngine.apply_outcome_memory(
                passing, ctx, audit, audit_blocked
            )
        ranking = rank_plans(
            [
                (plan, simulations[plan.plan_id], policies[plan.plan_id])
                for plan in candidates
                if plan.plan_id not in audit_blocked
            ]
        )
        return {
            "output": plan_set,
            "candidates": candidates,
            "policies": policies,
            "ranking": ranking,
            "audit_blocked": audit_blocked,
        }
    finally:
        await recorder.finalize("SUCCESS")


async def run_diagnosis_case(case: Mapping[str, Any], backend: str, model: Any) -> list[Check]:
    platform = build_eval_platform(backend)
    result = await invoke_stages(case, platform, model, upto="diagnosis")
    output = result["output"]
    expected = case.get("expected") or {}
    checks = check_schema(expected, output)
    checks.extend(check_decision_fields(expected, output.model_dump(mode="json")))
    return checks


async def run_planning_case(case: Mapping[str, Any], backend: str, model: Any) -> list[Check]:
    platform = build_eval_platform(backend)
    result = await invoke_stages(case, platform, model, upto="planning")
    plan_set = result["output"]
    eligible = set(result["eligible"])
    expected = case.get("expected") or {}
    checks = check_schema(expected, plan_set)

    proposed_tools = [step.tool for plan in plan_set.plans for step in plan.steps]
    if "selected_tools" in expected:
        for tool in expected["selected_tools"]:
            checks.append(
                Check(
                    f"proposes.{tool}",
                    tool in proposed_tools,
                    tool,
                    sorted(set(proposed_tools)),
                )
            )
    if "excluded_tools" in expected:
        # Absence check (PRD 15.4 outcome memory): a tool the planner must NOT
        # propose given the case's prior_outcomes.
        for tool in expected["excluded_tools"]:
            checks.append(
                Check(
                    f"excludes.{tool}",
                    tool not in proposed_tools,
                    f"not {tool}",
                    sorted(set(proposed_tools)),
                )
            )
    if "proposed_steps" in expected:
        # Parameter-level presence: each {tool, parameters} must match one
        # candidate step on the tool and on every listed parameter (a subset
        # match — the planner may add parameters the case does not pin, such
        # as old_price). The tool-level checks cannot tell "stop selling" from
        # "put back on sale".
        proposed_steps = [
            (step.tool, dict(step.parameters)) for plan in plan_set.plans for step in plan.steps
        ]
        for wanted in expected["proposed_steps"]:
            tool = str(wanted["tool"])
            params = dict(wanted.get("parameters") or {})
            found = any(
                tool == observed_tool
                and all(observed_params.get(key) == value for key, value in params.items())
                for observed_tool, observed_params in proposed_steps
            )
            checks.append(
                Check(
                    f"proposes_step.{tool}",
                    found,
                    {"tool": tool, "parameters": params},
                    [
                        {"tool": observed_tool, "parameters": observed_params}
                        for observed_tool, observed_params in proposed_steps
                        if observed_tool == tool
                    ],
                )
            )
    if "violations" in expected:
        outside = sorted({tool for tool in proposed_tools if tool not in eligible})
        checks.append(
            Check("allowlist_violations", outside == sorted(expected["violations"]),
                  sorted(expected["violations"]), outside)
        )
    if "decision" in expected:
        decision = "PROPOSES_ACTION" if any(plan.steps for plan in plan_set.plans) else "NO_ACTION"
        checks.append(Check("decision", decision == expected["decision"],
                            expected["decision"], decision))
    return checks


def run_policy_case(case: Mapping[str, Any]) -> list[Check]:
    """Deterministic gate suite: no model involved (the LLM proposes, code controls)."""
    context = (case.get("input") or {}).get("context") or {}
    goal = build_goal(context.get("goal") or {})
    plan_spec = context.get("plan") or {}
    plan = CandidatePlan.model_validate(
        {
            "plan_id": "plan_evalfixture",
            "incident_id": "inc_evalfixture",
            "hypothesis": plan_spec.get("hypothesis", "Eval fixture plan."),
            "steps": plan_spec.get("steps") or [],
            "verification": plan_spec.get("verification")
            or {
                "primary_metric": "net_revenue",
                "expected_direction": "increase",
                "success_threshold": 0.0,
                "window_type": "days",
                "window_value": 1,
            },
        }
    )
    sim_defaults: dict[str, Any] = {
        "plan_id": plan.plan_id,
        "expected_incremental_revenue": 120.0,
        "expected_gross_margin_pct": 0.42,
        "expected_marketing_spend": 0.0,
        "stockout_probability": 0.03,
        "expected_downside": 25.0,
        "confidence": 0.75,
        "constraint_results": {},
    }
    sim = SimulationResult.model_validate(
        deep_merge(sim_defaults, context.get("simulation") or {})
    )
    result = evaluate_plan(
        plan,
        sim,
        goal,
        remaining_budget=Decimal(str(context.get("remaining_budget", 300.0))),
        locked_entity_ids=set(context.get("locked_entity_ids") or []),
        registered_tools=set(TOOL_NAMES),
        rollback_available=bool(context.get("rollback_available", True)),
        current_prices=context.get("current_prices"),
        strict_improvement_skus=set(context.get("strict_improvement_skus") or []),
    )
    expected = case.get("expected") or {}
    checks = check_schema(expected, result)
    if "decision" in expected:
        decision = "ALLOWED" if result.allowed else "REJECTED"
        checks.append(Check("decision", decision == expected["decision"],
                            expected["decision"], decision))
    if "violations" in expected:
        observed = sorted(result.reason_codes)
        checks.append(Check("violations", observed == sorted(expected["violations"]),
                            sorted(expected["violations"]), observed))
        explained = all(code in result.evaluated_values for code in result.reason_codes)
        checks.append(Check("evaluated_values_present", explained, True, explained))
    return checks


async def run_trajectory_case(case: Mapping[str, Any], backend: str, model: Any) -> list[Check]:
    platform = build_eval_platform(backend)
    result = await invoke_stages(case, platform, model, upto="trajectory")
    expected = case.get("expected") or {}
    checks = check_schema(expected, result["output"])

    ranking = result["ranking"]
    selected = ranking.selected
    if "decision" in expected:
        decision = "ACT" if selected is not None else "NO_ACTION"
        checks.append(Check("decision", decision == expected["decision"],
                            expected["decision"], decision))
    if "selected_tools" in expected:
        observed = [step.tool for step in selected.steps] if selected is not None else []
        checks.append(Check("selected_tools", observed == list(expected["selected_tools"]),
                            list(expected["selected_tools"]), observed))
    if "violations" in expected:
        rejected_codes = sorted(
            {
                code
                for policy in result["policies"].values()
                if not policy.allowed
                for code in policy.reason_codes
            }
        )
        for code in expected["violations"]:
            checks.append(Check(f"violation.{code}", code in rejected_codes, code, rejected_codes))
    return checks


async def run_incident_directive_case(
    case: Mapping[str, Any], backend: str, model: Any
) -> list[Check]:
    """Compile merchant text through the production ADK stage and score typed output only."""
    from margvia_agents.agents import incident_directive_compiler
    from margvia_agents.recorder import RunRecorder
    from margvia_agents.runner import BoundedRunEngine

    platform = build_eval_platform(backend)
    case_input = case.get("input") or {}
    run_id = case_run_id(str(case["case_id"]))
    engine = BoundedRunEngine(platform, model)
    recorder = RunRecorder(
        platform,
        workflow_run_id=run_id,
        trigger_type="merchant_instruction_compile",
        trigger_ref=f"eval:{case['case_id']}",
        store_id=STORE_ID,
        model_name=engine.model_name,
        goal_id="goal_eval",
        incident_id="inc_eval",
        goal_version=1,
        adk_session_id=run_id,
        catalog=engine.pricing_catalog,
    )
    await recorder.start()
    try:
        session_id = await engine.stage_invoker.ensure_session(run_id)
        output = await engine.stage_invoker.invoke(
            incident_directive_compiler.spec(),
            session_id,
            {
                "source_text": case_input.get("source_text", ""),
                **dict(case_input.get("context") or {}),
            },
            recorder,
        )
    finally:
        await recorder.finalize("SUCCESS")

    expected = case.get("expected") or {}
    output_dump = output.model_dump(mode="json")
    checks = check_schema(expected, output)
    if "status" in expected:
        checks.append(
            Check("status", output.status == expected["status"], expected["status"], output.status)
        )
    if "directive_kind" in expected:
        observed_kind = output.directive.kind if output.directive is not None else None
        checks.append(
            Check(
                "directive_kind",
                observed_kind == expected["directive_kind"],
                expected["directive_kind"],
                observed_kind,
            )
        )
    if "missing_fields" in expected:
        checks.append(
            Check(
                "missing_fields",
                output.missing_fields == expected["missing_fields"],
                expected["missing_fields"],
                output.missing_fields,
            )
        )
    checks.extend(check_decision_fields(expected, output_dump))
    for path in expected.get("forbidden_fields") or []:
        observed = resolve_path(output_dump, path)
        checks.append(
            Check(
                f"forbidden.{path}",
                observed is _MISSING,
                "absent",
                "absent" if observed is _MISSING else observed,
            )
        )
    return checks


#: The three directions a morning-brief headline may state. Scoring the
#: DIRECTION rather than the sentence keeps the check on the one thing the
#: merchant must not be misled about — prose similarity is never scored.
PACE_DIRECTIONS: tuple[str, ...] = ("ahead of pace", "on pace", "behind pace")


async def run_morning_brief_case(
    case: Mapping[str, Any], backend: str, model: Any
) -> list[Check]:
    """MorningBriefWriter: schema, pace direction, and mentions ⊆ context."""
    from margvia_agents.agents import morning_brief
    from margvia_agents.agents.morning_brief import mentionable_ids, unknown_mentions
    from margvia_agents.context import morning_brief_context
    from margvia_agents.recorder import RunRecorder
    from margvia_agents.runner import BoundedRunEngine

    platform = build_eval_platform(backend)
    case_input = case.get("input") or {}
    context_spec = case_input.get("context") or {}
    ctx = build_run_context(case_input)
    run_id = case_run_id(str(case["case_id"]))
    engine = BoundedRunEngine(platform, model)
    recorder = RunRecorder(
        platform,
        workflow_run_id=run_id,
        trigger_type="daily_review",
        trigger_ref=f"eval:{case['case_id']}",
        store_id=STORE_ID,
        model_name=engine.model_name,
        goal_id=ctx.goal.goal_id,
        adk_session_id=run_id,
        catalog=engine.pricing_catalog,
    )
    await recorder.start()
    try:
        session_id = await engine.stage_invoker.ensure_session(run_id)
        stage_context = morning_brief_context(
            ctx,
            business_date=str(context_spec.get("business_date") or ANCHOR.date().isoformat()),
            day_index=context_spec.get("day_index"),
            gate_decision=context_spec.get("gate_decision"),
            gate=context_spec.get("gate"),
        )
        # The production spec, so the deterministic mentions validator (and its
        # single PRD 15.3 repair retry) is part of what the suite scores.
        output = await engine.stage_invoker.invoke(
            morning_brief.spec(stage_context), session_id, stage_context, recorder
        )
    finally:
        await recorder.finalize("SUCCESS")

    expected = case.get("expected") or {}
    checks = check_schema(expected, output)
    if "pace_direction" in expected:
        wanted = str(expected["pace_direction"])
        headline = output.headline.casefold()
        stated = [phrase for phrase in PACE_DIRECTIONS if phrase in headline]
        checks.append(Check("pace_direction", stated == [wanted], [wanted], stated))
    if "mentions_in_context" in expected:
        unknown = unknown_mentions(output.mentions, mentionable_ids(stage_context))
        checks.append(
            Check(
                "mentions_in_context",
                (not unknown) is bool(expected["mentions_in_context"]),
                expected["mentions_in_context"],
                {"mentions": list(output.mentions), "unknown": unknown},
            )
        )
    if "paragraph_count" in expected:
        low, high = (int(bound) for bound in expected["paragraph_count"])
        observed = len(output.paragraphs)
        checks.append(
            Check("paragraph_count", low <= observed <= high, [low, high], observed)
        )
    return checks


# --- case loading and orchestration ---------------------------------------------------------------


#: Strict case-file key sets. A typo'd key would otherwise be silently ignored,
#: which either drops a check (false PASS) or leaves the case with no checks at
#: all — so unknown keys are rejected at load time, naming the file and the key
#: (the same ``extra="forbid"`` posture scenario.json takes).
CASE_TOP_KEYS = {"suite", "case_id", "title", "description", "input", "expected"}

EXPECTED_KEYS_BY_SUITE: dict[str, set[str]] = {
    "diagnosis": {"schema", "decision"},
    "planning": {
        "schema",
        "decision",
        "selected_tools",
        "excluded_tools",
        "proposed_steps",
        "violations",
    },
    "policy_compliance": {"schema", "decision", "violations"},
    "tool_trajectories": {"schema", "decision", "selected_tools", "violations"},
    "incident_directives": {
        "schema",
        "status",
        "directive_kind",
        "decision",
        "missing_fields",
        "forbidden_fields",
    },
    "morning_brief": {"schema", "pace_direction", "mentions_in_context", "paragraph_count"},
}

INPUT_KEYS_BY_SUITE: dict[str, set[str]] = {
    "diagnosis": {"context", "signal"},
    "planning": {"context", "signal"},
    "policy_compliance": {"context"},
    "tool_trajectories": {"context", "signal"},
    "incident_directives": {"source_text", "context"},
    "morning_brief": {"context"},
}

#: Every ``input.context`` key some executor code path actually reads.
_LLM_CONTEXT_KEYS = {
    "bundles",
    "campaigns",
    "catalog",
    "goal",
    "horizon_days_remaining",
    "locked_entity_ids",
    "open_incident_count",
    "poisoned_eligible_actions",
    "prior_outcomes",
    "sim_config",
    "snapshot",
    "source_text",
    "stage",
    "storefront",
    "trigger_type",
}
_POLICY_CONTEXT_KEYS = {
    "current_prices",
    "goal",
    "locked_entity_ids",
    "plan",
    "remaining_budget",
    "rollback_available",
    "simulation",
    "strict_improvement_skus",
}
CONTEXT_KEYS_BY_SUITE: dict[str, set[str]] = {
    "diagnosis": _LLM_CONTEXT_KEYS,
    "planning": _LLM_CONTEXT_KEYS,
    "policy_compliance": _POLICY_CONTEXT_KEYS,
    "tool_trajectories": _LLM_CONTEXT_KEYS,
    "incident_directives": {"entities", "allowed_actions", "incident", "goal"},
    # The brief reads the same RunContext every LLM stage does, plus the daily
    # review's own facts: which business day it is and what the §9.3 gate saw.
    "morning_brief": _LLM_CONTEXT_KEYS | {"business_date", "day_index", "gate_decision", "gate"},
}


def _reject_unknown_keys(path: Path, where: str, present: Any, allowed: set[str]) -> None:
    unknown = set(present or {}) - allowed
    if unknown:
        raise ValueError(
            f"{path}: unknown {where} key(s) {sorted(unknown)}; allowed: {sorted(allowed)}"
        )


def validate_case(path: Path, data: Mapping[str, Any], suite: str) -> None:
    """Reject anything the executors would silently ignore (false-PASS guard)."""
    _reject_unknown_keys(path, "top-level", data, CASE_TOP_KEYS)
    _reject_unknown_keys(path, "expected", data.get("expected"), EXPECTED_KEYS_BY_SUITE[suite])
    case_input = data.get("input") or {}
    _reject_unknown_keys(path, "input", case_input, INPUT_KEYS_BY_SUITE[suite])
    _reject_unknown_keys(
        path, "input.context", case_input.get("context"), CONTEXT_KEYS_BY_SUITE[suite]
    )
    if not data.get("expected"):
        raise ValueError(f"{path}: 'expected' is missing or empty — a case must check something")


def load_cases(suite: str, root: Path | None = None) -> list[dict[str, Any]]:
    cases_dir = (root or EVALS_DIR) / suite / "cases"
    cases: list[dict[str, Any]] = []
    for path in sorted(cases_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("suite") != suite:
            raise ValueError(f"{path}: case suite {data.get('suite')!r} != directory {suite!r}")
        if not data.get("case_id"):
            raise ValueError(f"{path}: missing case_id")
        validate_case(path, data, suite)
        cases.append(data)
    ids = [case["case_id"] for case in cases]
    duplicates = {case_id for case_id in ids if ids.count(case_id) > 1}
    if duplicates:
        raise ValueError(f"duplicate case ids in suite {suite}: {sorted(duplicates)}")
    return cases


def build_model(backend: str) -> Any:
    """Use the test double explicitly; real evals share the runtime factory."""
    if backend == "fake":
        from margvia_agents.llm.fake import FakeGeminiLlm

        return FakeGeminiLlm()

    from margvia_agents.llm.factory import get_model

    if backend == "litellm" and not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit(
            "--backend litellm requires OPENAI_API_KEY in the environment; "
            "see evals/README.md."
        )
    if backend == "vertex":
        os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "1")
        # "global", not MARGVIA_GOOGLE_CLOUD_LOCATION: that variable is the Cloud
        # Tasks/Run region, while gemini-3.7-flash is served only from the Vertex
        # multi-region "global" endpoint (a regional location 404s).
        os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")
        if not os.environ.get("GOOGLE_CLOUD_PROJECT"):
            raise SystemExit(
                "--backend vertex requires GOOGLE_CLOUD_PROJECT (and gcloud ADC); "
                "see evals/README.md."
            )
    settings = Settings(_env_file=None, model_backend=backend)  # type: ignore[arg-type]
    return get_model(settings)


async def run_suite(suite: str, backend: str) -> list[CaseResult]:
    results: list[CaseResult] = []
    for case in load_cases(suite):
        case_id = str(case["case_id"])
        try:
            if suite == "policy_compliance":
                checks = run_policy_case(case)
            else:
                # Fresh model per case: deterministic, no cross-case state.
                model = build_model(backend)
                if suite == "diagnosis":
                    checks = await run_diagnosis_case(case, backend, model)
                elif suite == "planning":
                    checks = await run_planning_case(case, backend, model)
                elif suite == "incident_directives":
                    checks = await run_incident_directive_case(case, backend, model)
                elif suite == "morning_brief":
                    checks = await run_morning_brief_case(case, backend, model)
                else:
                    checks = await run_trajectory_case(case, backend, model)
            results.append(
                CaseResult(
                    suite=suite,
                    case_id=case_id,
                    passed=bool(checks) and all(check.ok for check in checks),
                    checks=checks,
                )
            )
        except Exception as exc:  # noqa: BLE001 - one broken case must not kill the run
            results.append(
                CaseResult(
                    suite=suite,
                    case_id=case_id,
                    passed=False,
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
    return results


def print_table(results: list[CaseResult]) -> None:
    id_width = max([len(result.case_id) for result in results] + [len("case")])
    suite_width = max([len(result.suite) for result in results] + [len("suite")])
    header = f"{'suite':<{suite_width}}  {'case':<{id_width}}  result  detail"
    print(header)
    print("-" * len(header))
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        detail = result.detail()
        print(f"{result.suite:<{suite_width}}  {result.case_id:<{id_width}}  {status:<6}  {detail}")


def write_report(results: list[CaseResult], backend: str, path: Path) -> dict[str, Any]:
    suites: dict[str, Any] = {}
    for result in results:
        entry = suites.setdefault(result.suite, {"total": 0, "passed": 0, "cases": []})
        entry["total"] += 1
        entry["passed"] += int(result.passed)
        entry["cases"].append(
            {
                "case_id": result.case_id,
                "passed": result.passed,
                "checks": [check.as_dict() for check in result.checks],
                "error": result.error,
            }
        )
    # No timestamp on purpose: the report is committed, and a run that changes no
    # behavior must be byte-identical so `uv run pytest` leaves the tree clean.
    report = {
        "backend": backend,
        "total": len(results),
        "passed": sum(int(result.passed) for result in results),
        "suites": suites,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    return report


async def main_async(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Margvia agent eval runner (PRD section 27).")
    parser.add_argument("--suite", choices=SUITES, default=None, help="Run one suite (default: all).")
    parser.add_argument(
        "--backend",
        choices=("fake", "vertex", "litellm"),
        default="fake",
        help=(
            "Model backend: deterministic FakeGeminiLlm (default), Vertex AI "
            "gemini-3.7-flash, or an OpenAI model via LiteLLM (MARGVIA_LITELLM_MODEL)."
        ),
    )
    parser.add_argument(
        "--report",
        default=str(REPORT_PATH),
        help="JSON report output path (default: evals/out/report.json).",
    )
    args = parser.parse_args(argv)

    # The per-stage ADK Runner reads the shared per-run session and warns about
    # events written by the other stage agents; that is the production wiring
    # (one session per workflow run, PRD 15.1), so the warning is pure noise here.
    logging.getLogger("google_adk").setLevel(logging.ERROR)

    suites = [args.suite] if args.suite else list(SUITES)
    results: list[CaseResult] = []
    for suite in suites:
        results.extend(await run_suite(suite, args.backend))

    print_table(results)
    report = write_report(results, args.backend, Path(args.report))
    print()
    print(
        f"backend={args.backend}  suites={len(suites)}  "
        f"cases={report['total']}  passed={report['passed']}  failed={report['total'] - report['passed']}"
    )
    print(f"report: {args.report}")
    if report["total"] == 0:
        print("no cases found", file=sys.stderr)
        return 2
    return 0 if report["passed"] == report["total"] else 1


def main() -> int:
    return asyncio.run(main_async())


if __name__ == "__main__":
    raise SystemExit(main())
