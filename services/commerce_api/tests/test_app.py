"""Application factory: lifespan observability bootstrap and platform injection."""

from margvia_commerce.app import create_app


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
