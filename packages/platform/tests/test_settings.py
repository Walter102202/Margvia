"""Tests for margvia_platform.settings.Settings."""

import pytest
from margvia_platform import Settings
from pydantic import ValidationError


def test_defaults_are_local_first():
    settings = Settings(_env_file=None)
    assert settings.mode == "local"
    assert settings.store == "memory"
    assert settings.bus == "local"
    assert settings.tasks == "local"
    assert settings.model_backend == "litellm"
    assert settings.agent_orchestrator == "legacy"
    assert settings.litellm_model == "openai/gpt-5.6-luna"
    assert settings.telemetry == "off"
    assert settings.time_scale == 1.0
    assert settings.store_id == "demo_store"
    assert settings.commerce_api_url == "http://localhost:8001"
    assert settings.signal_worker_url == "http://localhost:8002"
    assert settings.agent_runtime_url == "http://localhost:8003"
    assert settings.google_cloud_project is None
    assert settings.google_cloud_location == "us-central1"
    assert settings.vertex_model_location == "global"
    assert settings.topic_commerce_events == "commerce-events"
    assert settings.topic_business_signals == "business-signals"
    assert settings.topic_agent_run_events == "agent-run-events"
    assert settings.queue_verification == "verification-tasks"
    assert settings.queue_retry == "retry-tasks"
    assert settings.queue_merchant_instructions == "merchant-instruction-tasks"
    assert settings.tasks_service_account_email is None
    assert settings.internal_token == "local-dev-token"
    assert settings.operator_token is None
    assert settings.full_content_capture is False
    assert settings.shopify_enabled is False
    assert settings.shopify_authoritative is False
    assert settings.scheduler_service_account_email is None
    assert not hasattr(settings, "shopify_write_enabled")
    assert not hasattr(settings, "approval_required")
    assert settings.shopify_shop_domain is None
    assert settings.shopify_admin_token is None
    assert settings.shopify_webhook_secret is None
    assert settings.shopify_location_id is None


def test_env_prefix_margvia_overrides(monkeypatch):
    monkeypatch.setenv("MARGVIA_MODE", "gcp")
    monkeypatch.setenv("MARGVIA_STORE", "firestore")
    monkeypatch.setenv("MARGVIA_BUS", "pubsub")
    monkeypatch.setenv("MARGVIA_TASKS", "cloudtasks")
    monkeypatch.setenv("MARGVIA_TIME_SCALE", "25.5")
    monkeypatch.setenv("MARGVIA_GOOGLE_CLOUD_PROJECT", "margvia-demo")
    monkeypatch.setenv("MARGVIA_VERTEX_MODEL_LOCATION", "europe-west4")
    monkeypatch.setenv("MARGVIA_INTERNAL_TOKEN", "secret-token")
    monkeypatch.setenv("MARGVIA_OPERATOR_TOKEN", "operator-secret")
    monkeypatch.setenv("MARGVIA_SHOPIFY_AUTHORITATIVE", "true")
    monkeypatch.setenv(
        "MARGVIA_SCHEDULER_SERVICE_ACCOUNT_EMAIL",
        "margvia-scheduler@margvia-demo.iam.gserviceaccount.com",
    )
    monkeypatch.setenv(
        "MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL",
        "margvia-agent-runtime@margvia-demo.iam.gserviceaccount.com",
    )
    settings = Settings(_env_file=None)
    assert settings.mode == "gcp"
    assert settings.store == "firestore"
    assert settings.bus == "pubsub"
    assert settings.tasks == "cloudtasks"
    assert settings.time_scale == 25.5
    assert settings.google_cloud_project == "margvia-demo"
    assert settings.vertex_model_location == "europe-west4"
    assert settings.internal_token == "secret-token"
    assert settings.operator_token == "operator-secret"
    assert settings.shopify_authoritative is True
    assert settings.scheduler_service_account_email == (
        "margvia-scheduler@margvia-demo.iam.gserviceaccount.com"
    )
    assert settings.tasks_service_account_email == (
        "margvia-agent-runtime@margvia-demo.iam.gserviceaccount.com"
    )


def test_litellm_backend_literal_and_model_override(monkeypatch):
    monkeypatch.setenv("MARGVIA_MODEL_BACKEND", "litellm")
    monkeypatch.setenv("MARGVIA_LITELLM_MODEL", "openai/gpt-4.1-mini")
    settings = Settings(_env_file=None)
    assert settings.model_backend == "litellm"
    assert settings.litellm_model == "openai/gpt-4.1-mini"


def test_agent_orchestrator_env_selects_native_workflow(monkeypatch):
    """Removing the setting would silently send the submission back through
    the legacy Python choreography instead of the native ADK graph."""
    monkeypatch.setenv("MARGVIA_AGENT_ORCHESTRATOR", "workflow")

    assert Settings(_env_file=None).agent_orchestrator == "workflow"


