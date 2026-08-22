"""Goal lifecycle: compile proxy, deterministic validation and state transitions.

PRD sections 9.1, 10, 21, 25 ("Goal management"):

- ``compile`` proxies to agent_runtime ``POST /internal/compile`` (build plan
  WF3 addendum item 5) and returns the draft contract or ``UNSUPPORTED_GOAL``.
  In gcp mode the call additionally carries a Google ID token, because the
  agent runtime's Cloud Run ingress is IAM-gated (see ``..idtoken``).
- ``create`` runs the deterministic PRD 10.3 validator; contracts are stored
  as ``draft`` — no autonomous action can occur before explicit confirmation.
- ``activate`` enforces the single-active-goal rule, re-validates, persists the
  transition and emits the ``goal.activated`` root event on the commerce bus.
- ``pause``/``resume``/``cancel`` implement the PRD 22.1 controls; pausing
  prevents new plans but never corrupts existing verification records (the
  goal document only changes its ``status`` field).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import httpx
from margvia_domain.business_clock import business_now
from margvia_domain.goal import GoalContract, GoalValidationError, validate_contract
from margvia_domain.ids import new_id
from margvia_events.factory import new_root_event
from margvia_obs import bind_log_context, business_span
from margvia_platform.ports import Platform

from ..idtoken import (
    GoogleIdTokenProvider,
    IdTokenUnavailableError,
    internal_call_headers,
)
from .event_service import PRODUCER_SERVICE, persist_and_publish

logger = logging.getLogger(__name__)

GOALS = "goals"

ACTIVATABLE_FROM = {"draft"}
CANCELLABLE_FROM = {"draft", "active", "paused"}


class GoalNotFoundError(Exception):
    """No goal document with the requested id."""


class GoalStateError(Exception):
    """The requested lifecycle transition is not legal from the current status."""


class GoalValidationFailure(Exception):
    """The contract failed the deterministic PRD 10.3 validator."""

    def __init__(self, errors: list[GoalValidationError]) -> None:
        super().__init__("; ".join(f"{e.code}: {e.message}" for e in errors))
        self.errors = errors


class GoalService:
    """Owns the ``goals`` collection and the goal lifecycle events."""

    def __init__(
        self,
        platform: Platform,
        producer_version: str,
        http_client_factory: Callable[[], httpx.AsyncClient],
        id_token_provider: GoogleIdTokenProvider | None = None,
    ) -> None:
        self._platform = platform
        self._store = platform.store
        self._settings = platform.settings
        self._clock = platform.clock
        self._producer_version = producer_version
        self._client_factory = http_client_factory
        # Inert in local mode; only the gcp branch of the compile proxy uses it.
        self._id_tokens = id_token_provider or GoogleIdTokenProvider()

    # -- compile proxy (WF3 addendum item 5) --------------------------------

    async def compile(self, compile_request: dict[str, Any]) -> tuple[int, dict]:
        """Proxy the natural-language objective to the agent runtime's compiler.

        Returns ``(status_code, body)`` verbatim from
        ``POST {agent_runtime_url}/internal/compile``; an unreachable runtime
        yields ``(502, {"error": "AGENT_RUNTIME_UNAVAILABLE", ...})``.

        In gcp mode the request also carries a Google ID token whose audience
        is the agent runtime's base URL (its Cloud Run ingress is IAM-gated).
        A token that cannot be minted yields
        ``(503, {"error": "AGENT_RUNTIME_AUTH_UNAVAILABLE", ...})`` — never an
        unhandled exception. Local mode is unaffected: the shared internal
        token remains the only credential.
        """
        base_url = self._settings.agent_runtime_url.rstrip("/")
        url = base_url + "/internal/compile"
        try:
            headers = await internal_call_headers(
                self._settings, audience=base_url, provider=self._id_tokens
            )
        except IdTokenUnavailableError as exc:
            logger.error("goal compile proxy could not authenticate to %s: %s", url, exc)
            return 503, {
                "error": "AGENT_RUNTIME_AUTH_UNAVAILABLE",
                "explanation": (
                    "could not obtain a Google identity token for the agent runtime "
                    f"at {base_url}"
                ),
            }
        body = {**compile_request, "store_id": self._settings.store_id}
        try:
            async with self._client_factory() as client:
                response = await client.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            logger.error("goal compile proxy to %s failed: %s", url, exc)
            return 502, {
                "error": "AGENT_RUNTIME_UNAVAILABLE",
                "explanation": f"agent runtime at {url} is unreachable",
            }
        try:
            payload = response.json()
        except ValueError:
            payload = {"error": "INVALID_COMPILER_RESPONSE", "explanation": response.text}
        return response.status_code, payload

    # -- CRUD / lifecycle ----------------------------------------------------

    async def create(self, contract: dict[str, Any]) -> dict:
        """Validate and persist a draft contract (PRD 10.3; status forced to draft)."""
        data = dict(contract)
        data.setdefault("goal_id", new_id("goal"))
        data.setdefault("store_id", self._settings.store_id)
        data["status"] = "draft"
        data.setdefault("version", 1)
        data.setdefault("autonomy_mode", "autonomous_within_policy")
        errors = validate_contract(data)
        if errors:
            raise GoalValidationFailure(errors)
        model = GoalContract.model_validate(data)
        doc = model.model_dump(mode="json")
        await self._store.put(GOALS, model.goal_id, doc)
        bind_log_context(goal_id=model.goal_id, store_id=self._settings.store_id)
        return await self._get_or_raise(model.goal_id)

    async def activate(self, goal_id: str) -> dict:
        """Confirm a draft: single active goal, re-validate, emit ``goal.activated``."""
        with business_span(
            "goal.activate", {"goal_id": goal_id, "store_id": self._settings.store_id}
        ):
            goal = await self._get_or_raise(goal_id)
            if goal.get("status") not in ACTIVATABLE_FROM:
                raise GoalStateError(
                    f"goal {goal_id} is {goal.get('status')!r}; only a draft can be activated"
                )
            active = await self._active_goals(exclude=goal_id)
            if active:
                raise GoalStateError(
                    f"goal {active[0]['goal_id']} is already active; only one goal "
                    "may be active (PRD 10.1)"
                )
            errors = validate_contract(goal)
            if errors:
                raise GoalValidationFailure(errors)
            now = self._clock.now()
            await self._store.patch(
                GOALS,
                goal_id,
                {"status": "active", "activated_at": now.isoformat()},
                expected_version=int(goal["_version"]),
            )
            event = new_root_event(
                "goal.activated",
                self._settings.store_id,
                [goal_id],
                {"goal_id": goal_id, "source_text": goal.get("source_text", "")},
                source="merchant_console",
                producer_service=PRODUCER_SERVICE,
                producer_version=self._producer_version,
                # Business time: during a Scenario Lab run the activation joins
                # the virtual timeline (margvia_domain.business_clock).
                occurred_at=await business_now(
                    self._store, self._settings.store_id, now
                ),
            )
            bind_log_context(
                goal_id=goal_id,
                correlation_id=event.correlation_id,
                root_trigger_id=event.root_trigger_id,
            )
            await persist_and_publish(self._platform, event)
            stored = await self._get_or_raise(goal_id)
            stored["activation_event_id"] = event.event_id
            return stored

    async def pause(self, goal_id: str) -> dict:
        return await self._transition(goal_id, from_statuses={"active"}, to="paused")

    async def resume(self, goal_id: str) -> dict:
        goal = await self._get_or_raise(goal_id)
        if goal.get("status") != "paused":
            raise GoalStateError(
                f"goal {goal_id} is {goal.get('status')!r}; only a paused goal can resume"
            )
        active = await self._active_goals(exclude=goal_id)
        if active:
            raise GoalStateError(
                f"goal {active[0]['goal_id']} is already active; only one goal may be active"
            )
        return await self._transition(goal_id, from_statuses={"paused"}, to="active")

    async def cancel(self, goal_id: str) -> dict:
        return await self._transition(goal_id, from_statuses=CANCELLABLE_FROM, to="cancelled")

    async def current(self) -> dict | None:
        """The single active goal, else the most recently updated paused goal."""
        for status in ("active", "paused"):
            docs = await self._store.query(
                GOALS,
                [("store_id", "==", self._settings.store_id), ("status", "==", status)],
                order_by="_updated_at",
                descending=True,
                limit=1,
            )
            if docs:
                return docs[0]
        return None

    async def get(self, goal_id: str) -> dict:
        return await self._get_or_raise(goal_id)

    # -- helpers -------------------------------------------------------------

    async def _transition(
        self, goal_id: str, *, from_statuses: set[str], to: str
    ) -> dict:
        goal = await self._get_or_raise(goal_id)
        status = goal.get("status")
        if status not in from_statuses:
            raise GoalStateError(
                f"goal {goal_id} is {status!r}; cannot transition to {to!r} "
                f"(requires one of {sorted(from_statuses)})"
            )
        await self._store.patch(
            GOALS, goal_id, {"status": to}, expected_version=int(goal["_version"])
        )
        return await self._get_or_raise(goal_id)

    async def _get_or_raise(self, goal_id: str) -> dict:
        goal = await self._store.get(GOALS, goal_id)
        if goal is None:
            raise GoalNotFoundError(f"goal {goal_id!r} does not exist")
        return goal

    async def _active_goals(self, *, exclude: str | None = None) -> list[dict]:
        docs = await self._store.query(
            GOALS,
            [("store_id", "==", self._settings.store_id), ("status", "==", "active")],
        )
        return [doc for doc in docs if doc.get("goal_id") != exclude]
