"""Margvia tool gateway: typed, audited, reversible commerce mutations (PRD section 17).

Gemini never writes state directly — every change flows through
:class:`margvia_tools.executor.ToolGateway`, which validates typed parameters,
checks preconditions, captures before/after state, writes the immutable action
ledger, emits causally-linked child events and keeps a rollback payload per
successful action.
"""

from .catalog import TOOL_CATALOG, ToolSpec, get_tool
from .compensation import (
    AT_ROLLBACK_TIME,
    build_rollback_payload,
    compensation_idempotency_key,
    restore_operation,
    rollback_idempotency_key,
    strip_meta,
)
from .executor import (
    ACTIONS_COLLECTION,
    COMPENSATION_ACTOR,
    ERROR_INVALID_PARAMETERS,
    ERROR_PRECONDITION_FAILED,
    ERROR_TOOL_EXECUTION,
    ERROR_UNKNOWN_TOOL,
    ERROR_VERSION_CONFLICT,
    EVENTS_COLLECTION,
    PlanExecutionContext,
    PlanExecutionResult,
    ToolCallRequest,
    ToolCallResult,
    ToolGateway,
)
from .params import (
    PARAM_MODELS,
    CreateBundleParams,
    CreateCampaignParams,
    PauseBundleParams,
    PauseCampaignParams,
    ReorderStorefrontParams,
    ReplaceBundleProductParams,
    RollbackActionParams,
    SetFeaturedProductParams,
    ToolParams,
    UpdateCheckoutMessageParams,
    UpdateFreeShippingThresholdParams,
    UpdateProductDiscountParams,
    UpdateProductPriceParams,
)
from .tools.common import ApplyInput, ApplyOutput, EventDraft, PreconditionError

__all__ = [
    "ACTIONS_COLLECTION",
    "AT_ROLLBACK_TIME",
    "COMPENSATION_ACTOR",
    "ERROR_INVALID_PARAMETERS",
    "ERROR_PRECONDITION_FAILED",
    "ERROR_TOOL_EXECUTION",
    "ERROR_UNKNOWN_TOOL",
    "ERROR_VERSION_CONFLICT",
    "EVENTS_COLLECTION",
    "PARAM_MODELS",
    "TOOL_CATALOG",
    "ApplyInput",
    "ApplyOutput",
    "CreateBundleParams",
    "CreateCampaignParams",
    "EventDraft",
    "PauseBundleParams",
    "PauseCampaignParams",
    "PlanExecutionContext",
    "PlanExecutionResult",
    "PreconditionError",
    "ReorderStorefrontParams",
    "ReplaceBundleProductParams",
    "RollbackActionParams",
    "SetFeaturedProductParams",
    "ToolCallRequest",
    "ToolCallResult",
    "ToolGateway",
    "ToolParams",
    "ToolSpec",
    "UpdateCheckoutMessageParams",
    "UpdateFreeShippingThresholdParams",
    "UpdateProductDiscountParams",
    "UpdateProductPriceParams",
    "build_rollback_payload",
    "compensation_idempotency_key",
    "get_tool",
    "restore_operation",
    "rollback_idempotency_key",
    "strip_meta",
]
