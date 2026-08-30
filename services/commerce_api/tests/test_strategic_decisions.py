"""Incident-less strategic runs are decisions the merchant can read.

A ``goal_activated`` / ``daily_review`` run executes a real plan with no signal
and no incident behind it (PRD 9.2 point 5, 9.3). Until this projection existed
the Console listed incidents only, so the activation run could discount a
product and the merchant would read "No business situation currently requires
action" beside the changed number.
"""

from importlib import import_module

from .conftest import STORE_ID, make_contract

GOAL_ID = "goal_strategy"
ACTIVATION_RUN_ID = "run_activation01"
REVIEW_RUN_ID = "run_review00001"
ACTIVATION_EVENT_ID = "evt_goal_activated"
REVIEW_EVENT_ID = "evt_review_day3"
ACTIVATION_CORRELATION = "corr_activation"
REVIEW_CORRELATION = "corr_review_day3"
#: Every verification is its OWN bounded run (PRD 24.3), and the verifier
#: rewrites the verification document's ``workflow_run_id`` to that run's id
#: when it evaluates. An evaluated verification therefore never carries the id
#: of the run that planned it — seeding one that does would test a document
#: state the system cannot produce.
VERIFICATION_RUN_ID = "run_verify00001"


def _service():
    return import_module("margvia_commerce.domain.narrative_service")


async def _seed_goal_and_product(platform) -> dict:
    goal = make_contract(goal_id=GOAL_ID, status="active")
    await platform.store.put("goals", GOAL_ID, goal)
    await platform.store.put(
        "products",
        "p_serum",
        {
            "product_id": "p_serum",
            "store_id": STORE_ID,
            "sku": "SKIN-SERUM-30",
            "name": "Vitamin C Serum",
            "price": 44.0,
            "unit_cost": 15.0,
            "category": "skin",
            "active": True,
        },
    )
    return goal


