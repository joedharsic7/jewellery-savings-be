from typing import Optional

from fastapi import Header, HTTPException, Request, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from src import settings


def get_db(request: Request) -> AsyncIOMotorDatabase:
    """Retrieve the active MongoDB database instance from app state."""
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection is not initialized.",
        )
    return db


def verify_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> None:
    """Enforce optional static LAN API key when configured in .env."""
    configured_key = settings.API_KEY.strip()
    if configured_key and x_api_key != configured_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )
