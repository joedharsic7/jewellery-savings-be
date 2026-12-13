from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query

from src.api.deps import verify_api_key
from src.api_models.v1.gold_rates.schemas import (
    GoldRateHistoryResponse,
    GoldRatesResponse,
)
from src.service.gold_rates import gold_rate_service

router = APIRouter(
    prefix="/api/gold-rates",
    tags=["Gold Rates"],
    dependencies=[Depends(verify_api_key)],
)


@router.get("", response_model=GoldRatesResponse)
async def get_gold_rates(
    purity: Optional[str] = Query(
        default=None,
        description="Optional purity filter: 999 (24K), 995 (23.9K), 916 (22K), 750 (18K), or 585 (14K).",
    ),
    karat: Optional[str] = Query(
        default=None,
        description="Optional karat filter: 24K, 23.9K, 22K, 18K, or 14K.",
    ),
    refresh: bool = Query(
        default=False,
        description="Bypass in-memory cache and fetch fresh rates from Dharun Bullion API.",
    ),
) -> GoldRatesResponse:
    """Get latest IBJA gold benchmark rates via Dharun Bullion API."""
    return await gold_rate_service.get_current_gold_rates(
        purity=purity,
        karat=karat,
        refresh=refresh,
    )


@router.get("/history", response_model=GoldRateHistoryResponse)
async def get_gold_rate_history(
    purity: Literal["999", "995", "916", "750", "585"] = Query(
        default="916",
        description="Gold purity: 999 (24K), 995 (23.9K), 916 (22K), 750 (18K), or 585 (14K).",
    ),
    days: int = Query(
        default=30,
        ge=1,
        le=3650,
        description="Number of past days to fetch (1 to 3650).",
    ),
    refresh: bool = Query(
        default=False,
        description="Bypass in-memory cache and fetch fresh history from Dharun Bullion API.",
    ),
) -> GoldRateHistoryResponse:
    """Get historical IBJA gold benchmark rates via Dharun Bullion API."""
    return await gold_rate_service.get_gold_rate_history(
        purity=purity,
        days=days,
        refresh=refresh,
    )
