from fastapi import APIRouter, HTTPException

from app.core.cache import get_redis
from app.core.db import get_connection

router = APIRouter(tags=["Health"])


@router.get("/health", summary="Database and Redis connectivity")
def health_check() -> dict[str, str]:
    try:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok;")
            row = cur.fetchone()
            if not row or row["ok"] != 1:
                raise HTTPException(status_code=503, detail="Database check failed")
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unreachable: {exc}") from exc

    redis_status = "disabled"
    client = get_redis()
    if client is not None:
        try:
            redis_status = "connected" if client.ping() else "unavailable"
        except Exception:
            redis_status = "unavailable"

    return {"status": "ok", "database": "connected", "redis": redis_status}