"""Plan ranking (PRD section 16.4).

After the policy gate filters infeasible plans, every candidate receives:

.. code-block:: text

    risk_adjusted_score =
        expected_incremental_revenue × confidence
      − downside_weight × expected_downside      (default 0.50)
      − spend_saving_weight × min(0, expected_marketing_spend)  (default 1.00)
      − operational_action_cost                  (action_cost_per_step × step count)

``expected_marketing_spend`` is the plan's *net new* committed spend over the
horizon (PRD section 16.2), so it is negative when a plan frees budget. The
spend term only *credits* savings — hence the ``min(0, …)``. Positive spend
is deliberately not charged here: the simulator already folds it into
``fixed_costs`` and therefore into ``expected_downside = max(0, fixed_costs −
pessimistic_effect)``, so charging it again would bill the same dollars twice.
Savings are the mirror case — they *reduce* ``fixed_costs``, but the
``max(0, …)`` clamp discards the credit, so a purely cost-saving plan
(pausing a non-incremental campaign) would never score above zero no matter
how much it saves. This is a documented deviation from the three-term formula
PRD 16.4 lists literally; see docs/architecture.md.

The coefficients are configurable arguments. ``Ranking.selected`` is ``None``
— meaning ``NO_ACTION`` — when no plan is feasible or the best feasible score
is less than or equal to zero.

``margvia_domain`` does not define a Ranking schema, so :class:`RankedPlan`
and :class:`Ranking` are defined here (strict Pydantic models).
"""

from margvia_domain import CandidatePlan, PolicyResult, SimulationResult
from pydantic import BaseModel, ConfigDict, Field

__all__ = ["RankedPlan", "Ranking", "rank_plans"]


class RankedPlan(BaseModel):
    """One scored candidate: plan + simulation + policy verdict + PRD 16.4 score."""

    model_config = ConfigDict(extra="forbid")

    plan: CandidatePlan
    #: Copy of the input simulation with ``risk_adjusted_score`` filled in
    #: (ranking owns that field per PRD 16.2 note).
    simulation: SimulationResult
    policy: PolicyResult
    risk_adjusted_score: float
    operational_action_cost: float
    feasible: bool


class Ranking(BaseModel):
    """Full deterministic ordering plus the selection (PRD 16.4).

    ``ordered`` lists every candidate — feasible plans first by descending
    score, then infeasible plans by descending score; ties break on the
    candidate's position in the planner's output so the ordering is fully
    deterministic (``plan_id`` derives from the run id, a uuid). ``selected is None``
    means ``NO_ACTION``.
    """

    model_config = ConfigDict(extra="forbid")

    ordered: list[RankedPlan] = Field(default_factory=list)
    selected: CandidatePlan | None = None


def rank_plans(
    scored: list[tuple[CandidatePlan, SimulationResult, PolicyResult]],
    *,
    downside_weight: float = 0.5,
    spend_saving_weight: float = 1.0,
    action_cost_per_step: float = 5.0,
) -> Ranking:
    """Score and order candidate plans per PRD 16.4.

    Infeasible plans (``policy.allowed is False``) are still scored for the
    audit trail but can never be selected. The selection is the best feasible
    plan when its score is strictly positive; otherwise ``selected`` is
    ``None`` (``NO_ACTION``).
    """
    entries: list[RankedPlan] = []
    for plan, sim, policy in scored:
        operational_action_cost = action_cost_per_step * len(plan.steps)
        score = (
            sim.expected_incremental_revenue * sim.confidence
            - downside_weight * sim.expected_downside
            - spend_saving_weight * min(0.0, sim.expected_marketing_spend)
            - operational_action_cost
        )
        entries.append(
            RankedPlan(
                plan=plan,
                simulation=sim.model_copy(update={"risk_adjusted_score": score}),
                policy=policy,
                risk_adjusted_score=score,
                operational_action_cost=operational_action_cost,
                feasible=policy.allowed,
            )
        )

    # Ties break on the candidate's position in the planner's output — never
    # on plan_id, which derives from the run id (a uuid) and would order equal
    # scores at random between two runs of the same decision.
    entries = [
        entry
        for _, entry in sorted(
            enumerate(entries),
            key=lambda item: (not item[1].feasible, -item[1].risk_adjusted_score, item[0]),
        )
    ]

    selected: CandidatePlan | None = None
    if entries and entries[0].feasible and entries[0].risk_adjusted_score > 0:
        selected = entries[0].plan
    return Ranking(ordered=entries, selected=selected)
