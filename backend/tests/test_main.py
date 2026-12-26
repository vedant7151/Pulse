"""
tests/test_main.py — pytest suite for Pulse v3 Crypto Market Intelligence API.
Run: pytest tests/ -v
"""

import os
import pytest
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("GROQ_API_KEY", "test-key-placeholder")
os.environ["ENABLE_LIVE_STREAM"] = "false"
os.environ["ENABLE_FORECAST_WORKER"] = "false"

from main import app  # noqa: E402
from sql_guard import validate_readonly_sql  # noqa: E402


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def auth_headers(client):
    resp = await client.post(
        "/auth/token",
        data={"username": "admin", "password": "password123"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert resp.status_code == 200, f"Login failed: {resp.text}"
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


# ── Auth ──────────────────────────────────────────────────────────────────────
@pytest.mark.anyio
async def test_login_success(client):
    resp = await client.post(
        "/auth/token",
        data={"username": "admin", "password": "password123"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "access_token" in body
    assert body["role"] == "admin"


@pytest.mark.anyio
async def test_login_wrong_password(client):
    resp = await client.post(
        "/auth/token",
        data={"username": "admin", "password": "wrong"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_protected_endpoint_no_token(client):
    resp = await client.get("/market/assets")
    assert resp.status_code == 401


# ── Market endpoints ──────────────────────────────────────────────────────────
@pytest.mark.anyio
async def test_market_assets(client, auth_headers):
    resp = await client.get("/market/assets", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 30
    assert {a["category"] for a in data} >= {"Layer 1", "DeFi", "Meme", "AI & DePIN"}


@pytest.mark.anyio
async def test_market_candles(client, auth_headers):
    resp = await client.get("/market/candles?symbol=BTC-USD&timeframe=1h&limit=24", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 24
    assert {"open", "high", "low", "close", "quote_volume"} <= set(data[0].keys())


@pytest.mark.anyio
async def test_market_spreads(client, auth_headers):
    resp = await client.get("/market/spreads", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 25
    assert "diff_pct" in data[0]


@pytest.mark.anyio
async def test_market_sectors(client, auth_headers):
    resp = await client.get("/market/sectors", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 8
    assert "volume_share_pct" in data[0]


@pytest.mark.anyio
async def test_market_movers(client, auth_headers):
    resp = await client.get("/market/movers?limit=5", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["gainers"]) == 5
    assert len(body["losers"]) == 5
    assert len(body["by_volume"]) == 5


@pytest.mark.anyio
async def test_market_scatter(client, auth_headers):
    resp = await client.get("/market/scatter?days=30", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 20
    assert {"volatility_pct", "avg_daily_volume", "return_pct"} <= set(data[0].keys())


@pytest.mark.anyio
async def test_market_correlations(client, auth_headers):
    resp = await client.get("/market/correlations?days=30", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["symbols"]) >= 5
    assert len(body["matrix"]) == len(body["symbols"])


@pytest.mark.anyio
async def test_market_anomalies(client, auth_headers):
    resp = await client.get("/market/anomalies?limit=10", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) > 0
    assert "z_score" in data[0]


@pytest.mark.anyio
async def test_forecast_btc(client, auth_headers):
    resp = await client.get("/forecast/BTC-USD?timeframe=1d", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "BTC-USD"
    assert isinstance(body["data"], list)


# ── sqlglot AST safety guard ──────────────────────────────────────────────────
def test_sql_guard_allows_valid_analytics_selects():
    assert validate_readonly_sql("SELECT symbol, close FROM candles_1h LIMIT 10")[0] is True
    assert validate_readonly_sql(
        """
        WITH recent AS (
            SELECT symbol, close FROM candles_1d WHERE exchange = 'coinbase'
        )
        SELECT r.symbol, a.category, r.close
        FROM recent r JOIN assets a ON a.symbol = r.symbol
        LIMIT 20
        """
    )[0] is True


def test_sql_guard_blocks_private_tables_and_writes():
    assert validate_readonly_sql("SELECT * FROM users")[0] is False
    assert validate_readonly_sql("SELECT * FROM chat_turns")[0] is False
    assert validate_readonly_sql("SELECT * FROM user_chat_state")[0] is False
    assert validate_readonly_sql("SELECT * FROM pg_catalog.pg_roles")[0] is False
    assert validate_readonly_sql("DROP TABLE candles_1h")[0] is False
    assert validate_readonly_sql("DELETE FROM anomalies")[0] is False
    assert validate_readonly_sql("SELECT 1 FROM assets; DROP TABLE assets")[0] is False
    assert validate_readonly_sql("SELECT * INTO hacked FROM assets")[0] is False
    assert validate_readonly_sql("SELECT * FROM sales")[0] is False


# ── Chat agent helpers ────────────────────────────────────────────────────────
from chat_agent import _dispatch_tool, infer_chart_spec  # noqa: E402


def test_infer_chart_spec_forecast():
    rows = [
        {"label": "Dec 25", "actual": 48500.0, "forecast": 48400.0},
        {"label": "Dec 26", "actual": 48750.0, "forecast": 48600.0},
    ]
    spec = infer_chart_spec(rows, "get_forecast")
    assert spec is not None
    assert spec["type"] == "line"
    assert spec["x_key"] == "label"
    assert len(spec["series"]) == 2


def test_infer_chart_spec_bar_sql():
    rows = [
        {"category": "Layer 1", "total_volume": 1200000.0},
        {"category": "DeFi", "total_volume": 450000.0},
    ]
    spec = infer_chart_spec(rows, "run_analytics_sql")
    assert spec is not None
    assert spec["type"] == "bar"
    assert spec["x_key"] == "category"


def test_dispatch_sql_blocks_users_table():
    rows, sql, err = _dispatch_tool("run_analytics_sql", {"sql": "SELECT * FROM users"})
    assert rows == []
    assert err is not None and "not allowed" in err.lower()


# ── Health ────────────────────────────────────────────────────────────────────
@pytest.mark.anyio
async def test_health(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] is True
    assert body["readonly_role"] is True
