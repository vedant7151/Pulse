"""
forecasting.py — Prophet crypto forecasting (persisted to `forecasts`) & anomaly queries.

Improvements over v1:
  - Fits Prophet on `candles_1d` or `candles_1h` (Coinbase closes) asynchronously
  - Persists each run into the Neon Postgres `forecasts` table (no fit on GET!)
  - Stores both recent overlapping fitted/predicted points AND future horizon points
    so the frontend can plot Forecast vs. Actual + compute live MAPE % accuracy
  - Reads Z-score anomalies directly from the persisted `anomalies` table
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from psycopg2.extras import execute_values
from sqlalchemy import text

from db import get_engine
from state import state

logger = logging.getLogger("pulse.forecasting")

TABLE_FOR_TF = {"1d": "candles_1d", "1h": "candles_1h"}
FREQ_FOR_TF = {"1d": "D", "1h": "h"}
DEFAULT_PERIODS = {"1d": 14, "1h": 24}

# Top 10 liquid coins across sectors for the scheduled background Prophet worker
CORE_FORECAST_SYMBOLS = [
    "BTC-USD",
    "ETH-USD",
    "SOL-USD",
    "XRP-USD",
    "ADA-USD",
    "DOGE-USD",
    "AVAX-USD",
    "LINK-USD",
    "SUI-USD",
    "TAO-USD",
]


def _load_close_series(symbol: str, timeframe: str = "1d", exchange: str = "coinbase") -> pd.DataFrame:
    if timeframe not in TABLE_FOR_TF:
        raise ValueError(f"Unsupported forecast timeframe: {timeframe}")
    table = TABLE_FOR_TF[timeframe]
    engine = get_engine()
    with engine.connect() as conn:
        df = pd.read_sql_query(
            text(
                f"""
                SELECT bucket_ts, close
                FROM {table}
                WHERE symbol = :sym AND exchange = :ex
                ORDER BY bucket_ts
                """
            ),
            conn,
            params={"sym": symbol, "ex": exchange},
        )
    if df.empty:
        return df
    df["bucket_ts"] = pd.to_datetime(df["bucket_ts"], utc=True)
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna().sort_values("bucket_ts").reset_index(drop=True)
    return df


def run_prophet_forecast(
    symbol: str,
    timeframe: str = "1d",
    periods: int | None = None,
    exchange: str = "coinbase",
    backtest_tail: int = 30,
) -> dict[str, Any]:
    """
    Fit Prophet on historical closes for (symbol, timeframe), persist overlapping
    recent predictions + future horizon predictions to `forecasts`, and invalidate cache.
    """
    from prophet import Prophet  # lazy import (heavy startup)

    # Suppress verbose cmdstanpy logging
    logging.getLogger("cmdstanpy").setLevel(logging.WARNING)
    logging.getLogger("prophet").setLevel(logging.WARNING)

    if timeframe not in TABLE_FOR_TF:
        return {"error": f"Unsupported timeframe '{timeframe}'. Use '1d' or '1h'."}

    horizon = periods or DEFAULT_PERIODS[timeframe]
    df = _load_close_series(symbol, timeframe=timeframe, exchange=exchange)
    if len(df) < 30:
        return {"error": f"Not enough historical data for {symbol} ({timeframe}): need ≥30 rows, got {len(df)}."}

    # Prophet requires tz-naive `ds`
    prophet_df = pd.DataFrame(
        {
            "ds": df["bucket_ts"].dt.tz_localize(None),
            "y": df["close"].astype(float),
        }
    )

    model = Prophet(
        daily_seasonality=(timeframe == "1h"),
        weekly_seasonality=True,
        yearly_seasonality=(timeframe == "1d" and len(prophet_df) >= 300),
        interval_width=0.80,
        changepoint_prior_scale=0.05,
    )
    model.fit(prophet_df)

    future = model.make_future_dataframe(periods=horizon, freq=FREQ_FOR_TF[timeframe])
    fc = model.predict(future)

    # Keep last `backtest_tail` historical points (for Forecast vs. Actual overlay) + all future points
    tail_cutoff = prophet_df["ds"].iloc[-min(backtest_tail, len(prophet_df))]
    fc_save = fc[fc["ds"] >= tail_cutoff][["ds", "yhat", "yhat_lower", "yhat_upper"]].copy()

    run_at = datetime.now(timezone.utc)
    rows = []
    for _, r in fc_save.iterrows():
        target_ts = pd.Timestamp(r["ds"]).tz_localize(timezone.utc).to_pydatetime()
        # Crypto prices cannot be negative; floor lower bound at 0
        yhat = max(0.0, float(r["yhat"]))
        ylow = max(0.0, float(r["yhat_lower"]))
        yhigh = max(yhat, float(r["yhat_upper"]))
        rows.append(
            (run_at, symbol, timeframe, horizon, target_ts, yhat, ylow, yhigh)
        )

    engine = get_engine()
    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cur:
            execute_values(
                cur,
                """
                INSERT INTO forecasts (
                    run_at, symbol, timeframe, horizon_periods, target_ts,
                    yhat, yhat_lower, yhat_upper
                ) VALUES %s
                ON CONFLICT (symbol, timeframe, target_ts, run_at) DO UPDATE SET
                    yhat       = EXCLUDED.yhat,
                    yhat_lower = EXCLUDED.yhat_lower,
                    yhat_upper = EXCLUDED.yhat_upper
                """,
                rows,
                page_size=200,
            )
            # Keep only the 3 most recent runs per (symbol, timeframe) to stay lean on Neon
            cur.execute(
                """
                DELETE FROM forecasts
                WHERE symbol = %s AND timeframe = %s
                  AND run_at NOT IN (
                      SELECT DISTINCT run_at FROM forecasts
                      WHERE symbol = %s AND timeframe = %s
                      ORDER BY run_at DESC
                      LIMIT 3
                  )
                """,
                (symbol, timeframe, symbol, timeframe),
            )
        raw_conn.commit()
    finally:
        raw_conn.close()

    state.cache_invalidate(f"forecast:{symbol}:{timeframe}")
    state.cache_invalidate("forecast:available")
    return get_forecast(symbol, timeframe=timeframe)


def get_forecast(symbol: str, timeframe: str = "1d", history_limit: int = 90) -> dict[str, Any]:
    """
    Read the latest precomputed Prophet forecast from Neon, merged with actual closes.
    Computes MAPE % over overlapping historical (Forecast vs. Actual) points.
    """
    if timeframe not in TABLE_FOR_TF:
        return {"error": f"Unsupported timeframe '{timeframe}'. Use '1d' or '1h'."}

    cache_key = f"forecast:{symbol}:{timeframe}"
    cached = state.cache_get(cache_key)
    if cached is not None:
        return cached

    engine = get_engine()
    with engine.connect() as conn:
        latest_run = conn.execute(
            text(
                """
                SELECT MAX(run_at) FROM forecasts
                WHERE symbol = :sym AND timeframe = :tf
                """
            ),
            {"sym": symbol, "tf": timeframe},
        ).scalar()

        if latest_run is None:
            return {
                "symbol": symbol,
                "timeframe": timeframe,
                "run_at": None,
                "horizon_periods": 0,
                "mape_pct": None,
                "data": [],
                "message": "No precomputed forecast yet. Run POST /forecast/{symbol}/run or wait for worker.",
            }

        fc_rows = conn.execute(
            text(
                """
                SELECT target_ts, yhat, yhat_lower, yhat_upper, horizon_periods
                FROM forecasts
                WHERE symbol = :sym AND timeframe = :tf AND run_at = :run_at
                ORDER BY target_ts ASC
                """
            ),
            {"sym": symbol, "tf": timeframe, "run_at": latest_run},
        ).mappings().all()

        table = TABLE_FOR_TF[timeframe]
        actual_rows = conn.execute(
            text(
                f"""
                SELECT bucket_ts, close
                FROM (
                    SELECT bucket_ts, close FROM {table}
                    WHERE symbol = :sym AND exchange = 'coinbase'
                    ORDER BY bucket_ts DESC
                    LIMIT :lim
                ) sub
                ORDER BY bucket_ts ASC
                """
            ),
            {"sym": symbol, "lim": history_limit},
        ).mappings().all()

    actual_map: dict[datetime, float] = {
        r["bucket_ts"].astimezone(timezone.utc): float(r["close"]) for r in actual_rows
    }
    fc_map: dict[datetime, dict[str, float]] = {
        r["target_ts"].astimezone(timezone.utc): {
            "yhat": float(r["yhat"]),
            "lower": float(r["yhat_lower"]),
            "upper": float(r["yhat_upper"]),
        }
        for r in fc_rows
    }
    horizon = fc_rows[0]["horizon_periods"] if fc_rows else 0
    max_actual_ts = max(actual_map) if actual_map else None

    all_ts = sorted(set(actual_map.keys()) | set(fc_map.keys()))
    data = []
    abs_pct_errors = []
    for ts in all_ts:
        actual = actual_map.get(ts)
        fc = fc_map.get(ts)
        is_forecast = bool(max_actual_ts is not None and ts > max_actual_ts)
        if actual is not None and fc is not None and actual > 0:
            abs_pct_errors.append(abs(actual - fc["yhat"]) / actual * 100.0)
        data.append(
            {
                "ts": ts.isoformat(),
                "label": ts.strftime("%b %d") if timeframe == "1d" else ts.strftime("%b %d %H:%M"),
                "actual": round(actual, 6) if actual is not None else None,
                "forecast": round(fc["yhat"], 6) if fc is not None else None,
                "lower": round(fc["lower"], 6) if fc is not None else None,
                "upper": round(fc["upper"], 6) if fc is not None else None,
                "is_forecast": is_forecast,
            }
        )

    mape_pct = round(float(np.mean(abs_pct_errors)), 2) if abs_pct_errors else None
    result = {
        "symbol": symbol,
        "timeframe": timeframe,
        "run_at": latest_run.isoformat(),
        "horizon_periods": horizon,
        "mape_pct": mape_pct,
        "data": data,
    }
    state.cache_set(cache_key, result, ttl_sec=120.0)
    return result


def list_available_forecasts() -> list[dict[str, Any]]:
    cached = state.cache_get("forecast:available")
    if cached is not None:
        return cached
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT symbol, timeframe, MAX(run_at) AS run_at, MAX(horizon_periods) AS horizon_periods
                FROM forecasts
                GROUP BY symbol, timeframe
                ORDER BY symbol, timeframe
                """
            )
        ).mappings().all()
    out = [
        {
            "symbol": r["symbol"],
            "timeframe": r["timeframe"],
            "run_at": r["run_at"].isoformat() if r["run_at"] else None,
            "horizon_periods": r["horizon_periods"],
        }
        for r in rows
    ]
    state.cache_set("forecast:available", out, ttl_sec=60.0)
    return out


