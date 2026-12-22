from datetime import UTC, datetime

from fastapi import APIRouter

from app.repositories import meta_repo
from app.schemas.meta import DataStatusResponse

router = APIRouter(prefix="/api/v1", tags=["Data Status"])


@router.get(
    "/data-status",
    response_model=DataStatusResponse,
    summary="Freshness of every dataset and the latest run of each worker job",
    description="Not cached: always reflects the database. Use it for 'data as of' badges.",
)
def data_status() -> DataStatusResponse:
    last_success = meta_repo.get_last_successful_runs()
    jobs = [
        {**j, "details": j["details"] or {}, "last_success_at": last_success.get(j["job_name"])}
        for j in meta_repo.get_latest_job_runs()
    ]
    return DataStatusResponse(
        generated_at=datetime.now(UTC),
        datasets=meta_repo.get_dataset_status(),
        jobs=jobs,
    )
