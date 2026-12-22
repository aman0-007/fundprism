"""Shared route helpers: documented query parameters, 404s and model caching."""

from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, TypeVar

from fastapi import HTTPException, Path, Query
from pydantic import BaseModel, TypeAdapter

from app.core.cache import cached
from app.repositories.common import (
    COMPARISON_PERIOD_PATTERN,
    LONG_PERIOD_PATTERN,
    PERIOD_PATTERN,
)

M = TypeVar("M", bound=BaseModel)

SchemeCode = Annotated[int, Path(description="AMFI scheme code", examples=[122639])]
Period = Annotated[
    str,
    Query(pattern=PERIOD_PATTERN,
          description="Window ending at the latest data point: 1M, 3M, 6M, 1Y, 2Y, 3Y, 5Y, "
                      "7Y, 10Y or MAX"),
]
ComparisonPeriod = Annotated[
    str,
    Query(pattern=COMPARISON_PERIOD_PATTERN,
          description="Window ending at the latest NAV: 1Y, 2Y, 3Y, 5Y, 7Y, 10Y or MAX"),
]
LongPeriod = Annotated[
    str, Query(pattern=LONG_PERIOD_PATTERN, description="1Y, 3Y, 5Y or MAX")
]
StartDate = Annotated[
    date | None, Query(description="Explicit window start (overrides `period`)")
]
EndDate = Annotated[date | None, Query(description="Explicit window end (default: latest)")]
PlanType = Annotated[str, Query(pattern="^(DIRECT|REGULAR)$", description="DIRECT or REGULAR")]

NOT_FOUND = {404: {"description": "Scheme / resource not found or no data yet"}}


def not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=404, detail=detail)


def check_range(start_date: date | None, end_date: date | None) -> None:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=400, detail="start_date must be <= end_date")


def cached_model(
    key: str,
    model: type[M],
    loader: Callable[[], M],
    should_cache: Callable[[M], bool] = lambda _: True,
) -> M:
    """Read-through cache of a response model (stored as JSON)."""
    return cached(
        key,
        loader,
        parse=model.model_validate,
        dump=lambda m: m.model_dump(mode="json"),
        should_cache=should_cache,
    )


def cached_list(
    key: str,
    item: type[M],
    loader: Callable[[], list[M]],
) -> list[M]:
    """Read-through cache of a list of models; empty lists are not cached."""
    adapter: TypeAdapter[list[Any]] = TypeAdapter(list[item])  # type: ignore[valid-type]
    return cached(
        key,
        loader,
        parse=adapter.validate_python,
        dump=lambda items: adapter.dump_python(items, mode="json"),
        should_cache=bool,
    )
