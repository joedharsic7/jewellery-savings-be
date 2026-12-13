import asyncio
import logging
import time
from typing import Any, Optional

import httpx
from fastapi import HTTPException, status

from src import settings
from src.api_models.v1.gold_rates.schemas import (
    GoldRateHistoryItem,
    GoldRateHistoryResponse,
    GoldRateItem,
    GoldRatesResponse,
    GoldRatesSource,
)
from src.core.timezone import now_ist

logger = logging.getLogger(__name__)

PURITY_KARAT_MAP: dict[str, str] = {
    "999": "24K",
    "995": "23.9K",
    "916": "22K",
    "750": "18K",
    "585": "14K",
}

_latest_cache: Optional[tuple[float, GoldRatesResponse]] = None
_history_cache: dict[tuple[str, int], tuple[float, GoldRateHistoryResponse]] = {}
_cache_lock = asyncio.Lock()


def clear_cache() -> None:
    """Clear in-memory gold rate caches (useful in tests)."""
    global _latest_cache
    _latest_cache = None
    _history_cache.clear()


def _extract_source_and_note(
    meta: dict[str, Any],
) -> tuple[Optional[GoldRatesSource], Optional[str]]:
    raw_source = meta.get("source")
    source: Optional[GoldRatesSource] = None
    if isinstance(raw_source, dict):
        source = GoldRatesSource(
            name=raw_source.get("name"),
            url=raw_source.get("url"),
            retrieved=raw_source.get("retrieved"),
            attribution=raw_source.get("attribution"),
        )
    note = meta.get("note")
    return source, note if isinstance(note, str) else None


async def _fetch_bullion_json(
    path: str = "", params: Optional[dict[str, Any]] = None
) -> dict[str, Any]:
    """Fetch JSON from Dharun Bullion API and translate transport/API errors."""
    url = f"{settings.BULLION_API_BASE_URL}{path}"
    try:
        async with httpx.AsyncClient(
            timeout=settings.BULLION_API_TIMEOUT_SECONDS
        ) as client:
            response = await client.get(url, params=params)
    except httpx.TimeoutException as exc:
        logger.warning("Timed out fetching gold rates from %s: %s", url, exc)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Gold rate provider timed out.",
        ) from exc
    except httpx.RequestError as exc:
        logger.warning("Failed to reach gold rate provider %s: %s", url, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to reach gold rate provider.",
        ) from exc

    try:
        body = response.json()
    except ValueError as exc:
        logger.warning("Invalid JSON from gold rate provider %s", url)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Invalid response received from gold rate provider.",
        ) from exc

    if not response.is_success:
        error_msg = None
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                error_msg = err.get("message")
        detail = error_msg or f"Gold rate provider returned HTTP {response.status_code}."
        logger.warning("Gold rate provider error (%s): %s", response.status_code, detail)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=detail,
        )

    if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected response structure from gold rate provider.",
        )
    return body


def _filter_gold_rates(
    rates: list[GoldRateItem],
    purity: Optional[str],
    karat: Optional[str],
) -> list[GoldRateItem]:
    filtered = rates
    if purity:
        target_purity = purity.strip()
        filtered = [item for item in filtered if item.purity == target_purity]
    if karat:
        target_karat = karat.strip().upper()
        filtered = [
            item
            for item in filtered
            if item.karat and item.karat.upper() == target_karat
        ]
    return filtered


def _find_per_gram(rates: list[GoldRateItem], purity: str) -> Optional[float]:
    for item in rates:
        if item.purity == purity:
            return item.per_gram
    return None


