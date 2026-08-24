"""Application factory: lifespan observability bootstrap and platform injection."""

from margvia_commerce.app import create_app
from margvia_platform.settings import Settings


class RecordingShopifyClient:
    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


def shopify_settings() -> Settings:
    return Settings(
        _env_file=None,
        shopify_enabled=True,
        shopify_shop_domain="demo.myshopify.com",
        shopify_admin_token="test-token",
        shopify_webhook_secret="test-secret",
        shopify_location_id="gid://shopify/Location/42",
    )


async def test_lifespan_bootstraps_observability_without_breaking_business(app):
    # Telemetry mode "off" + JSON logging setup must never raise (PRD 26:
    # observability failures cannot affect business behavior).
    async with app.router.lifespan_context(app):
        assert app.state.platform is not None


async def test_create_app_uses_injected_platform(platform):
    application = create_app(platform)
    assert application.state.platform is platform
    assert application.state.gateway is not None
    assert application.state.event_service is not None
    assert application.state.goal_service is not None
    assert application.state.scenario_engine is not None


def test_module_level_app_exists_for_uvicorn():
    from margvia_commerce.app import app as module_app

    assert module_app.title == "Margvia Commerce API"


async def test_lifespan_closes_owned_but_preserves_injected_shopify_client(
    platform, monkeypatch
):
    platform.settings = shopify_settings()
    recorded = RecordingShopifyClient()
    monkeypatch.setattr(
        "margvia_platform.shopify.client.ShopifyClient",
        lambda domain, token: recorded,
    )
    application = create_app(platform)

    async with application.router.lifespan_context(application):
        assert application.state.shopify_client is recorded
        assert recorded.closed is False

    assert recorded.closed is True

    injected = RecordingShopifyClient()
    application = create_app(platform)
    application.state.shopify_client = injected

    async with application.router.lifespan_context(application):
        assert application.state.shopify_client is injected

    assert injected.closed is False
