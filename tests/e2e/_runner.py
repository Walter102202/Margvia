"""Scenario e2e driver (build plan Task 5.2).

Executes one committed scenario end-to-end through the REAL ScenarioEngine
(``/v1/scenarios/{id}/reset`` + ``/v1/scenarios/{id}/step`` — the PRD section
23 controls) against the in-process service trio from
:mod:`tests.integration._harness` (one shared in-memory platform, real
``LocalEventBus`` HTTP-push delivery, ``RouterTransport`` process boundary).

Virtual time
------------
Scenario timelines span hours to seven days, and every aggregate window is
anchored at event ``occurred_at`` (scenario/virtual time — see
``margvia_signals.state``). Real-time playback at an accelerated
``time_scale`` would tie the ordering of deferred verification callbacks
versus timeline entries to wall-clock jitter and to Python processing speed,
so the driver replaces both real-time sources with deterministic virtual-time
equivalents:

- :class:`VirtualClock` — a monotonic settable clock the driver advances to
  each timeline entry's offset before stepping it (the deterministic analogue
  of ``anchor + wall_elapsed * time_scale``);
- :class:`VirtualTaskQueue` — implements the platform ``TaskQueue`` port with
  the exact delivery semantics of ``LocalTaskQueue`` (same POST, same header
  merge, failures logged and never raised) but due at ``clock.now() +
  delay_seconds`` in VIRTUAL time; the driver delivers every due task, in due
  order, before advancing to the next timeline entry. This is the
  infinitely-accelerated, jitter-free limit of the local queue's
  ``delay_seconds / time_scale`` contract.

The result is a fully deterministic seven-day compressed run: identical
snapshots, detector arithmetic, verification interleaving and outcomes on
every execution.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import httpx
from fastapi import FastAPI
from margvia_agents.llm.fake import FakeGeminiLlm
from margvia_domain.business_clock import business_day_open
from margvia_platform.local.bus import LocalEventBus
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

from tests.integration._harness import (
    ANCHOR,
    GOAL_TEXT,
    INTERNAL_TOKEN,
    SCENARIOS_DIR,
    SPAN_EXPORTER,
    STORE_ID,
    RouterTransport,
    build_apps,
)

logger = logging.getLogger(__name__)

PRODUCER_VERSION = "e2e-tests"

#: Local collection names asserted by the DoD tests (PRD section 20).
AUDIT_COLLECTIONS = (
    "events",
    "detector_runs",
    "signals",
    "incidents",
    "plans",
    "actions",
    "verifications",
    "agent_runs",
    "model_calls",
    "scenario_runs",
)


class VirtualClock:
    """Monotonic settable clock: the scenario driver owns virtual time."""

    def __init__(self, start: datetime = ANCHOR) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance_to(self, instant: datetime) -> None:
        if instant > self._now:
            self._now = instant


@dataclass
class VirtualTask:
    """One deferred task ordered by virtual due time (FIFO within a tie)."""

    seq: int
    due: datetime
    queue: str
    target_url: str
    payload: dict
    headers: dict[str, str]

    @property
    def order(self) -> tuple[datetime, int]:
        return (self.due, self.seq)


class VirtualTaskQueue:
    """Platform ``TaskQueue`` port with deterministic virtual-time delivery.

    ``enqueue`` mirrors ``LocalTaskQueue`` exactly except the delay elapses in
    the driver's virtual clock instead of a scaled real sleep. The driver calls
    :meth:`deliver_due` before advancing the clock past any instant, so tasks
    fire at their due virtual time relative to the timeline — the semantics
    ``delay_seconds / time_scale`` approximates in real time.
    """

    def __init__(self, settings: Settings, clock: VirtualClock, client_factory) -> None:
        self._settings = settings
        self._clock = clock
        self._client_factory = client_factory
        self._seq = 0
        self._pending: list[VirtualTask] = []
        self.delivered: list[VirtualTask] = []

    @property
    def pending(self) -> list[VirtualTask]:
        return list(self._pending)

    async def enqueue(
        self,
        queue: str,
        target_url: str,
        payload: dict,
        delay_seconds: float,
        headers: dict[str, str],
        task_name: str | None = None,
    ) -> str:
        self._seq += 1
        task = VirtualTask(
            seq=self._seq,
            due=self._clock.now() + timedelta(seconds=max(delay_seconds, 0.0)),
            queue=queue,
            target_url=target_url,
            payload=dict(payload),
            headers=dict(headers),
        )
        self._pending.append(task)
        return f"task_virtual_{self._seq:06d}"

    async def deliver_due(self, until: datetime | None) -> int:
        """Deliver every task due at or before ``until`` (all tasks when None).

        Tasks fire in due order; the clock advances to each task's due instant
        before delivery, and tasks enqueued during delivery (verification
        extensions, replan verifications) join the same ordering.
        """
        count = 0
        while True:
            due_now = [t for t in self._pending if until is None or t.due <= until]
            if not due_now:
                return count
            task = min(due_now, key=lambda t: t.order)
            self._pending.remove(task)
            self._clock.advance_to(task.due)
            await self._deliver(task)
            self.delivered.append(task)
            count += 1

    async def drain(self) -> None:
        """Port-compatible flush: deliver everything still pending."""
        await self.deliver_due(None)

    async def _deliver(self, task: VirtualTask) -> None:
        # Same delivery contract as LocalTaskQueue._deliver: default internal
        # token merged under explicit headers; failures logged, never raised.
        headers = {"X-Margvia-Internal": self._settings.internal_token, **task.headers}
        try:
            async with self._client_factory() as client:
                response = await client.post(
                    task.target_url, json=task.payload, headers=headers
                )
            if response.status_code >= 400:
                logger.error(
                    "virtual tasks: task %d (queue %r) to %s failed with HTTP %d",
                    task.seq,
                    task.queue,
                    task.target_url,
                    response.status_code,
                )
        except Exception:
            logger.exception(
                "virtual tasks: task %d (queue %r) to %s failed",
                task.seq,
                task.queue,
                task.target_url,
            )


@dataclass
class ScenarioResult:
    """Everything one scenario execution produced, for read-only assertions."""

    scenario_id: str
    definition: dict[str, Any]
    platform: Platform
    settings: Settings
    transport: RouterTransport
    tasks: VirtualTaskQueue
    commerce_app: FastAPI
    goal_id: str
    goal: dict[str, Any]
    activation_event_id: str
    activation_snapshot: dict[str, Any]
    run_doc: dict[str, Any]
    docs: dict[str, list[dict]]
    traces: dict[str, dict[str, Any]] = field(default_factory=dict)
    dashboard: dict[str, Any] = field(default_factory=dict)
    costs: dict[str, Any] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    operating_summary: dict[str, Any] = field(default_factory=dict)
    #: Responses of the ``extra_events`` a test posted alongside the committed timeline.
    extra_event_responses: list[dict[str, Any]] = field(default_factory=list)

    @property
    def expected(self) -> dict[str, Any]:
        return dict(self.definition.get("expected") or {})

    @property
    def store(self) -> InMemoryDocumentStore:
        assert isinstance(self.platform.store, InMemoryDocumentStore)
        return self.platform.store

    # -- convenience views over the collected documents -------------------------

    def collection(self, name: str) -> list[dict]:
        return list(self.docs.get(name, []))

    @property
    def signals(self) -> list[dict]:
        return self.collection("signals")

    @property
    def incidents(self) -> list[dict]:
        return self.collection("incidents")

    @property
    def actions(self) -> list[dict]:
        return self.collection("actions")

    @property
    def plans(self) -> list[dict]:
        return self.collection("plans")

    @property
    def verifications(self) -> list[dict]:
        return self.collection("verifications")

    @property
    def agent_runs(self) -> list[dict]:
        return self.collection("agent_runs")

    @property
    def model_calls(self) -> list[dict]:
        return self.collection("model_calls")

    @property
    def events(self) -> list[dict]:
        return self.collection("events")

    @property
    def injected_event_ids(self) -> list[str]:
        return [str(eid) for eid in self.run_doc.get("injected_events") or []]

    def events_by_id(self) -> dict[str, dict]:
        return {str(doc["event_id"]): doc for doc in self.events}

    def expected_incident(self) -> dict:
        """The unique incident of the scenario's expected signal type."""
        signal_type = self.expected["signal_type"]
        matches = [i for i in self.incidents if i.get("signal_type") == signal_type]
        assert len(matches) == 1, (
            f"{self.scenario_id}: expected exactly one {signal_type} incident, "
            f"got {len(matches)}"
        )
        return matches[0]

    def incident_runs(self, incident_id: str) -> list[dict]:
        runs = [r for r in self.agent_runs if r.get("incident_id") == incident_id]
        runs.sort(key=lambda r: str(r.get("started_at")))
        return runs

    def incident_actions(self, incident_id: str) -> list[dict]:
        actions = [a for a in self.actions if a.get("incident_id") == incident_id]
        actions.sort(key=lambda a: str(a.get("started_at")))
        return actions

    def incident_verifications(self, incident_id: str) -> list[dict]:
        docs = [v for v in self.verifications if v.get("incident_id") == incident_id]
        docs.sort(key=lambda v: str(v.get("scheduled_for")))
        return docs


