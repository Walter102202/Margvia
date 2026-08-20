"""Local mode must never import google.cloud modules (lazy GCP imports).

Runs a fresh interpreter that imports margvia_platform, builds a fully local
platform, exercises every local adapter, and then asserts no ``google``
module landed in ``sys.modules``.
"""

import subprocess
import sys

SCRIPT = """
import asyncio
import sys

import margvia_platform
from margvia_platform import Settings, build_platform

settings = Settings(
    _env_file=None,
    mode="local",
    store="memory",
    bus="local",
    tasks="local",
)
platform = build_platform(settings)


async def exercise() -> None:
    await platform.store.put("stores", "demo_store", {"store_id": "demo_store"})
    assert (await platform.store.get("stores", "demo_store"))["_version"] == 1
    # No local subscriber for this topic: logged at DEBUG, no HTTP call.
    await platform.bus.publish(
        "agent-run-events",
        {"run": 1},
        {"correlation_id": "corr_1", "root_trigger_id": "evt_1", "event_type": "run.completed"},
    )
    # Dead target URL: delivery failure is logged, never raised.
    await platform.tasks.enqueue("retry-tasks", "http://127.0.0.1:9/never", {}, 0.0, {})
    await platform.tasks.drain()
    assert platform.clock.now().tzinfo is not None


asyncio.run(exercise())

google_modules = sorted(
    name for name in sys.modules if name == "google" or name.startswith("google.")
)
assert not google_modules, f"google modules were imported in local mode: {google_modules}"
print("NO_GOOGLE_IMPORTS_OK")
"""


def test_local_mode_never_imports_google_cloud():
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
    assert "NO_GOOGLE_IMPORTS_OK" in result.stdout
