"""Model backends: deterministic FakeGeminiLlm (local) and the Vertex model string."""

from .factory import get_model
from .fake import FakeGeminiLlm

__all__ = ["FakeGeminiLlm", "get_model"]
