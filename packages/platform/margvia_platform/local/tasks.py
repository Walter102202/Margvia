"""Local deferred-task adapter (Cloud Tasks-equivalent for local mode).

Each enqueued task becomes an ``asyncio.Task`` that sleeps
``delay_seconds / settings.time_scale`` and then POSTs the payload to the
target URL. A registry of pending tasks lets tests flush deliveries with
``await queue.drain()``. Delivery failures are logged, never raised.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from uuid import uuid4

import httpx

from ..settings import Settings
from ._http import LOCAL_DELIVERY_TIMEOUT

logger = logging.getLogger(__name__)


def _default_client_factory() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=LOCAL_DELIVERY_TIMEOUT)


class LocalTaskQueue:
    """In-process task queue honoring the Scenario Lab ``time_scale``."""

    def __init__(
        self,
        settings: Settings,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._client_factory = http_client_factory or _default_client_factory
        self._pending: dict[str, asyncio.Task[None]] = {}
        self._enqueued_names: set[str] = set()

    @property
    def pending(self) -> dict[str, asyncio.Task[None]]:
        """Snapshot of the not-yet-finished task registry."""
        return dict(self._pending)

    def _scaled_delay(self, delay_seconds: float) -> float:
        """Divide the requested delay by ``settings.time_scale`` (>1 accelerates)."""
        scale = self._settings.time_scale
        if scale <= 0:
            return 0.0
        return max(delay_seconds, 0.0) / scale

    async def enqueue(
        self,
        queue: str,
        target_url: str,
        payload: dict,
        delay_seconds: float,
        headers: dict[str, str],
        task_name: str | None = None,
    ) -> str:
        task_id = task_name or f"task_{uuid4().hex[:12]}"
        if task_name is not None and task_name in self._enqueued_names:
            return task_id
        if task_name is not None:
            self._enqueued_names.add(task_name)
        delay = self._scaled_delay(delay_seconds)
        task = asyncio.create_task(
            self._deliver(task_id, queue, target_url, payload, delay, dict(headers)),
            name=f"margvia-local-task-{queue}-{task_id}",
        )
        self._pending[task_id] = task
        task.add_done_callback(lambda _t, task_id=task_id: self._pending.pop(task_id, None))
        return task_id

    async def _deliver(
        self,
        task_id: str,
        queue: str,
        target_url: str,
        payload: dict,
        delay: float,
        headers: dict[str, str],
    ) -> None:
        try:
            if delay > 0:
                await asyncio.sleep(delay)
            merged_headers = {"X-Margvia-Internal": self._settings.internal_token, **headers}
            async with self._client_factory() as client:
                response = await client.post(target_url, json=payload, headers=merged_headers)
            if response.status_code >= 400:
                logger.error(
                    "local tasks: task %s (queue %r) to %s failed with HTTP %d",
                    task_id,
                    queue,
                    target_url,
                    response.status_code,
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "local tasks: task %s (queue %r) to %s failed", task_id, queue, target_url
            )

    async def drain(self) -> None:
        """Await every pending task, including tasks enqueued while draining."""
        while self._pending:
            tasks = list(self._pending.values())
            await asyncio.gather(*tasks, return_exceptions=True)