async def seed_activation_run(
    platform,
    *,
    outcome: str | None = None,
    rolled_back: bool = False,
    rollback_status: str = "SUCCESS",
    verification_extra: dict | None = None,
) -> dict:
    """A goal-activation run that discounted one product by 8%.

    ``outcome`` evaluates the verification the way the verifier does: the
    document is re-filed under the verification's own run. ``rolled_back`` adds
    the compensating ledger row that same verification run wrote (with
    ``rollback_status`` — the gateway files a FAILED row when the reversal did
    not land). ``verification_extra`` overlays the window-extension bookkeeping
    the verifier patches onto an INCONCLUSIVE read.
    """
    goal = await _seed_goal_and_product(platform)
    store = platform.store
    await store.put(
        "events",
        ACTIVATION_EVENT_ID,
        {
            "event_id": ACTIVATION_EVENT_ID,
            "event_type": "goal.activated",
            "store_id": STORE_ID,
            "entity_ids": [GOAL_ID],
            "occurred_at": "2026-08-22T09:00:00+00:00",
            "correlation_id": ACTIVATION_CORRELATION,
            "root_trigger_id": ACTIVATION_EVENT_ID,
            "payload": {"goal_id": GOAL_ID},
        },
    )
    await store.put(
        "agent_runs",
        ACTIVATION_RUN_ID,
        {
            "workflow_run_id": ACTIVATION_RUN_ID,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "incident_id": None,
            "trigger_type": "goal_activated",
            "trigger_ref": GOAL_ID,
            "correlation_id": ACTIVATION_CORRELATION,
            "root_trigger_id": ACTIVATION_EVENT_ID,
            "started_at": "2026-08-22T09:00:05+00:00",
            "business_started_at": "2026-08-22T09:00:05+00:00",
            "completed_at": "2026-08-22T09:00:20+00:00",
            "status": "SUCCESS",
            "selected_plan_id": "plan_activation",
        },
    )
    await store.put(
        "plans",
        "plan_activation",
        {
            "plan_id": "plan_activation",
            "incident_id": "",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "workflow_run_id": ACTIVATION_RUN_ID,
            "created_at": "2026-08-22T09:00:10+00:00",
            "hypothesis": "An 8% discount on SKIN-SERUM-30 opens the week with volume.",
            "steps": [
                {
                    "step": 1,
                    "tool": "update_product_discount",
                    "parameters": {"sku": "SKIN-SERUM-30", "discount_pct": 0.08},
                }
            ],
            "simulation": {
                "expected_incremental_revenue": 210.0,
                "expected_gross_margin_pct": 0.34,
                "confidence": 0.81,
            },
            "policy": {"allowed": True, "reason_codes": []},
            "selected": True,
        },
    )
    await store.put(
        "plans",
        "plan_activation_alt",
        {
            "plan_id": "plan_activation_alt",
            "incident_id": "",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "workflow_run_id": ACTIVATION_RUN_ID,
            "created_at": "2026-08-22T09:00:11+00:00",
            "hypothesis": "Feature the serum on the storefront instead.",
            "simulation": {"expected_incremental_revenue": 80.0, "confidence": 0.7},
            "policy": {"allowed": True, "reason_codes": []},
            "selected": False,
        },
    )
    await store.put(
        "actions",
        "act_activation",
        {
            "action_id": "act_activation",
            "plan_id": "plan_activation",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "incident_id": "",
            "workflow_run_id": ACTIVATION_RUN_ID,
            "correlation_id": ACTIVATION_CORRELATION,
            "root_trigger_id": ACTIVATION_EVENT_ID,
            "tool": "update_product_discount",
            "parameters": {"sku": "SKIN-SERUM-30", "discount_pct": 0.08},
            "before_state": {"sku": "SKIN-SERUM-30", "discount_pct": 0.0},
            "after_state": {"sku": "SKIN-SERUM-30", "discount_pct": 0.08},
            "status": "SUCCESS",
            "started_at": "2026-08-22T09:00:15+00:00",
            "idempotency_key": "activation-discount",
            "generated_event_ids": [],
        },
    )
    await store.put(
        "verifications",
        "ver_activation",
        {
            "verification_run_id": "ver_activation",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "incident_id": "",
            "plan_id": "plan_activation",
            "action_id": "act_activation",
            # Pending: still the planning run. Evaluated: the verifier's own
            # run, exactly as ``verifier.py`` patches it.
            "workflow_run_id": VERIFICATION_RUN_ID if outcome else ACTIVATION_RUN_ID,
            "correlation_id": ACTIVATION_CORRELATION,
            "root_trigger_id": ACTIVATION_EVENT_ID,
            "primary_metric": "net_revenue",
            "expected_direction": "increase",
            "success_threshold": 100.0,
            "baseline_value": 1000.0,
            "observed_value": 1400.0 if outcome else None,
            "window_type": "hours",
            "window_value": 6,
            "scheduled_for": "2026-08-22T09:00:20+00:00",
            "due_at": "2026-08-22T15:00:20+00:00",
            "evaluated_at": "2026-08-22T15:00:20+00:00" if outcome else None,
            "outcome": outcome,
            "next_decision": "RESOLVE" if outcome == "SUCCESS" else None,
            **(verification_extra or {}),
        },
    )
    if rolled_back:
        # The compensating row the verifier's own run wrote (the tool gateway
        # files it under the run that REQUESTED the rollback, keeping the
        # original action's plan id).
        await store.put(
            "actions",
            "act_activation_rollback",
            {
                "action_id": "act_activation_rollback",
                "plan_id": "plan_activation",
                "store_id": STORE_ID,
                "goal_id": GOAL_ID,
                "incident_id": "",
                "workflow_run_id": VERIFICATION_RUN_ID,
                "correlation_id": ACTIVATION_CORRELATION,
                "root_trigger_id": ACTIVATION_EVENT_ID,
                "tool": "rollback_action",
                "parameters": {"action_id": "act_activation"},
                "before_state": {"sku": "SKIN-SERUM-30", "discount_pct": 0.08},
                "after_state": {"sku": "SKIN-SERUM-30", "discount_pct": 0.0},
                "status": rollback_status,
                "started_at": "2026-08-22T15:00:25+00:00",
                "idempotency_key": "rollback:act_activation",
                "generated_event_ids": [],
            },
        )
    return goal


