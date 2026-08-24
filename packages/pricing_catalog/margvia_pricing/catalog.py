"""Versioned model pricing catalog (PRD §20 ``pricing_catalog`` collection, §24.7).

The catalog holds one :class:`PricingVersion` per document. Each version applies to
every model matching its ``model_pattern`` (``fnmatch`` glob) from ``effective_from``
onward, until a later matching version takes effect. Prices are Decimal end-to-end;
the shipped seed data carries the providers' real list prices, with source URLs and
the retrieval date recorded in the catalog ``note``.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from fnmatch import fnmatchcase
from importlib import resources

from pydantic import BaseModel, ConfigDict, Field, field_validator

_DEFAULT_DATA_PACKAGE = "margvia_pricing"
_DEFAULT_DATA_FILE = ("data", "pricing_v1.json")


class NoPricingError(LookupError):
    """No pricing version covers the given model at the given point in time."""


class UsdPer1M(BaseModel):
    """USD price per one million tokens for each billable usage category."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt: Decimal = Field(ge=0)
    candidate: Decimal = Field(ge=0)
    cached_content: Decimal = Field(ge=0)
    tool_use_prompt: Decimal = Field(ge=0)
    thought: Decimal = Field(ge=0)


class PricingVersion(BaseModel):
    """One versioned pricing entry with an effective date and a model glob pattern."""

    model_config = ConfigDict(extra="forbid", frozen=True, protected_namespaces=())

    pricing_version_id: str
    model_pattern: str
    effective_from: datetime
    usd_per_1m: UsdPer1M

    @field_validator("effective_from")
    @classmethod
    def _normalize_utc(cls, value: datetime) -> datetime:
        """Normalize to timezone-aware UTC; naive datetimes are assumed UTC."""
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def matches(self, model: str) -> bool:
        """Case-sensitive fnmatch of the model string against ``model_pattern``."""
        return fnmatchcase(model, self.model_pattern)


class _CatalogFile(BaseModel):
    """On-disk schema of a pricing catalog JSON file."""

    model_config = ConfigDict(extra="forbid")

    catalog_id: str
    note: str = ""
    versions: list[PricingVersion]


def _as_utc(at: datetime) -> datetime:
    """Interpret naive datetimes as UTC (deterministic — never the system zone)."""
    if at.tzinfo is None:
        return at.replace(tzinfo=UTC)
    return at.astimezone(UTC)


class PricingCatalog:
    """In-memory pricing catalog that resolves model prices by effective date."""

    def __init__(
        self,
        versions: Sequence[PricingVersion],
        *,
        catalog_id: str = "custom",
        note: str = "",
    ) -> None:
        # Ascending, deterministic order: latest effective version is last.
        self._versions: tuple[PricingVersion, ...] = tuple(
            sorted(versions, key=lambda v: (v.effective_from, v.pricing_version_id))
        )
        self.catalog_id = catalog_id
        self.note = note

    @property
    def versions(self) -> tuple[PricingVersion, ...]:
        """All versions, ordered by (effective_from, pricing_version_id) ascending."""
        return self._versions

    @classmethod
    def from_json(cls, text: str) -> PricingCatalog:
        """Build a catalog from a JSON document matching the catalog file schema."""
        raw = _CatalogFile.model_validate(json.loads(text))
        return cls(raw.versions, catalog_id=raw.catalog_id, note=raw.note)

    @classmethod
    def load_default(cls) -> PricingCatalog:
        """Load the seeded demo catalog shipped inside the package via importlib.resources."""
        text = (
            resources.files(_DEFAULT_DATA_PACKAGE)
            .joinpath(*_DEFAULT_DATA_FILE)
            .read_text(encoding="utf-8")
        )
        return cls.from_json(text)

    def resolve(self, model: str, at: datetime) -> PricingVersion:
        """Return the version with the latest ``effective_from <= at`` matching ``model``.

        Raises:
            NoPricingError: if no version matches the model pattern, or every
                matching version becomes effective only after ``at``.
        """
        at_utc = _as_utc(at)
        candidates = [
            version
            for version in self._versions
            if version.matches(model) and version.effective_from <= at_utc
        ]
        if not candidates:
            raise NoPricingError(
                f"no pricing version for model {model!r} effective at {at_utc.isoformat()}"
            )
        return candidates[-1]
