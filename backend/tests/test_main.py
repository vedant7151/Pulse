"""
tests/test_main.py — pytest tests for FastAPI backend.
Run: pytest tests/ -v
Requires DATABASE_URL (Neon/Supabase Postgres) to be set in backend/.env and
`python setup_db.py` to have been run at least once (creates + seeds tables).
"""

import pytest
from httpx import AsyncClient, ASGITransport

# We set a dummy key in case tests hit AI endpoints that create the Groq client
import os
os.environ.setdefault("GROQ_API_KEY", "test-key-placeholder")

from main import app  # noqa: E402


# ── Fixtures ──────────────────────────────────────────────────────────────────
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
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# ── Auth tests ────────────────────────────────────────────────────────────────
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
    assert body["token_type"] == "bearer"
    assert body["role"] == "admin"


@pytest.mark.anyio
async def test_login_wrong_password(client):
    resp = await client.post(
        "/auth/token",
        data={"username": "admin", "password": "wrongpassword"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_login_unknown_user(client):
    resp = await client.post(
        "/auth/token",
        data={"username": "nobody", "password": "password123"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_me_endpoint(client, auth_headers):
    resp = await client.get("/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["username"] == "admin"


@pytest.mark.anyio
async def test_protected_endpoint_no_token(client):
    resp = await client.get("/metrics/monthly-revenue")
    assert resp.status_code == 401


# ── Metrics tests ─────────────────────────────────────────────────────────────
@pytest.mark.anyio
async def test_monthly_revenue(client, auth_headers):
    resp = await client.get("/metrics/monthly-revenue", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    if data:
        assert "month" in data[0]
        assert "revenue" in data[0]
        assert data[0]["revenue"] >= 0


@pytest.mark.anyio
async def test_region_breakdown(client, auth_headers):
    resp = await client.get("/metrics/region-breakdown", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    regions = [r["region"] for r in data]
    # Superstore has 4 known regions
    for region in regions:
        assert isinstance(region, str)
        assert len(region) > 0


@pytest.mark.anyio
async def test_top_products(client, auth_headers):
    resp = await client.get("/metrics/top-products", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) <= 10
    if data:
        assert "product_name" in data[0]
        assert "total_sales" in data[0]


@pytest.mark.anyio
async def test_mom_growth(client, auth_headers):
    resp = await client.get("/metrics/mom-growth", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    if len(data) > 1:
        # Second row should have a growth value
        assert "mom_growth_pct" in data[1]


# ── SQL safety tests ──────────────────────────────────────────────────────────
from main import _is_safe_select  # noqa: E402


def test_safe_select():
    assert _is_safe_select("SELECT * FROM sales LIMIT 10") is True
    assert _is_safe_select("select sum(sales) from sales") is True
    assert _is_safe_select("  SELECT id FROM sales  ") is True


def test_unsafe_statements():
    assert _is_safe_select("DROP TABLE sales") is False
    assert _is_safe_select("INSERT INTO sales VALUES (1)") is False
    assert _is_safe_select("UPDATE sales SET sales=0") is False
    assert _is_safe_select("DELETE FROM sales") is False
    assert _is_safe_select("ALTER TABLE sales ADD COLUMN foo TEXT") is False
    assert _is_safe_select("SELECT 1; DROP TABLE sales") is False
    assert _is_safe_select("PRAGMA table_info(sales)") is False


def test_comment_stripping():
    # SQL with comment before DROP should still be caught
    assert _is_safe_select("SELECT 1 -- DROP TABLE sales") is True  # comment safely stripped
    assert _is_safe_select("DROP TABLE -- comment\n sales") is False


# ── Health test ───────────────────────────────────────────────────────────────
@pytest.mark.anyio
async def test_health(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