async def seed_daily_review_run(
    platform, *, triggered: bool = True, executed: bool = False
) -> dict:
    """A day-3 daily review: gate row plus (optionally) the run it triggered."""
    goal = await _seed_goal_and_product(platform)
    store = platform.store
    await store.put(
        "events",
        REVIEW_EVENT_ID,
        {
            "event_id": REVIEW_EVENT_ID,
            "event_type": "goal.daily_review_due",
            "store_id": STORE_ID,
            "entity_ids": [GOAL_ID],
            "occurred_at": "2026-08-25T00:00:00+00:00",
            "correlation_id": REVIEW_CORRELATION,
            "root_trigger_id": REVIEW_EVENT_ID,
            "payload": {"goal_id": GOAL_ID, "virtual_day": 3},
        },
    )
    await store.put(
        "detector_runs",
        "det_gate_day3",
        {
            "detector_run_id": "det_gate_day3",
            "detector_name": "daily_review_gate",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "correlation_id": REVIEW_CORRELATION,
            "root_trigger_id": REVIEW_EVENT_ID,
            "input_event_ids": [REVIEW_EVENT_ID],
            "input_state_version": 31,
            "observed_value": 820.0,
            "threshold_value": 1200.0,
            "estimated_impact": 380.0,
            "decision": "TRIGGERED" if triggered else "SUPPRESSED",
            "reason_code": "THRESHOLD_EXCEEDED" if triggered else "BELOW_THRESHOLD",
            "evaluated_at": "2026-08-25T00:00:00+00:00",
            "gate": {
                "elapsed_days": 3.0,
                "remaining_days": 4.0,
                "realized_revenue": 820.0,
                "baseline_daily_revenue": 400.0,
                "target_pace": 1200.0,
                "underperforming": True,
                "remaining_budget": 133.0,
                "revision_incident_ids": [],
                "opportunities": [{"kind": "overstock", "sku": "SKIN-SERUM-30"}],
                "open_incident_count": 0,
            },
        },
    )
    if not triggered:
        return goal
    await store.put(
        "agent_runs",
        REVIEW_RUN_ID,
        {
            "workflow_run_id": REVIEW_RUN_ID,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "incident_id": None,
            "trigger_type": "daily_review",
            "trigger_ref": GOAL_ID,
            "correlation_id": REVIEW_CORRELATION,
            "root_trigger_id": REVIEW_EVENT_ID,
            "started_at": "2026-08-25T00:00:05+00:00",
            "business_started_at": "2026-08-25T00:00:05+00:00",
            "completed_at": "2026-08-25T00:00:30+00:00",
            "status": "SUCCESS" if executed else "NO_ACTION",
            "selected_plan_id": "plan_review" if executed else None,
        },
    )
    await store.put(
        "plans",
        "plan_review",
        {
            "plan_id": "plan_review",
            "incident_id": "",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "workflow_run_id": REVIEW_RUN_ID,
            "created_at": "2026-08-25T00:00:10+00:00",
            "hypothesis": "Feature the serum to recover the pace.",
            "steps": [
                {
                    "step": 1,
                    "tool": "set_featured_product",
                    "parameters": {"product_id": "p_serum"},
                }
            ],
            "simulation": {"expected_incremental_revenue": 150.0, "confidence": 0.75},
            "policy": {"allowed": True, "reason_codes": []},
            "selected": executed,
        },
    )
    if executed:
        await store.put(
            "actions",
            "act_review",
            {
                "action_id": "act_review",
                "plan_id": "plan_review",
                "store_id": STORE_ID,
                "goal_id": GOAL_ID,
                "incident_id": "",
                "workflow_run_id": REVIEW_RUN_ID,
                "correlation_id": REVIEW_CORRELATION,
                "root_trigger_id": REVIEW_EVENT_ID,
                "tool": "set_featured_product",
                "parameters": {"product_id": "p_serum"},
                "before_state": {"product_id": "p_hair"},
                "after_state": {"product_id": "p_serum"},
                "status": "SUCCESS",
                "started_at": "2026-08-25T00:00:20+00:00",
                "idempotency_key": "review-feature",
                "generated_event_ids": [],
            },
        )
    return goal


# --------------------------------------------------------------- projection


