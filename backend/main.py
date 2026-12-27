"""
main.py — FastAPI backend v3.0 for Pulse Crypto Market Intelligence.

Features:
- Live Coinbase Exchange + Kraken v2 WebSocket ingestion (embedded `direct` mode
  by default; switch to Kafka/Redpanda via EVENT_BUS=kafka)
- Real-time browser streaming via WebSocket (/ws/live) & SSE (/stream/live)
- 30-pair, 8-sector analytics APIs (candles, spreads, sectors, movers, scatter,
  correlation matrix, anomalies, stream health)
- Background Prophet forecasting worker persisting runs to `forecasts` (with
  Forecast vs. Actual overlay & MAPE % accuracy)
- Dedicated `pulse_readonly` Postgres role + sqlglot AST validator + 5s timeout
- JWT auth, Groq AI executive summary (TTL cached), PDF export, rate limiting
"""

import asyncio
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import uuid4

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import OAuth2PasswordRequestForm
from openai import OpenAI
from pydantic import BaseModel
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy import text

load_dotenv()

from auth import Token, User, authenticate_user, create_access_token, get_current_user, require_admin  # noqa: E402
from chat_agent import classify_sentiment, run_agent_step  # noqa: E402
from db import get_engine, is_dedicated_readonly_role_configured, run_readonly_sql  # noqa: E402
from export_pdf import generate_pdf_report  # noqa: E402
from forecasting import (  # noqa: E402
    compute_forecast_batch,
    get_anomalies,
    get_forecast,
    list_available_forecasts,
    run_prophet_forecast,
)
from ingestion.consumer import MarketConsumer  # noqa: E402
from ingestion.event_bus import get_event_bus  # noqa: E402
from ingestion.models import TOPIC_ALERTS_ANOMALIES, TOPIC_CANDLES_1M, TOPIC_TICKS_RAW  # noqa: E402
from ingestion.producer import MarketProducer  # noqa: E402
from sql_guard import is_safe_select, validate_readonly_sql  # noqa: E402
from state import get_active_redis_url, state  # noqa: E402

logger = logging.getLogger("pulse.api")

GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")

CANDLE_TABLES = {"1m": "candles_1m", "1h": "candles_1h", "1d": "candles_1d"}
SUMMARY_CACHE_TTL = 900  # 15 minutes for live market summary
FORECAST_REFRESH_SEC = int(os.getenv("FORECAST_REFRESH_SEC", "3600"))

_active_redis_url = get_active_redis_url()
limiter = Limiter(key_func=get_remote_address, storage_uri=_active_redis_url or "memory://")