def _build_current_response(body: dict[str, Any]) -> GoldRatesResponse:
    data = body["data"]
    meta = body.get("meta") if isinstance(body.get("meta"), dict) else {}
    raw_rates = data.get("rates")
    if not isinstance(raw_rates, list) or not data.get("date"):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Gold rate provider returned incomplete rate data.",
        )

    gold_rates: list[GoldRateItem] = []
    try:
        for entry in raw_rates:
            if not isinstance(entry, dict) or entry.get("metal") != "gold":
                continue
            purity = str(entry.get("purity", ""))
            gold_rates.append(
                GoldRateItem(
                    metal="gold",
                    purity=purity,
                    karat=entry.get("karat") or PURITY_KARAT_MAP.get(purity),
                    session=entry.get("session"),
                    rupees=float(entry["rupees"]),
                    unit=str(entry.get("unit", "10 grams")),
                    per_gram=float(entry["perGram"]),
                    change=(
                        float(entry["change"])
                        if entry.get("change") is not None
                        else None
                    ),
                    previous_date=entry.get("previousDate"),
                )
            )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected rate format from gold rate provider.",
        ) from exc

    source, note = _extract_source_and_note(meta)
    return GoldRatesResponse(
        rate_date=str(data["date"]),
        currency="INR",
        rates=gold_rates,
        gold_24k_per_gram=_find_per_gram(gold_rates, "999"),
        gold_22k_per_gram=_find_per_gram(gold_rates, "916"),
        gold_18k_per_gram=_find_per_gram(gold_rates, "750"),
        source=source,
        note=note,
        cached=False,
        fetched_at=now_ist(),
    )


def _build_history_response(
    body: dict[str, Any], purity: str
) -> GoldRateHistoryResponse:
    data = body["data"]
    meta = body.get("meta") if isinstance(body.get("meta"), dict) else {}
    raw_rates = data.get("rates")
    if not isinstance(raw_rates, list):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Gold rate provider returned incomplete historical data.",
        )

    try:
        history_items: list[GoldRateHistoryItem] = [
            GoldRateHistoryItem(
                rate_date=str(entry["date"]),
                session=entry.get("session"),
                rupees=float(entry["rupees"]),
                per_gram=float(entry["perGram"]),
            )
            for entry in raw_rates
            if isinstance(entry, dict)
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unexpected historical rate format from gold rate provider.",
        ) from exc

    resolved_purity = str(data.get("purity") or purity)
    source, note = _extract_source_and_note(meta)
    total = meta.get("total")
    return GoldRateHistoryResponse(
        metal=str(data.get("metal") or "gold"),
        purity=resolved_purity,
        karat=PURITY_KARAT_MAP.get(resolved_purity),
        unit=str(data.get("unit") or "10 grams"),
        currency="INR",
        total=int(total) if total is not None else len(history_items),
        rates=history_items,
        source=source,
        note=note,
        cached=False,
        fetched_at=now_ist(),
    )


async def get_current_gold_rates(
    purity: Optional[str] = None,
    karat: Optional[str] = None,
    refresh: bool = False,
) -> GoldRatesResponse:
    """Return latest IBJA gold rates via Dharun Bullion API with short TTL caching."""
    global _latest_cache
    ttl = max(0, settings.BULLION_CACHE_TTL_SECONDS)

    async with _cache_lock:
        if not refresh and ttl > 0 and _latest_cache is not None:
            cached_at, cached_resp = _latest_cache
            if (time.monotonic() - cached_at) < ttl:
                filtered = _filter_gold_rates(cached_resp.rates, purity, karat)
                return cached_resp.model_copy(update={"rates": filtered, "cached": True})

        body = await _fetch_bullion_json()
        fresh_resp = _build_current_response(body)
        if ttl > 0:
            _latest_cache = (time.monotonic(), fresh_resp)

    filtered = _filter_gold_rates(fresh_resp.rates, purity, karat)
    return fresh_resp.model_copy(update={"rates": filtered})


async def get_gold_rate_history(
    purity: str = "916",
    days: int = 30,
    refresh: bool = False,
) -> GoldRateHistoryResponse:
    """Return historical gold benchmark rates for a given purity and day count."""
    ttl = max(0, settings.BULLION_CACHE_TTL_SECONDS)
    cache_key = (purity, days)

    async with _cache_lock:
        if not refresh and ttl > 0 and cache_key in _history_cache:
            cached_at, cached_resp = _history_cache[cache_key]
            if (time.monotonic() - cached_at) < ttl:
                return cached_resp.model_copy(update={"cached": True})

        body = await _fetch_bullion_json(
            path="/history",
            params={"metal": "gold", "purity": purity, "days": days},
        )
        fresh_resp = _build_history_response(body, purity=purity)
        if ttl > 0:
            _history_cache[cache_key] = (time.monotonic(), fresh_resp)

    return fresh_resp
