"""One definition of "the latest change Margvia made", shared by two surfaces.

The Console's operating summary and the morning brief both tell the merchant
how many changes Margvia has made toward the goal and which one was last. They
derive it from different documents — projected decision stories on one side, the
action ledger on the other — so without a shared rule they drift, and the
merchant reads two different counts for the same week on the same screen.
"""

from margvia_domain.latest_change import (
    ExecutedChange,
    changes_made,
    count_word,
    executed_changes_from_actions,
    latest_change,
)


def _change(decision_id: str, at: str, label: str = "") -> ExecutedChange:
    return ExecutedChange(decision_id=decision_id, at=at, label=label)


def test_count_word_spells_small_numbers_and_falls_back_to_digits():
    assert count_word(1) == "one"
    assert count_word(7) == "seven"
    assert count_word(12) == "12"


def test_latest_change_is_the_one_that_landed_last():
    changes = [
        _change("a", "2026-08-22T09:00:00+00:00"),
        _change("c", "2026-08-24T09:00:00+00:00"),
        _change("b", "2026-08-23T09:00:00+00:00"),
    ]

    assert latest_change(changes).decision_id == "c"


def test_a_change_that_never_landed_is_not_a_change():
    """An empty ``at`` is "this plan executed nothing" — never counted."""
    changes = [_change("planned_only", ""), _change("a", "2026-08-22T09:00:00+00:00")]

    sentence, count = changes_made(changes)

    assert count == 1
    assert latest_change(changes).decision_id == "a"
    assert sentence is not None


def test_no_executed_change_produces_no_sentence():
    assert changes_made([]) == (None, 0)
    assert changes_made([_change("planned_only", "")]) == (None, 0)
    assert latest_change([]) is None


def test_the_sentence_reads_the_way_the_console_states_it():
    changes = [
        _change("a", "2026-08-22T09:00:00+00:00", "Vitamin C Serum's discount changed to 8%."),
        _change("b", "2026-08-23T09:00:00+00:00", "Featured the serum on the storefront"),
    ]

    sentence, count = changes_made(changes)

    assert count == 2
    assert sentence == (
        "Since activation Margvia made two changes; latest: "
        "Featured the serum on the storefront."
    )


def test_one_change_is_singular_and_a_trailing_period_is_not_doubled():
    sentence, count = changes_made(
        [_change("a", "2026-08-22T09:00:00+00:00", "Discounted the serum 8%.")]
    )

    assert count == 1
    assert sentence == "Since activation Margvia made one change; latest: Discounted the serum 8%."


def test_a_change_without_a_label_still_counts():
    sentence, _ = changes_made([_change("a", "2026-08-22T09:00:00+00:00")])

    assert sentence == "Since activation Margvia made one change; latest: a business change."


# ------------------------------------------------- projection from the ledger


def _action(action_id: str, plan_id: str, at: str, **overrides) -> dict:
    doc = {
        "action_id": action_id,
        "plan_id": plan_id,
        "workflow_run_id": f"run_{plan_id}",
        "tool": "update_product_price",
        "parameters": {"sku": "SKIN-SERUM-30"},
        "status": "SUCCESS",
        "business_started_at": at,
        "started_at": at,
    }
    doc.update(overrides)
    return doc


def test_one_decision_is_one_change_however_many_tools_it_ran():
    """Counting ledger rows would make the brief say "three changes" for the
    one decision the Console shows as one."""
    actions = [
        _action("a1", "plan_1", "2026-08-22T09:00:00+00:00"),
        _action("a2", "plan_1", "2026-08-22T09:00:30+00:00", tool="set_featured_product"),
        _action("a3", "plan_2", "2026-08-23T09:00:00+00:00"),
    ]

    changes = executed_changes_from_actions(actions)

    assert [change.decision_id for change in changes] == ["run_plan_1", "run_plan_2"]
    assert changes[0].at == "2026-08-22T09:00:30+00:00"
    assert changes[0].tools == ["set_featured_product", "update_product_price"]


def test_an_incident_that_replanned_is_still_one_change():
    """The Console lists one row per incident, replans included; so does this.

    Grouping by plan would tell the merchant Margvia made two changes about a
    situation whose decision page shows one.
    """
    actions = [
        _action("a1", "plan_1", "2026-08-22T09:00:00+00:00", incident_id="inc_1"),
        _action("a2", "plan_2", "2026-08-23T09:00:00+00:00", incident_id="inc_1"),
        _action("a3", "plan_3", "2026-08-24T09:00:00+00:00", incident_id="inc_2"),
    ]

    changes = executed_changes_from_actions(actions)

    assert [change.decision_id for change in changes] == ["inc_1", "inc_2"]
    assert changes[0].at == "2026-08-23T09:00:00+00:00"


def test_only_successful_ledger_rows_are_changes():
    actions = [
        _action("a1", "plan_1", "2026-08-22T09:00:00+00:00", status="FAILED"),
        _action("a2", "plan_2", "2026-08-23T09:00:00+00:00"),
    ]

    assert [c.decision_id for c in executed_changes_from_actions(actions)] == ["run_plan_2"]


def test_a_rollback_row_is_the_undoing_of_a_change_not_a_new_one():
    actions = [
        _action("a1", "plan_1", "2026-08-22T09:00:00+00:00"),
        _action(
            "a2",
            "plan_1",
            "2026-08-23T09:00:00+00:00",
            tool="rollback_action",
            parameters={"action_id": "a1"},
        ),
    ]

    changes = executed_changes_from_actions(actions)

    assert [change.decision_id for change in changes] == ["run_plan_1"]
    assert changes[0].at == "2026-08-22T09:00:00+00:00"


def test_a_row_with_neither_incident_nor_run_falls_back_to_its_plan():
    actions = [
        _action("a1", "plan_legacy", "2026-08-22T09:00:00+00:00", workflow_run_id=""),
        _action("a2", "", "2026-08-23T09:00:00+00:00", workflow_run_id=""),
    ]

    changes = executed_changes_from_actions(actions)

    assert [change.decision_id for change in changes] == ["plan_legacy", "a2"]


def test_entity_ids_come_from_the_caller_never_from_a_second_parameter_registry():
    """Which parameter names an entity is ``margvia_agents.memory``'s registry.

    Re-deriving it here would be a second copy of a fan-out point the repo
    already guards in one place, so the projection asks the caller instead.
    """
    actions = [
        _action("a1", "plan_1", "2026-08-22T09:00:00+00:00"),
        _action(
            "a2",
            "plan_1",
            "2026-08-22T09:00:10+00:00",
            tool="set_featured_product",
            parameters={"product_id": "p_serum"},
        ),
    ]

    plain = executed_changes_from_actions(actions)
    named = executed_changes_from_actions(
        actions, entity_ids_for=lambda doc: list(dict(doc.get("parameters") or {}).values())
    )

    assert plain[0].entity_ids == []
    assert named[0].entity_ids == ["SKIN-SERUM-30", "p_serum"]


def test_the_projection_is_ordered_oldest_first_and_total():
    """Ties break on the decision id so two stamped identically never swap."""
    actions = [
        _action("a1", "plan_b", "2026-08-22T09:00:00+00:00"),
        _action("a2", "plan_a", "2026-08-22T09:00:00+00:00"),
    ]

    assert [c.decision_id for c in executed_changes_from_actions(actions)] == [
        "run_plan_a",
        "run_plan_b",
    ]
