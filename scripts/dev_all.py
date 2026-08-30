"""Run the full Margvia stack locally in ONE process.

Local infrastructure needs no GCP credentials; executable agent runs still
require the configured real model provider credential (LiteLLM by default).

All three services share a single in-memory platform (one store, one local bus,
one task queue), so cross-service state behaves exactly like Firestore would in
the deployed topology, while the local bus/task queue deliver over real HTTP to
the sibling servers on localhost.

Usage (from the repo root):
    uv run python scripts/dev_all.py

Then, in another terminal, the web app:
    pnpm --dir apps/web dev

Ports: commerce_api :8001, signal_worker :8002, agent_runtime :8003.
"""

from __future__ import annotations

import asyncio
import logging

import uvicorn
from margvia_platform.factory import build_platform
from margvia_platform.settings import Settings

logger = logging.getLogger("margvia.dev_all")


def _server(app, port: int) -> uvicorn.Server:
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="info", loop="asyncio")
    server = uvicorn.Server(config)
    # Multiple servers in one loop: only the process, not each server, owns signals.
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
    return server


async def main() -> None:
    settings = Settings()
    if settings.store != "memory":
        logger.warning(
            "dev_all shares one in-process platform; MARGVIA_STORE=%s will be honored "
            "but only 'memory' requires single-process mode.",
            settings.store,
        )
    platform = build_platform(settings)

    from margvia_agents.app import create_app as create_agents_app
    from margvia_commerce.app import create_app as create_commerce_app
    from margvia_signals.app import create_app as create_signals_app

    servers = [
        _server(create_commerce_app(platform), 8001),
        _server(create_signals_app(platform), 8002),
        _server(create_agents_app(platform), 8003),
    ]
    print("Margvia local stack: commerce_api :8001 | signal_worker :8002 | agent_runtime :8003")
    print("Scenario Lab lives on the web app (:3000) or via POST /v1/scenarios/... on :8001")
    await asyncio.gather(*(s.serve() for s in servers))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nMargvia local stack stopped.")
