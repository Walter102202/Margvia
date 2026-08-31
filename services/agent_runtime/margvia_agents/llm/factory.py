"""Real model selection for executable runtimes.

``"litellm"`` yields :class:`MargviaLiteLlm` over ``settings.litellm_model``
(OpenAI via LiteLLM, no GCP); ``"vertex"`` yields the primary Vertex model
``gemini-3.7-flash`` through Margvia's schema-compatible Gemini adapter.
Deterministic CI/evals construct their test model directly and never enter
this factory.
"""

import os
from typing import Final

from google.adk.models.base_llm import BaseLlm
from margvia_platform.settings import Settings

PRIMARY_MODEL: Final[str] = "gemini-3.7-flash"


def _validate_vertex_startup(settings: Settings) -> str:
    """Fail before health checks pass when Vertex cannot authenticate."""
    if os.environ.get("GOOGLE_GENAI_USE_VERTEXAI") != "1":
        raise RuntimeError(
            "MARGVIA_MODEL_BACKEND=vertex requires GOOGLE_GENAI_USE_VERTEXAI=1"
        )
    project = os.environ.get("GOOGLE_CLOUD_PROJECT") or settings.google_cloud_project
    if not project:
        raise RuntimeError(
            "MARGVIA_MODEL_BACKEND=vertex requires GOOGLE_CLOUD_PROJECT "
            "or MARGVIA_GOOGLE_CLOUD_PROJECT"
        )
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", project)
    try:
        import google.auth
        from google.auth.exceptions import DefaultCredentialsError

        google.auth.default()
    except DefaultCredentialsError as exc:
        raise RuntimeError(
            "MARGVIA_MODEL_BACKEND=vertex requires Application Default Credentials"
        ) from exc
    return project


def get_model(settings: Settings) -> BaseLlm | str:
    """Return the real model selected for this executable runtime."""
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
        # Lazy: Vertex startup must never import LiteLLM (mirrors the google.cloud rule).
        from .litellm_openai import MargviaLiteLlm

        # OpenAI reasoning models reject temperature!=1 (400). drop_params strips
        # registry-known unsupported params, but litellm's registry does not know
        # post-release ids, so temperature is dropped explicitly on top.
        return MargviaLiteLlm(
            model=settings.litellm_model,
            drop_params=True,
            additional_drop_params=["temperature"],
        )
    project = _validate_vertex_startup(settings)
    from .vertex_gemini import MargviaVertexLlm

    return MargviaVertexLlm(
        model=PRIMARY_MODEL,
        client_kwargs={
            "vertexai": True,
            "project": project,
            "location": settings.vertex_model_location,
        },
    )
