"""Margvia signal worker service (PRD sections 9.3-9.4, 12-14, 19.1).

Consumes raw commerce events (Pub/Sub push envelope), maintains the
deterministic ``BusinessSnapshot`` aggregates transactionally, runs the seven
detectors and the daily-review gate, persists every ``DetectorRun``, manages
incident open/update with deduplication and cooldowns, and publishes agent
triggers to the ``business-signals`` topic. Deliberately LLM-free: 1,000 raw
events produce zero model calls (PRD section 25 Monitoring).
"""

from margvia_signals.app import create_app
from margvia_signals.ingest import IngestResult, handle

__all__ = ["IngestResult", "create_app", "handle"]
