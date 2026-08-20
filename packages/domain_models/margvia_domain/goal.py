"""GoalContract and its deterministic validation (PRD sections 10.2 and 10.3).

Two validation surfaces share one rule set:

* Pydantic model validators on :class:`GoalContract` — constructing an invalid
  contract raises ``ValidationError``.
* :func:`validate_contract` — accepts a raw mapping (e.g. an Objective Compiler
  draft) or a ``GoalContract`` and returns structured
  :class:`GoalValidationError` items instead of raising, including
  ``UNSUPPORTED_GOAL`` for an unsupported objective metric or direction.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final

from pydantic import Field, model_validator

from ._base import DomainModel
from .enums import TOOL_NAMES, AutonomyMode, GoalStatus, ToolName

SUPPORTED_OBJECTIVE_METRICS: Final[frozenset[str]] = frozenset({"net_revenue"})
SUPPORTED_DIRECTIONS: Final[frozenset[str]] = frozenset({"maximize"})

MIN_HORIZON_DAYS: Final[int] = 3
MAX_HORIZON_DAYS: Final[int] = 14

# Supported bounds for risk constraints (PRD 10.3 "outside supported bounds").
# These are demo configuration values, not universal business rules.
MAX_PRICE_CHANGE_BOUND: Final[float] = 0.50
MAX_DISCOUNT_BOUND: Final[float] = 0.90

# Structured error codes returned by validate_contract().
UNSUPPORTED_GOAL: Final[str] = "UNSUPPORTED_GOAL"
INVALID_HORIZON: Final[str] = "INVALID_HORIZON"
INVALID_MARGIN: Final[str] = "INVALID_MARGIN"
INVALID_BUDGET: Final[str] = "INVALID_BUDGET"
RISK_CONSTRAINT_OUT_OF_BOUNDS: Final[str] = "RISK_CONSTRAINT_OUT_OF_BOUNDS"
UNREGISTERED_ACTION: Final[str] = "UNREGISTERED_ACTION"
CONTRADICTORY_CONSTRAINTS: Final[str] = "CONTRADICTORY_CONSTRAINTS"


class Objective(DomainModel):
    metric: str
    direction: str
    target_value: float | None = None
    comparison_baseline: str = "forecast_no_action"


class Horizon(DomainModel):
    start_at: datetime
    end_at: datetime
    timezone: str


class HardConstraints(DomainModel):
    minimum_gross_margin_pct: float
    maximum_marketing_spend: float


class RiskConstraints(DomainModel):
    maximum_price_change_pct_per_action: float
    maximum_discount_pct: float
    maximum_stockout_probability_after_action: float
    maximum_expected_downside: float
    minimum_plan_confidence: float


class GoalValidationError(DomainModel):
    """One structured validation failure (deterministic, PRD 10.3)."""

    code: str
    field: str | None = None
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class GoalContract(DomainModel):
    """Seven-day operating contract (PRD section 10.2, field names verbatim)."""

    goal_id: str
    store_id: str
    source_text: str
    objective: Objective
    horizon: Horizon
    hard_constraints: HardConstraints
    risk_constraints: RiskConstraints
    allowed_actions: list[ToolName]
    autonomy_mode: AutonomyMode = "autonomous_within_policy"
    status: GoalStatus = GoalStatus.DRAFT
    version: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _enforce_prd_10_3_rules(self) -> "GoalContract":
        errors = _rule_errors(
            metric=self.objective.metric,
            direction=self.objective.direction,
            start_at=self.horizon.start_at,
            end_at=self.horizon.end_at,
            minimum_gross_margin_pct=self.hard_constraints.minimum_gross_margin_pct,
            maximum_marketing_spend=self.hard_constraints.maximum_marketing_spend,
            maximum_price_change_pct_per_action=(
                self.risk_constraints.maximum_price_change_pct_per_action
            ),
            maximum_discount_pct=self.risk_constraints.maximum_discount_pct,
            maximum_stockout_probability_after_action=(
                self.risk_constraints.maximum_stockout_probability_after_action
            ),
            maximum_expected_downside=self.risk_constraints.maximum_expected_downside,
            minimum_plan_confidence=self.risk_constraints.minimum_plan_confidence,
            allowed_actions=list(self.allowed_actions),
        )
        if errors:
            raise ValueError(
                "invalid goal contract: "
                + "; ".join(f"{error.code}: {error.message}" for error in errors)
            )
        return self


def validate_contract(contract: "GoalContract | Mapping[str, Any]") -> list[GoalValidationError]:
    """Run the deterministic PRD 10.3 rules and return structured errors (empty = valid).

    Accepts either a validated ``GoalContract`` (always returns ``[]`` since
    construction enforces the same rules) or a raw mapping such as an Objective
    Compiler draft, which is validated defensively without raising.
    """
    if isinstance(contract, GoalContract):
        data: Mapping[str, Any] = contract.model_dump()
    else:
        data = contract

    objective = _as_mapping(data.get("objective"))
    horizon = _as_mapping(data.get("horizon"))
    hard = _as_mapping(data.get("hard_constraints"))
    risk = _as_mapping(data.get("risk_constraints"))
    allowed = data.get("allowed_actions")

    return _rule_errors(
        metric=objective.get("metric"),
        direction=objective.get("direction"),
        start_at=_as_datetime(horizon.get("start_at")),
        end_at=_as_datetime(horizon.get("end_at")),
        minimum_gross_margin_pct=hard.get("minimum_gross_margin_pct"),
        maximum_marketing_spend=hard.get("maximum_marketing_spend"),
        maximum_price_change_pct_per_action=risk.get("maximum_price_change_pct_per_action"),
        maximum_discount_pct=risk.get("maximum_discount_pct"),
        maximum_stockout_probability_after_action=risk.get(
            "maximum_stockout_probability_after_action"
        ),
        maximum_expected_downside=risk.get("maximum_expected_downside"),
        minimum_plan_confidence=risk.get("minimum_plan_confidence"),
        allowed_actions=list(allowed) if isinstance(allowed, list | tuple) else [],
    )


# --- internal rule engine -------------------------------------------------------------------


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _rule_errors(
    *,
    metric: Any,
    direction: Any,
    start_at: datetime | None,
    end_at: datetime | None,
    minimum_gross_margin_pct: Any,
    maximum_marketing_spend: Any,
    maximum_price_change_pct_per_action: Any,
    maximum_discount_pct: Any,
    maximum_stockout_probability_after_action: Any,
    maximum_expected_downside: Any,
    minimum_plan_confidence: Any,
    allowed_actions: list[Any],
) -> list[GoalValidationError]:
    errors: list[GoalValidationError] = []

    # Rule: unsupported objective metric or direction (PRD 10.1 / 10.3).
    if metric not in SUPPORTED_OBJECTIVE_METRICS:
        errors.append(
            GoalValidationError(
                code=UNSUPPORTED_GOAL,
                field="objective.metric",
                message=f"Unsupported objective metric {metric!r}; "
                f"supported: {sorted(SUPPORTED_OBJECTIVE_METRICS)}.",
                details={"metric": metric},
            )
        )
    if direction not in SUPPORTED_DIRECTIONS:
        errors.append(
            GoalValidationError(
                code=UNSUPPORTED_GOAL,
                field="objective.direction",
                message=f"Unsupported objective direction {direction!r}; "
                f"supported: {sorted(SUPPORTED_DIRECTIONS)}.",
                details={"direction": direction},
            )
        )

    # Rule: horizon must be valid and 3-14 days inclusive.
    errors.extend(_horizon_errors(start_at, end_at))

    # Rule: gross margin must be strictly between 0 and 1.
    if not _is_number(minimum_gross_margin_pct) or not (0.0 < minimum_gross_margin_pct < 1.0):
        errors.append(
            GoalValidationError(
                code=INVALID_MARGIN,
                field="hard_constraints.minimum_gross_margin_pct",
                message="minimum_gross_margin_pct must be a number strictly between 0 and 1.",
                details={"minimum_gross_margin_pct": minimum_gross_margin_pct},
            )
        )

    # Rule: budget must be non-negative.
    if not _is_number(maximum_marketing_spend) or maximum_marketing_spend < 0:
        errors.append(
            GoalValidationError(
                code=INVALID_BUDGET,
                field="hard_constraints.maximum_marketing_spend",
                message="maximum_marketing_spend must be a non-negative number.",
                details={"maximum_marketing_spend": maximum_marketing_spend},
            )
        )

    # Rule: every risk constraint within supported (demo) bounds.
    errors.extend(
        _risk_bound_errors(
            maximum_price_change_pct_per_action=maximum_price_change_pct_per_action,
            maximum_discount_pct=maximum_discount_pct,
            maximum_stockout_probability_after_action=maximum_stockout_probability_after_action,
            maximum_expected_downside=maximum_expected_downside,
            minimum_plan_confidence=minimum_plan_confidence,
        )
    )

    # Rule: every allowed action must be a registered tool.
    for action in allowed_actions:
        if action not in TOOL_NAMES:
            errors.append(
                GoalValidationError(
                    code=UNREGISTERED_ACTION,
                    field="allowed_actions",
                    message=f"Allowed action {action!r} is not a registered tool.",
                    details={"action": action},
                )
            )

    # Rule: contradictory constraints (concrete cross-field rule, documented).
    #
    # A discount of d applied to a product whose baseline gross margin equals the
    # floor m yields a per-sale margin of 1 - (1 - m) / (1 - d), which is <= 0
    # (and therefore below any positive floor) whenever d >= m. A contract with
    # maximum_discount_pct >= minimum_gross_margin_pct therefore authorizes an
    # action that can never satisfy the hard margin constraint, so the two
    # constraints cannot coexist.
    if (
        _is_number(minimum_gross_margin_pct)
        and _is_number(maximum_discount_pct)
        and maximum_discount_pct >= minimum_gross_margin_pct
    ):
        errors.append(
            GoalValidationError(
                code=CONTRADICTORY_CONSTRAINTS,
                field="risk_constraints.maximum_discount_pct",
                message=(
                    "maximum_discount_pct must be lower than minimum_gross_margin_pct: "
                    "a maximum discount at or above the margin floor allows single "
                    "actions that necessarily breach the margin constraint."
                ),
                details={
                    "maximum_discount_pct": maximum_discount_pct,
                    "minimum_gross_margin_pct": minimum_gross_margin_pct,
                },
            )
        )

    return errors


def _horizon_errors(start_at: datetime | None, end_at: datetime | None) -> list[GoalValidationError]:
    def err(message: str, **details: Any) -> GoalValidationError:
        return GoalValidationError(
            code=INVALID_HORIZON, field="horizon", message=message, details=details
        )

    if start_at is None or end_at is None:
        return [err("Horizon requires parseable start_at and end_at datetimes.")]
    if (start_at.tzinfo is None) != (end_at.tzinfo is None):
        return [err("Horizon start_at and end_at must both be aware or both naive.")]
    seconds = (end_at - start_at).total_seconds()
    if seconds <= 0:
        return [err("Horizon end_at must be after start_at.")]
    days = round(seconds / 86_400)
    if not MIN_HORIZON_DAYS <= days <= MAX_HORIZON_DAYS:
        return [
            err(
                f"Horizon must span {MIN_HORIZON_DAYS}-{MAX_HORIZON_DAYS} days inclusive; "
                f"got ~{days} days.",
                horizon_days=days,
            )
        ]
    return []


def _risk_bound_errors(
    *,
    maximum_price_change_pct_per_action: Any,
    maximum_discount_pct: Any,
    maximum_stockout_probability_after_action: Any,
    maximum_expected_downside: Any,
    minimum_plan_confidence: Any,
) -> list[GoalValidationError]:
    checks: list[tuple[str, Any, float, float, bool]] = [
        # (field, value, low, high, low_exclusive)
        (
            "maximum_price_change_pct_per_action",
            maximum_price_change_pct_per_action,
            0.0,
            MAX_PRICE_CHANGE_BOUND,
            True,
        ),
        ("maximum_discount_pct", maximum_discount_pct, 0.0, MAX_DISCOUNT_BOUND, False),
        (
            "maximum_stockout_probability_after_action",
            maximum_stockout_probability_after_action,
            0.0,
            1.0,
            False,
        ),
        ("minimum_plan_confidence", minimum_plan_confidence, 0.0, 1.0, False),
    ]
    errors: list[GoalValidationError] = []
    for field, value, low, high, low_exclusive in checks:
        in_bounds = (
            _is_number(value)
            and (value > low if low_exclusive else value >= low)
            and value <= high
        )
        if not in_bounds:
            bound_text = f"({low}, {high}]" if low_exclusive else f"[{low}, {high}]"
            errors.append(
                GoalValidationError(
                    code=RISK_CONSTRAINT_OUT_OF_BOUNDS,
                    field=f"risk_constraints.{field}",
                    message=f"{field} must be a number in {bound_text}.",
                    details={field: value},
                )
            )
    if not _is_number(maximum_expected_downside) or maximum_expected_downside < 0:
        errors.append(
            GoalValidationError(
                code=RISK_CONSTRAINT_OUT_OF_BOUNDS,
                field="risk_constraints.maximum_expected_downside",
                message="maximum_expected_downside must be a non-negative number.",
                details={"maximum_expected_downside": maximum_expected_downside},
            )
        )
    return errors
