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
    model_backend: Literal["fake", "vertex", "litellm"] = "fake"
    # LiteLLM model id, used only when model_backend == "litellm"; the OpenAI key
    # is read by LiteLLM itself from OPENAI_API_KEY, never through Margvia code.
    litellm_model: str = "openai/gpt-5.6-luna"
    telemetry: Literal["off", "console", "otlp", "gcp"] = "off"
    time_scale: float = 1.0  # >1 accelerates delays (Scenario Lab)
    store_id: str = "demo_store"
    commerce_api_url: str = "http://localhost:8001"
    signal_worker_url: str = "http://localhost:8002"
    agent_runtime_url: str = "http://localhost:8003"
    google_cloud_project: str | None = None
    google_cloud_location: str = "us-central1"
    topic_commerce_events: str = "commerce-events"
    topic_business_signals: str = "business-signals"
    topic_agent_run_events: str = "agent-run-events"
    queue_verification: str = "verification-tasks"
    queue_retry: str = "retry-tasks"
    # Service account the Cloud Tasks HTTP-target OIDC token is minted for (the
    # Cloud Tasks API requires one on real GCP): infra/terraform/iam.tf provisions
    # margvia-agent-runtime@<PROJECT_ID>.iam.gserviceaccount.com and grants it
    # actAs on itself. Unset (None) in local mode; the local queue ignores it.
    tasks_service_account_email: str | None = None
    internal_token: str = "local-dev-token"  # demo-only signed token, local mode (PRD §21)
    full_content_capture: bool = False  # PRD §24.8; may only be true when mode == "local"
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
