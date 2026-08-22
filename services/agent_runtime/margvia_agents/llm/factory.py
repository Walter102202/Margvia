"""Model backend selection (build plan locked contract).

``model_backend="fake"`` yields the deterministic :class:`FakeGeminiLlm`;
``"litellm"`` yields :class:`MargviaLiteLlm` over ``settings.litellm_model``
(OpenAI via LiteLLM, no GCP); any other backend yields the primary Vertex
model string ``gemini-3.7-flash`` (PRD section 8). Switching is a pure
configuration change: the ADK graph is identical, only the model swaps.
"""

import os
from typing import Final

from google.adk.models.base_llm import BaseLlm
from margvia_platform.settings import Settings

from .fake import FakeGeminiLlm

PRIMARY_MODEL: Final[str] = "gemini-3.7-flash"


def get_model(settings: Settings) -> BaseLlm | str:
    """Return the model for the configured backend (FakeGeminiLlm or model string)."""
    if settings.model_backend == "fake":
        return FakeGeminiLlm()
    if settings.model_backend == "litellm":
        if not os.environ.get("OPENAI_API_KEY"):
            # The key conventionally lives in .env (never committed), but LiteLLM
            # reads only the process environment — bridge exactly this one key
            # (same cwd convention as Settings' env_file=".env"). Loading the whole
            # file would let .env shadow real environment variables process-wide.
            from dotenv import dotenv_values

            key = dotenv_values(".env").get("OPENAI_API_KEY")
            if key:
                os.environ["OPENAI_API_KEY"] = key
            else:
                raise RuntimeError(
                    "MARGVIA_MODEL_BACKEND=litellm requires OPENAI_API_KEY "
                    "(environment or .env)"
                )
        # Lazy: fake/vertex must never import litellm (mirrors the google.cloud rule).
        from .litellm_openai import MargviaLiteLlm

        # OpenAI reasoning models reject temperature!=1 (400). drop_params strips
        # registry-known unsupported params, but litellm's registry does not know
        # post-release ids, so temperature is dropped explicitly on top.
        return MargviaLiteLlm(
            model=settings.litellm_model,
            drop_params=True,
            additional_drop_params=["temperature"],
        )
    return PRIMARY_MODEL
