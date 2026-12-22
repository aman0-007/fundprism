from datetime import date, datetime
from typing import Any

from pydantic import BaseModel


class DatasetStatus(BaseModel):
    name: str
    description: str
    source: str
    as_of_date: date | None = None
    updated_at: datetime | None = None
    rows: int


class JobRunStatus(BaseModel):
    job_name: str
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    last_success_at: datetime | None = None
    details: dict[str, Any] = {}


class DataStatusResponse(BaseModel):
    generated_at: datetime
    datasets: list[DatasetStatus]
    jobs: list[JobRunStatus]
