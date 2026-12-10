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


def test_env_files_cover_repo_root_and_backend_regardless_of_cwd():
    from pathlib import Path

    from app.core.config import ENV_FILES

    backend_dir = Path(__file__).resolve().parents[1]
    assert ENV_FILES[0] == backend_dir.parent / ".env"
    assert ENV_FILES[1] == backend_dir / ".env"
    assert ENV_FILES[0].is_absolute() and ENV_FILES[1].is_absolute()


def test_settings_read_root_env_file(tmp_path, monkeypatch):
    from app.core.config import Settings

    root_env = tmp_path / ".env"
    root_env.write_text("LLM_PROVIDER=groq\nSUPABASE_URL=https://demo.supabase.co\n", encoding="utf-8")
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    loaded = Settings(_env_file=(root_env, tmp_path / "missing.env"))
    assert loaded.llm_provider == "groq"
    assert loaded.supabase_url == "https://demo.supabase.co"