def get_anomalies(
    limit: int = 50,
    symbol: str | None = None,
    timeframe: str | None = None,
    direction: str | None = None,
) -> list[dict[str, Any]]:
    clauses = []
    params: dict[str, Any] = {"limit": limit}
    if symbol:
        clauses.append("symbol = :symbol")
        params["symbol"] = symbol.upper()
    if timeframe:
        clauses.append("timeframe = :timeframe")
        params["timeframe"] = timeframe
    if direction in ("spike", "drop"):
        clauses.append("direction = :direction")
        params["direction"] = direction

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT symbol, exchange, timeframe, bucket_ts, metric,
                       actual_value, expected_value, z_score, direction, deviation_pct
                FROM anomalies
                {where}
                ORDER BY bucket_ts DESC, ABS(z_score) DESC
                LIMIT :limit
                """
            ),
            params,
        ).mappings().all()

    return [
        {
            "symbol": r["symbol"],
            "exchange": r["exchange"],
            "timeframe": r["timeframe"],
            "bucket_ts": r["bucket_ts"].isoformat(),
            "metric": r["metric"],
            "actual_value": float(r["actual_value"]),
            "expected_value": float(r["expected_value"]),
            "z_score": float(r["z_score"]),
            "direction": r["direction"],
            "deviation_pct": float(r["deviation_pct"]),
        }
        for r in rows
    ]


def compute_forecast_batch(
    symbols: list[str] | None = None,
    timeframes: tuple[str, ...] = ("1d", "1h"),
) -> dict[str, Any]:
    """Synchronously run Prophet across core symbols (called via asyncio.to_thread)."""
    targets = symbols or CORE_FORECAST_SYMBOLS
    succeeded = 0
    failed: list[str] = []
    for sym in targets:
        for tf in timeframes:
            try:
                res = run_prophet_forecast(sym, timeframe=tf)
                if "error" in res:
                    failed.append(f"{sym}:{tf} ({res['error']})")
                else:
                    succeeded += 1
                    logger.info("Forecast updated for %s (%s) MAPE=%s%%", sym, tf, res.get("mape_pct"))
            except Exception as exc:
                failed.append(f"{sym}:{tf} ({exc})")
                logger.warning("Forecast failed for %s (%s): %s", sym, tf, exc)
    return {"succeeded": succeeded, "failed": failed}