def test_fake_is_not_a_runtime_model_backend():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, model_backend="fake")


def test_env_file_with_foreign_keys_is_tolerated(tmp_path):
    """Secrets for other tools (e.g. OPENAI_API_KEY for the litellm backend)
    live in the same .env; Settings must ignore them, not reject the file."""
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_API_KEY=sk-test-not-a-real-key\nMARGVIA_STORE_ID=env_store\n")
    settings = Settings(_env_file=str(env_file))
    assert settings.store_id == "env_store"


def test_unprefixed_env_vars_are_ignored(monkeypatch):
    monkeypatch.delenv("MARGVIA_MODE", raising=False)
    monkeypatch.setenv("MODE", "gcp")
    assert Settings(_env_file=None).mode == "local"


def test_invalid_literal_rejected():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, store="postgres")


def test_full_content_capture_forbidden_outside_local_mode():
    with pytest.raises(ValidationError, match="full_content_capture"):
        Settings(_env_file=None, mode="gcp", full_content_capture=True)


def test_full_content_capture_allowed_in_local_mode():
    settings = Settings(_env_file=None, mode="local", full_content_capture=True)
    assert settings.full_content_capture is True


def test_shared_settings_do_not_require_commerce_operator_token() -> None:
    assert Settings(_env_file=None, mode="local", operator_token=None).operator_token is None
    assert Settings(_env_file=None, mode="gcp", operator_token=None).operator_token is None


def test_shopify_enabled_requires_complete_connection():
    required = (
        "shopify_shop_domain",
        "shopify_admin_token",
        "shopify_webhook_secret",
        "shopify_location_id",
    )
    for missing in required:
        values = {
            "shopify_enabled": True,
            "shopify_shop_domain": "demo.myshopify.com",
            "shopify_admin_token": "test-token",
            "shopify_webhook_secret": "test-secret",
            "shopify_location_id": "gid://shopify/Location/42",
        }
        values[missing] = None
        with pytest.raises(ValidationError, match=missing):
            Settings(_env_file=None, **values)

    blank_domain = {
        "shopify_enabled": True,
        "shopify_shop_domain": "   ",
        "shopify_admin_token": "test-token",
        "shopify_webhook_secret": "test-secret",
        "shopify_location_id": "gid://shopify/Location/42",
    }
    with pytest.raises(ValidationError, match="shopify_shop_domain"):
        Settings(_env_file=None, **blank_domain)


def test_shopify_enabled_normalizes_domain():
    settings = Settings(
        _env_file=None,
        shopify_enabled=True,
        shopify_shop_domain=" Demo.MyShopify.com ",
        shopify_admin_token="test-token",
        shopify_webhook_secret="test-secret",
        shopify_location_id="gid://shopify/Location/42",
    )
    assert settings.shopify_shop_domain == "demo.myshopify.com"

    with pytest.raises(ValidationError, match="shopify_shop_domain"):
        Settings(
            _env_file=None,
            shopify_enabled=True,
            shopify_shop_domain="attacker.example",
            shopify_admin_token="test-token",
            shopify_webhook_secret="test-secret",
            shopify_location_id="gid://shopify/Location/42",
        )


def test_telegram_channel_defaults_are_off():
    settings = Settings(_env_file=None)
    assert settings.telegram_enabled is False
    assert settings.telegram_bot_token is None
    assert settings.telegram_chat_id is None
    assert settings.console_url == "http://localhost:3000"


def test_telegram_enabled_requires_bot_token_and_chat_id():
    for missing in ("telegram_bot_token", "telegram_chat_id"):
        values = {
            "telegram_enabled": True,
            "telegram_bot_token": "123:abc",
            "telegram_chat_id": "-100123",
        }
        values[missing] = "  "
        with pytest.raises(ValidationError, match=missing):
            Settings(_env_file=None, **values)
    settings = Settings(
        _env_file=None,
        telegram_enabled=True,
        telegram_bot_token="123:abc",
        telegram_chat_id="-100123",
        console_url="https://console.example/",
    )
    assert settings.console_url == "https://console.example"


def test_output_token_bounds_default_and_override(monkeypatch):
    """The stage output bounds are deployment knobs: a thinking model that gets
    cut mid-object is fixed in the environment, not in code."""
    defaults = Settings(_env_file=None)
    assert defaults.model_max_output_tokens == 8192
    assert defaults.model_planner_max_output_tokens == 16384

    monkeypatch.setenv("MARGVIA_MODEL_MAX_OUTPUT_TOKENS", "12000")
    monkeypatch.setenv("MARGVIA_MODEL_PLANNER_MAX_OUTPUT_TOKENS", "32768")
    raised = Settings(_env_file=None)
    assert raised.model_max_output_tokens == 12000
    assert raised.model_planner_max_output_tokens == 32768
