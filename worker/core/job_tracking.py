from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from psycopg.types.json import Jsonb

from core.db import get_connection
from core.logging import get_logger

logger = get_logger(__name__)


class JobRun:
    """Collects counters for a job run; persisted to ``job_runs.details`` when it finishes."""

    def __init__(self, job_name: str, run_id: int | None) -> None:
        self.job_name = job_name
        self.run_id = run_id
        self.details: dict[str, Any] = {}

    def record(self, key: str, value: Any) -> None:
        self.details[key] = value


def _start(job_name: str) -> int | None:
    try:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO job_runs (job_name) VALUES (%s) RETURNING id;", (job_name,)
            )
            return int(cur.fetchone()["id"])
    except Exception as exc:  # bookkeeping must never break a data job
        logger.warning("Could not record start of job %s: %s", job_name, exc)
        return None


def _finish(run: JobRun, status: str) -> None:
    if run.run_id is None:
        return
    try:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE job_runs
                SET finished_at = NOW(), status = %s, details = %s
                WHERE id = %s;
                """,
                (status, Jsonb(run.details), run.run_id),
            )
    except Exception as exc:
        logger.warning("Could not record end of job %s: %s", run.job_name, exc)


@contextmanager
def track_job(job_name: str) -> Iterator[JobRun]:
    """Records a ``job_runs`` row (RUNNING -> SUCCESS/FAILED) around a job body."""
    run = JobRun(job_name, _start(job_name))
    try:
        yield run
    except BaseException as exc:
        run.record("error", str(exc)[:500])
        _finish(run, "FAILED")
        raise
    _finish(run, "SUCCESS")
