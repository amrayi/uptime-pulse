from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    port: int = 8000
    database_url: str = "sqlite:///./data/pulse.db"
    admin_token: str = ""
    retention_days: int = 30
    default_interval: int = 60
    min_interval: int = 30
    failure_threshold: int = 2
    allow_private_targets: bool = False
    site_title: str = "Uptime Pulse"
    base_url: str = ""
    log_level: str = "INFO"
    max_monitors: int = 50
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    discord_webhook_url: str = ""
    generic_webhook_url: str = ""
    metrics_token: str = ""

    @property
    def sqlalchemy_database_url(self) -> str:
        url = self.database_url
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
