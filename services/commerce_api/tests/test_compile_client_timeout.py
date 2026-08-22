"""The goal-compile proxy's default HTTP client must tolerate real-model latency.

With ``MARGVIA_MODEL_BACKEND=litellm`` a compile takes ~9s (LLM round trip);
httpx's 5s default read timeout turned every real compile into
``AGENT_RUNTIME_UNAVAILABLE`` even though the runtime was healthy.
"""

import asyncio

from margvia_commerce.app import default_compile_client


def test_default_compile_client_read_timeout_covers_llm_latency() -> None:
    async def check() -> None:
        async with default_compile_client() as client:
            assert client.timeout.read >= 30
            # Connect stays snappy so a genuinely down runtime still fails fast.
            assert client.timeout.connect is not None
            assert client.timeout.connect <= 10

    asyncio.run(check())
