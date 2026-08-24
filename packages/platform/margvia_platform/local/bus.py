"""Local HTTP-push event bus adapter (Pub/Sub-equivalent for local mode).

Publishing builds a Pub/Sub-push-compatible envelope and POSTs it to the
in-process subscriber for the topic. Exactly like Pub/Sub, the publisher is
decoupled from delivery: delivery failures are logged and never surface to
the publisher.
"""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import Callable

import httpx

from ..settings import Settings

logger = logging.getLogger(__name__)

EVENTS_PUSH_PATH = "/internal/events/push"
AGENT_RUNS_PUSH_PATH = "/internal/agent-runs/push"

#: How long a push delivery may take before the local bus gives up. On GCP the
#: same wait is the ``business-signals`` push subscription's
#: ``ack_deadline_seconds`` (infra/terraform/pubsub.tf), itself anchored to the
#: agent_runtime Cloud Run request timeout (infra/terraform/run.tf,
#: ``timeout = "300s"``) — the longest a healthy handler may take. The three
#: numbers must stay equal; ``test_local_bus.py`` reads both Terraform files and
#: fails if they drift.
#:
#: httpx defaults to 5s, below even the under-30s *target* for a bounded agent
#: run (PRD section 26, Performance). With a real model backend that made every
#: business-signals delivery abort client-side and log a failure while the
#: handler was in fact still running to completion.
DELIVERY_TIMEOUT_SECONDS = 300.0


def _default_client_factory() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=DELIVERY_TIMEOUT_SECONDS)


class LocalEventBus:
    """Delivers published messages to local subscribers over HTTP push.

    Delivery map (PRD section 19.3 topics):

    - ``commerce-events``    -> ``{signal_worker_url}/internal/events/push``
    - ``business-signals``   -> ``{agent_runtime_url}/internal/agent-runs/push``
    - ``agent-run-events``   -> no local subscriber; logged at DEBUG.
    """

    def __init__(
        self,
        settings: Settings,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._client_factory = http_client_factory or _default_client_factory
        self._delivery_map: dict[str, str | None] = {
            settings.topic_commerce_events: (
                settings.signal_worker_url.rstrip("/") + EVENTS_PUSH_PATH
            ),
            settings.topic_business_signals: (
                settings.agent_runtime_url.rstrip("/") + AGENT_RUNS_PUSH_PATH
            ),
            settings.topic_agent_run_events: None,
        }

    @staticmethod
    def build_envelope(payload: dict, attributes: dict[str, str]) -> dict:
        """Build a Pub/Sub-push-compatible envelope for ``payload``."""
        data = base64.b64encode(
            json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
        ).decode("ascii")
        return {
            "message": {"data": data, "attributes": dict(attributes)},
            "subscription": "local",
        }

    async def publish(self, topic: str, payload: dict, attributes: dict[str, str]) -> None:
        envelope = self.build_envelope(payload, attributes)
        if topic not in self._delivery_map:
            logger.warning("local bus: unknown topic %r; message dropped", topic)
            return
        target_url = self._delivery_map[topic]
        if target_url is None:
            logger.debug(
                "local bus: no local subscriber for topic %r; attributes=%s",
                topic,
                envelope["message"]["attributes"],
            )
            return
        headers = {"X-Margvia-Internal": self._settings.internal_token}
        try:
            async with self._client_factory() as client:
                response = await client.post(target_url, json=envelope, headers=headers)
            if response.status_code >= 400:
                logger.error(
                    "local bus: delivery of topic %r to %s failed with HTTP %d",
                    topic,
                    target_url,
                    response.status_code,
                )
        except Exception:
            # Publishers never see delivery failures (Pub/Sub decoupling).
            logger.exception("local bus: delivery of topic %r to %s failed", topic, target_url)