def load_definition(scenario_id: str) -> dict[str, Any]:
    path = SCENARIOS_DIR / scenario_id / "scenario.json"
    return json.loads(path.read_text(encoding="utf-8"))


def entry_offset_seconds(entry: dict[str, Any]) -> float:
    """Mirror of ``TimelineEntry.offset_seconds`` (day * 86400 + at_offset_s)."""
    return float(entry.get("day", 0)) * 86_400.0 + float(entry.get("at_offset_s", 0.0))


async def drive_scenario(
    scenario_id: str,
    *,
    queued_stage_outputs: Mapping[str, list[Mapping[str, Any] | str]] | None = None,
    extra_events: Sequence[Mapping[str, Any]] | None = None,
) -> ScenarioResult:
    """Run one scenario end-to-end and collect every artifact for assertions.

    ``extra_events`` are test-only timeline entries (``{at_offset_s, endpoint,
    payload}``, the committed ``kind: "event"`` shape) posted through the same
    public endpoints at their virtual offset, without touching the committed
    scenario — for probes that must not live in the demo data (a hostile sku).
    """
    definition = load_definition(scenario_id)
    settings = Settings(
        _env_file=None,
        mode="local",
        store="memory",
        bus="local",
        tasks="local",
        model_backend="litellm",
        telemetry="off",
        time_scale=float(definition.get("time_scale", 1.0)),
        store_id=STORE_ID,
        internal_token=INTERNAL_TOKEN,
    )
    transport = RouterTransport()

    def client_factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport)

    clock = VirtualClock(ANCHOR)
    tasks = VirtualTaskQueue(settings, clock, client_factory)
    platform = Platform(
        settings=settings,
        store=InMemoryDocumentStore(clock=clock),
        bus=LocalEventBus(settings, client_factory),
        tasks=tasks,
        clock=clock,
    )
    commerce_app, _signals_app, agents_app = build_apps(
        platform,
        transport,
        client_factory,
        agent_model=FakeGeminiLlm(),
    )

    SPAN_EXPORTER.clear()
    goal_text = str(definition.get("goal_text") or GOAL_TEXT)
    async with httpx.AsyncClient(
        transport=transport, base_url=settings.commerce_api_url, timeout=60.0
    ) as client:
        # Scenario Lab reset: clear the store, reload the committed seed.
        reset = await client.post(f"/v1/scenarios/{scenario_id}/reset")
        assert reset.status_code == 200, reset.text
        run_id = str(reset.json()["scenario_run_id"])

        # Goal lifecycle through the public API (the activation step the
        # scenario notes require before playback): compile -> create -> activate.
        compiled = await client.post("/v1/goals/compile", json={"source_text": goal_text})
        assert compiled.status_code == 200, compiled.text
        draft = compiled.json()
        assert "error" not in draft, draft
        created = await client.post("/v1/goals", json=draft)
        assert created.status_code == 201, created.text
        goal_id = str(created.json()["goal_id"])
        activated = await client.post(f"/v1/goals/{goal_id}/activate")
        assert activated.status_code == 200, activated.text
        activation_event_id = str(activated.json()["activation_event_id"])
        activation_snapshot = (
            await platform.store.get("business_snapshots", f"current_{STORE_ID}") or {}
        )

        # Test-only fake hook, applied after goal activation so queued planner
        # output belongs to the incident run rather than the activation run.
        for stage, outputs in (queued_stage_outputs or {}).items():
            inject = getattr(agents_app.state.model, "inject_response_text", None)
            if not callable(inject):
                raise TypeError("queued_stage_outputs requires the deterministic model double")
            for output in outputs:
                text = output if isinstance(output, str) else json.dumps(output, sort_keys=True)
                inject(stage, text)

        pending_extra = sorted(extra_events or [], key=entry_offset_seconds)
        extra_responses: list[dict[str, Any]] = []

        async def post_extra_due(limit: float | None) -> None:
            while pending_extra and (
                limit is None or entry_offset_seconds(pending_extra[0]) <= limit
            ):
                extra = pending_extra.pop(0)
                occurred_at = business_day_open(ANCHOR) + timedelta(
                    seconds=entry_offset_seconds(extra)
                )
                await tasks.deliver_due(occurred_at)
                clock.advance_to(occurred_at)
                payload = {"occurred_at": occurred_at.isoformat(), **dict(extra["payload"])}
                posted = await client.post(str(extra["endpoint"]), json=payload)
                assert posted.status_code in (200, 201), (
                    f"{scenario_id} extra event failed: {posted.text}"
                )
                extra_responses.append(posted.json())

        # Timeline playback through the engine's own step control, on virtual
        # time: deliver due deferred tasks, advance the clock, step one entry.
        # Offsets count from the day's opening, exactly where the engine anchors
        # the run (business_clock.business_day_open), so the driver's clock and
        # the engine's business time never drift apart.
        for entry in definition.get("timeline") or []:
            offset = entry_offset_seconds(entry)
            await post_extra_due(offset)
            target = business_day_open(ANCHOR) + timedelta(seconds=offset)
            await tasks.deliver_due(target)
            clock.advance_to(target)
            stepped = await client.post(f"/v1/scenarios/{scenario_id}/step")
            assert stepped.status_code == 200, (
                f"{scenario_id} step failed: {stepped.text}"
            )
        await post_extra_due(None)

        # Flush every remaining deferred task (verification chains included).
        await tasks.deliver_due(None)

        run_response = await client.get(f"/v1/scenarios/runs/{run_id}")
        assert run_response.status_code == 200, run_response.text
        run_doc = run_response.json()

        docs = {
            name: await platform.store.query(name)
            for name in sorted(getattr(platform.store, "_collections", {}))
        }

        goal = await platform.store.get("goals", goal_id) or {}
        result = ScenarioResult(
            scenario_id=scenario_id,
            definition=definition,
            platform=platform,
            settings=settings,
            transport=transport,
            tasks=tasks,
            commerce_app=commerce_app,
            goal_id=goal_id,
            goal=goal,
            activation_event_id=activation_event_id,
            activation_snapshot=activation_snapshot,
            run_doc=run_doc,
            docs=docs,
            extra_event_responses=extra_responses,
        )

        # Console read models (PRD 22.3 / 24.7): the full business trace of
        # every incident, the dashboard, and the goal cost roll-up.
        for incident in result.incidents:
            incident_id = str(incident["incident_id"])
            trace = await client.get(f"/v1/incidents/{incident_id}/trace")
            assert trace.status_code == 200, trace.text
            result.traces[incident_id] = trace.json()
        dashboard = await client.get("/v1/dashboard")
        assert dashboard.status_code == 200, dashboard.text
        result.dashboard = dashboard.json()
        costs = await client.get(f"/v1/goals/{goal_id}/costs")
        assert costs.status_code == 200, costs.text
        result.costs = costs.json()
        goal_summary = await client.get(f"/v1/goals/{goal_id}/summary")
        assert goal_summary.status_code == 200, goal_summary.text
        result.summary = goal_summary.json()
        # The summary route is the one console read that WRITES (its own
        # projection doc); the docs snapshot above predates it.
        result.docs["goal_summaries"] = await platform.store.query("goal_summaries")
        decisions = await client.get("/v1/decisions")
        assert decisions.status_code == 200, decisions.text
        decision_summaries = decisions.json()["decisions"]
        assert all(
            "technical_evidence" not in summary for summary in decision_summaries
        ), "the decision inbox must stay lightweight"
        result.decisions = []
        for summary in decision_summaries:
            detail = await client.get(
                f"/v1/decisions/{summary['decision_id']}"
            )
            assert detail.status_code == 200, detail.text
            story = detail.json()
            assert story["decision_id"] == summary["decision_id"]
            assert story["headline"] == summary["headline"]
            assert "technical_evidence" in story
            result.decisions.append(story)
        operating_summary = await client.get("/v1/operating-summary")
        assert operating_summary.status_code == 200, operating_summary.text
        result.operating_summary = operating_summary.json()

    return result
