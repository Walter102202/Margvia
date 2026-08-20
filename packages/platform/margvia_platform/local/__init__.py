"""Local (in-process) adapters for the Margvia platform ports."""

from .bus import LocalEventBus
from .clock import SystemClock
from .store import InMemoryDocumentStore
from .tasks import LocalTaskQueue

__all__ = ["InMemoryDocumentStore", "LocalEventBus", "LocalTaskQueue", "SystemClock"]
