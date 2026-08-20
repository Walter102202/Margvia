"""Pub/Sub event bus adapter.

``google.cloud`` imports are lazy (constructor only, and only when no
publisher client is injected) so importing this module never pulls Google
Cloud libraries.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from ..settings import Settings

logger = logging.getLogger(__name__)


class PubSubEventBus:
    """EventBus port backed by ``google.cloud.pubsub_v1.PublisherClient``.

    Payloads are published as compact JSON bytes with the causal/trace
    attributes as Pub/Sub message attributes (PRD section 19.6).

    Publish failures are logged and swallowed, exactly like
    :class:`margvia_platform.local.bus.LocalEventBus`: the ``EventBus`` port
    contract is that publishers are decoupled from delivery, so a bus outage
    must never propagate into the caller's business transaction.
    """

    def __init__(self, settings: Settings, *, publisher: Any | None = None) -> None:
        if settings.google_cloud_project is None:
            raise ValueError("google_cloud_project is required for the Pub/Sub event bus")
        if publisher is None:
            from google.cloud import pubsub_v1  # lazy: GCP mode only

            publisher = pubsub_v1.PublisherClient()
        self._publisher = publisher
        self._project: str = settings.google_cloud_project

    async def publish(self, topic: str, payload: dict, attributes: dict[str, str]) -> None:
        try:
            topic_path = self._publisher.topic_path(self._project, topic)
            data = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
            future = self._publisher.publish(topic_path, data, **attributes)
            # The publisher returns a concurrent future; resolve it off the event loop.
            await asyncio.to_thread(future.result)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Publishers never see delivery failures (Pub/Sub decoupling).
            logger.exception("pubsub: publish to topic %r failed", topic)
