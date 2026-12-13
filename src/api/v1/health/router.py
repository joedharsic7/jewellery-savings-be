from fastapi import APIRouter, Request

from src import settings
from src.core.timezone import now_ist
from src.db.mongodb import db_manager

router = APIRouter(tags=["Health"])


@router.get("/api/health")
async def health_check(request: Request) -> dict:
    """Return service status, local IST timestamp, and MongoDB connectivity."""
    has_override = (
        getattr(request.app.state, "db", None) is not None and db_manager.client is None
    )
    mongo_ok = True if has_override else await db_manager.ping()

    return {
        "status": "ok" if mongo_ok else "degraded",
        "app_name": settings.APP_NAME,
        "timezone": settings.TIMEZONE,
        "current_ist_time": now_ist().isoformat(),
        "mongodb_connected": mongo_ok,
    }
