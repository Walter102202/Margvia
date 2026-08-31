"""Runtime settings for Margvia.

Every field can be overridden through environment variables with the
``MARGVIA_`` prefix (e.g. ``MARGVIA_MODE=gcp``) or a ``.env`` file.
Switching between local and GCP infrastructure is a pure configuration
change: no code changes are required (PRD section 8, section 19).
"""

from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven configuration shared by every Margvia service."""

    mode: Literal["local", "gcp"] = "local"
    store: Literal["memory", "firestore"] = "memory"
    bus: Literal["local", "pubsub"] = "local"
    tasks: Literal["local", "cloudtasks"] = "local"
    model_backend: Literal["vertex", "litellm"] = "litellm"
    # Selects only the in-process orchestration mechanism. Both paths use the
    # same model, deterministic business code, adapters, and persisted schemas.
    agent_orchestrator: Literal["legacy", "workflow"] = "legacy"
    # LiteLLM model id, used only when model_backend == "litellm"; the OpenAI key
    # is read by LiteLLM itself from OPENAI_API_KEY, never through Margvia code.
    litellm_model: str = "openai/gpt-5.6-luna"
    # Bounded output per model stage. Every stage answers a fixed schema, never
    # long prose, and LiteLLM reserves the model's ENTIRE output window against
    # provider credit on every call unless a bound is set. A thinking model
    # draws its reasoning tokens from this same budget before the answer is
    # emitted (Gemini counts thoughts against max_output_tokens too), so the
    # bound must stay generous: 8192 is ~8x the largest observed stage output.
    # The ActionPlanner reasons over 2-4 candidate plans and gets its own,
    # larger bound. Raise these on the GCP day if a stage ends FAILED_SCHEMA
    # with an output cut mid-object.
    model_max_output_tokens: int = 8192
    model_planner_max_output_tokens: int = 16384
    telemetry: Literal["off", "console", "otlp", "gcp"] = "off"
    time_scale: float = 1.0  # >1 accelerates delays (Scenario Lab)
    store_id: str = "demo_store"
    commerce_api_url: str = "http://localhost:8001"
    signal_worker_url: str = "http://localhost:8002"
    agent_runtime_url: str = "http://localhost:8003"
    google_cloud_project: str | None = None
    google_cloud_location: str = "us-central1"
    # Gemini publisher models may use a global inference endpoint even when
    # regional infrastructure (Cloud Run, Cloud Tasks, Pub/Sub) stays local.
    vertex_model_location: str = "global"
    topic_commerce_events: str = "commerce-events"
    topic_business_signals: str = "business-signals"
    topic_agent_run_events: str = "agent-run-events"
    queue_verification: str = "verification-tasks"
    queue_retry: str = "retry-tasks"
    queue_merchant_instructions: str = "merchant-instruction-tasks"
    # Service account the Cloud Tasks HTTP-target OIDC token is minted for (the
    # Cloud Tasks API requires one on real GCP): infra/terraform/iam.tf provisions
    # margvia-agent-runtime@<PROJECT_ID>.iam.gserviceaccount.com and grants it
    # actAs on itself. Unset (None) in local mode; the local queue ignores it.
    tasks_service_account_email: str | None = None
    # Identity Cloud Scheduler uses for its OIDC call into Commerce. Only
    # Commerce consumes it; the shared Settings model keeps it optional.
    scheduler_service_account_email: str | None = None
    internal_token: str = "local-dev-token"  # demo-only signed token, local mode (PRD §21)
    # Required only for the world-reachable GCP demo. The web client presents
    # it on public mutations; local development remains header-free (PRD §26).
    operator_token: str | None = None
    full_content_capture: bool = False  # PRD §24.8; may only be true when mode == "local"
    # ---- Shopify real-store mode (flag-gated deviation from PRD non-goals; see
    # docs/shopify-connection.md). All default off: with these flags unset the
    # simulated-store demo path is bit-for-bit unchanged. ----
    # Non-secret, deployment-wide statement of who owns inventory facts. The
    # private worker/runtime need this without receiving Shopify credentials.
    shopify_authoritative: bool = False
    shopify_enabled: bool = False  # inbound webhooks + catalog sync
    shopify_shop_domain: str | None = None  # e.g. margvia-dev.myshopify.com
    shopify_admin_token: str | None = None  # custom-app Admin API token; never commit
    shopify_webhook_secret: str | None = None  # webhook HMAC signing secret
    shopify_location_id: str | None = None  # inventory location GID
    # ---- Telegram outbound decision channel (design extension; see
    # docs/telegram-channel.md). Outbound only, fired by code on incident
    # state transitions; off by default and byte-identical when off. ----
    telegram_enabled: bool = False
    telegram_bot_token: str | None = None  # @BotFather token; never commit
    telegram_chat_id: str | None = None  # merchant chat/group id
    # Public base URL of the Merchant Console: every outbound message ends
    # with ``{console_url}/console/decisions/{incident_id}``.
    console_url: str = "http://localhost:3000"
    # extra="ignore": the .env also carries secrets for other tools (e.g.
    # OPENAI_API_KEY, read by LiteLLM itself) that must not break Settings.
    model_config = SettingsConfigDict(env_prefix="MARGVIA_", env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def _forbid_full_capture_outside_local(self) -> "Settings":
        """Full prompt/response capture is local-development only (PRD section 24.8)."""
        if self.full_content_capture and self.mode != "local":
            raise ValueError(
                "full_content_capture may only be enabled when mode == 'local' (PRD 24.8)"
            )
        return self

    @model_validator(mode="after")
    def _telegram_enabled_requires_bot_and_chat(self) -> "Settings":
        """The enabled channel needs the bot token and the chat id (fail fast)."""
        self.console_url = self.console_url.strip().rstrip("/")
        if not self.telegram_enabled:
            return self
        missing = [
            name
            for name in ("telegram_bot_token", "telegram_chat_id")
            if not str(getattr(self, name) or "").strip()
        ]
        if missing:
            raise ValueError(f"telegram_enabled requires {', '.join(missing)}")
        return self

    @model_validator(mode="after")
    def _shopify_enabled_requires_connection(self) -> "Settings":
        """The enabled bridge requires one complete store/location connection."""
        if not self.shopify_enabled:
            return self
        required = (
            "shopify_shop_domain",
            "shopify_admin_token",
            "shopify_webhook_secret",
            "shopify_location_id",
        )
        missing = [
            name
            for name in required
            if not str(getattr(self, name) or "").strip()
        ]
        if missing:
            raise ValueError(f"shopify_enabled requires {', '.join(missing)}")
        assert self.shopify_shop_domain is not None
        domain = self.shopify_shop_domain.strip().lower()
        suffix = ".myshopify.com"
        subdomain = domain.removesuffix(suffix)
        if (
            not domain.endswith(suffix)
            or not subdomain
            or "." in subdomain
            or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789-" for char in subdomain)
        ):
            raise ValueError("shopify_shop_domain must be a *.myshopify.com hostname")
        self.shopify_shop_domain = domain
        return self
