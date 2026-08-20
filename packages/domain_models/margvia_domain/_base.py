"""Shared base model and cross-cutting value objects for Margvia domain models.

Every domain model forbids unknown fields (``extra="forbid"``) so that persisted
documents and LLM-produced payloads are validated strictly against the PRD schemas.
``protected_namespaces`` is cleared because the PRD mandates field names such as
``model_version`` and ``model_call_count`` (PRD section 24.5 / 24.6).
"""

from pydantic import BaseModel, ConfigDict


class DomainModel(BaseModel):
    """Base class for all Margvia domain models (strict, PRD-exact field sets)."""

    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class CausationRef(DomainModel):
    """Direct parent artifact reference: ``{artifact_type, artifact_id}`` (PRD section 12.3)."""

    artifact_type: str
    artifact_id: str
