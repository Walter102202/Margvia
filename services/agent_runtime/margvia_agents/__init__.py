"""Margvia agent_runtime: Google-ADK-based bounded agent workflows (build plan Task 3.3).

Public surface: :func:`create_app` (FastAPI factory), :class:`BoundedRunEngine`,
:class:`VerificationEngine`, the deterministic :class:`FakeGeminiLlm` backend
and the LLM stage specs under :mod:`margvia_agents.agents`.
"""

from .app import create_app
from .llm import FakeGeminiLlm, get_model
from .runner import BoundedRunEngine, TriggerPayload
from .verifier import VerificationEngine

__all__ = [
    "BoundedRunEngine",
    "FakeGeminiLlm",
    "TriggerPayload",
    "VerificationEngine",
    "create_app",
    "get_model",
]
