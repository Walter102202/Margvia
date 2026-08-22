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
            raise RuntimeError(
                "MARGVIA_MODEL_BACKEND=litellm requires OPENAI_API_KEY in the environment"
            )
        # Lazy: fake/vertex must never import litellm (mirrors the google.cloud rule).
        from .litellm_openai import MargviaLiteLlm

        return MargviaLiteLlm(model=settings.litellm_model)
    return PRIMARY_MODEL
