import logging
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from core.config import get_settings


class ISTFormatter(logging.Formatter):
    def __init__(self, fmt: str, tz_name: str = "Asia/Kolkata") -> None:
        super().__init__(fmt)
        self._tz = ZoneInfo(tz_name)

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        dt = datetime.fromtimestamp(record.created, tz=self._tz)
        if datefmt:
            return dt.strftime(datefmt)
        return dt.strftime("%Y-%m-%d %H:%M:%S %Z")


def get_logger(name: str) -> logging.Logger:
    settings = get_settings()
    logger = logging.getLogger(name)

    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        formatter = ISTFormatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            tz_name=settings.tz,
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.propagate = False

    logger.setLevel(settings.log_level.upper())
    return logger
