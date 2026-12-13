import httpx
import pytest
import pytest_asyncio

from src import settings
from src.main import create_app
from src.service.gold_rates import clear_cache
from tests.in_memory_db import InMemoryDatabase

SAMPLE_BULLION_PAYLOAD = {
    "data": {
        "date": "2026-12-11",
        "rates": [
            {
                "metal": "gold",
                "purity": "999",
                "karat": "24K",
                "session": "PM",
                "rupees": 127241,
                "unit": "10 grams",
                "perGram": 12724.1,
                "change": 2096,
                "previousDate": "2026-12-11",
            },
            {
                "metal": "gold",
                "purity": "916",
                "karat": "22K",
                "session": "PM",
                "rupees": 116553,
                "unit": "10 grams",
                "perGram": 11655.3,
                "change": 1920,
                "previousDate": "2026-12-11",
            },
            {
                "metal": "gold",
                "purity": "750",
                "karat": "18K",
                "session": "PM",
                "rupees": 95431,
                "unit": "10 grams",
                "perGram": 9543.1,
                "change": 1572,
                "previousDate": "2026-12-11",
            },
            {
                "metal": "silver",
                "purity": "999",
                "session": "PM",
                "rupees": 152967,
                "unit": "1 kg",
                "perGram": 152.97,
                "change": 4179,
                "previousDate": "2026-12-11",
            },
        ],
    },
    "meta": {
        "source": {
            "name": "Gold, silver and platinum rates",
            "url": "https://ibjarates.com/",
            "retrieved": "2026-12-11T11:59:07Z",
            "attribution": "Rates as published by IBJA.",
        },
        "note": "IBJA benchmark rates before GST and making charges.",
    },
}

SAMPLE_HISTORY_PAYLOAD = {
    "data": {
        "metal": "gold",
        "purity": "916",
        "rates": [
            {"date": "2026-12-10", "session": "PM", "rupees": 118308, "perGram": 11830.8},
            {"date": "2026-12-11", "session": "PM", "rupees": 116553, "perGram": 11655.3},
        ],
        "unit": "10 grams",
    },
    "meta": {
        "total": 2,
        "source": {
            "name": "Gold, silver and platinum rates",
            "url": "https://ibjarates.com/",
            "retrieved": "2026-12-11T11:59:07Z",
            "attribution": "Rates as published by IBJA.",
        },
        "note": "IBJA benchmark rates before GST and making charges.",
    },
}


@pytest.fixture(autouse=True)
def reset_gold_rate_cache():
    clear_cache()
    yield
    clear_cache()


@pytest_asyncio.fixture
async def client():
    db = InMemoryDatabase()
    app = create_app(db_override=db, start_scheduler=False)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as async_client:
            yield async_client


def _patch_async_client(monkeypatch, handler):
    real_async_client = httpx.AsyncClient
    transport = httpx.MockTransport(handler)

    def _mock_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _mock_client)


@pytest.mark.asyncio
async def test_get_gold_rates_filters_gold_and_caches(
    client: httpx.AsyncClient, monkeypatch
):
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        assert str(request.url) == "https://api.dharun.dev/v1/bullion"
        return httpx.Response(200, json=SAMPLE_BULLION_PAYLOAD)

    _patch_async_client(monkeypatch, handler)

    res = await client.get("/api/gold-rates")
    assert res.status_code == 200
    body = res.json()
    assert body["rate_date"] == "2026-12-11"
    assert body["currency"] == "INR"
    assert body["cached"] is False
    assert body["gold_24k_per_gram"] == 12724.1
    assert body["gold_22k_per_gram"] == 11655.3
    assert body["gold_18k_per_gram"] == 9543.1
    assert len(body["rates"]) == 3
    assert all(item["metal"] == "gold" for item in body["rates"])
    assert call_count == 1

    # Second call with karat filter should hit cache without another upstream call
    res_22k = await client.get("/api/gold-rates", params={"karat": "22k"})
    assert res_22k.status_code == 200
    body_22k = res_22k.json()
    assert body_22k["cached"] is True
    assert len(body_22k["rates"]) == 1
    assert body_22k["rates"][0]["purity"] == "916"
    assert call_count == 1

    # refresh=true bypasses cache
    res_refresh = await client.get(
        "/api/gold-rates", params={"purity": "999", "refresh": "true"}
    )
    assert res_refresh.status_code == 200
    body_refresh = res_refresh.json()
    assert body_refresh["cached"] is False
    assert len(body_refresh["rates"]) == 1
    assert body_refresh["rates"][0]["karat"] == "24K"
    assert call_count == 2


@pytest.mark.asyncio
async def test_get_gold_rate_history(client: httpx.AsyncClient, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/bullion/history"
        assert request.url.params["metal"] == "gold"
        assert request.url.params["purity"] == "916"
        assert request.url.params["days"] == "7"
        return httpx.Response(200, json=SAMPLE_HISTORY_PAYLOAD)

    _patch_async_client(monkeypatch, handler)

    res = await client.get(
        "/api/gold-rates/history", params={"purity": "916", "days": 7}
    )
    assert res.status_code == 200
    body = res.json()
    assert body["metal"] == "gold"
    assert body["purity"] == "916"
    assert body["karat"] == "22K"
    assert body["total"] == 2
    assert len(body["rates"]) == 2
    assert body["rates"][1]["per_gram"] == 11655.3


@pytest.mark.asyncio
async def test_gold_rates_upstream_errors(client: httpx.AsyncClient, monkeypatch):
    def error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={"error": {"message": "Bullion upstream temporarily unavailable"}},
        )

    _patch_async_client(monkeypatch, error_handler)
    res = await client.get("/api/gold-rates")
    assert res.status_code == 502
    assert "Bullion upstream temporarily unavailable" in res.json()["detail"]

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    _patch_async_client(monkeypatch, timeout_handler)
    timeout_res = await client.get("/api/gold-rates")
    assert timeout_res.status_code == 504


@pytest.mark.asyncio
async def test_gold_rates_respects_api_key(monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "local-secret-123")
    db = InMemoryDatabase()
    app = create_app(db_override=db, start_scheduler=False)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as c:
            unauth = await c.get("/api/gold-rates")
            assert unauth.status_code == 401
