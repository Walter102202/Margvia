"""Margvia commerce API service (build plan Task 3.1).

Exposes the PRD section 21 surface: merchant goal lifecycle, dashboard,
incidents and their business traces, action detail/rollback, the commerce
event write path, the Scenario Lab and the internal tool-execution endpoints.
"""

from .app import create_app

__all__ = ["create_app"]