async def test_goal_activation_run_becomes_a_decision(platform):
    goal = await seed_activation_run(platform)

    story = await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal)

    assert story is not None
    assert story["decision_id"] == ACTIVATION_RUN_ID
    assert story["kind"] == "goal_activation"
    assert story["day_index"] is None
    assert story["headline"] == "Vitamin C Serum's discount changed from 0% to 8%"
    # Executed but not yet verified: the run is being measured, and the wording
    # comes from the incident table rather than a new IncidentStatus.
    assert story["status"] == "Measuring results"
    assert story["what_happened"] == (
        "Your goal became active, so Margvia reviewed the whole store before the week started."
    )
    assert story["business_impact"] == (
        "The change Margvia made at activation projects $210.00 in incremental revenue."
    )
    assert story["decision"]["why_selected"] == (
        "An 8% discount on Vitamin C Serum opens the week with volume."
    )
    assert [item["summary"] for item in story["decision"]["alternatives_considered"]] == [
        "Feature the serum on the storefront instead."
    ]


async def test_verified_activation_run_reads_the_confirmed_vocabulary(platform):
    goal = await seed_activation_run(platform, outcome="SUCCESS")

    story = await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal)

    assert story is not None
    assert story["status"] == "Resolved"
    assert story["outcome"] == (
        "Net revenue increased from $1,000.00 to $1,400.00. The change met its target."
    )


async def test_harmful_activation_run_reads_the_reverted_vocabulary(platform):
    goal = await seed_activation_run(platform, outcome="HARMFUL", rolled_back=True)

    story = await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal)

    assert story is not None
    assert story["status"] == "Change reversed"


async def test_underperforming_strategic_run_never_promises_a_replan(platform):
    """The replan budget is per incident, so an incident-less run gets none.

    ``verifier._replan`` records ``ReplanSkippedNoIncident`` and returns when
    there is no incident, so nothing further ever happens to this decision.
    Borrowing the REPLANNING wording would show the merchant "Adjusting
    strategy" forever — in-flight work that will never happen, pinned near the
    top of the inbox by its status rank.
    """
    goal = await seed_activation_run(platform, outcome="UNDERPERFORMING")

    story = await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal)

    assert story is not None
    assert story["status"] == "Attempt failed — needs you"
    # And the verdict sentence must not narrate the replan either.
    assert story["outcome"] == (
        "Net revenue increased from $1,000.00 to $1,400.00. The result was below target."
        " The change was left in place and no further step is scheduled."
    )


async def test_inconclusive_read_still_measuring_while_its_extension_is_pending(platform):
    """PRD 9.5's single window extension IS more measurement, and says so."""
    goal = await seed_activation_run(
        platform,
        outcome="INCONCLUSIVE",
        verification_extra={
            "extension_count": 1,
            "extended": True,
            # The verifier stamps the extended verdict's business due time when
            # it schedules the second read; it has not arrived yet.
            "business_evaluated_at": "2026-08-22T15:00:20+00:00",
            "business_due_at": "2026-08-22T21:00:20+00:00",
        },
    )

    story = await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal)

    assert story is not None
    assert story["status"] == "Measuring results"
    assert story["outcome"] is not None
    assert story["outcome"].endswith(
        "Margvia extended the observation window for more evidence."
    )


async def test_inconclusive_after_the_extension_stops_promising_a_verdict(platform):
    """A second inconclusive read is terminal (verifier.py records the error)."""
    goal = await seed_activation_run(
        platform,
        outcome="INCONCLUSIVE",
        verification_extra={
            "extension_count": 1,
            "extended": True,
            "business_due_at": "2026-08-22T21:00:20+00:00",
            "business_evaluated_at": "2026-08-22T21:00:25+00:00",
        },
    )

    story = await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal)

    assert story is not None
    assert story["status"] == "Attempt failed — needs you"
    assert story["outcome"] is not None
    assert story["outcome"].endswith(
        "The extended observation window closed without a clear answer."
    )