# ── Helpers ───────────────────────────────────────────────────────────────────
def _query_all(sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(text(sql), params or {}).mappings().all()
    return [dict(r) for r in rows]


def _hydrate_snapshots_from_db() -> None:
    """Seed StateStore with latest DB prices so /market/live is instant on boot."""
    rows = _query_all(
        """
        WITH latest_1m AS (
            SELECT DISTINCT ON (symbol, exchange)
                symbol, exchange, bucket_ts, close, spread_avg
            FROM candles_1m
            ORDER BY symbol, exchange, bucket_ts DESC
        ),
        latest_1h AS (
            SELECT symbol, exchange, bucket_ts, close, quote_volume,
                   ROW_NUMBER() OVER (PARTITION BY symbol, exchange ORDER BY bucket_ts DESC) AS rn
            FROM candles_1h
        ),
        cur_1h AS (SELECT symbol, exchange, close FROM latest_1h WHERE rn = 1),
        prev_24h AS (SELECT symbol, exchange, close AS open_24h FROM latest_1h WHERE rn = 25),
        vol_24h AS (
            SELECT symbol, exchange, SUM(quote_volume) AS vol_24h
            FROM latest_1h WHERE rn <= 24 GROUP BY symbol, exchange
        )
        SELECT a.symbol, a.name, a.category, e.exchange,
               COALESCE(m.close, c.close) AS price,
               m.spread_avg,
               COALESCE(m.bucket_ts, now()) AS ts,
               p.open_24h,
               v.vol_24h
        FROM assets a
        CROSS JOIN (VALUES ('coinbase'), ('kraken')) AS e(exchange)
        LEFT JOIN latest_1m m ON m.symbol = a.symbol AND m.exchange = e.exchange
        LEFT JOIN cur_1h c ON c.symbol = a.symbol AND c.exchange = e.exchange
        LEFT JOIN prev_24h p ON p.symbol = a.symbol AND p.exchange = e.exchange
        LEFT JOIN vol_24h v ON v.symbol = a.symbol AND v.exchange = e.exchange
        WHERE COALESCE(m.close, c.close) IS NOT NULL
        """
    )
    for r in rows:
        price = float(r["price"])
        open_24h = float(r["open_24h"]) if r["open_24h"] else None
        chg = round((price - open_24h) / open_24h * 100.0, 3) if open_24h and open_24h > 0 else None
        state.set_snapshot(
            r["exchange"],
            r["symbol"],
            {
                "symbol": r["symbol"],
                "exchange": r["exchange"],
                "price": price,
                "size": 0.0,
                "bid": None,
                "ask": None,
                "spread_pct": float(r["spread_avg"]) if r["spread_avg"] is not None else None,
                "open_24h": open_24h,
                "volume_24h": float(r["vol_24h"]) if r["vol_24h"] is not None else None,
                "change_24h_pct": chg,
                "ts": r["ts"].isoformat() if r["ts"] else datetime.now(timezone.utc).isoformat(),
            },
        )


def _is_safe_select(sql: str) -> bool:
    """Compatibility helper backed by sqlglot AST validation."""
    return is_safe_select(sql)


def _extract_sql(raw: str) -> str:
    match = re.search(r"```(?:sql)?\s*(.*?)```", raw, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    match = re.search(r"((?:WITH|SELECT)\b.*?)(?:;|$)", raw, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return raw.strip()


def _llm_client() -> OpenAI:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY is not set")
    return OpenAI(api_key=api_key, base_url=GROQ_BASE_URL)


# ── Chat memory (Postgres-backed) ─────────────────────────────────────────────
def _get_history(session_id: str, limit: int = 20) -> list[dict]:
    rows = _query_all(
        """
        SELECT question, sql_query AS sql, answer
        FROM chat_turns
        WHERE session_id = :sid
        ORDER BY id DESC
        LIMIT :limit
        """,
        {"sid": session_id, "limit": limit},
    )
    return list(reversed(rows))


def _remember_turn(session_id: str, question: str, sql: str, answer: str = "") -> None:
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO chat_turns (session_id, question, sql_query, answer)
                VALUES (:sid, :question, :sql, :answer)
                """
            ),
            {"sid": session_id, "question": question, "sql": sql, "answer": answer},
        )


# ── Dynamic DB schema context for LLM ─────────────────────────────────────────
DB_SCHEMA = """
Tables (PostgreSQL — ONLY these analytics tables are allowed):
  assets(symbol PK, name, base_currency, quote_currency, category, coinbase_id, kraken_rest_pair, kraken_ws_symbol, is_active)
    -- category values: 'Layer 1', 'Payments', 'Layer 2', 'DeFi', 'AI & DePIN', 'Meme', 'Gaming', 'Stablecoin'
  candles_1m(symbol, exchange, bucket_ts, open, high, low, close, volume, quote_volume, trade_count, spread_avg)
  candles_1h(symbol, exchange, bucket_ts, open, high, low, close, volume, quote_volume, trade_count, spread_avg)
  candles_1d(symbol, exchange, bucket_ts, open, high, low, close, volume, quote_volume, trade_count, spread_avg)
    -- exchange values: 'coinbase', 'kraken'
    -- quote_volume is USD volume (always use quote_volume when comparing volume across coins!)
  anomalies(symbol, exchange, timeframe, bucket_ts, metric, actual_value, expected_value, z_score, direction, deviation_pct)
    -- metric: 'return_pct' | 'quote_volume'; direction: 'spike' | 'drop'
  forecasts(run_at, symbol, timeframe, horizon_periods, target_ts, yhat, yhat_lower, yhat_upper)
  stream_health(exchange, last_tick_at, ticks_per_min, status, updated_at)
"""


def _data_freshness() -> tuple[str, str]:
    cached = state.cache_get("meta:freshness")
    if cached:
        return tuple(cached)
    rows = _query_all("SELECT MIN(bucket_ts) AS min_ts, MAX(bucket_ts) AS max_ts FROM candles_1h")
    min_ts = str(rows[0]["min_ts"]) if rows and rows[0]["min_ts"] else "unknown"
    max_ts = str(rows[0]["max_ts"]) if rows and rows[0]["max_ts"] else "unknown"
    state.cache_set("meta:freshness", [min_ts, max_ts], ttl_sec=60.0)
    return min_ts, max_ts


def _sql_prompt(question: str, history: list[dict]) -> str:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    min_ts, max_ts = _data_freshness()
    history_text = ""
    if history:
        history_text = "\nPrevious conversation turns:\n"
        for h in history[-6:]:
            history_text += f"Q: {h['question']}\nSQL: {h['sql']}\n\n"
    return f"""You are a PostgreSQL crypto market analyst. Generate ONE valid read-only SELECT query answering the user's question.
Return ONLY the SQL inside a ```sql code block. No explanation.

{DB_SCHEMA}
{history_text}
TIME CONTEXT:
- Current UTC time: {now_iso}
- Latest hourly candle in database: {max_ts} (earliest hourly candle: {min_ts}).
- Daily candles span ~1–2 years; 1m candles span recent live window.
- Use `NOW() - INTERVAL '...'` or subqueries against `MAX(bucket_ts)` for recent windows.
- Default `exchange = 'coinbase'` unless the user asks to compare exchanges.
- Always use `quote_volume` (USD) instead of raw `volume` when comparing different coins.

User question: {question}"""


# ── Background tasks (Live stream + Prophet worker) ───────────────────────────
async def _on_ingestion_event(topic: str, payload: dict[str, Any]) -> None:
    if topic == TOPIC_TICKS_RAW:
        state.set_snapshot(payload["exchange"], payload["symbol"], payload)
        await state.publish_event({"type": "tick", "data": payload})
    elif topic == TOPIC_CANDLES_1M:
        await state.publish_event({"type": "candle_1m", "data": payload})
    elif topic == TOPIC_ALERTS_ANOMALIES:
        await state.publish_event({"type": "anomaly", "data": payload})


async def _forecast_worker_loop(stop_event: asyncio.Event) -> None:
    """Refresh Prophet forecasts periodically without blocking FastAPI requests."""
    await asyncio.sleep(3)
    while not stop_event.is_set():
        try:
            avail = await asyncio.to_thread(list_available_forecasts)
            have_keys = {(a["symbol"], a["timeframe"]) for a in avail}
            if len(have_keys) == 0:
                logger.info("Seeding initial Prophet forecasts in background...")
                res = await asyncio.to_thread(compute_forecast_batch)
                logger.info("Initial forecast batch done: %s", res)
            else:
                logger.info("Refreshing Prophet forecasts in background...")
                res = await asyncio.to_thread(compute_forecast_batch)
                logger.info("Forecast refresh done: %s", res)
        except Exception as exc:
            logger.warning("Forecast worker error: %s", exc)

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=FORECAST_REFRESH_SEC)
        except asyncio.TimeoutError:
            pass


async def _kafka_tick_relay_loop(stop_event: asyncio.Event) -> None:
    """
    When running decoupled under Docker Compose (ENABLE_LIVE_STREAM=false, EVENT_BUS=kafka),
    relay live raw ticks from Redpanda straight to browser /ws/live subscribers without
    spending Upstash Redis Pub/Sub quota.
    """
    bus = get_event_bus()
    try:
        async for topic, payload in bus.subscribe([TOPIC_TICKS_RAW], group_id="pulse-api-relay"):
            if stop_event.is_set():
                break
            if topic == TOPIC_TICKS_RAW:
                state.set_snapshot(payload["exchange"], payload["symbol"], payload)
                await state.publish_event({"type": "tick", "data": payload})
    except asyncio.CancelledError:
        pass
    except Exception as exc:
        logger.warning("Kafka tick relay stopped: %s", exc)


# ── FastAPI app & lifespan ────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM assets LIMIT 1"))
    except Exception as e:
        raise RuntimeError(
            f"Could not reach `assets` table in Postgres ({e}). "
            "Set DATABASE_URL in backend/.env and run: python backfill_crypto.py"
        )

    await asyncio.to_thread(_hydrate_snapshots_from_db)

    stop_event = asyncio.Event()
    tasks: list[asyncio.Task] = []
    bus = None
    producer = None
    consumer = None

    enable_stream = os.getenv("ENABLE_LIVE_STREAM", "true").lower() in ("1", "true", "yes")
    event_bus_mode = os.getenv("EVENT_BUS", "direct").strip().lower()
    if enable_stream or event_bus_mode == "kafka":
        await state.start_pubsub()
    if enable_stream:
        bus = get_event_bus()
        await bus.start()
        producer = MarketProducer(bus)
        consumer = MarketConsumer(bus, flush_interval_sec=10.0, on_event=_on_ingestion_event)
        tasks.append(asyncio.create_task(producer.run(), name="ws-producer"))
        tasks.append(asyncio.create_task(consumer.run(), name="ws-consumer"))
        app.state.stream_mode = bus.mode
    elif event_bus_mode == "kafka":
        tasks.append(asyncio.create_task(_kafka_tick_relay_loop(stop_event), name="kafka-tick-relay"))
        app.state.stream_mode = "kafka-relay"
    else:
        app.state.stream_mode = "disabled"

    enable_forecasts = os.getenv("ENABLE_FORECAST_WORKER", "true").lower() in ("1", "true", "yes")
    if enable_forecasts:
        tasks.append(asyncio.create_task(_forecast_worker_loop(stop_event), name="prophet-worker"))

    try:
        yield
    finally:
        stop_event.set()
        if producer:
            producer.stop()
        if consumer:
            consumer.stop()
        if bus:
            await bus.stop()
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if consumer:
            try:
                await consumer.flush_once()
            except Exception:
                pass
        await state.stop_pubsub()


app = FastAPI(title="Pulse Crypto Market Intelligence API", version="3.0.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

cors_origins = [
    o.strip()
    for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Auth endpoints ────────────────────────────────────────────────────────────
@app.post("/auth/token", response_model=Token)
async def login(form_data: OAuth2PasswordRequestForm = Depends()):
    user = authenticate_user(form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )
    token = create_access_token(
        data={"sub": user["username"], "role": user["role"]},
        expires_delta=timedelta(minutes=60 * 8),
    )
    return Token(access_token=token, token_type="bearer", role=user["role"])


@app.get("/auth/me", response_model=User)
async def me(current_user: User = Depends(get_current_user)):
    return current_user


# ── Live WebSocket & SSE streaming ────────────────────────────────────────────
@app.websocket("/ws/live")
async def ws_live(websocket: WebSocket):
    """
    Push initial snapshots + real-time Coinbase/Kraken ticks, 1m candles, and anomalies.
    Optional query param: ?symbols=BTC-USD,ETH-USD
    """
    await websocket.accept()
    symbols_param = websocket.query_params.get("symbols", "")
    filter_syms = {s.strip().upper() for s in symbols_param.split(",") if s.strip()} or None

    initial = state.all_snapshots()
    if filter_syms:
        initial = [s for s in initial if s.get("symbol") in filter_syms]
    await websocket.send_json({"type": "snapshot", "data": initial})

    try:
        async for event in state.subscribe():
            if filter_syms:
                ev_sym = (event.get("data") or {}).get("symbol")
                if ev_sym and ev_sym not in filter_syms:
                    continue
            await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


@app.get("/stream/live")
async def sse_live(symbols: str = ""):
    """Server-Sent Events alternative to /ws/live."""
    filter_syms = {s.strip().upper() for s in symbols.split(",") if s.strip()} or None

    async def gen():
        initial = state.all_snapshots()
        if filter_syms:
            initial = [s for s in initial if s.get("symbol") in filter_syms]
        yield f"data: {json.dumps({'type': 'snapshot', 'data': initial})}\n\n"
        async for event in state.subscribe():
            if filter_syms:
                ev_sym = (event.get("data") or {}).get("symbol")
                if ev_sym and ev_sym not in filter_syms:
                    continue
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


# ── Market Analytics endpoints ────────────────────────────────────────────────
@app.get("/market/assets")
@limiter.limit("60/minute")
async def market_assets(request: Request, current_user: User = Depends(get_current_user)):
    cached = state.cache_get("market:assets")
    if cached is not None:
        return cached
    rows = _query_all(
        """
        SELECT symbol, name, base_currency, quote_currency, category,
               coinbase_id, kraken_rest_pair, kraken_ws_symbol
        FROM assets
        WHERE is_active = TRUE
        ORDER BY category, symbol
        """
    )
    state.cache_set("market:assets", rows, ttl_sec=300.0)
    return rows


@app.get("/market/live")
@limiter.limit("120/minute")
async def market_live(request: Request, current_user: User = Depends(get_current_user)):
    """Merged live ticker view across Coinbase & Kraken for all 30 assets."""
    assets = await market_assets(request, current_user)
    health = _query_all("SELECT exchange, last_tick_at, ticks_per_min, status FROM stream_health")
    out = []
    for a in assets:
        sym = a["symbol"]
        cb = state.get_snapshot("coinbase", sym)
        kr = state.get_snapshot("kraken", sym)
        primary = cb or kr or {}
        cb_p = cb["price"] if cb else None
        kr_p = kr["price"] if kr else None
        arb_diff_pct = (
            round((cb_p - kr_p) / kr_p * 100.0, 4)
            if cb_p and kr_p and kr_p > 0
            else None
        )
        out.append(
            {
                "symbol": sym,
                "name": a["name"],
                "category": a["category"],
                "price": primary.get("price"),
                "coinbase_price": cb_p,
                "kraken_price": kr_p,
                "exchange_diff_pct": arb_diff_pct,
                "spread_pct": primary.get("spread_pct"),
                "change_24h_pct": primary.get("change_24h_pct"),
                "volume_24h": primary.get("volume_24h"),
                "ts": primary.get("ts"),
            }
        )
    return {
        "assets": out,
        "health": [
            {
                "exchange": h["exchange"],
                "last_tick_at": h["last_tick_at"].isoformat() if h["last_tick_at"] else None,
                "ticks_per_min": float(h["ticks_per_min"]),
                "status": h["status"],
            }
            for h in health
        ],
        "stream_status": state.status(),
    }


@app.get("/market/candles")
@limiter.limit("60/minute")
async def market_candles(
    request: Request,
    symbol: str = "BTC-USD",
    timeframe: str = "1h",
    exchange: str = "coinbase",
    limit: int = Query(default=200, ge=10, le=750),
    current_user: User = Depends(get_current_user),
):
    if timeframe not in CANDLE_TABLES:
        raise HTTPException(status_code=400, detail="timeframe must be 1m, 1h, or 1d")
    if exchange not in ("coinbase", "kraken"):
        raise HTTPException(status_code=400, detail="exchange must be coinbase or kraken")

    sym = symbol.upper()
    table = CANDLE_TABLES[timeframe]
    rows = _query_all(
        f"""
        SELECT bucket_ts, open, high, low, close, volume, quote_volume, trade_count, spread_avg
        FROM (
            SELECT bucket_ts, open, high, low, close, volume, quote_volume, trade_count, spread_avg
            FROM {table}
            WHERE symbol = :sym AND exchange = :ex
            ORDER BY bucket_ts DESC
            LIMIT :lim
        ) sub
        ORDER BY bucket_ts ASC
        """,
        {"sym": sym, "ex": exchange, "lim": limit},
    )
    return [
        {
            "ts": r["bucket_ts"].isoformat(),
            "label": (
                r["bucket_ts"].strftime("%H:%M")
                if timeframe == "1m"
                else r["bucket_ts"].strftime("%b %d %H:%M")
                if timeframe == "1h"
                else r["bucket_ts"].strftime("%b %d")
            ),
            "open": float(r["open"]),
            "high": float(r["high"]),
            "low": float(r["low"]),
            "close": float(r["close"]),
            "volume": float(r["volume"]),
            "quote_volume": float(r["quote_volume"]),
            "trade_count": int(r["trade_count"]),
            "spread_avg": float(r["spread_avg"]) if r["spread_avg"] is not None else None,
        }
        for r in rows
    ]


@app.get("/market/spreads")
@limiter.limit("60/minute")
async def market_spreads(request: Request, current_user: User = Depends(get_current_user)):
    """Cross-exchange price difference (Coinbase vs Kraken) across all 30 pairs."""
    cached = state.cache_get("market:spreads")
    if cached is not None:
        return cached
    rows = _query_all(
        """
        WITH latest AS (
            SELECT DISTINCT ON (symbol, exchange)
                symbol, exchange, close, spread_avg, bucket_ts
            FROM candles_1h
            ORDER BY symbol, exchange, bucket_ts DESC
        )
        SELECT a.symbol, a.name, a.category,
               cb.close AS coinbase_price,
               kr.close AS kraken_price,
               cb.spread_avg AS coinbase_spread_pct,
               kr.spread_avg AS kraken_spread_pct,
               CASE WHEN kr.close > 0
                    THEN ROUND(((cb.close - kr.close) / kr.close * 100)::numeric, 4)
                    ELSE 0 END AS diff_pct
        FROM assets a
        JOIN latest cb ON cb.symbol = a.symbol AND cb.exchange = 'coinbase'
        JOIN latest kr ON kr.symbol = a.symbol AND kr.exchange = 'kraken'
        ORDER BY ABS(cb.close - kr.close) / NULLIF(kr.close, 0) DESC
        """
    )
    out = [
        {
            "symbol": r["symbol"],
            "name": r["name"],
            "category": r["category"],
            "coinbase_price": float(r["coinbase_price"]),
            "kraken_price": float(r["kraken_price"]),
            "diff_pct": float(r["diff_pct"]),
            "abs_diff_pct": abs(float(r["diff_pct"])),
            "coinbase_spread_pct": float(r["coinbase_spread_pct"]) if r["coinbase_spread_pct"] is not None else None,
            "kraken_spread_pct": float(r["kraken_spread_pct"]) if r["kraken_spread_pct"] is not None else None,
        }
        for r in rows
    ]
    state.cache_set("market:spreads", out, ttl_sec=30.0)
    return out


@app.get("/market/sectors")
@limiter.limit("60/minute")
async def market_sectors(request: Request, current_user: User = Depends(get_current_user)):
    """Sector dominance: 24h USD volume, avg 24h return %, pair count, leader."""
    cached = state.cache_get("market:sectors")
    if cached is not None:
        return cached
    rows = _query_all(
        """
        WITH ranked AS (
            SELECT symbol, bucket_ts, close, quote_volume,
                   ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY bucket_ts DESC) AS rn
            FROM candles_1h
            WHERE exchange = 'coinbase'
        ),
        latest AS (SELECT symbol, close FROM ranked WHERE rn = 1),
        prev24 AS (SELECT symbol, close AS prev_close FROM ranked WHERE rn = 25),
        vol24 AS (
            SELECT symbol, SUM(quote_volume) AS vol_24h
            FROM ranked WHERE rn <= 24 GROUP BY symbol
        ),
        joined AS (
            SELECT a.symbol, a.category,
                   COALESCE(v.vol_24h, 0) AS vol_24h,
                   CASE WHEN p.prev_close > 0
                        THEN (l.close - p.prev_close) / p.prev_close * 100.0
                        ELSE 0 END AS chg_24h
            FROM assets a
            JOIN latest l ON l.symbol = a.symbol
            LEFT JOIN prev24 p ON p.symbol = a.symbol
            LEFT JOIN vol24 v ON v.symbol = a.symbol
        )
        SELECT category,
               COUNT(*) AS pair_count,
               ROUND(SUM(vol_24h)::numeric, 2) AS total_volume_24h,
               ROUND(AVG(chg_24h)::numeric, 2) AS avg_change_24h_pct,
               (ARRAY_AGG(symbol ORDER BY chg_24h DESC))[1] AS top_performer,
               ROUND(MAX(chg_24h)::numeric, 2) AS top_change_pct
        FROM joined
        GROUP BY category
        ORDER BY total_volume_24h DESC
        """
    )
    total_vol = sum(float(r["total_volume_24h"] or 0) for r in rows) or 1.0
    out = [
        {
            "category": r["category"],
            "pair_count": int(r["pair_count"]),
            "total_volume_24h": float(r["total_volume_24h"] or 0),
            "volume_share_pct": round(float(r["total_volume_24h"] or 0) / total_vol * 100.0, 2),
            "avg_change_24h_pct": float(r["avg_change_24h_pct"] or 0),
            "top_performer": r["top_performer"],
            "top_change_pct": float(r["top_change_pct"] or 0),
        }
        for r in rows
    ]
    state.cache_set("market:sectors", out, ttl_sec=60.0)
    return out


@app.get("/market/movers")
@limiter.limit("60/minute")
async def market_movers(
    request: Request,
    limit: int = Query(default=10, ge=3, le=30),
    current_user: User = Depends(get_current_user),
):
    """Top gainers, top losers, and top volume coins over last 24h."""
    cache_key = f"market:movers:{limit}"
    cached = state.cache_get(cache_key)
    if cached is not None:
        return cached
    rows = _query_all(
        """
        WITH ranked AS (
            SELECT symbol, bucket_ts, close, quote_volume,
                   ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY bucket_ts DESC) AS rn
            FROM candles_1h
            WHERE exchange = 'coinbase'
        ),
        latest AS (SELECT symbol, close AS price FROM ranked WHERE rn = 1),
        prev24 AS (SELECT symbol, close AS prev_price FROM ranked WHERE rn = 25),
        vol24 AS (
            SELECT symbol, SUM(quote_volume) AS vol_24h
            FROM ranked WHERE rn <= 24 GROUP BY symbol
        )
        SELECT a.symbol, a.name, a.category, l.price,
               CASE WHEN p.prev_price > 0
                    THEN ROUND(((l.price - p.prev_price) / p.prev_price * 100)::numeric, 2)
                    ELSE 0 END AS change_24h_pct,
               ROUND(COALESCE(v.vol_24h, 0)::numeric, 2) AS volume_24h
        FROM assets a
        JOIN latest l ON l.symbol = a.symbol
        LEFT JOIN prev24 p ON p.symbol = a.symbol
        LEFT JOIN vol24 v ON v.symbol = a.symbol
        """
    )
    items = [
        {
            "symbol": r["symbol"],
            "name": r["name"],
            "category": r["category"],
            "price": float(r["price"]),
            "change_24h_pct": float(r["change_24h_pct"] or 0),
            "volume_24h": float(r["volume_24h"] or 0),
        }
        for r in rows
    ]
    out = {
        "gainers": sorted(items, key=lambda x: x["change_24h_pct"], reverse=True)[:limit],
        "losers": sorted(items, key=lambda x: x["change_24h_pct"])[:limit],
        "by_volume": sorted(items, key=lambda x: x["volume_24h"], reverse=True)[:limit],
    }
    state.cache_set(cache_key, out, ttl_sec=30.0)
    return out


@app.get("/market/scatter")
@limiter.limit("60/minute")
async def market_scatter(
    request: Request,
    days: int = Query(default=30, ge=7, le=180),
    current_user: User = Depends(get_current_user),
):
    """Volatility (daily return stddev %) vs. avg daily USD volume vs. period return %."""
    cache_key = f"market:scatter:{days}"
    cached = state.cache_get(cache_key)
    if cached is not None:
        return cached
    engine = get_engine()
    with engine.connect() as conn:
        df = pd.read_sql_query(
            text(
                """
                SELECT c.symbol, a.name, a.category, c.bucket_ts, c.close, c.quote_volume
                FROM candles_1d c
                JOIN assets a ON a.symbol = c.symbol
                WHERE c.exchange = 'coinbase'
                  AND c.bucket_ts >= (SELECT MAX(bucket_ts) - (:days || ' days')::interval FROM candles_1d)
                ORDER BY c.symbol, c.bucket_ts
                """
            ),
            conn,
            params={"days": days},
        )
    out = []
    if not df.empty:
        for (sym, name, cat), g in df.groupby(["symbol", "name", "category"]):
            g = g.sort_values("bucket_ts")
            if len(g) < 5:
                continue
            rets = g["close"].pct_change().dropna() * 100.0
            total_ret = (g["close"].iloc[-1] - g["close"].iloc[0]) / g["close"].iloc[0] * 100.0
            out.append(
                {
                    "symbol": sym,
                    "name": name,
                    "category": cat,
                    "volatility_pct": round(float(rets.std()), 2),
                    "avg_daily_volume": round(float(g["quote_volume"].mean()), 2),
                    "return_pct": round(float(total_ret), 2),
                    "price": float(g["close"].iloc[-1]),
                }
            )
    state.cache_set(cache_key, out, ttl_sec=120.0)
    return out


@app.get("/market/correlations")
@limiter.limit("30/minute")
async def market_correlations(
    request: Request,
    days: int = Query(default=30, ge=7, le=180),
    symbols: str = "BTC-USD,ETH-USD,SOL-USD,XRP-USD,ADA-USD,DOGE-USD,LINK-USD,AAVE-USD,AVAX-USD,TAO-USD",
    current_user: User = Depends(get_current_user),
):
    """Pearson correlation matrix of daily returns across selected pairs (for heatmap)."""
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()][:12]
    cache_key = f"market:corr:{days}:{','.join(sym_list)}"
    cached = state.cache_get(cache_key)
    if cached is not None:
        return cached
    engine = get_engine()
    with engine.connect() as conn:
        df = pd.read_sql_query(
            text(
                """
                SELECT symbol, bucket_ts, close
                FROM candles_1d
                WHERE exchange = 'coinbase'
                  AND symbol = ANY(:syms)
                  AND bucket_ts >= (SELECT MAX(bucket_ts) - (:days || ' days')::interval FROM candles_1d)
                ORDER BY bucket_ts
                """
            ),
            conn,
            params={"syms": sym_list, "days": days},
        )
    if df.empty:
        return {"symbols": [], "matrix": []}
    pivot = df.pivot_table(index="bucket_ts", columns="symbol", values="close").sort_index()
    rets = pivot.pct_change().dropna(how="all")
    corr = rets.corr().round(3).fillna(0.0)
    ordered = [s for s in sym_list if s in corr.columns]
    matrix = [[float(corr.loc[r, c]) for c in ordered] for r in ordered]
    result = {"symbols": ordered, "days": days, "matrix": matrix}
    state.cache_set(cache_key, result, ttl_sec=180.0)
    return result


@app.get("/market/anomalies")
@limiter.limit("60/minute")
async def market_anomalies(
    request: Request,
    symbol: Optional[str] = None,
    timeframe: Optional[str] = None,
    direction: Optional[str] = None,
    limit: int = Query(default=40, ge=1, le=200),
    current_user: User = Depends(get_current_user),
):
    return get_anomalies(limit=limit, symbol=symbol, timeframe=timeframe, direction=direction)


@app.get("/market/health")
@limiter.limit("60/minute")
async def market_health(request: Request, current_user: User = Depends(get_current_user)):
    rows = _query_all("SELECT exchange, last_tick_at, ticks_per_min, status, updated_at FROM stream_health")
    return {
        "exchanges": [
            {
                "exchange": r["exchange"],
                "last_tick_at": r["last_tick_at"].isoformat() if r["last_tick_at"] else None,
                "ticks_per_min": float(r["ticks_per_min"]),
                "status": r["status"],
            }
            for r in rows
        ],
        "stream": state.status(),
        "readonly_role": is_dedicated_readonly_role_configured(),
    }


# ── Forecasting endpoints ─────────────────────────────────────────────────────
@app.get("/forecast/summary/available")
@limiter.limit("60/minute")
async def forecast_available(request: Request, current_user: User = Depends(get_current_user)):
    return list_available_forecasts()


@app.get("/forecast/{symbol}")
@limiter.limit("60/minute")
async def forecast_symbol(
    request: Request,
    symbol: str,
    timeframe: str = "1d",
    current_user: User = Depends(get_current_user),
):
    if timeframe not in ("1d", "1h"):
        raise HTTPException(status_code=400, detail="timeframe must be 1d or 1h")
    return get_forecast(symbol.upper(), timeframe=timeframe)


@app.post("/forecast/{symbol}/run")
@limiter.limit("6/minute")
async def trigger_forecast(
    request: Request,
    symbol: str,
    timeframe: str = "1d",
    periods: int = Query(default=14, ge=1, le=90),
    current_user: User = Depends(require_admin),
):
    if timeframe not in ("1d", "1h"):
        raise HTTPException(status_code=400, detail="timeframe must be 1d or 1h")
    res = await asyncio.to_thread(run_prophet_forecast, symbol.upper(), timeframe, periods)
    if "error" in res:
        raise HTTPException(status_code=400, detail=res["error"])
    return res


# ── Executive AI Summary (cached via StateStore) ──────────────────────────────
@app.get("/summary/market")
@app.get("/summary/weekly")
@limiter.limit("20/minute")
async def market_summary(request: Request, current_user: User = Depends(get_current_user)):
    cached = state.cache_get("summary:market")
    if cached is not None:
        return cached

    movers = await market_movers(request, limit=5, current_user=current_user)
    sectors = await market_sectors(request, current_user=current_user)
    spreads = await market_spreads(request, current_user=current_user)
    anomalies = get_anomalies(limit=10)

    total_vol_24h = round(sum(s["total_volume_24h"] for s in sectors), 2)
    top_gainer = movers["gainers"][0] if movers["gainers"] else None
    top_loser = movers["losers"][0] if movers["losers"] else None
    top_sector = sectors[0] if sectors else None
    biggest_spread = spreads[0] if spreads else None

    metrics = {
        "tracked_pairs": 30,
        "total_volume_24h_usd": total_vol_24h,
        "top_gainer": top_gainer,
        "top_loser": top_loser,
        "leading_sector": top_sector,
        "biggest_exchange_spread": biggest_spread,
        "recent_anomaly_count": len(anomalies),
    }

    client = _llm_client()
    prompt = f"""You are a concise crypto market analyst. Write exactly 3 sentences summarizing the live 24h market snapshot below. Be specific with coin symbols, percentages, and USD volume.

Data:
{json.dumps(metrics, indent=2)}

Rules:
- Sentence 1: overall 24h USD volume & leading sector
- Sentence 2: biggest gainer vs biggest loser
- Sentence 3: notable Coinbase vs Kraken spread or recent anomaly alert
- No bullet points, no headers, just 3 crisp sentences."""

    try:
        resp = client.chat.completions.create(
            model=GROQ_MODEL,
            max_tokens=1200,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
        )
        summary_text = (resp.choices[0].message.content or "").strip()
    except Exception as e:
        summary_text = f"Summary generation failed: {e}"

    result = {
        "summary": summary_text,
        "metrics": metrics,
        "anomalies": anomalies[:5],
        "cached_at": time.time(),
    }
    if summary_text and not summary_text.startswith("Summary generation failed:"):
        state.cache_set("summary:market", result, ttl_sec=SUMMARY_CACHE_TTL)
    return result


# ── AI Chat endpoints (Phase 6 will upgrade to tool-calling + self-correction + charts) ──
class QueryRequest(BaseModel):
    question: str
    session_id: Optional[str] = None


class ChatHistoryBody(BaseModel):
    session_id: Optional[str] = None
    messages: list[dict] = []


@app.get("/chat/history")
@limiter.limit("60/minute")
async def get_chat_history(request: Request, current_user: User = Depends(get_current_user)):
    rows = _query_all(
        "SELECT session_id, messages FROM user_chat_state WHERE username = :u",
        {"u": current_user.username},
    )
    if not rows:
        return {"session_id": None, "messages": []}
    return {"session_id": rows[0]["session_id"], "messages": rows[0]["messages"] or []}


@app.post("/chat/history")
@limiter.limit("60/minute")
async def save_chat_history(
    request: Request,
    body: ChatHistoryBody,
    current_user: User = Depends(get_current_user),
):
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO user_chat_state (username, session_id, messages, updated_at)
                VALUES (:username, :session_id, CAST(:messages AS JSONB), now())
                ON CONFLICT (username) DO UPDATE
                SET session_id = EXCLUDED.session_id,
                    messages = EXCLUDED.messages,
                    updated_at = now()
                """
            ),
            {
                "username": current_user.username,
                "session_id": body.session_id,
                "messages": json.dumps((body.messages or [])[-50:]),
            },
        )
    return {"ok": True}


@app.post("/query")
@limiter.limit("15/minute")
async def nl_query(
    request: Request,
    body: QueryRequest,
    current_user: User = Depends(require_admin),
):
    """Tool-calling crypto agent with SQL self-correction, inline chart spec, & server sentiment."""
    client = _llm_client()
    session_id = body.session_id or str(uuid4())
    history = _get_history(session_id)

    try:
        agent_res = await asyncio.to_thread(run_agent_step, client, GROQ_MODEL, body.question, history)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Agent failed: {e}")

    if agent_res["direct_answer"]:
        answer_text = agent_res["direct_answer"]
    elif agent_res["error"] and not agent_res["rows"]:
        answer_text = f"I couldn't complete that lookup: {agent_res['error']}"
    else:
        synth_prompt = f"""Question: {body.question}
Tool used: {agent_res['tool_used']}
Results (first 20): {json.dumps(agent_res['rows'][:20], default=str, indent=2)}

Write 2-3 clear, concise sentences suitable for a live crypto market dashboard. Lead with the key coin/number. If discussing Prophet forecast bands, note that lower/upper bounds represent an 80% confidence interval (not 95%). Do not mention SQL."""
        try:
            ans_resp = client.chat.completions.create(
                model=GROQ_MODEL,
                max_tokens=1400,
                messages=[{"role": "user", "content": synth_prompt}],
                temperature=0.2,
            )
            answer_text = (ans_resp.choices[0].message.content or "").strip()
        except Exception as e:
            answer_text = f"Could not generate summary: {e}"

    sentiment = await asyncio.to_thread(classify_sentiment, answer_text, client, GROQ_MODEL)
    trace_label = agent_res["sql"] or (f"tool:{agent_res['tool_used']}" if agent_res["tool_used"] else "")
    _remember_turn(session_id, body.question, trace_label, answer_text)

    return {
        "tool_used": agent_res["tool_used"],
        "sql": agent_res["sql"],
        "retried": agent_res["retried"],
        "result_rows": agent_res["rows"],
        "chart": agent_res["chart"],
        "answer": answer_text,
        "sentiment": sentiment,
        "session_id": session_id,
    }


@app.post("/query/stream")
@limiter.limit("10/minute")
async def nl_query_stream(
    request: Request,
    body: QueryRequest,
    current_user: User = Depends(require_admin),
):
    """Streaming tool-calling agent (SSE: meta w/ chart -> token -> done w/ server sentiment)."""
    client = _llm_client()
    session_id = body.session_id or str(uuid4())
    history = _get_history(session_id)

    try:
        agent_res = await asyncio.to_thread(run_agent_step, client, GROQ_MODEL, body.question, history)
    except Exception as e:
        async def err_gen():
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"
        return StreamingResponse(err_gen(), media_type="text/event-stream")

    async def token_stream():
        meta = {
            "type": "meta",
            "tool_used": agent_res["tool_used"],
            "sql": agent_res["sql"],
            "retried": agent_res["retried"],
            "row_count": len(agent_res["rows"]),
            "rows": agent_res["rows"][:10],
            "chart": agent_res["chart"],
            "session_id": session_id,
        }
        yield f"data: {json.dumps(meta, default=str)}\n\n"

        if agent_res["direct_answer"]:
            text_out = agent_res["direct_answer"]
            yield f"data: {json.dumps({'type': 'token', 'text': text_out})}\n\n"
            sentiment = await asyncio.to_thread(classify_sentiment, text_out, client, GROQ_MODEL)
            _remember_turn(session_id, body.question, agent_res["sql"] or "", text_out)
            yield f"data: {json.dumps({'type': 'done', 'sentiment': sentiment, 'tool_used': agent_res['tool_used'], 'retried': agent_res['retried']})}\n\n"
            return

        if agent_res["error"] and not agent_res["rows"]:
            yield f"data: {json.dumps({'type': 'error', 'error': agent_res['error']})}\n\n"
            return

        synth_prompt = f"""Question: {body.question}
Tool used: {agent_res['tool_used']}
Results (first 20): {json.dumps(agent_res['rows'][:20], default=str, indent=2)}

Write 2-3 crisp market-analyst sentences. Lead with the key coin, price, or percentage. If discussing Prophet forecast bands, note that lower/upper bounds represent an 80% confidence interval (not 95%). Do not mention SQL or tool names."""

        answer_parts: list[str] = []
        try:
            stream = client.chat.completions.create(
                model=GROQ_MODEL,
                max_tokens=1400,
                messages=[{"role": "user", "content": synth_prompt}],
                temperature=0.2,
                stream=True,
            )
            for chunk in stream:
                if not chunk.choices:
                    continue
                token = chunk.choices[0].delta.content
                if token:
                    answer_parts.append(token)
                    yield f"data: {json.dumps({'type': 'token', 'text': token})}\n\n"
            full_answer = "".join(answer_parts)
            sentiment = await asyncio.to_thread(classify_sentiment, full_answer, client, GROQ_MODEL)
            trace_label = agent_res["sql"] or (f"tool:{agent_res['tool_used']}" if agent_res["tool_used"] else "")
            _remember_turn(session_id, body.question, trace_label, full_answer)
            yield f"data: {json.dumps({'type': 'done', 'sentiment': sentiment, 'tool_used': agent_res['tool_used'], 'retried': agent_res['retried']})}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"

    return StreamingResponse(token_stream(), media_type="text/event-stream")


# ── PDF Export ────────────────────────────────────────────────────────────────
@app.get("/export/pdf")
@limiter.limit("5/minute")
async def export_pdf(request: Request, current_user: User = Depends(require_admin)):
    cached_summary = state.cache_get("summary:market") or {}
    summary_text = cached_summary.get("summary")
    try:
        pdf_bytes = generate_pdf_report(market_summary=summary_text)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"PDF generation failed: {e}")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="pulse_crypto_report.pdf"'},
    )


# ── Health ────────────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    db_ok = True
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    return {
        "status": "ok",
        "version": "3.0.0",
        "db": db_ok,
        "readonly_role": is_dedicated_readonly_role_configured(),
        "stream_mode": getattr(app.state, "stream_mode", "unknown"),
        "state": state.status(),
    }
