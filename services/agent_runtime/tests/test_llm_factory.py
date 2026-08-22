"""Backend selection in margvia_agents.llm.factory (litellm backend design spec).

The fake and vertex assertions are regression pins: those two paths must be
byte-for-byte unaffected by the litellm branch. The subprocess guard mirrors
packages/platform/tests/test_no_google_imports.py — the fake path must never
import litellm, just as local mode never imports google.cloud.
"""

import os
import subprocess
import sys

import pytest
from margvia_agents.llm.factory import PRIMARY_MODEL, get_model
from margvia_agents.llm.fake import FakeGeminiLlm
from margvia_platform.settings import Settings


def _settings(**kwargs) -> Settings:
    return Settings(_env_file=None, **kwargs)


def test_fake_backend_returns_fake_gemini_llm():
    assert isinstance(get_model(_settings(model_backend="fake")), FakeGeminiLlm)


def test_vertex_backend_returns_primary_model_string():
    assert get_model(_settings(model_backend="vertex")) == PRIMARY_MODEL == "gemini-3.7-flash"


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


FAKE_GUARD_SCRIPT = """
import sys

from margvia_platform.settings import Settings

from margvia_agents.llm.factory import get_model
from margvia_agents.llm.fake import FakeGeminiLlm

model = get_model(Settings(_env_file=None, model_backend="fake"))
assert isinstance(model, FakeGeminiLlm)
banned = sorted(n for n in sys.modules if n == "litellm" or n.startswith("litellm."))
assert not banned, f"litellm imported in fake mode: {banned}"
print("NO_LITELLM_IMPORT_OK")
"""


def test_fake_backend_never_imports_litellm():
    result = subprocess.run(
        [sys.executable, "-c", FAKE_GUARD_SCRIPT],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
    assert "NO_LITELLM_IMPORT_OK" in result.stdout