async def test_a_reversal_that_failed_is_not_reported_as_reversed(platform):
    """"Change reversed" is a claim about the store, so the ledger must back it.

    An incident whose rollback fails transitions to FAILED; an incident-less run
    has no state machine to record that, so the wording has to read the
    compensating row the gateway actually filed.
    """
    goal = await seed_activation_run(
        platform, outcome="HARMFUL", rolled_back=True, rollback_status="FAILED"
    )

    story = await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal)

    assert story is not None
    assert story["status"] == "Attempt failed — needs you"
    assert story["outcome"] is not None
    assert story["outcome"].endswith(
        "Margvia could not undo the change; it is still in place."
    )


async def test_the_evaluated_verification_reaches_the_run_that_planned_it(platform):
    """The join must survive the verifier re-filing the document under its run.

    A verification is evaluated by its own bounded run, which rewrites the
    document's ``workflow_run_id``. Keyed on that field the strategic story
    would lose every verdict it ever got and read "Measuring results" forever —
    including for a change that was reversed in the store.
    """
    goal = await seed_activation_run(platform, outcome="SUCCESS")

    story = await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal)

    assert story is not None
    verifications = story["technical_evidence"]["artifacts"]["verifications"]
    assert [doc["verification_run_id"] for doc in verifications] == ["ver_activation"]
    assert [entry["stage"] for entry in story["technical_evidence"]["timeline"]][-1] == (
        "verification_result"
    )
    assert story["status"] != "Measuring results"


async def test_the_reversal_of_a_harmful_change_is_part_of_the_run_story(platform):
    """The rollback row is filed under the verification run, not the planning run."""
    goal = await seed_activation_run(platform, outcome="HARMFUL", rolled_back=True)

    story = await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal)

    assert story is not None
    # The headline still names what the run DECIDED; the reversal is an
    # outcome, not a second decision.
    assert story["headline"] == "Vitamin C Serum's discount changed from 0% to 8%"
    assert [action["what_changed"] for action in story["actions"]] == [
        "Vitamin C Serum's discount changed from 0% to 8%.",
        "The previous business change was reversed.",
    ]


async def test_daily_review_carries_its_day_and_the_gate_facts(platform):
    goal = await seed_daily_review_run(platform, executed=True)

    story = await _service().project_strategic_story(platform, REVIEW_RUN_ID, goal)

    assert story is not None
    assert story["kind"] == "daily_review"
    assert story["day_index"] == 3
    assert story["headline"] == "Vitamin C Serum became the featured product"
    assert story["what_happened"] == (
        "Day 3 review compared $820.00 realized against a $1,200.00 pace."
    )
    assert story["business_impact"] == "Revenue is $380.00 behind the goal's pace."
    assert story["supporting_metrics"] == [
        {"label": "Realized revenue", "value": "$820.00"},
        {"label": "Target pace", "value": "$1,200.00"},
    ]
    # The gate facts the review acted on are auditable in the technical trace.
    gate_rows = [
        row
        for row in story["technical_evidence"]["artifacts"]["detector_runs"]
        if row["detector_name"] == "daily_review_gate"
    ]
    assert gate_rows and gate_rows[0]["gate"]["remaining_budget"] == 133.0


async def test_review_without_a_change_says_so_instead_of_still_evaluating(platform):
    goal = await seed_daily_review_run(platform, executed=False)

    story = await _service().project_strategic_story(platform, REVIEW_RUN_ID, goal)

    assert story is not None
    assert story["headline"] == "Reviewed the store; no changes needed"
    assert story["status"] == "Reviewed — no action worth taking"
    assert story["decision"]["selected_action"] == "Margvia decided no change was worth making."


async def test_failed_strategic_run_is_not_a_decision(platform):
    goal = await seed_activation_run(platform)
    await platform.store.patch("agent_runs", ACTIVATION_RUN_ID, {"status": "FAILED"})

    assert await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal) is None


# ------------------------------------------------------------------- routes


async def test_decision_list_and_detail_resolve_a_strategic_run(client, platform):
    await seed_activation_run(platform)

    listing = await client.get("/v1/decisions")
    detail = await client.get(f"/v1/decisions/{ACTIVATION_RUN_ID}")

    assert listing.status_code == 200
    rows = listing.json()["decisions"]
    assert [row["decision_id"] for row in rows] == [ACTIVATION_RUN_ID]
    assert rows[0]["kind"] == "goal_activation"
    assert "technical_evidence" not in rows[0]
    assert detail.status_code == 200
    assert detail.json()["headline"] == rows[0]["headline"]
    assert detail.json()["technical_evidence"]["workflow_run_id"] == ACTIVATION_RUN_ID


