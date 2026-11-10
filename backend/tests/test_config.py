import pytest
from pydantic import ValidationError

from app.core.config import Settings


def make_settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


def test_default_settings():
    config = make_settings()

    assert config.app_name == "LeadHunter AI"
    assert config.app_env == "development"
    assert config.api_v1_prefix == "/api/v1"
    assert config.log_level == "INFO"


def test_settings_load_from_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")

    config = make_settings()

    assert config.app_env == "testing"
    assert config.log_level == "WARNING"


def test_environment_and_optional_credentials_are_supported():
    config = make_settings(
        app_env="testing",
        log_level="DEBUG",
        supabase_anon_key="public-key",
    )

    assert config.app_env == "testing"
    assert config.log_level == "DEBUG"
    assert config.supabase_anon_key == "public-key"
    assert config.supabase_service_role_key is None
    assert config.openai_api_key is None
    assert config.telegram_bot_token is None


def test_invalid_environment_is_rejected():
    with pytest.raises(ValidationError):
        make_settings(app_env="staging")


def test_secrets_are_masked_and_safe_summary_excludes_values():
    secret = "service-role-secret"
    config = make_settings(supabase_service_role_key=secret)

    assert secret not in str(config)
    assert secret not in repr(config)
    assert secret not in str(config.safe_summary())
    assert config.safe_summary()["supabase_configured"] is False
