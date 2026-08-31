"""Deferred verification: deterministic metric evaluation and outcome handling (PRD 9.5).

The metric calculation is pure deterministic code reusing the Phase-2 packages
(:mod:`margvia_forecasting` Monte Carlo for stockout probability,
:mod:`margvia_sim` state building, the PRD 11 formulas). The
``VerifierSummary`` LLM stage only summarizes the already-decided outcome and
never computes a metric (PRD 15.2).

Outcome handling (PRD 9.5):

- ``SUCCESS``          -> keep the plan, incident ``MONITORING -> RESOLVED``.
- ``UNDERPERFORMING``  -> replan bounded run, respecting the incident's replan
                          cap of 2 (PRD section 8); at the cap the incident fails.
- ``HARMFUL``          -> immediate rollback via the commerce API, then replan.
- ``INCONCLUSIVE``     -> extend the observation window exactly once (flagged
                          on the verification doc); a second inconclusive read
                          fails the incident (documented demo decision).
- ``POLICY_BREACH``    -> immediate rollback, incident ``FAILED`` + critical flag.

The rollback is a natural experiment. A ``HARMFUL`` verdict is a before/after
comparison with no counterfactual: it cannot tell "the change hurt" from "the
change did not stop an ongoing decline". Undoing the change is the "off"
switch of that experiment, so a successful rollback schedules ONE more
verification document (``kind: "post_rollback"``, same metric, same window,
and the HARMFUL verification's own ``baseline_value`` — the value from BEFORE
the change, never a fresh read). When it fires, :func:`decide_attribution`
labels the harm ``action`` (the metric came back once the change was undone)
or ``environment`` (it stayed down; the change was not the cause), and stays
``pending`` when the metric cannot be observed. A post-rollback read never
carries a PRD 9.5 ``outcome`` and never rolls back, replans or transitions an
incident; it only feeds the entity outcome memory (PRD 15.4), where an
``environment`` attribution lifts the bar on repeating the call.

Every verification run is a NEW bounded technical trace (PRD 24.3): the run
does not join the originating trace; it links back through ``goal_id``,
``incident_id``, ``action_id``, ``verification_run_id``, ``correlation_id`` and
``root_trigger_id``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from margvia_domain import (
    BusinessSnapshot,
    CausationRef,
    GoalContract,
    Incident,
    IncidentStatus,
    ReplanLimitExceededError,
    RollbackAttribution,
    VerificationOutcome,
    VerificationRun,
    default_next_decision,
)
from margvia_domain.business_clock import business_now
from margvia_domain.ids import new_id
from margvia_domain.marketing_ledger import goal_marketing_spend
from margvia_forecasting import (
    campaign_incremental_profit,
    days_of_supply,
    stockout_probability,
)
from margvia_obs import bind_log_context, business_span
from margvia_platform.ports import Platform, VersionConflictError
from margvia_sim import SimulationConfig, build_state

from .agents import verifier_summary
from .context import (
    CAMPAIGNS,
    INCIDENTS,
    PRODUCTS,
    SNAPSHOTS,
    MissingContextError,
    merge_product_economics,
    parse_model,
    strip_meta,
)
from .graph import SchemaViolationError, StageError, StageInvoker
from .notices import announce_decision, build_rollback_notice, business_occurred_at
from .recorder import RunRecorder

if TYPE_CHECKING:
    from .runner import BoundedRunEngine

logger = logging.getLogger(__name__)

VERIFICATIONS = "verifications"
GOALS = "goals"
STORES = "stores"
ACTIONS = "actions"

#: Demo mapping from sample-based observation windows to schedulable seconds.
SECONDS_PER_HOUR: Final[float] = 3600.0
SECONDS_PER_DAY: Final[float] = 86400.0
SECONDS_PER_SESSION: Final[float] = 60.0
SECONDS_PER_ORDER: Final[float] = 300.0

#: Shortest observation window the horizon bound may impose (one business hour).
#: Below this a window stops being a measurement, so it is the floor even when
#: the goal horizon has less than an hour left — or has already closed.
MINIMUM_WINDOW_SECONDS: Final[float] = SECONDS_PER_HOUR

#: HARMFUL tolerance: worse than baseline by >5% relative (floor 0.01 absolute).
HARM_RELATIVE_TOLERANCE: Final[float] = 0.05
HARM_ABSOLUTE_FLOOR: Final[float] = 0.01

#: Suffix of the post-rollback read's id: ``{harmful verification id}:post_rollback``.
#: Deterministic on purpose — one experiment per rollback, addressable without
#: a query from the verification whose HARMFUL verdict it explains.
POST_ROLLBACK_SUFFIX: Final[str] = ":post_rollback"
ATTEMPT_PROGRESS_FIELD: Final[str] = "attempt_progress"
ATTEMPT_PAYLOAD_FIELDS: Final[tuple[str, ...]] = (
    "observed_value",
    "evaluated_at",
    "business_evaluated_at",
    "outcome",
    "next_decision",
    "workflow_run_id",
    "trace_id",
    "span_id",
    "summary",
    "evaluated_goal_version",
)
REPLAN_CLAIM_LEASE_SECONDS: Final[float] = 900.0


def attempt_progress(doc: Mapping[str, Any], attempt: int) -> dict[str, Any]:
    """Return one attempt's checkpoint and immutable verdict payload.

    Older rows stored the payload only at the document top level. Merge that
    shape underneath the attempt entry so in-flight rows remain recoverable
    during rollout; once ``attempt_progress`` exists, a missing sibling entry
    must not borrow another attempt's top-level verdict.
    """
    progress = doc.get(ATTEMPT_PROGRESS_FIELD)
    entry = progress.get(str(attempt)) if isinstance(progress, Mapping) else None
    if isinstance(entry, Mapping):
        payload = {key: doc.get(key) for key in ATTEMPT_PAYLOAD_FIELDS}
        payload.update(entry)
        return payload
    if not isinstance(progress, Mapping) and doc.get("evaluated_at") and doc.get("outcome"):
        return {
            "stage": "VERDICT_PERSISTED",
            **{key: doc.get(key) for key in ATTEMPT_PAYLOAD_FIELDS},
        }
    return {}


def window_seconds(window_type: str, window_value: float) -> float:
    """Convert a verification window into schedulable seconds (demo mapping)."""
    scale = {
        "hours": SECONDS_PER_HOUR,
        "days": SECONDS_PER_DAY,
        "sessions": SECONDS_PER_SESSION,
        "orders": SECONDS_PER_ORDER,
    }.get(window_type, SECONDS_PER_HOUR)
    return max(0.0, float(window_value)) * scale


def horizon_bounded_window(
    requested_seconds: float,
    *,
    horizon_end: datetime | None,
    business_now: datetime,
) -> float:
    """Shrink an observation window so its verdict lands while the goal is live.

    The planner names the window it wants and the schema bounds it only from
    below (``window_value: float = Field(gt=0)``), so nothing stops a plan from
    asking to be measured a full week after an action taken mid-week. That
    verdict arrives after the deadline it was meant to serve: the incident never
    leaves ``MONITORING``, and — because the ``HARMFUL`` rollback branch hangs
    off this very timer — a damaging change is never reversed either. The LLM
    proposes the window; code decides when it can actually be observed.

    Windows are BUSINESS seconds (the task queue divides by
    ``MARGVIA_TIME_SCALE`` to reach real seconds), so the remaining horizon is
    measured against the business clock too. Measuring it against the real clock
    would defeat the bound during a Scenario Lab run: a compressed week ends
    seven virtual days but only minutes of real time after it started, so the
    real-clock remainder still reads as most of a week at the moment the week
    is already over.

    In the final moments of a horizon the floor wins over the bound: a window
    of seconds observes nothing and would only produce ``INCONCLUSIVE``, so the
    verdict may land just past the deadline. A slightly late verdict closes the
    loop; a window of zero never does.
    """
    if horizon_end is None:
        return requested_seconds
    end, reference = horizon_end, business_now
    if end.tzinfo is None and reference.tzinfo is not None:
        reference = reference.replace(tzinfo=None)
    elif end.tzinfo is not None and reference.tzinfo is None:
        end = end.replace(tzinfo=None)
    remaining = (end - reference).total_seconds()
    return max(MINIMUM_WINDOW_SECONDS, min(requested_seconds, remaining))


def read_metric(
    metric: str,
    *,
    snapshot: BusinessSnapshot,
    sim_config: SimulationConfig,
    entity_ids: list[str],
    horizon_days: int,
    seed: int,
) -> float | None:
    """Deterministically read one verification metric from the current state.

    Returns ``None`` when the metric cannot be observed (undefined rate, no
    matching entity) — the verification outcome is then ``INCONCLUSIVE``.

    The inventory metrics read the same baseline the simulator builds
    (:func:`margvia_sim.build_state`), so ``sim_config`` must carry the
    products' ``active`` flags (:func:`merge_product_economics`): a SKU taken
    off sale has no demand, and a SKU with no demand has no stockout risk —
    the simulator's zero-demand rule, applied here too, because the Monte
    Carlo reads a SKU below its safety buffer as a certain stockout whether
    or not anyone can buy it.
    """
    if metric == "conversion_rate":
        return snapshot.conversion.conversion_rate
    if metric == "checkout_completion_rate":
        return snapshot.checkout.completion_rate
    if metric == "gross_margin_pct":
        return snapshot.rolling_7d_gross_margin_pct
    if metric == "net_revenue":
        return snapshot.rolling_7d_net_revenue

    if metric == "campaign_incremental_profit":
        campaign = next(
            (
                snapshot.campaigns[cid]
                for cid in sorted(snapshot.campaigns)
                if cid in set(entity_ids)
            ),
            None,
        )
        if campaign is None and len(snapshot.campaigns) == 1:
            campaign = next(iter(snapshot.campaigns.values()))
        if campaign is None:
            return None
        margin = (
            snapshot.rolling_7d_gross_margin_pct
            if snapshot.rolling_7d_gross_margin_pct is not None
            else sim_config.default_blended_margin_pct
        )
        return float(
            campaign_incremental_profit(campaign.attributable_revenue, margin, campaign.spend)
        )

    if metric in ("stockout_probability", "days_of_supply"):
        state = build_state(snapshot.model_copy(deep=True), max(1, horizon_days), sim_config)
        skus = [sku for sku in entity_ids if sku in state.skus]
        if not skus:
            skus = sorted(
                sku for sku, item in state.skus.items() if item.available is not None
            )
        values: list[float] = []
        for index, sku in enumerate(sorted(skus)):
            sku_state = state.skus[sku]
            if sku_state.available is None:
                continue
            demand = state.inventory_demand_per_day(sku)
            if metric == "stockout_probability":
                if demand <= 0:
                    # Nothing is forecast to be bought, so nothing can fail
                    # to be served: an explicit 0.0, never the Monte Carlo's
                    # day-zero buffer breach (mirrors simulate._max_stockout).
                    values.append(0.0)
                    continue
                values.append(
                    stockout_probability(
                        [demand] * max(1, horizon_days),
                        sku_state.available,
                        sku_state.safety_stock,
                        seed=seed + index,
                        draws=sim_config.mc_draws,
                        inbound=sku_state.inbound_arrivals,
                    )
                )
            else:
                values.append(days_of_supply(sku_state.available, demand))
        if not values:
            return None
        return max(values)

    return None


def decide_outcome(
    *,
    expected_direction: str,
    success_threshold: float | None,
    baseline_value: float | None,
    observed_value: float | None,
    hard_constraint_breached: bool,
) -> VerificationOutcome:
    """Pure PRD 9.5 outcome decision from the deterministic reads."""
    if hard_constraint_breached:
        return VerificationOutcome.POLICY_BREACH
    if observed_value is None:
        return VerificationOutcome.INCONCLUSIVE
    if success_threshold is not None:
        if expected_direction == "decrease" and observed_value <= success_threshold:
            return VerificationOutcome.SUCCESS
        if expected_direction == "increase" and observed_value >= success_threshold:
            return VerificationOutcome.SUCCESS
    if baseline_value is not None:
        tolerance = harm_tolerance(baseline_value)
        if expected_direction == "decrease" and observed_value > baseline_value + tolerance:
            return VerificationOutcome.HARMFUL
        if expected_direction == "increase" and observed_value < baseline_value - tolerance:
            return VerificationOutcome.HARMFUL
    return VerificationOutcome.UNDERPERFORMING


def verification_seed(
    doc: Mapping[str, Any], verification: VerificationRun, derive: Callable[[str], int]
) -> int:
    """The Monte-Carlo seed of a verification read.

    The baseline was read with a seed the runner persisted on the document
    (``simulation_seed``); reading the metric with the same seed makes the
    draws cancel between baseline and observation. A document written before
    the field existed falls back to the verification's business identity —
    never to the run id, which is a uuid.
    """
    persisted = doc.get("simulation_seed")
    if isinstance(persisted, int) and not isinstance(persisted, bool):
        return persisted
    return derive(
        ":".join(
            [
                verification.store_id,
                str(verification.primary_metric),
                str(verification.expected_direction),
                str(verification.planned_goal_version),
                str(verification.window_type),
                str(verification.window_value),
            ]
        )
    )


def harm_tolerance(baseline_value: float) -> float:
    """The PRD 9.5 HARMFUL tolerance around a baseline (shared by both decisions)."""
    return max(abs(baseline_value) * HARM_RELATIVE_TOLERANCE, HARM_ABSOLUTE_FLOOR)


def decide_attribution(
    *,
    expected_direction: str,
    baseline_value: float | None,
    observed_value: float | None,
) -> RollbackAttribution:
    """Pure post-rollback attribution of a HARMFUL verdict.

    ``baseline_value`` is the HARMFUL verification's baseline — the metric
    before the change. Once the change is undone, the metric is "recovered"
    when it is back within the same tolerance :func:`decide_outcome` used to
    call it harmful: for ``increase`` metrics ``observed >= baseline -
    tolerance``, for ``decrease`` metrics ``observed <= baseline + tolerance``.
    Recovered means the change was the cause (``action``); not recovered means
    the decline outlived the change (``environment``). An unobservable read
    decides nothing and stays ``pending`` (the memory treats pending as a bar).
    """
    if observed_value is None or baseline_value is None:
        return "pending"
    tolerance = harm_tolerance(baseline_value)
    if expected_direction == "decrease":
        recovered = observed_value <= baseline_value + tolerance
    else:
        recovered = observed_value >= baseline_value - tolerance
    return "action" if recovered else "environment"


def post_rollback_id(verification_id: str) -> str:
    """Id of the post-rollback read that belongs to ``verification_id``."""
    return f"{verification_id}{POST_ROLLBACK_SUFFIX}"


class VerificationEngine:
    """Runs one deferred verification as its own bounded workflow run."""

    def __init__(self, platform: Platform, run_engine: BoundedRunEngine) -> None:
        self._platform = platform
        self._store = platform.store
        self._clock = platform.clock
        self._settings = platform.settings
        self._run_engine = run_engine
        self._workflow_runtime = None

    async def run(self, verification_id: str, *, attempt: int = 0) -> dict[str, Any]:
        if self._settings.agent_orchestrator == "workflow":
            if self._workflow_runtime is None:
                from .workflows.verification import VerificationWorkflowRuntime

                self._workflow_runtime = VerificationWorkflowRuntime(self)
            return await self._workflow_runtime.execute(verification_id, attempt=attempt)
        return await self._run_legacy(verification_id, attempt=attempt)

    async def _run_legacy(
        self,
        verification_id: str,
        *,
        workflow_run_id: str | None = None,
        attempt: int = 0,
    ) -> dict[str, Any]:
        """Evaluate one verification and apply the PRD 9.5 next decision."""
        doc = await self._store.get(VERIFICATIONS, verification_id)
        if doc is None:
            raise MissingContextError(f"verification {verification_id!r} not found")
        known = set(VerificationRun.model_fields)
        verification = VerificationRun.model_validate(
            {key: value for key, value in strip_meta(doc).items() if key in known}
        )
        progress = attempt_progress(doc, attempt)
        if verification.kind == "outcome" and progress.get("stage") == "APPLIED":
            return {
                "verification_id": verification_id,
                "outcome": progress.get("outcome"),
                "workflow_run_id": progress.get("workflow_run_id") or "",
                "status": progress.get("outcome") or "ALREADY_APPLIED",
            }
        entity_ids = [str(item) for item in doc.get("entity_ids") or []]
        action_ids = [str(item) for item in doc.get("action_ids") or []]
        store_id = verification.store_id

        goal_doc = await self._store.get(GOALS, verification.goal_id)
        goal = parse_model(GoalContract, goal_doc) if goal_doc else None
        snapshot_doc = await self._store.get(SNAPSHOTS, f"current_{store_id}")
        snapshot = (
            parse_model(BusinessSnapshot, snapshot_doc)
            if snapshot_doc
            else BusinessSnapshot(
                snapshot_id="snap_bootstrap00",
                store_id=store_id,
                state_version=0,
                as_of=self._clock.now(),
            )
        )
        store_doc = await self._store.get(STORES, store_id) or {}
        try:
            sim_config = SimulationConfig.model_validate(
                store_doc.get("simulation_config") or {}
            )
        except Exception:
            sim_config = SimulationConfig()
        # The read sees the catalog as it is NOW — including which products
        # are on sale — through the same seam LoadContext used for the
        # baseline; a product the plan took off sale must not be forecast as
        # still selling when its own verification comes due.
        product_docs = await self._store.query(PRODUCTS, [("store_id", "==", store_id)])
        sim_config = merge_product_economics(sim_config, product_docs)
        # The PRD 9.5 POLICY_BREACH read needs the GOAL's marketing spend, not
        # the store's lifetime aggregate (margvia_domain.marketing_ledger):
        # charging the goal for campaigns that ended before it started would
        # roll back a healthy plan for a budget the merchant never overspent.
        campaign_docs = await self._store.query(CAMPAIGNS, [("store_id", "==", store_id)])
        marketing_spend = goal_marketing_spend(goal_doc, campaign_docs)

        bind_log_context(
            store_id=store_id,
            goal_id=verification.goal_id,
            incident_id=verification.incident_id,
            plan_id=verification.plan_id,
            correlation_id=verification.correlation_id,
            root_trigger_id=verification.root_trigger_id,
        )

        if verification.kind == "post_rollback":
            # The natural experiment's read: measure, attribute, persist —
            # never a PRD 9.5 next decision (see _run_post_rollback).
            return await self._run_post_rollback(
                verification_id,
                doc,
                verification,
                workflow_run_id=workflow_run_id,
                goal=goal,
                snapshot=snapshot,
                sim_config=sim_config,
                entity_ids=entity_ids,
            )

        # Each verification is a NEW bounded run with its own trace (PRD 24.3),
        # linked to the originating artifacts purely through ids.
        recovered_run_id = str(progress.get("workflow_run_id") or "") or None
        recorder = RunRecorder(
            self._platform,
            workflow_run_id=(
                workflow_run_id or recovered_run_id or self._run_engine.new_run_id()
            ),
            trigger_type="verification",
            trigger_ref=verification_id,
            store_id=store_id,
            model_name=self._run_engine.model_name,
            goal_id=verification.goal_id,
            incident_id=verification.incident_id,
            correlation_id=verification.correlation_id,
            root_trigger_id=verification.root_trigger_id,
            causation_ref={
                "artifact_type": "verification",
                "artifact_id": verification_id,
            },
            goal_version=goal.version if goal is not None else verification.planned_goal_version,
            adk_session_id=None,
            catalog=self._run_engine.pricing_catalog,
        )
        outcome: VerificationOutcome | None = None
        status = "FAILED"
        try:
            with business_span(
                "verification.run",
                {
                    "verification_run_id": verification_id,
                    "workflow_run_id": recorder.workflow_run_id,
                    "goal_id": verification.goal_id,
                    "incident_id": verification.incident_id,
                    "correlation_id": verification.correlation_id or "",
                    "root_trigger_id": verification.root_trigger_id or "",
                },
            ):
                await recorder.start()
                if progress.get("stage") == "VERDICT_PERSISTED":
                    outcome = VerificationOutcome(str(progress["outcome"]))
                    observed = progress.get("observed_value")
                    business_evaluated_at = str(progress["business_evaluated_at"])
                    await self._apply_next_decision(
                        verification_id=verification_id,
                        verification=verification,
                        outcome=outcome,
                        observed=observed,
                        action_ids=action_ids,
                        entity_ids=entity_ids,
                        already_extended=self._already_extended(
                            verification, attempt=attempt, progress=progress
                        ),
                        recorder=recorder,
                        goal=goal,
                        business_now_at=datetime.fromisoformat(business_evaluated_at),
                        source_doc=doc,
                    )
                else:
                    recorder.record_stage("VerificationMetricRead")
                    seed = verification_seed(doc, verification, self._run_engine.derive_seed)
                    horizon_days = self._horizon_days_remaining(goal)
                    with business_span(
                        "verification.metric", {"metric": verification.primary_metric}
                    ):
                        observed = read_metric(
                            verification.primary_metric,
                            snapshot=snapshot,
                            sim_config=sim_config,
                            entity_ids=entity_ids,
                            horizon_days=horizon_days,
                            seed=seed,
                        )
                    breached = self._hard_constraint_breached(goal, snapshot, marketing_spend)
                    outcome = decide_outcome(
                        expected_direction=verification.expected_direction,
                        success_threshold=verification.success_threshold,
                        baseline_value=verification.baseline_value,
                        observed_value=observed,
                        hard_constraint_breached=breached,
                    )
                    next_decision = default_next_decision(outcome)

                    summary_text = await self._summarize(
                        recorder, verification, outcome.value, observed, next_decision
                    )

                    trace_id, span_id = self._current_trace_ids()
                    # Merchant-facing DISPLAY stamp (PRD 22.3): the verdict reads
                    # on the virtual timeline; ``evaluated_at`` stays on the real
                    # clock (the metric read above is deterministic and must not
                    # depend on the interpolated virtual clock).
                    business_evaluated = await business_now(
                        self._store, store_id, self._clock.now()
                    )
                    business_evaluated_at = business_evaluated.isoformat()
                    await self._persist_attempt_verdict(
                        verification_id,
                        attempt=attempt,
                        fields={
                            "observed_value": observed,
                            "evaluated_at": self._clock.now().isoformat(),
                            "business_evaluated_at": business_evaluated_at,
                            "outcome": outcome.value,
                            "next_decision": next_decision,
                            "workflow_run_id": recorder.workflow_run_id,
                            "trace_id": trace_id,
                            "span_id": span_id,
                            "summary": summary_text,
                            "evaluated_goal_version": (
                                goal.version
                                if goal is not None
                                else verification.planned_goal_version
                            ),
                        },
                    )
                    # Kept as an explicit no-op boundary so crash-injection
                    # tests can prove the verdict write itself is sufficient.
                    await self._mark_attempt_stage(
                        verification_id, attempt=attempt, stage="VERDICT_PERSISTED"
                    )
                    await self._apply_next_decision(
                        verification_id=verification_id,
                        verification=verification,
                        outcome=outcome,
                        observed=observed,
                        action_ids=action_ids,
                        entity_ids=entity_ids,
                        already_extended=self._already_extended(
                            verification, attempt=attempt, progress=progress
                        ),
                        recorder=recorder,
                        goal=goal,
                        business_now_at=business_evaluated,
                        source_doc=doc,
                    )
                await self._mark_attempt_stage(
                    verification_id, attempt=attempt, stage="APPLIED"
                )
                assert outcome is not None
                status = outcome.value
                logger.info("verification.completed")
        except (SchemaViolationError, StageError) as exc:
            recorder.record_error(str(exc))
            if progress.get("stage") != "VERDICT_PERSISTED":
                outcome = None
            status = "FAILED_SCHEMA" if isinstance(exc, SchemaViolationError) else "FAILED"
        except Exception as exc:  # audit trail first; the endpoint reports the failure
            recorder.record_error(f"{type(exc).__name__}: {exc}")
            status = "FAILED"
            raise
        finally:
            if not recorder.finalized:
                await recorder.finalize(status)
        return {
            "verification_id": verification_id,
            "outcome": outcome.value if outcome is not None else None,
            "workflow_run_id": recorder.workflow_run_id,
            "status": status,
        }

    # ------------------------------------------------------------- internals

    @staticmethod
    def _already_extended(
        verification: VerificationRun, *, attempt: int, progress: Mapping[str, Any]
    ) -> bool:
        """Distinguish attempt-0 recovery from the legitimate second read."""
        return attempt >= 1 or (
            verification.extension_count >= 1
            and progress.get("stage") != "VERDICT_PERSISTED"
        )

    async def _mark_attempt_stage(
        self, verification_id: str, *, attempt: int, stage: str
    ) -> None:
        """CAS-merge a stage without losing a concurrently finishing attempt."""
        stage_rank = {"VERDICT_PERSISTED": 1, "APPLIED": 2}
        for _retry in range(5):
            current = await self._store.get(VERIFICATIONS, verification_id) or {}
            progress = current.get(ATTEMPT_PROGRESS_FIELD)
            attempts = dict(progress) if isinstance(progress, Mapping) else {}
            prior = attempts.get(str(attempt))
            entry = dict(prior) if isinstance(prior, Mapping) else {}
            if stage_rank.get(str(entry.get("stage")), 0) >= stage_rank.get(stage, 0):
                return
            entry["stage"] = stage
            attempts[str(attempt)] = entry
            try:
                await self._store.patch(
                    VERIFICATIONS,
                    verification_id,
                    {ATTEMPT_PROGRESS_FIELD: attempts},
                    expected_version=int(current.get("_version") or 0),
                )
                return
            except VersionConflictError:
                continue
        raise VersionConflictError(
            f"{VERIFICATIONS}/{verification_id}: attempt checkpoint remained contended"
        )

    async def _persist_attempt_verdict(
        self,
        verification_id: str,
        *,
        attempt: int,
        fields: Mapping[str, Any],
    ) -> None:
        """Atomically persist the public verdict and its attempt-owned payload."""
        for _retry in range(5):
            current = await self._store.get(VERIFICATIONS, verification_id) or {}
            progress = current.get(ATTEMPT_PROGRESS_FIELD)
            attempts = dict(progress) if isinstance(progress, Mapping) else {}
            attempts[str(attempt)] = {
                "stage": "VERDICT_PERSISTED",
                **{key: fields.get(key) for key in ATTEMPT_PAYLOAD_FIELDS},
            }
            try:
                await self._store.patch(
                    VERIFICATIONS,
                    verification_id,
                    {**dict(fields), ATTEMPT_PROGRESS_FIELD: attempts},
                    expected_version=int(current.get("_version") or 0),
                )
                return
            except VersionConflictError:
                continue
        raise VersionConflictError(
            f"{VERIFICATIONS}/{verification_id}: verdict remained contended"
        )

    def _current_trace_ids(self) -> tuple[str | None, str | None]:
        from margvia_obs import current_trace_ids

        return current_trace_ids()

    def _horizon_days_remaining(self, goal: GoalContract | None) -> int:
        """Remaining goal horizon in days at the evaluation instant.

        Inventory metrics are read over the REMAINING horizon: stockout risk
        after an action means "before the horizon ends", and already-elapsed
        days cannot stock out again (mirrors LoadContext's
        horizon_days_remaining used for the baseline read at scheduling time).
        Deliberately the REAL clock (matches LoadContext): the interpolated
        business clock varies with scheduling jitter x time_scale and a metric
        read must stay deterministic.
        """
        if goal is None:
            return 7
        remaining_seconds = (goal.horizon.end_at - self._clock.now()).total_seconds()
        return max(1, round(remaining_seconds / 86_400))

    # --------------------------------------------- the post-rollback experiment

    async def _schedule_post_rollback_read(
        self,
        *,
        verification_id: str,
        verification: VerificationRun,
        source_doc: Mapping[str, Any],
        action_ids: list[str],
        entity_ids: list[str],
        rollback_action_ids: list[str],
        goal: GoalContract | None,
        business_now_at: datetime | None,
        recorder: RunRecorder,
    ) -> str:
        """Create + enqueue the ONE post-rollback read of a HARMFUL rollback.

        Same metric, direction, window and horizon bound as the verification
        whose verdict it explains; ``baseline_value`` is copied from it (the
        value before the change — the experiment's control), never re-read.
        The document is ``attribution: "pending"`` until the read lands.
        """
        post_id = post_rollback_id(verification_id)
        existing = await self._store.get(VERIFICATIONS, post_id)
        if existing is not None and existing.get("task_id"):
            return post_id
        now = self._clock.now()
        if business_now_at is None:
            business_now_at = await business_now(self._store, verification.store_id, now)
        requested = window_seconds(verification.window_type, verification.window_value)
        delay = horizon_bounded_window(
            requested,
            horizon_end=goal.horizon.end_at if goal is not None else None,
            business_now=business_now_at,
        )
        trace_id, span_id = self._current_trace_ids()
        goal_version = goal.version if goal is not None else verification.planned_goal_version
        post = VerificationRun(
            verification_run_id=post_id,
            kind="post_rollback",
            source_verification_id=verification_id,
            rollback_action_id=rollback_action_ids[0] if rollback_action_ids else None,
            attribution="pending",
            store_id=verification.store_id,
            goal_id=verification.goal_id,
            planned_goal_version=verification.planned_goal_version,
            evaluated_goal_version=goal_version,
            incident_id=verification.incident_id,
            plan_id=verification.plan_id,
            action_id=verification.action_id,
            workflow_run_id=recorder.workflow_run_id,
            correlation_id=verification.correlation_id,
            root_trigger_id=verification.root_trigger_id,
            # Caused by the rollback that threw the "off" switch.
            causation_ref=(
                CausationRef(artifact_type="action", artifact_id=rollback_action_ids[0])
                if rollback_action_ids
                else CausationRef(artifact_type="verification", artifact_id=verification_id)
            ),
            primary_metric=verification.primary_metric,
            expected_direction=verification.expected_direction,
            success_threshold=None,  # no target: the read attributes, it does not judge
            baseline_value=verification.baseline_value,
            window_type=verification.window_type,
            window_value=verification.window_value,
            effective_window_seconds=delay,
            window_shortened=delay < requested,
            scheduled_for=now,
            trace_id=trace_id,
            span_id=span_id,
        )
        if existing is None:
            await self._store.put(
                VERIFICATIONS,
                post_id,
                {
                    **post.model_dump(mode="json"),
                    "entity_ids": entity_ids,
                    # The rolled-back actions: the join key of the memory projection.
                    "action_ids": action_ids,
                    "rollback_action_ids": rollback_action_ids,
                    # Same draws as the HARMFUL verification's baseline and read.
                    "simulation_seed": source_doc.get("simulation_seed"),
                    # DISPLAY stamps (PRD 22.3), same contract as outcome verifications.
                    "business_scheduled_for": business_now_at.isoformat(),
                    "business_due_at": (
                        business_now_at + timedelta(seconds=delay)
                    ).isoformat(),
                },
            )
        task_id = await self._run_engine.enqueue_verification_task(
            post_id,
            delay_seconds=delay,
            goal_id=verification.goal_id,
            incident_id=verification.incident_id,
            correlation_id=verification.correlation_id,
            root_trigger_id=verification.root_trigger_id,
        )
        await self._store.patch(VERIFICATIONS, post_id, {"task_id": task_id})
        recorder.record_stage("PostRollbackReadScheduled")
        logger.info("verification.post_rollback_scheduled")
        return post_id

    async def _run_post_rollback(
        self,
        verification_id: str,
        doc: dict[str, Any],
        verification: VerificationRun,
        *,
        workflow_run_id: str | None = None,
        goal: GoalContract | None,
        snapshot: BusinessSnapshot,
        sim_config: SimulationConfig,
        entity_ids: list[str],
    ) -> dict[str, Any]:
        """Measure the post-rollback read and persist its attribution ONCE.

        Its own bounded run (PRD 24.3) with no model call: the read is the
        same deterministic ``read_metric`` the outcome verification used, the
        decision is :func:`decide_attribution`, and nothing else happens — no
        outcome, no next decision, no rollback, no replan, no incident
        transition. ``evaluated_at`` is stamped exactly once; a redelivery that
        finds it set (beyond the endpoint's delivery claim) changes nothing.
        """
        if doc.get("evaluated_at"):
            logger.warning("post-rollback read already evaluated; delivery ignored")
            return {
                "verification_id": verification_id,
                "outcome": None,
                "attribution": doc.get("attribution"),
                "workflow_run_id": doc.get("workflow_run_id") or "",
                "status": "ALREADY_EVALUATED",
            }
        store_id = verification.store_id
        recorder = RunRecorder(
            self._platform,
            workflow_run_id=workflow_run_id or self._run_engine.new_run_id(),
            trigger_type="verification",
            trigger_ref=verification_id,
            store_id=store_id,
            model_name=self._run_engine.model_name,
            goal_id=verification.goal_id,
            incident_id=verification.incident_id,
            correlation_id=verification.correlation_id,
            root_trigger_id=verification.root_trigger_id,
            causation_ref={"artifact_type": "verification", "artifact_id": verification_id},
            goal_version=goal.version if goal is not None else verification.planned_goal_version,
            adk_session_id=None,
            catalog=self._run_engine.pricing_catalog,
        )
        attribution: RollbackAttribution = "pending"
        status = "FAILED"
        try:
            with business_span(
                "verification.post_rollback",
                {
                    "verification_run_id": verification_id,
                    "source_verification_id": verification.source_verification_id or "",
                    "workflow_run_id": recorder.workflow_run_id,
                    "goal_id": verification.goal_id,
                    "incident_id": verification.incident_id,
                    "correlation_id": verification.correlation_id or "",
                    "root_trigger_id": verification.root_trigger_id or "",
                },
            ):
                await recorder.start()
                recorder.record_stage("PostRollbackMetricRead")
                seed = verification_seed(doc, verification, self._run_engine.derive_seed)
                with business_span(
                    "verification.metric", {"metric": verification.primary_metric}
                ):
                    observed = read_metric(
                        verification.primary_metric,
                        snapshot=snapshot,
                        sim_config=sim_config,
                        entity_ids=entity_ids,
                        horizon_days=self._horizon_days_remaining(goal),
                        seed=seed,
                    )
                attribution = decide_attribution(
                    expected_direction=verification.expected_direction,
                    baseline_value=verification.baseline_value,
                    observed_value=observed,
                )
                trace_id, span_id = self._current_trace_ids()
                business_evaluated = await business_now(
                    self._store, store_id, self._clock.now()
                )
                await self._store.patch(
                    VERIFICATIONS,
                    verification_id,
                    {
                        "observed_value": observed,
                        "evaluated_at": self._clock.now().isoformat(),
                        "business_evaluated_at": business_evaluated.isoformat(),
                        "attribution": attribution,
                        "workflow_run_id": recorder.workflow_run_id,
                        "trace_id": trace_id,
                        "span_id": span_id,
                        "evaluated_goal_version": (
                            goal.version if goal is not None else verification.planned_goal_version
                        ),
                    },
                )
                recorder.record_stage(f"PostRollbackAttributed:{attribution}")
                status = "COMPLETED"
                logger.info("verification.post_rollback_completed")
        except Exception as exc:  # audit trail first; the endpoint reports the failure
            recorder.record_error(f"{type(exc).__name__}: {exc}")
            status = "FAILED"
            raise
        finally:
            if not recorder.finalized:
                await recorder.finalize(status)
        return {
            "verification_id": verification_id,
            "outcome": None,
            "attribution": attribution,
            "workflow_run_id": recorder.workflow_run_id,
            "status": status,
        }

    def _hard_constraint_breached(
        self,
        goal: GoalContract | None,
        snapshot: BusinessSnapshot,
        marketing_spend: float,
    ) -> bool:
        """PRD 9.5 POLICY_BREACH read: a hard constraint is currently violated.

        ``marketing_spend`` is the goal-scoped figure (spend incurred since
        activation, per campaign), not ``snapshot.marketing_spend_total``.
        """
        if goal is None:
            return False
        margin = snapshot.rolling_7d_gross_margin_pct
        if margin is not None and margin < goal.hard_constraints.minimum_gross_margin_pct:
            return True
        return marketing_spend > goal.hard_constraints.maximum_marketing_spend

    async def _summarize(
        self,
        recorder: RunRecorder,
        verification: VerificationRun,
        outcome: str,
        observed: float | None,
        next_decision: str,
    ) -> str:
        """VerifierSummary LLM stage: summarize only, never compute (PRD 15.2)."""
        invoker: StageInvoker = self._run_engine.stage_invoker
        session_id = await invoker.ensure_session(recorder.workflow_run_id)
        recorder.summary.adk_session_id = session_id
        context = {
            "outcome": outcome,
            "primary_metric": verification.primary_metric,
            "expected_direction": verification.expected_direction,
            "baseline_value": verification.baseline_value,
            "observed_value": observed,
            "success_threshold": verification.success_threshold,
            "incident_id": verification.incident_id,
            "next_decision": next_decision,
        }
        output = await invoker.invoke(verifier_summary.spec(), session_id, context, recorder)
        return str(getattr(output, "summary", ""))

    async def _apply_next_decision(
        self,
        *,
        verification_id: str,
        verification: VerificationRun,
        outcome: VerificationOutcome,
        observed: float | None,
        action_ids: list[str],
        entity_ids: list[str],
        already_extended: bool,
        recorder: RunRecorder,
        goal: GoalContract | None = None,
        business_now_at: datetime | None = None,
        source_doc: Mapping[str, Any] | None = None,
    ) -> None:
        if verification.kind == "post_rollback":
            # A post-rollback read has no PRD 9.5 next decision: it must never
            # roll back, replan or move an incident, whatever ``outcome`` a
            # caller computed for it. Structural guard; ``run`` never gets here.
            logger.warning("post-rollback read reached the next-decision path; ignored")
            recorder.record_error("post_rollback read has no next decision")
            return
        incident_doc = await self._store.get(INCIDENTS, verification.incident_id)
        incident = parse_model(Incident, incident_doc) if incident_doc else None

        if outcome is VerificationOutcome.SUCCESS:
            if incident is not None and incident.status is IncidentStatus.MONITORING:
                incident.transition(IncidentStatus.RESOLVED)
                incident.resolved_at = self._clock.now()
                # business_resolved_at is the DISPLAY twin of resolved_at
                # (same instant the verdict was stamped with above).
                await self._patch_incident(
                    incident,
                    extra=(
                        {"business_resolved_at": business_now_at.isoformat()}
                        if business_now_at is not None
                        else None
                    ),
                )
            return

        if outcome is VerificationOutcome.INCONCLUSIVE:
            if not already_extended:
                requested = window_seconds(
                    verification.window_type, verification.window_value
                )
                # The extension is bounded by the same horizon as the original
                # window (PRD 9.5 allows exactly one): re-running the full
                # window unbounded would push a verdict that was already too
                # late another whole window past the deadline.
                delay = (
                    horizon_bounded_window(
                        requested,
                        horizon_end=goal.horizon.end_at if goal else None,
                        business_now=business_now_at,
                    )
                    if business_now_at is not None
                    else requested
                )
                # Keep the INCONCLUSIVE outcome on record; the extension flag
                # documents the single allowed window extension (PRD 9.5).
                await self._store.patch(
                    VERIFICATIONS,
                    verification_id,
                    {
                        "extension_count": 1,
                        "extended": True,
                        "effective_window_seconds": delay,
                        "window_shortened": delay < requested,
                        **(
                            {
                                "business_due_at": (
                                    business_now_at + timedelta(seconds=delay)
                                ).isoformat()
                            }
                            if business_now_at is not None
                            else {}
                        ),
                    },
                )
                await self._run_engine.enqueue_verification_task(
                    verification_id,
                    delay_seconds=delay,
                    goal_id=verification.goal_id,
                    incident_id=verification.incident_id,
                    correlation_id=verification.correlation_id,
                    root_trigger_id=verification.root_trigger_id,
                    attempt=1,
                )
                recorder.record_stage("VerificationExtended")
                return
            # Second inconclusive read: terminal failure (documented demo decision).
            recorder.record_error("verification inconclusive after one extension")
            if incident is not None and incident.status is IncidentStatus.MONITORING:
                incident.transition(IncidentStatus.FAILED)
                await self._patch_incident(incident)
            return

        if outcome is VerificationOutcome.UNDERPERFORMING:
            await self._replan(incident, verification, recorder, from_status="MONITORING")
            return

        if outcome is VerificationOutcome.HARMFUL:
            if incident is not None and incident.status is IncidentStatus.FAILED:
                return
            # A durable replan id means rollback and notification already
            # completed. Resume/echo that run directly instead of replaying
            # the effects that precede it.
            source = await self._store.get(VERIFICATIONS, verification_id) or {}
            if source.get("replan_workflow_run_id"):
                await self._replan(
                    incident, verification, recorder, from_status="ROLLED_BACK"
                )
                return
            if incident is not None and incident.status in {
                IncidentStatus.ROLLED_BACK,
                IncidentStatus.REPLANNING,
            }:
                await self._replan(
                    incident, verification, recorder, from_status="ROLLED_BACK"
                )
                return
            rollback_ok, rollback_action_ids = await self._rollback(
                incident, action_ids, recorder
            )
            await self._announce_rollback(
                incident,
                action_ids,
                outcome,
                verification,
                observed,
                rollback_ok,
            )
            if rollback_ok:
                # The "off" switch is thrown: measure whether the metric comes
                # back once the change is gone (the only counterfactual the
                # ledger can supply). Scheduled whatever the incident does next
                # — and BEST-EFFORT: the rollback already executed, so a
                # failure to file or enqueue the read (Cloud Tasks raises
                # synchronously on IAM/quota/network) must never keep the
                # incident from its ROLLED_BACK transition and mandatory
                # replan (PRD 9.5). An unscheduled read leaves the row
                # ``pending``, which the memory treats as a bar (conservative).
                try:
                    await self._schedule_post_rollback_read(
                        verification_id=verification_id,
                        verification=verification,
                        source_doc=source_doc or {},
                        action_ids=action_ids,
                        entity_ids=entity_ids,
                        rollback_action_ids=rollback_action_ids,
                        goal=goal,
                        business_now_at=business_now_at,
                        recorder=recorder,
                    )
                except Exception as exc:  # noqa: BLE001 - audit, never block the decision
                    recorder.record_error(
                        f"post_rollback read not scheduled: {type(exc).__name__}"
                    )
                    logger.warning("verification.post_rollback_schedule_failed")
            if incident is None:
                return
            if not rollback_ok:
                if incident.status is not IncidentStatus.FAILED:
                    incident.transition(IncidentStatus.FAILED)
                    await self._patch_incident(incident)
                return
            if incident.replan_count >= 2:
                recorder.record_error("replan cap reached after rollback; incident failed")
                if incident.status is not IncidentStatus.FAILED:
                    incident.transition(IncidentStatus.FAILED)
                    await self._patch_incident(incident)
                return
            if incident.status is IncidentStatus.ROLLING_BACK:
                incident.transition(IncidentStatus.ROLLED_BACK)
                await self._patch_incident(incident)
            await self._replan(incident, verification, recorder, from_status="ROLLED_BACK")
            return

        if outcome is VerificationOutcome.POLICY_BREACH:
            if incident is not None and incident.status is IncidentStatus.FAILED:
                return
            # No post-rollback read: the breach is a hard-constraint fact, not
            # a before/after comparison that needs a counterfactual.
            rollback_ok, _ = await self._rollback(incident, action_ids, recorder)
            await self._announce_rollback(
                incident, action_ids, outcome, verification, observed, rollback_ok
            )
            if incident is not None:
                incident.severity = incident.severity.__class__("critical")
                if incident.status is not IncidentStatus.FAILED:
                    incident.transition(IncidentStatus.FAILED)
                await self._patch_incident(incident, extra={"critical": True})
            return

    async def _replan(
        self,
        incident: Incident | None,
        verification: VerificationRun,
        recorder: RunRecorder,
        *,
        from_status: str,
    ) -> None:
        """Bounded replan run, respecting the max-2-replans cap (PRD section 8)."""
        del from_status
        if incident is None:
            # The replan budget is defined per incident (PRD section 8); a
            # verification of an incident-less strategic run has no budget to
            # spend, so replanning here would be unbounded (each replan would
            # schedule another verification forever). The daily strategic
            # review (PRD 9.3) is the sanctioned revisit path instead.
            recorder.record_stage("ReplanSkippedNoIncident")
            logger.info("verification.replan_skipped_no_incident")
            return

        from .runner import TriggerPayload, derive_workflow_run_id

        trigger = TriggerPayload(
            trigger_type="verification",
            store_id=verification.store_id,
            goal_id=verification.goal_id,
            # The replan responds to the SAME diagnosed condition: reload the
            # incident's signal so the planner proposes signal-appropriate
            # alternatives instead of generic review plans.
            signal_id=incident.signal_id if incident is not None else None,
            incident_id=verification.incident_id,
            correlation_id=verification.correlation_id,
            root_trigger_id=verification.root_trigger_id,
            occurred_at=(
                await business_now(
                    self._store, verification.store_id, self._clock.now()
                )
            ).isoformat(),
            ref_id=verification.verification_run_id,
            goal_version=recorder.summary.goal_version,
            causation_ref={
                "artifact_type": "verification",
                "artifact_id": verification.verification_run_id,
            },
        )
        next_replan_count = incident.replan_count + (
            0 if incident.status is IncidentStatus.REPLANNING else 1
        )
        proposed_run_id = derive_workflow_run_id(
            trigger, replan_count=next_replan_count
        )
        assert proposed_run_id is not None
        owner_token = new_id("chk")
        replan_workflow_run_id, owns_claim = await self._claim_replan(
            verification.verification_run_id,
            proposed_run_id=proposed_run_id,
            owner_token=owner_token,
        )
        if not owns_claim:
            decided = await self._run_engine._decided_summary(replan_workflow_run_id)
            if decided is not None:
                await self._complete_replan_claim(
                    verification.verification_run_id,
                    replan_workflow_run_id,
                    owner_token=None,
                )
                recorder.record_stage("ReplanRecovered")
                return
            await self._wait_for_replan_claim(
                verification.verification_run_id, replan_workflow_run_id
            )
            recorder.record_stage("ReplanRecovered")
            return

        decided = await self._run_engine._decided_summary(replan_workflow_run_id)
        if decided is not None:
            await self._complete_replan_claim(
                verification.verification_run_id,
                replan_workflow_run_id,
                owner_token=owner_token,
            )
            recorder.record_stage("ReplanRecovered")
            return

        try:
            if incident.status is not IncidentStatus.REPLANNING:
                incident.transition(IncidentStatus.REPLANNING)
        except ReplanLimitExceededError:
            recorder.record_error("replan cap (2) reached; incident failed")
            if incident.status is IncidentStatus.MONITORING:
                incident.transition(IncidentStatus.FAILED)
            await self._patch_incident(incident)
            await self._complete_replan_claim(
                verification.verification_run_id,
                replan_workflow_run_id,
                owner_token=owner_token,
            )
            return
        await self._patch_incident(incident)
        recorder.record_stage("ReplanTriggered")
        # The replan is its OWN bounded run and must open its own trace linked
        # by ids (PRD 24.3): sever the ambient context so its spans do not
        # nest inside this verification's trace.
        from opentelemetry import context as otel_context

        token = otel_context.attach(otel_context.Context())
        try:
            result = await self._run_engine.run(
                trigger, workflow_run_id=replan_workflow_run_id
            )
            if result.get("status") in {"RUNNING", "FAILED"}:
                await self._release_replan_claim(
                    verification.verification_run_id,
                    replan_workflow_run_id,
                    owner_token=owner_token,
                )
                raise RuntimeError(
                    f"nested replan remained undecided: {result.get('status')}"
                )
            await self._complete_replan_claim(
                verification.verification_run_id,
                replan_workflow_run_id,
                owner_token=owner_token,
            )
        finally:
            otel_context.detach(token)

    async def _claim_replan(
        self,
        verification_id: str,
        *,
        proposed_run_id: str,
        owner_token: str,
    ) -> tuple[str, bool]:
        """CAS-claim the one replan launched by a verification verdict."""
        now = self._clock.now()
        for _retry in range(5):
            source = await self._store.get(VERIFICATIONS, verification_id) or {}
            claim = source.get("replan_claim")
            if isinstance(claim, Mapping):
                run_id = str(claim.get("workflow_run_id") or proposed_run_id)
                if claim.get("status") == "COMPLETED":
                    return run_id, False
                if claim.get("status") == "FAILED":
                    age = REPLAN_CLAIM_LEASE_SECONDS
                else:
                    claimed_at = claim.get("claimed_at")
                    try:
                        age = (
                            now - datetime.fromisoformat(str(claimed_at))
                        ).total_seconds()
                    except (TypeError, ValueError):
                        age = REPLAN_CLAIM_LEASE_SECONDS
                if age < REPLAN_CLAIM_LEASE_SECONDS:
                    return run_id, False
            else:
                run_id = str(source.get("replan_workflow_run_id") or proposed_run_id)
            replacement = {
                "workflow_run_id": run_id,
                "owner_token": owner_token,
                "status": "IN_PROGRESS",
                "claimed_at": now.isoformat(),
            }
            try:
                await self._store.patch(
                    VERIFICATIONS,
                    verification_id,
                    {
                        "replan_workflow_run_id": run_id,
                        "replan_claim": replacement,
                    },
                    expected_version=int(source.get("_version") or 0),
                )
                return run_id, True
            except VersionConflictError:
                continue
        raise VersionConflictError(
            f"{VERIFICATIONS}/{verification_id}: replan claim remained contended"
        )

    async def _complete_replan_claim(
        self,
        verification_id: str,
        workflow_run_id: str,
        *,
        owner_token: str | None,
    ) -> None:
        for _retry in range(5):
            source = await self._store.get(VERIFICATIONS, verification_id) or {}
            claim = source.get("replan_claim")
            if isinstance(claim, Mapping):
                if claim.get("status") == "COMPLETED":
                    return
                if owner_token is not None and claim.get("owner_token") != owner_token:
                    return
                completed = {**dict(claim), "status": "COMPLETED"}
            else:
                completed = {
                    "workflow_run_id": workflow_run_id,
                    "owner_token": owner_token,
                    "status": "COMPLETED",
                }
            try:
                await self._store.patch(
                    VERIFICATIONS,
                    verification_id,
                    {"replan_claim": completed},
                    expected_version=int(source.get("_version") or 0),
                )
                return
            except VersionConflictError:
                continue
        raise VersionConflictError(
            f"{VERIFICATIONS}/{verification_id}: replan completion remained contended"
        )

    async def _release_replan_claim(
        self,
        verification_id: str,
        workflow_run_id: str,
        *,
        owner_token: str,
    ) -> None:
        for _retry in range(5):
            source = await self._store.get(VERIFICATIONS, verification_id) or {}
            claim = source.get("replan_claim")
            if not isinstance(claim, Mapping) or claim.get("owner_token") != owner_token:
                return
            failed = {
                **dict(claim),
                "workflow_run_id": workflow_run_id,
                "status": "FAILED",
            }
            try:
                await self._store.patch(
                    VERIFICATIONS,
                    verification_id,
                    {"replan_claim": failed},
                    expected_version=int(source.get("_version") or 0),
                )
                return
            except VersionConflictError:
                continue
        raise VersionConflictError(
            f"{VERIFICATIONS}/{verification_id}: replan release remained contended"
        )

    async def _wait_for_replan_claim(
        self, verification_id: str, workflow_run_id: str
    ) -> None:
        for _poll in range(100):
            source = await self._store.get(VERIFICATIONS, verification_id) or {}
            claim = source.get("replan_claim")
            if isinstance(claim, Mapping) and claim.get("status") == "COMPLETED":
                return
            decided = await self._run_engine._decided_summary(workflow_run_id)
            if decided is not None:
                await self._complete_replan_claim(
                    verification_id, workflow_run_id, owner_token=None
                )
                return
            await asyncio.sleep(0.01)
        raise RuntimeError(f"replan {workflow_run_id} is still owned by another delivery")

    async def _rollback(
        self, incident: Incident | None, action_ids: list[str], recorder: RunRecorder
    ) -> tuple[bool, list[str]]:
        """Roll back the verified plan's actions (reverse order) via the commerce API.

        Returns whether every rollback succeeded and the ``rollback_action``
        ledger row ids in execution order (a replayed rollback names the row
        it replayed).
        """
        if incident is not None and incident.status is IncidentStatus.MONITORING:
            incident.transition(IncidentStatus.ROLLING_BACK)
            await self._patch_incident(incident)
        recorder.record_stage("Rollback")
        logger.info("rollback.started")
        ok = True
        rollback_action_ids: list[str] = []
        with business_span(
            "rollback.execute", {"incident_id": incident.incident_id if incident else ""}
        ):
            for action_id in reversed(action_ids):
                result = await self._run_engine.post_rollback(
                    action_id, "verifier", recorder.workflow_run_id
                )
                # A SKIPPED_IDEMPOTENT replay made no commerce mutation, so it
                # must not count as a tool call (PRD 27: the run summary's
                # count reconciles against the action ledger).
                if result.get("status") != "SKIPPED_IDEMPOTENT":
                    recorder.record_tool_calls(1)
                if result.get("status") == "FAILED":
                    recorder.record_error(f"rollback of {action_id} failed")
                    ok = False
                elif result.get("action_id"):
                    rollback_action_ids.append(str(result["action_id"]))
        logger.info("rollback.completed" if ok else "rollback.failed")
        return ok, rollback_action_ids

    async def _announce_rollback(
        self,
        incident: Incident | None,
        action_ids: list[str],
        outcome: VerificationOutcome,
        verification: VerificationRun,
        observed: float | None,
        rollback_ok: bool,
    ) -> None:
        """Trigger point 2: the verifier's rollback leaves the product (best-effort).

        Runs after the compensating ``rollback_action`` ledger rows exist; the
        notice projects the verdict and the reverted actions' own ledger rows.
        """
        if incident is None:
            return
        try:
            source = await self._store.get(
                VERIFICATIONS, verification.verification_run_id
            )
            if source is not None and source.get("rollback_notice_attempted"):
                return
            await self._store.patch(
                VERIFICATIONS,
                verification.verification_run_id,
                {"rollback_notice_attempted": True},
            )
        except Exception:  # pragma: no cover - a notice never blocks the decision
            logger.exception("could not claim the ROLLED_BACK notice")
            return
        try:
            reverted = []
            for action_id in action_ids:
                doc = await self._store.get(ACTIONS, action_id)
                if doc is not None:
                    reverted.append(doc)
            notice = build_rollback_notice(
                incident=incident,
                reverted_actions=reverted,
                outcome=outcome.value,
                metric=verification.primary_metric,
                observed=observed,
                baseline=verification.baseline_value,
                rollback_ok=rollback_ok,
                console_url=self._settings.console_url,
                occurred_at=await business_occurred_at(self._platform, incident.store_id),
            )
        except Exception:  # pragma: no cover - defensive: never fail the run
            logger.exception("could not build the ROLLED_BACK notice")
            return
        await announce_decision(self._platform, self._run_engine.channel, notice)

    async def _patch_incident(
        self, incident: Incident, extra: dict[str, Any] | None = None
    ) -> None:
        fields: dict[str, Any] = {
            "status": incident.status.value,
            "replan_count": incident.replan_count,
            "severity": incident.severity.value,
        }
        if incident.resolved_at is not None:
            fields["resolved_at"] = incident.resolved_at.isoformat()
        if extra:
            fields.update(extra)
        await self._store.patch(INCIDENTS, incident.incident_id, fields)