async def test_unknown_run_id_still_404s(client, platform):
    await seed_activation_run(platform)

    response = await client.get("/v1/decisions/run_does_not_exist")

    assert response.status_code == 404


# -------------------------------------------------------- operating summary


async def test_operating_summary_counts_changes_without_inventing_a_situation(
    client, platform
):
    await seed_activation_run(platform)

    response = await client.get("/v1/operating-summary")

    assert response.status_code == 200
    body = response.json()
    # A strategic run is not a "situation": the handling sentence stays quiet.
    assert body["active_story_count"] == 0
    assert body["sentence"] == (
        "Your revenue goal is on track and no business situation currently requires action."
    )
    assert body["changes_count"] == 1
    assert body["changes_sentence"] == (
        "Since activation Margvia made one change; latest: "
        "Vitamin C Serum's discount changed from 0% to 8%."
    )


async def test_operating_summary_has_no_changes_sentence_before_the_first_change(
    client, platform
):
    await seed_daily_review_run(platform, executed=False)

    body = (await client.get("/v1/operating-summary")).json()

    assert body["changes_sentence"] is None
    assert body["changes_count"] == 0


# --------------------------------------------------------------- dashboard


async def test_dashboard_reports_the_last_daily_review_with_its_decision(client, platform):
    await seed_daily_review_run(platform, executed=True)

    body = (await client.get("/v1/dashboard")).json()

    assert body["last_daily_review"] == {
        "evaluated_at": "2026-08-25T00:00:00+00:00",
        "decision": "TRIGGERED",
        "reason_code": "THRESHOLD_EXCEEDED",
        "gate": {
            "realized_revenue": 820.0,
            "target_pace": 1200.0,
            "underperforming": True,
            "remaining_budget": 133.0,
            "reason": None,
            "opportunities_count": 1,
        },
        "decision_id": REVIEW_RUN_ID,
    }


async def test_dashboard_last_daily_review_has_no_decision_when_suppressed(client, platform):
    await seed_daily_review_run(platform, triggered=False)

    body = (await client.get("/v1/dashboard")).json()

    assert body["last_daily_review"]["decision"] == "SUPPRESSED"
    assert body["last_daily_review"]["decision_id"] is None


async def test_dashboard_last_daily_review_is_null_before_any_review(client, platform):
    body = (await client.get("/v1/dashboard")).json()

    assert body["last_daily_review"] is None


async def test_strategic_runs_are_batched_not_read_one_by_one(client, platform, monkeypatch):
    """Seven daily reviews a week must not become seven round trips per artifact."""
    await seed_activation_run(platform)
    await seed_daily_review_run(platform, executed=True)

    calls: dict[str, int] = {}
    original_query = platform.store.query

    async def counting_query(collection, *args, **kwargs):
        calls[collection] = calls.get(collection, 0) + 1
        return await original_query(collection, *args, **kwargs)

    monkeypatch.setattr(platform.store, "query", counting_query)
    listing = await client.get("/v1/decisions")

    assert listing.status_code == 200
    assert listing.json()["count"] == 2
    # One query per artifact collection for the whole strategic set (no
    # incidents exist here, so these counts are the strategic path's alone).
    assert calls["actions"] == 1
    assert calls["plans"] == 1
    assert calls["verifications"] == 1


# ------------------------------------------------- the brief on its decision


BRIEF_ID = "brief_day3aaaaaa"


