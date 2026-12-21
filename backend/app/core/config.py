from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]
# .env is read from the repository root and from backend/ (the latter wins), wherever uvicorn is
# started from. A .env in the current directory still applies last, as before.
ENV_FILES: tuple[Path, ...] = (_BACKEND_DIR.parent / ".env", _BACKEND_DIR / ".env", Path(".env"))


class Settings(BaseSettings):
    app_name: str = "LeadHunter AI"
    app_env: Literal["development", "testing", "production"] = "development"
    api_v1_prefix: str = "/api/v1"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    nominatim_base_url: str = "https://nominatim.openstreetmap.org"
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    # Free public mirrors tried in order when the main instance fails (comma-separated; empty disables).
    # dresel.systems runs a South America instance (Lima); see wiki.openstreetmap.org/wiki/Overpass_API.
    overpass_fallback_urls: str = (
        "https://ovp.dresel.systems/api-sa/interpreter,"
        "https://overpass.private.coffee/api/interpreter,"
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter"
    )
    nominatim_user_agent: str = "LeadHunterAI/0.1 (contact: configure-me@example.com)"
    # Records read per district before filtering chains, scoring and choosing which ones to show.
    discovery_max_records: int = 5000
    # Overture Maps (free, no key) is the main source; OpenStreetMap is used when it fails.
    overture_enabled: bool = True
    overture_min_confidence: float = 0.7
    overture_cache_dir: str = ".cache/overture"
    overture_cache_days: int = 7
    search_timeout_seconds: int = 45
    # OSM usage policy: at most 1 Nominatim request per second, cache results.
    nominatim_min_interval_seconds: float = 1.1
    geocode_cache_path: str = ".cache/geocode.json"
    search_cache_ttl_seconds: int = 86400
    supabase_url: str | None = None
    supabase_anon_key: str | None = None
    supabase_service_role_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    openai_model: str | None = None
    # Free LLM providers through an OpenAI-compatible API: Groq (free tier) or Ollama (local).
    llm_provider: Literal["none", "groq", "ollama", "openai_compatible"] = "none"
    llm_api_key: SecretStr | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_timeout_seconds: int = 60
    llm_max_prospects: int = 5
    # Website audit: Google PageSpeed Insights works without a key at low volume; a free key raises the quota.
    pagespeed_enabled: bool = False
    pagespeed_api_key: SecretStr | None = None
    # Google Places API (New), optional: phone, website, hours and rating from Google Maps.
    # Billing account required; Text Search Enterprise has a free monthly cap (1,000 calls as of 2026-12).
    google_places_api_key: SecretStr | None = None
    google_places_monthly_limit: int = 900
    google_places_include_reviews: bool = False
    google_places_usage_path: str = ".cache/google_places_usage.json"
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    # Daily selection sent to the owner's Telegram (app/daily.py): one district per day, in this order.
    daily_districts: str = "Comas,Los Olivos,Independencia,San Martín de Porres"
    daily_tenant_id: str | None = None
    daily_sender_name: str = "Jack"
    agency_url: str = "https://bjk-digital.jeancueto-04.workers.dev"
    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    @property
    def overpass_endpoints(self) -> list[str]:
        urls = [self.overpass_url, *self.overpass_fallback_urls.split(",")]
        return list(dict.fromkeys(url.strip() for url in urls if url.strip()))

    def safe_summary(self) -> dict[str, str | bool]:
        """Return configuration metadata without exposing credentials."""
        return {
            "app_env": self.app_env,
            "log_level": self.log_level,
            "supabase_configured": bool(self.supabase_url and self.supabase_service_role_key),
            "openai_configured": self.openai_api_key is not None,
            "llm_provider": self.llm_provider,
            "telegram_configured": bool(self.telegram_bot_token and self.telegram_chat_id),
        }

settings = Settings()
