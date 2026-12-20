from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database
    database_url: str = Field(..., alias="DATABASE_URL")
    db_pool_min_size: int = 1
    db_pool_max_size: int = 5

    # Logging & Timezone
    log_level: str = Field("INFO", alias="LOG_LEVEL")
    tz: str = Field("Asia/Kolkata", alias="TZ")

    # External Data Sources
    mfapi_base_url: str = Field("https://api.mfapi.in", alias="MFAPI_BASE_URL")
    amfi_nav_url: str = Field("https://www.amfiindia.com/spages/NAVAll.txt", alias="AMFI_NAV_URL")
    redis_url: str = Field("", alias="REDIS_URL")
    holdings_api_url: str = Field("", alias="HOLDINGS_API_URL")
    holdings_api_key: str = Field("", alias="HOLDINGS_API_KEY")
    holdings_api_host: str = Field("", alias="HOLDINGS_API_HOST")

    # Financial & Validation Defaults
    risk_free_rate_pct: float = Field(6.5, alias="RISK_FREE_RATE_PCT")
    nav_anomaly_threshold_pct: float = Field(15.0, alias="NAV_ANOMALY_THRESHOLD_PCT")

    @property
    def risk_free_rate(self) -> float:
        """Returns risk-free rate as a decimal (e.g., 6.5 -> 0.065)."""
        return self.risk_free_rate_pct / 100.0


@lru_cache(maxsize=1)
def get_settings() -> WorkerSettings:
    return WorkerSettings()
