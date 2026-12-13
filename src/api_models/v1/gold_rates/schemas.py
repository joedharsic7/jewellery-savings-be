from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class GoldRateItem(BaseModel):
    """Single gold purity benchmark rate returned by Dharun Bullion API."""

    metal: str
    purity: str
    karat: Optional[str] = None
    session: Optional[str] = None
    rupees: float
    unit: str
    per_gram: float
    change: Optional[float] = None
    previous_date: Optional[str] = None


class GoldRatesSource(BaseModel):
    """Attribution metadata for IBJA bullion benchmark rates."""

    name: Optional[str] = None
    url: Optional[str] = None
    retrieved: Optional[str] = None
    attribution: Optional[str] = None


class GoldRatesResponse(BaseModel):
    """Current gold benchmark rates formatted for the mobile client."""

    rate_date: str
    currency: str = "INR"
    rates: list[GoldRateItem]
    gold_24k_per_gram: Optional[float] = None
    gold_22k_per_gram: Optional[float] = None
    gold_18k_per_gram: Optional[float] = None
    source: Optional[GoldRatesSource] = None
    note: Optional[str] = None
    cached: bool = False
    fetched_at: datetime


class GoldRateHistoryItem(BaseModel):
    """Single historical benchmark entry for a gold purity."""

    rate_date: str
    session: Optional[str] = None
    rupees: float
    per_gram: float


class GoldRateHistoryResponse(BaseModel):
    """Historical gold benchmark rates over a requested day range."""

    metal: str
    purity: str
    karat: Optional[str] = None
    unit: str
    currency: str = "INR"
    total: int
    rates: list[GoldRateHistoryItem]
    source: Optional[GoldRatesSource] = None
    note: Optional[str] = None
    cached: bool = False
    fetched_at: datetime
