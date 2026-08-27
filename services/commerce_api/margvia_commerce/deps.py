"""Typed accessors for application state shared across routes.

``create_app`` wires one :class:`margvia_platform.Platform`, one
:class:`margvia_tools.ToolGateway` and the domain services onto
``app.state``; routes reach them through these dependencies so tests can
inject an in-memory platform (build plan, Task 3.1).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import Request
from margvia_platform.ports import Platform
from margvia_tools.executor import ToolGateway

if TYPE_CHECKING:
    from .domain.event_service import EventService
    from .domain.goal_amendment_service import GoalAmendmentService
    from .domain.goal_service import GoalService
    from .domain.intervention_service import InterventionService
    from .domain.sandbox_service import SandboxService
    from .domain.scenario_engine import ScenarioEngine
    from .domain.storefront_purchase_service import StorefrontPurchaseService


def get_platform(request: Request) -> Platform:
    return request.app.state.platform


def get_gateway(request: Request) -> ToolGateway:
    return request.app.state.gateway


def get_event_service(request: Request) -> EventService:
    return request.app.state.event_service


def get_goal_service(request: Request) -> GoalService:
    return request.app.state.goal_service


def get_goal_amendment_service(request: Request) -> GoalAmendmentService:
    return request.app.state.goal_amendment_service


def get_intervention_service(request: Request) -> InterventionService:
    return request.app.state.intervention_service


def get_scenario_engine(request: Request) -> ScenarioEngine:
    return request.app.state.scenario_engine


def get_sandbox_service(request: Request) -> SandboxService:
    return request.app.state.sandbox_service


def get_storefront_purchase_service(request: Request) -> StorefrontPurchaseService:
    return request.app.state.storefront_purchase_service
