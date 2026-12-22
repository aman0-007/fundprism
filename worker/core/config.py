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
    # Pause between holdings requests, and retries of a rate-limited (429) or timed-out one.
    # The provider enforces a per-second burst limit on top of the monthly quota.
    holdings_request_delay_s: float = Field(1.0, alias="HOLDINGS_REQUEST_DELAY_S")
    holdings_max_retries: int = Field(5, alias="HOLDINGS_MAX_RETRIES")

    # Unit of `snapshot.aum_crores` returned by the holdings API: "crore", "lakh", "rupee" or
    # "none" (default: AUM from the holdings API is ignored until the unit is confirmed).
    holdings_aum_unit: str = Field("none", alias="HOLDINGS_AUM_UNIT")

    # Financial & Validation Defaults
    # Used only when the `risk_free_rates` table has no data for a window.
    risk_free_rate_pct: float = Field(6.5, alias="RISK_FREE_RATE_PCT")
    nav_anomaly_threshold_pct: float = Field(15.0, alias="NAV_ANOMALY_THRESHOLD_PCT")

    # NAV pipeline hygiene
    backfill_include_regular: bool = Field(True, alias="BACKFILL_INCLUDE_REGULAR")
    gap_repair_max_schemes: int = Field(150, alias="GAP_REPAIR_MAX_SCHEMES")
    stale_scheme_days: int = Field(45, alias="STALE_SCHEME_DAYS")

    # Reference data (official TRI, security master, factsheets, managers, factors, ...)
    # Files dropped in this folder are imported once each (idempotent by content hash).
    reference_data_dir: str = Field("data/reference", alias="REFERENCE_DATA_DIR")
    # Optional JSON object mapping dataset -> list of CSV/JSON URLs fetched by the sync job,
    # e.g. {"risk_free_rates": ["https://example.org/tbill.csv"]}
    reference_feeds: str = Field("", alias="REFERENCE_FEEDS")

    # AMFI statutory disclosures (quarterly scheme-wise average AUM, monthly TER)
    amfi_api_base_url: str = Field("https://www.amfiindia.com", alias="AMFI_API_BASE_URL")
    amfi_api_timeout_sec: float = Field(180.0, alias="AMFI_API_TIMEOUT_SEC")
    # Nightly incremental sync: AAUM quarters of the latest N financial years, TER of the
    # last N closed months, and a refresh of the running month's TER every N days.
    amfi_sync_in_nightly: bool = Field(True, alias="AMFI_SYNC_IN_NIGHTLY")
    amfi_aaum_recent_years: int = Field(2, alias="AMFI_AAUM_RECENT_YEARS")
    amfi_ter_recent_months: int = Field(2, alias="AMFI_TER_RECENT_MONTHS")
    amfi_ter_refresh_days: int = Field(7, alias="AMFI_TER_REFRESH_DAYS")
    # Months of TER history loaded by `jobs.amfi_disclosures --full` (AMFI has data from 2018)
    amfi_ter_history_months: int = Field(36, alias="AMFI_TER_HISTORY_MONTHS")

    # Analytics
    min_peer_group_size: int = Field(5, alias="MIN_PEER_GROUP_SIZE")
    factor_window_months: int = Field(36, alias="FACTOR_WINDOW_MONTHS")

    @property
    def risk_free_rate(self) -> float:
        """Returns risk-free rate as a decimal (e.g., 6.5 -> 0.065)."""
        return self.risk_free_rate_pct / 100.0


@lru_cache(maxsize=1)
def get_settings() -> WorkerSettings:
    return WorkerSettings()
