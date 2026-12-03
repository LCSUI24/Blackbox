"""Checkout demo settings; the only place the demo reads the environment."""

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

Variant = Literal["buggy", "fixed"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CHECKOUT_")

    variant: Variant  # CHECKOUT_VARIANT; anything else fails validation
    db_path: Path | None = None  # CHECKOUT_DB_PATH; default is db.py's temp file
    demo_enabled: bool = False  # CHECKOUT_DEMO_ENABLED; mounts /demo/* (R16.1)
    # SDK is initialised only when both are set; init() reads SDK_ALLOW_INSECURE_HTTP.
    sdk_collector_url: str | None = Field(None, validation_alias="SDK_COLLECTOR_URL")
    sdk_project_key: str | None = Field(
        None, validation_alias="SDK_PROJECT_KEY", repr=False
    )
