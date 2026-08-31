"""Real backend selection in margvia_agents.llm.factory."""

import os
from unittest.mock import patch

import pytest
from google.adk.models.base_llm import BaseLlm
from google.auth.exceptions import DefaultCredentialsError
from margvia_agents.llm.factory import PRIMARY_MODEL, get_model
from margvia_platform.settings import Settings


def _settings(**kwargs) -> Settings:
    return Settings(_env_file=None, **kwargs)


def test_vertex_backend_returns_primary_model_with_explicit_global_client(monkeypatch):
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "margvia-demo")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    with patch("google.auth.default", return_value=(object(), "margvia-demo")):
        model = get_model(_settings(model_backend="vertex"))

    assert isinstance(model, BaseLlm)
    assert model.model == PRIMARY_MODEL == "gemini-3.7-flash"
    assert model.client_kwargs == {
        "vertexai": True,
        "project": "margvia-demo",
        "location": "global",
    }


def test_vertex_backend_fails_startup_without_vertex_routing(monkeypatch):
    monkeypatch.delenv("GOOGLE_GENAI_USE_VERTEXAI", raising=False)
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "margvia-demo")
    with pytest.raises(RuntimeError, match="GOOGLE_GENAI_USE_VERTEXAI=1"):
        get_model(_settings(model_backend="vertex"))


def test_vertex_backend_fails_startup_without_adc(monkeypatch):
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "margvia-demo")
    with patch("google.auth.default", side_effect=DefaultCredentialsError("missing ADC")):
        with pytest.raises(RuntimeError, match="Application Default Credentials"):
            get_model(_settings(model_backend="vertex"))


def test_vertex_backend_fails_startup_without_project(monkeypatch):
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    with pytest.raises(RuntimeError, match="GOOGLE_CLOUD_PROJECT"):
        get_model(_settings(model_backend="vertex", google_cloud_project=None))


def test_litellm_backend_returns_margvia_litellm(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    from margvia_agents.llm.litellm_openai import MargviaLiteLlm

    model = get_model(_settings(model_backend="litellm"))
    assert isinstance(model, MargviaLiteLlm)
    assert model.model == "openai/gpt-5.6-luna"


def test_litellm_backend_drops_params_unsupported_by_the_target_model(monkeypatch):
    """OpenAI reasoning models reject temperature!=1 (400); litellm's drop_params
    strips what the target model does not support instead of failing the call."""
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    model = get_model(_settings(model_backend="litellm"))
    assert model._additional_args.get("drop_params") is True
    # litellm's registry does not know post-release model ids, so temperature is
    # dropped explicitly — reasoning models only accept the default (1).
    assert model._additional_args.get("additional_drop_params") == ["temperature"]


def test_litellm_backend_without_api_key_raises_actionable_error(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)  # no .env here, so the dotenv fallback finds nothing
    with pytest.raises(RuntimeError, match=r"litellm.*OPENAI_API_KEY"):
        get_model(_settings(model_backend="litellm"))


def test_litellm_backend_reads_key_from_dotenv_when_env_missing(monkeypatch, tmp_path):
    """The key conventionally lives in .env (never committed); LiteLLM reads only
    the process environment, so the factory must bridge the two."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    (tmp_path / ".env").write_text("OPENAI_API_KEY=sk-test-dotenv-key\n")
    monkeypatch.chdir(tmp_path)
    try:
        model = get_model(_settings(model_backend="litellm"))
        assert model.model == "openai/gpt-5.6-luna"
        assert os.environ.get("OPENAI_API_KEY") == "sk-test-dotenv-key"
    finally:
        os.environ.pop("OPENAI_API_KEY", None)


def test_litellm_model_env_override_reaches_constructed_model(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("MARGVIA_LITELLM_MODEL", "openai/gpt-4.1-mini")
    assert get_model(_settings(model_backend="litellm")).model == "openai/gpt-4.1-mini"
