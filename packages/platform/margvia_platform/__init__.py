"""Margvia platform: settings, typed ports and the adapter factory.

Local adapters are the default; GCP adapters (Firestore, Pub/Sub, Cloud
Tasks) are selected purely via environment variables and imported lazily,
so local mode never imports ``google.cloud`` libraries.
"""

from .factory import build_platform
from .ports import (
    Clock,
    DocumentStore,
    EventBus,
    Platform,
    TaskQueue,
    Txn,
    VersionConflictError,
)
from .settings import Settings

__all__ = [
    "Clock",
    "DocumentStore",
    "EventBus",
    "Platform",
    "Settings",
    "TaskQueue",
    "Txn",
    "VersionConflictError",
    "build_platform",
]
