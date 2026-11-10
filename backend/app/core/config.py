from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "LeadHunter AI"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    nominatim_base_url: str = "https://nominatim.openstreetmap.org"
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    nominatim_user_agent: str = "LeadHunterAI/0.1 (contact: configure-me@example.com)"
    search_max_results: int = 50
    search_timeout_seconds: int = 45
    supabase_url: str | None = None
    supabase_service_role_key: str | None = None
    openai_api_key: str | None = None
    openai_model: str | None = None
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

settings = Settings()
