from fastapi import APIRouter, Depends, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from src.api.deps import get_db, verify_api_key
from src.api_models.v1.schemes.schemas import (
    SchemeCreate,
    SchemeDeleteResponse,
    SchemeResponse,
    SchemeUpdate,
)
from src.service.schemes import scheme_service

router = APIRouter(
    prefix="/api/schemes",
    tags=["Schemes"],
    dependencies=[Depends(verify_api_key)],
)


@router.post("", response_model=SchemeResponse, status_code=status.HTTP_201_CREATED)
async def create_scheme(
    payload: SchemeCreate,
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> SchemeResponse:
    """Configure a jewellery savings scheme and auto-generate its full payment schedule."""
    return await scheme_service.create_scheme(db, payload)


@router.get("", response_model=list[SchemeResponse])
async def list_schemes(
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> list[SchemeResponse]:
    """List configured schemes with the active scheme first."""
    return await scheme_service.list_schemes(db)


@router.get("/{scheme_id}", response_model=SchemeResponse)
async def get_scheme(
    scheme_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> SchemeResponse:
    """Get details for a specific scheme."""
    return await scheme_service.get_scheme(db, scheme_id)


@router.put("/{scheme_id}", response_model=SchemeResponse)
async def update_scheme(
    scheme_id: str,
    payload: SchemeUpdate,
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> SchemeResponse:
    """Update scheme settings and recalculate unpaid future installments if needed."""
    return await scheme_service.update_scheme(db, scheme_id, payload)


@router.delete("/{scheme_id}", response_model=SchemeDeleteResponse)
async def delete_scheme(
    scheme_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db),
) -> SchemeDeleteResponse:
    """Delete a scheme and cascade-delete its payments and notification settings."""
    return await scheme_service.delete_scheme(db, scheme_id)
