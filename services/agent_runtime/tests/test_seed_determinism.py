"""The simulation seed is business identity, never a minted id.

Run, signal and incident ids are uuids. A Monte-Carlo seed hashed from one
made the stockout estimate — and policy rule 4 on a borderline plan — differ
between two runs of the same scenario (the weekly e2e flipped to
POLICY_BLOCKED on some CI runs). The seed now derives from what makes two
runs the same decision, the verifier re-reads with the seed the baseline used,
and ranking ties break on the planner's order.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
from margvia_agents.runner import BoundedRunEngine, TriggerPayload, simulation_seed_key
from margvia_agents.verifier import verification_seed
from margvia_platform.ports import Platform

from .conftest import AUTH, GOAL_ID, signal_trigger_payload


def _ctx(*, store="demo_store", version=1, signal=None, incident=None):
    return SimpleNamespace(
        goal=SimpleNamespace(store_id=store, version=version), signal=signal, incident=incident
    )


def _signal(signal_id: str, *, entity_ids: list[str]):
    return SimpleNamespace(signal_id=signal_id, type="conversion_drop_detected", entity_ids=entity_ids)


def _incident(incident_id: str, *, entity_ids: list[str], replan_count: int = 0):
    return SimpleNamespace(
        incident_id=incident_id,
        signal_type="conversion_drop_detected",
        entity_ids=entity_ids,
        replan_count=replan_count,
    )


def test_seed_key_ignores_every_minted_id() -> None:
    a = TriggerPayload(trigger_type="signal", store_id="demo_store", signal_id="sig_a", incident_id="inc_a")
    b = TriggerPayload(trigger_type="signal", store_id="demo_store", signal_id="sig_b", incident_id="inc_b")
    ctx_a = _ctx(signal=_signal("sig_a", entity_ids=["p_2", "p_1"]), incident=_incident("inc_a", entity_ids=["p_1", "p_2"]))
    ctx_b = _ctx(signal=_signal("sig_b", entity_ids=["p_1", "p_2"]), incident=_incident("inc_b", entity_ids=["p_2", "p_1"]))
    assert simulation_seed_key(a, ctx_a) == simulation_seed_key(b, ctx_b)
    assert simulation_seed_key(a, ctx_a) == "demo_store:signal:conversion_drop_detected:p_1,p_2:1:0"
    assert BoundedRunEngine.derive_seed(simulation_seed_key(a, ctx_a)) == BoundedRunEngine.derive_seed(
        simulation_seed_key(b, ctx_b)
    )


def test_seed_key_changes_with_the_decision_not_the_delivery() -> None:
    trigger = TriggerPayload(trigger_type="signal", store_id="demo_store")
    base = _ctx(signal=_signal("sig", entity_ids=["p_1"]), incident=_incident("inc", entity_ids=["p_1"]))
    other_entity = _ctx(signal=_signal("sig", entity_ids=["p_9"]), incident=_incident("inc", entity_ids=["p_9"]))
    replanned = _ctx(signal=_signal("sig", entity_ids=["p_1"]), incident=_incident("inc", entity_ids=["p_1"], replan_count=1))
    amended = _ctx(version=2, signal=_signal("sig", entity_ids=["p_1"]), incident=_incident("inc", entity_ids=["p_1"]))
    review = _ctx()
    keys = {
        simulation_seed_key(trigger, base),
        simulation_seed_key(trigger, other_entity),
        simulation_seed_key(trigger, replanned),
        simulation_seed_key(trigger, amended),
        simulation_seed_key(TriggerPayload(trigger_type="daily_review", store_id="demo_store"), review),
    }
    assert len(keys) == 5
    assert simulation_seed_key(TriggerPayload(trigger_type="daily_review", store_id="demo_store"), review) == (
        "demo_store:daily_review:::1:0"
    )


def test_seed_key_falls_back_to_the_incident_when_there_is_no_signal() -> None:
    trigger = TriggerPayload(trigger_type="replan", store_id="demo_store")
    ctx = _ctx(incident=_incident("inc", entity_ids=["p_3"], replan_count=1))
    assert simulation_seed_key(trigger, ctx) == "demo_store:replan:conversion_drop_detected:p_3:1:1"


def test_verifier_reuses_the_persisted_baseline_seed() -> None:
    verification = SimpleNamespace(
        store_id="demo_store",
        primary_metric="stockout_probability",
        expected_direction="decrease",
        planned_goal_version=1,
        window_type="hours",
        window_value=6.0,
    )
    calls: list[str] = []

    def derive(key: str) -> int:
        calls.append(key)
        return 7

    assert verification_seed({"simulation_seed": 123456}, verification, derive) == 123456
    assert calls == []
    # A document written before the field existed: business identity, not the run id.
    assert verification_seed({}, verification, derive) == 7
    assert calls == ["demo_store:stockout_probability:decrease:1:hours:6.0"]
    assert verification_seed({"simulation_seed": True}, verification, derive) == 7
    assert verification_seed({"simulation_seed": "run_abc"}, verification, derive) == 7


async def test_a_scheduled_verification_carries_the_run_seed(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """The verifier's read shares the baseline's draws (same seed, persisted)."""
    response = await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    assert response.status_code == 200, response.text
    docs = await platform.store.query("verifications", [("goal_id", "==", GOAL_ID)])
    assert docs, "the happy path schedules a verification"
    for doc in docs:
        seed = doc.get("simulation_seed")
        assert isinstance(seed, int) and not isinstance(seed, bool)
        assert 0 <= seed < 2**32
