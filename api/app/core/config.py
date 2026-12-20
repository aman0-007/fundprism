from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class APISettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(..., alias="DATABASE_URL")
    app_env: str = Field("development", alias="APP_ENV")
    log_level: str = Field("info", alias="LOG_LEVEL")
    redis_url: str = Field("", alias="REDIS_URL")

    db_pool_min_size: int = 2
    db_pool_max_size: int = 10


@lru_cache(maxsize=1)
def get_settings() -> APISettings:
    return APISettings()