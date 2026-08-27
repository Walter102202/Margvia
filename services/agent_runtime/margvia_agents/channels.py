"""Outbound merchant-intervention channel port and Console adapter."""

from typing import Protocol

from margvia_domain import DomainModel, InterventionRequest


class ChannelDelivery(DomainModel):
    channel: str
    status: str
    external_ref: str | None = None


class MerchantInterventionChannel(Protocol):
    async def notify(self, request: InterventionRequest) -> ChannelDelivery: ...


class ConsoleThreadChannel:
    async def notify(self, request: InterventionRequest) -> ChannelDelivery:
        return ChannelDelivery(
            channel="console", status="AVAILABLE_IN_THREAD", external_ref=None
        )