async def seed_review_brief(platform, **overrides) -> dict:
    doc = {
        "brief_id": BRIEF_ID,
        "store_id": STORE_ID,
        "goal_id": GOAL_ID,
        "goal_version": 1,
        "business_date": "2026-08-25",
        "day_index": 3,
        "generated_business_at": "2026-08-25T00:00:40+00:00",
        "generated_at": "2026-08-25T00:00:40+00:00",
        "workflow_run_id": REVIEW_RUN_ID,
        "gate_decision": "TRIGGERED",
        "headline": "Day 3: revenue is behind pace — $820 against $1,200 expected.",
        "paragraphs": ["Yesterday was slow.", "Margvia featured the serum."],
        "mentions": ["SKIN-SERUM-30"],
        "model_call_id": "llm_day3aaaaaa",
        "status": "SUCCESS",
        "schema_version": 1,
    }
    doc.update(overrides)
    await platform.store.put("daily_briefs", doc["brief_id"], doc)
    return doc


async def test_a_daily_review_decision_carries_that_days_brief(platform):
    """The review's prose belongs on the review's own page.

    Until this the brief lived only in the dashboard's morning window and on
    the Goal tab: the decision that produced it — the page a merchant opens to
    ask "what did Margvia do on day 3?" — did not show what Margvia said.
    """
    goal = await seed_daily_review_run(platform, executed=True)
    await seed_review_brief(platform)

    story = await _service().project_strategic_story(platform, REVIEW_RUN_ID, goal)

    assert story["morning_brief"] == {
        "brief_id": BRIEF_ID,
        "business_date": "2026-08-25",
        "day_index": 3,
        "headline": "Day 3: revenue is behind pace — $820 against $1,200 expected.",
        "paragraphs": ["Yesterday was slow.", "Margvia featured the serum."],
        "generated_business_at": "2026-08-25T00:00:40+00:00",
        "status": "SUCCESS",
    }


async def test_a_review_without_a_brief_reports_null_never_a_missing_key(platform):
    goal = await seed_daily_review_run(platform, executed=True)

    story = await _service().project_strategic_story(platform, REVIEW_RUN_ID, goal)

    assert story["morning_brief"] is None


async def test_a_brief_that_failed_its_schema_is_shown_as_failed_not_hidden(platform):
    """The Goal tab audits every brief; so does the decision it belongs to."""
    goal = await seed_daily_review_run(platform, executed=True)
    await seed_review_brief(platform, status="FAILED_SCHEMA", headline="", paragraphs=[])

    story = await _service().project_strategic_story(platform, REVIEW_RUN_ID, goal)

    assert story["morning_brief"]["status"] == "FAILED_SCHEMA"
    assert story["morning_brief"]["headline"] == ""


async def test_an_activation_decision_has_no_brief(platform):
    """Only the daily review writes one; activation is not a morning."""
    goal = await seed_activation_run(platform)

    story = await _service().project_strategic_story(platform, ACTIVATION_RUN_ID, goal)

    assert story["morning_brief"] is None


async def test_the_decision_route_serves_the_brief(client, platform):
    await seed_daily_review_run(platform, executed=True)
    await seed_review_brief(platform)

    body = (await client.get(f"/v1/decisions/{REVIEW_RUN_ID}")).json()

    assert body["morning_brief"]["brief_id"] == BRIEF_ID


async def test_the_goal_compile_run_is_not_a_decision(client, platform):
    """Compiling the goal text is recorded as a ``goal_activated`` run with
    ``trigger_ref = "compile:{store_id}"`` (PRD 10.3) — it reads the merchant's
    sentence, it decides nothing about the store, and it must never show up in
    the inbox as a second "Goal activation" that "reviewed the store"."""
    await seed_activation_run(platform)
    await platform.store.put(
        "agent_runs",
        "run_compile00001",
        {
            "workflow_run_id": "run_compile00001",
            "store_id": STORE_ID,
            "goal_id": None,
            "incident_id": None,
            "trigger_type": "goal_activated",
            "trigger_ref": f"compile:{STORE_ID}",
            "correlation_id": "corr_compile",
            "root_trigger_id": None,
            "started_at": "2026-08-22T08:59:00+00:00",
            "completed_at": "2026-08-22T08:59:04+00:00",
            "status": "SUCCESS",
            "selected_plan_id": None,
        },
    )

    listing = await client.get("/v1/decisions")
    detail = await client.get("/v1/decisions/run_compile00001")

    assert [row["decision_id"] for row in listing.json()["decisions"]] == [ACTIVATION_RUN_ID]
    assert detail.status_code == 404
