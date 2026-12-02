"""API settings. The only place the API reads the environment."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BLACKBOX_")

    database_url: str = "postgresql+asyncpg://blackbox@localhost:5432/blackbox"
    bootstrap_project_name: str | None = None
    bootstrap_project_key: SecretStr | None = None  # repr/str are masked
    retention_enabled: bool = True
    retention_interval_s: float = 3600.0
