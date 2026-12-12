"""Settings defaults and secret handling."""

import pytest

from darijadesk.config import Settings


@pytest.mark.unit
def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "LLM_BASE_URL",
        "LLM_MODEL",
        "LLM_API_KEY",
        "LLM_CACHE_MODE",
        "SESSION_HASH_SECRET",
        "DAILY_BUDGET_USD",
        "CONVERSATION_TOKEN_BUDGET",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)
    assert settings.llm_cache_mode == "live"
    assert settings.daily_budget_usd == 1.0
    assert settings.conversation_token_budget == 20_000
    assert "dev-only-change-me" not in repr(settings)
    assert settings.is_dev_secret is True


@pytest.mark.unit
def test_settings_read_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_CACHE_MODE", "replay")
    monkeypatch.setenv("SESSION_HASH_SECRET", "not-the-default")
    settings = Settings(_env_file=None)
    assert settings.llm_model == "test-model"
    assert settings.llm_cache_mode == "replay"
    assert settings.is_dev_secret is False
