from fastapi import APIRouter, HTTPException

from app.core.db import get_connection

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check() -> dict[str, str]:
    try:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok;")
            row = cur.fetchone()
            if not row or row["ok"] != 1:
                raise HTTPException(status_code=503, detail="Database check failed")
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unreachable: {exc}") from exc

    return {"status": "ok", "database": "connected"}