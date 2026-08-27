"""Closed contracts for incident-scoped merchant intervention."""

import pytest
from margvia_domain import (
    DirectiveCompilation,
    ExecuteActionDirective,
    RequestReplanDirective,
)
from pydantic import ValidationError


def test_ready_compilation_contains_exactly_one_code_controlled_directive() -> None:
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
    assert parsed.directive.tool == "request_restock"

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


def test_replan_preferences_are_scoped_disjoint_and_never_roll_back() -> None:
    directive = RequestReplanDirective(
        kind="REQUEST_REPLAN",
        scope="CURRENT_INCIDENT_NEXT_RUN",
        preferred_tools=["request_restock"],
        excluded_tools=["update_product_price"],
    )
    assert directive.scope == "CURRENT_INCIDENT_NEXT_RUN"

    with pytest.raises(ValidationError):
        RequestReplanDirective(
            kind="REQUEST_REPLAN",
            scope="CURRENT_INCIDENT_NEXT_RUN",
            preferred_tools=["request_restock"],
            excluded_tools=["request_restock"],
        )
    with pytest.raises(ValidationError):
        RequestReplanDirective(
            kind="REQUEST_REPLAN",
            scope="CURRENT_INCIDENT_NEXT_RUN",
            preferred_tools=["rollback_action"],
            excluded_tools=[],
        )


def test_decision_notice_is_a_closed_typed_dto() -> None:
    from margvia_domain import DecisionNotice

    notice = DecisionNotice(
        incident_id="inc_1",
        goal_id="goal_1",
        kind="ACTION_EXECUTED",
        headline="Margvia acted",
        detail="update_product_price",
        console_url="http://localhost:3000/console/decisions/inc_1",
        correlation_id="corr_1",
        occurred_at="2026-08-19T10:00:00+00:00",
    )
    assert notice.kind == "ACTION_EXECUTED"
    with pytest.raises(ValidationError):
        DecisionNotice.model_validate({**notice.model_dump(), "kind": "SOMETHING_ELSE"})
    with pytest.raises(ValidationError):
        DecisionNotice.model_validate({**notice.model_dump(), "markdown": "**no**"})
