"""Cloud Tasks queue adapter.

``google.cloud`` imports are lazy (inside the constructor and ``enqueue``)
so importing this module never pulls Google Cloud libraries.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from ..ports import Clock
from ..settings import Settings


class CloudTasksQueue:
    """TaskQueue port backed by ``google.cloud.tasks_v2.CloudTasksAsyncClient``.

    Creates HTTP tasks with an OIDC token whose audience is the target URL
    and a ``schedule_time`` of ``clock.now() + delay_seconds /
    settings.time_scale`` — the same Scenario Lab acceleration
    :class:`margvia_platform.local.tasks.LocalTaskQueue` applies, so a demo
    verification window (1-4 days) reaches its callback in both modes
    (PRD section 25 items 18-21).
    ``service_account_email`` (threaded from
    ``Settings.tasks_service_account_email`` by ``build_platform``) names the
    service account the OIDC token is minted for; the Cloud Tasks API requires
    it for HTTP-target OIDC on real GCP, and the enqueuing identity needs
    ``roles/iam.serviceAccountUser`` on it (granted by
    ``infra/terraform/iam.tf``). When it is ``None`` the ``oidc_token`` carries
    only the audience -- the unchanged pre-existing behavior.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        client: Any | None = None,
        clock: Clock | None = None,
        service_account_email: str | None = None,
    ) -> None:
        if settings.google_cloud_project is None:
            raise ValueError("google_cloud_project is required for the Cloud Tasks queue")
        if client is None:
            from google.cloud import tasks_v2  # lazy: GCP mode only

            client = tasks_v2.CloudTasksAsyncClient()
        self._client = client
        self._settings = settings
        if clock is None:
            from ..local.clock import SystemClock

            clock = SystemClock()
        self._clock: Clock = clock
        self._service_account_email = service_account_email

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
        from google.api_core.exceptions import AlreadyExists
        from google.cloud import tasks_v2  # lazy: GCP mode only

        parent = self._client.queue_path(
            self._settings.google_cloud_project,
            self._settings.google_cloud_location,
            queue,
        )
        oidc_token: dict[str, str] = {"audience": target_url}
        if self._service_account_email is not None:
            oidc_token["service_account_email"] = self._service_account_email
        task: dict[str, Any] = {
            "http_request": {
                "http_method": tasks_v2.HttpMethod.POST,
                "url": target_url,
                "headers": {"Content-Type": "application/json", **headers},
                "body": json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8"),
                "oidc_token": oidc_token,
            },
            "schedule_time": self._clock.now()
            + timedelta(seconds=self._scaled_delay(delay_seconds)),
        }
        if task_name is not None:
            task["name"] = f"{parent}/tasks/{task_name}"
        try:
            response = await self._client.create_task(request={"parent": parent, "task": task})
        except AlreadyExists:
            if task_name is None:
                raise
            return str(task["name"])
        return str(response.name)
