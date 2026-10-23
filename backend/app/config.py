from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://statuspage:statuspage_dev_password@localhost:5432/statuspage"
    redis_url: str = "redis://localhost:6379/0"
    secret_key: str = "change-me-in-production"
    app_env: str = "development"

    # Comma-separated list of origins allowed to send credentialed requests
    # directly to the API (the Next.js server proxy is the normal path).
    allowed_origins: str = "http://localhost:3000"

    # Session cookie
    session_cookie_name: str = "sp_session"
    session_ttl_days: int = 14

    # Outbound HTTP checks
    check_max_redirects: int = 3
    check_max_response_bytes: int = 262_144  # 256 KiB
    check_user_agent: str = "StatusPage-Monitor/0.1 (+https://statuspage.local)"
    # Test-only escape hatch. Must stay false in any real deployment.
    check_allow_private_networks: bool = False

    # Scheduler
    scheduler_tick_seconds: float = 2.0
    scheduler_batch_size: int = 200
    # Redis key TTL guarding a scheduled slot against duplicate enqueue.
    scheduler_slot_claim_ttl: int = 120

    # Notifications (V2)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "status@example.com"
    public_base_url: str = "http://localhost:3000"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
